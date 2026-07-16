"""The Ears & Mouth — Phase 4: your AI answers a real phone call. 📞

ELI10: when someone calls the salon's Twilio number, this is the relay
race that runs for EVERY sentence the caller says:

  caller's voice ──► Twilio (the phone company) streams the raw sound
  to us over a websocket, in tiny base64 chunks, 50 per second
       │
       ▼
  Deepgram (the EARS 👂) listens to the chunks as they arrive and
  tells us the words — including "the speaker finished a sentence"
       │
       ▼
  our EXISTING agent (brain + hands + confirmation gate — Phase 2,
  unchanged!) decides what to say or do
       │
       ▼
  ElevenLabs (the MOUTH 👄) turns the reply into speech, and we
  stream it back through the same websocket into the caller's ear

Why a websocket and not normal requests? A phone call is a firehose,
not a letter: audio flows continuously in BOTH directions at once.

Barge-in: if the caller starts talking while the AI is speaking, we
send Twilio a "clear" message — the AI instantly shuts up and listens.
That one trick is what separates "demo" from "feels human".

The phone number's audio format is mulaw at 8000 Hz — 1950s telephone
quality (that's why phone calls sound like phone calls). Both Deepgram
and ElevenLabs speak it natively, so we never convert audio ourselves.
"""

import asyncio
import base64
import json
import os

import httpx
from fastapi import APIRouter, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import Response

from . import agent

router = APIRouter()

DEEPGRAM_KEY = os.getenv("DEEPGRAM_API_KEY")
ELEVEN_KEY = os.getenv("ELEVENLABS_API_KEY")
ELEVEN_VOICE = os.getenv("ELEVENLABS_VOICE_ID", "21m00Tcm4TlvDq8ikWAM")  # "Rachel"
VOICE_READY = bool(DEEPGRAM_KEY and ELEVEN_KEY)

# Generic on purpose: the salon's real name lives in the knowledge base
# (SALON_FACTS), and the agent introduces specifics itself when asked.
GREETING = "Thanks for calling! This is Grace, the salon's A I assistant. How can I help you today?"

# Dead-air killer: if the agent needs tools (4-5s), the caller hears
# silence and starts saying "hello?" — which then interrupts the answer.
# Humans fill that silence ("hmm, let me check...") — so does Grace now.
FILLER = "Let me check that for you, one moment."
FILLER_AFTER_SECONDS = 1.2   # answers faster than this need no filler
BARGE_IN_MIN_WORDS = 2       # "hello?" or a cough must not cut Grace off

_audio_cache: dict[str, bytes] = {}  # pre-synthesized phrases (filler, greeting)


# ---------- the front door: Twilio asks "what do I do with this call?" ----------

@router.post("/voice/incoming")
async def incoming_call(request: Request):
    """Twilio hits this URL the moment someone dials our number.
    We answer with TwiML — Twilio's little XML instruction language."""
    if not VOICE_READY:
        # Graceful fallback using Twilio's own robot voice: prove the wiring
        # works even before Deepgram/ElevenLabs keys are configured.
        twiml = (
            '<?xml version="1.0" encoding="UTF-8"?><Response>'
            "<Say>The voice agent is not fully configured yet. "
            "Please add the Deepgram and Eleven Labs keys, then call again.</Say></Response>"
        )
    else:
        host = request.headers.get("host", "localhost:8000")
        twiml = (
            '<?xml version="1.0" encoding="UTF-8"?><Response><Connect>'
            f'<Stream url="wss://{host}/voice/stream"/>'
            "</Connect></Response>"
        )
    return Response(content=twiml, media_type="application/xml")


# ---------- the Mouth: text → telephone audio ----------

async def tts_ulaw(text: str) -> bytes:
    """ElevenLabs text-to-speech, straight in telephone format (ulaw 8kHz).
    eleven_flash_v2_5 is their low-latency model — voice quality slightly
    below their flagship, but FAST, which matters more on a phone call."""
    async with httpx.AsyncClient() as hx:
        r = await hx.post(
            f"https://api.elevenlabs.io/v1/text-to-speech/{ELEVEN_VOICE}/stream",
            params={"output_format": "ulaw_8000"},
            headers={"xi-api-key": ELEVEN_KEY},
            json={"text": text, "model_id": "eleven_flash_v2_5"},
            timeout=60,
        )
        r.raise_for_status()
        return r.content


async def speak(ws: WebSocket, stream_sid: str, text: str, cache: bool = False) -> None:
    """Send spoken audio into the call, chunked, then a 'mark' so Twilio
    tells us when the last chunk has actually been PLAYED to the caller.
    cache=True: synthesize once, replay instantly forever (greeting/filler)."""
    if cache and text in _audio_cache:
        audio = _audio_cache[text]
    else:
        audio = await tts_ulaw(text)
        if cache:
            _audio_cache[text] = audio
    CHUNK = 4000  # ~half a second of ulaw@8k per websocket message
    for i in range(0, len(audio), CHUNK):
        await ws.send_json({
            "event": "media",
            "streamSid": stream_sid,
            "media": {"payload": base64.b64encode(audio[i:i + CHUNK]).decode()},
        })
    await ws.send_json({
        "event": "mark", "streamSid": stream_sid, "mark": {"name": "done-speaking"},
    })


async def shut_up(ws: WebSocket, stream_sid: str) -> None:
    """Barge-in: caller interrupted — clear all queued audio immediately."""
    await ws.send_json({"event": "clear", "streamSid": stream_sid})


# ---------- the call loop: Ears + Brain + Mouth working together ----------

@router.websocket("/voice/stream")
async def voice_stream(ws: WebSocket) -> None:
    await ws.accept()

    from deepgram import AsyncDeepgramClient  # import here: only needed on calls

    deepgram = AsyncDeepgramClient(api_key=DEEPGRAM_KEY)
    stream_sid: str | None = None
    call_sid: str = "unknown-call"
    speaking = False        # is our audio currently playing to the caller?
    sentence_parts: list[str] = []

    async with deepgram.listen.v1.connect(
        model="nova-3",
        encoding="mulaw",       # telephone audio format, exactly as Twilio sends it
        sample_rate=8000,
        channels=1,
        interim_results=True,   # words arrive WHILE the caller speaks (for barge-in)
        endpointing=300,        # 300ms of silence = "they finished a thought"
        smart_format=True,
        punctuate=True,
    ) as ears:

        async def handle_turn(user_text: str) -> None:
            """One full relay-race lap: words → agent → voice.
            If the agent is slow (tool calls), fill the silence like a human."""
            nonlocal speaking
            agent_task = asyncio.create_task(
                asyncio.to_thread(agent.chat, user_text, call_sid)
            )
            done, _ = await asyncio.wait({agent_task}, timeout=FILLER_AFTER_SECONDS)
            if not done:
                speaking = True
                await speak(ws, stream_sid, FILLER, cache=True)
            answer = (await agent_task)["answer"]
            speaking = True
            await speak(ws, stream_sid, answer)

        async def listen_to_ears() -> None:
            """React to everything Deepgram tells us about the caller's speech."""
            nonlocal speaking, sentence_parts
            async for event in ears:
                kind = type(event).__name__
                if kind == "ListenV1Results":
                    alt = event.channel.alternatives[0]
                    if len(alt.transcript.split()) >= BARGE_IN_MIN_WORDS and speaking:
                        # A real interruption (not a "hello?" or a cough) —
                        # stop speaking instantly and listen.
                        await shut_up(ws, stream_sid)
                        speaking = False
                    if event.is_final and alt.transcript.strip():
                        sentence_parts.append(alt.transcript)
                    if event.speech_final and sentence_parts:
                        user_text = " ".join(sentence_parts).strip()
                        sentence_parts = []
                        print(f"  CALLER: {user_text}", flush=True)
                        asyncio.create_task(handle_turn(user_text))

        ears_task: asyncio.Task | None = None
        try:
            while True:
                message = json.loads(await ws.receive_text())
                event = message.get("event")

                if event == "start":
                    stream_sid = message["start"]["streamSid"]
                    call_sid = message["start"].get("callSid", stream_sid)
                    print(f"[call] started: {call_sid}", flush=True)
                    ears_task = asyncio.create_task(listen_to_ears())
                    speaking = True
                    await speak(ws, stream_sid, GREETING, cache=True)

                elif event == "media":
                    # 20ms of caller audio → straight into Deepgram's ears
                    await ears.send_media(base64.b64decode(message["media"]["payload"]))

                elif event == "mark":
                    speaking = False  # our audio finished playing

                elif event == "stop":
                    print(f"[call] ended: {call_sid}", flush=True)
                    break
        except WebSocketDisconnect:
            print(f"[call] caller hung up: {call_sid}", flush=True)
        finally:
            if ears_task:
                ears_task.cancel()
