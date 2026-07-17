"""The Ears & Mouth — Phase 4: your AI answers a real phone call.

ELI10: when someone calls the salon's Twilio number, this relay race
runs for EVERY sentence the caller says:

  caller's voice -> Twilio streams the sound to us over a websocket
  -> Deepgram (the EARS) turns it into words as they're spoken
  -> our existing agent (brain + hands + confirmation gate) decides
  -> ElevenLabs (the MOUTH) speaks the reply back into the call

HUMAN-FEEL RULES (added after real-call feedback — "it's a robot!"):

  1. ONE VOICE AT A TIME (turn generations): every new caller utterance
     gets a generation number. Only the answer belonging to the LATEST
     generation may reach the caller's ear — stale answers from earlier
     questions are silently dropped instead of queuing into a monologue.
  2. FILLERS ARE RARE AND VARIED: "one moment" only when the agent is
     genuinely slow (tools), and the phrase rotates so it never sounds
     like a broken record.
  3. START SPEAKING EARLY: audio streams to the caller while ElevenLabs
     is still generating the rest of the sentence (no more waiting for
     the whole file).
  4. SHORT SPOKEN SENTENCES: on the phone the agent is told to answer in
     one natural sentence — nobody wants a paragraph read at them.
  5. BARGE-IN, POLITELY TUNED: two or more words interrupt her instantly
     (and cancel whatever she was about to say); a lone "okay" or a
     cough does not cut her off.

Telephone audio is mulaw at 8000 Hz; Deepgram and ElevenLabs both speak
it natively, so we never convert audio ourselves.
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
ELEVEN_VOICE = os.getenv("ELEVENLABS_VOICE_ID", "21m00Tcm4TlvDq8ikWAM")
VOICE_READY = bool(DEEPGRAM_KEY and ELEVEN_KEY)

# Generic on purpose: the salon's real name lives in the knowledge base
# (SALON_FACTS), and the agent introduces specifics itself when asked.
GREETING = "Thanks for calling! This is Grace, the salon's assistant. How can I help you today?"

# Fillers: only for genuinely slow turns, rotating so it never repeats.
FILLERS = [
    "One moment please.",
    "Let me check that for you.",
    "Just a second.",
    "Sure, checking now.",
]
FILLER_AFTER_SECONDS = 1.5   # fast answers (most of them) get NO filler
KEEPALIVE_PHRASE = "Thanks for your patience, almost done."
KEEPALIVE_EVERY_SECONDS = 6.0  # marathon tool-chains must not go silent
BARGE_IN_MIN_WORDS = 2       # "okay" or a cough must not cut her off

_audio_cache: dict[str, bytes] = {}  # pre-synthesized phrases (greeting, fillers)


# ---------- the front door: Twilio asks "what do I do with this call?" ----------

@router.post("/voice/incoming")
async def incoming_call(request: Request):
    """Twilio hits this URL the moment someone dials our number.
    We answer with TwiML — Twilio's little XML instruction language."""
    if not VOICE_READY:
        twiml = (
            '<?xml version="1.0" encoding="UTF-8"?><Response>'
            "<Say>The voice agent is not fully configured yet. "
            "Please add the Deepgram and Eleven Labs keys, then call again.</Say></Response>"
        )
    else:
        # Caller ID: the agent can't see phone metadata, so when a customer
        # says "book it on this number", we must hand it the actual number.
        # Inbound calls: the human is 'From'; outbound API calls: 'To'.
        form = await request.form()
        direction = str(form.get("Direction", "inbound"))
        human_number = str(form.get("To" if direction.startswith("outbound") else "From", ""))
        host = request.headers.get("host", "localhost:8000")
        twiml = (
            '<?xml version="1.0" encoding="UTF-8"?><Response><Connect>'
            f'<Stream url="wss://{host}/voice/stream">'
            f'<Parameter name="customer_phone" value="{human_number}"/>'
            "</Stream></Connect></Response>"
        )
    return Response(content=twiml, media_type="application/xml")


# ---------- the call loop ----------

@router.websocket("/voice/stream")
async def voice_stream(ws: WebSocket) -> None:
    await ws.accept()

    from deepgram import AsyncDeepgramClient  # only needed on calls

    deepgram = AsyncDeepgramClient(api_key=DEEPGRAM_KEY)
    stream_sid: str | None = None
    call_sid: str = "unknown-call"
    customer_phone: str = ""   # caller id, delivered via TwiML <Parameter>
    speaking = False   # is our audio currently playing to the caller?
    gen = 0            # turn generation — only the newest turn may speak
    sentence_parts: list[str] = []

    # ----- the Mouth -----

    async def send_audio(audio_iter, my_gen: int) -> None:
        """Forward audio chunks into the call, aborting instantly if the
        conversation has moved on (gen changed = caller interrupted)."""
        async for chunk in audio_iter:
            if gen != my_gen:
                return  # stale — stop feeding Twilio's buffer immediately
            await ws.send_json({
                "event": "media",
                "streamSid": stream_sid,
                "media": {"payload": base64.b64encode(chunk).decode()},
            })
        await ws.send_json({
            "event": "mark", "streamSid": stream_sid, "mark": {"name": "done"},
        })

    async def speak_cached(text: str, my_gen: int) -> None:
        """Instant playback for pre-synthesized phrases (greeting, fillers)."""
        if text not in _audio_cache:
            async with httpx.AsyncClient() as hx:
                r = await hx.post(
                    f"https://api.elevenlabs.io/v1/text-to-speech/{ELEVEN_VOICE}/stream",
                    params={"output_format": "ulaw_8000", "optimize_streaming_latency": 3},
                    headers={"xi-api-key": ELEVEN_KEY},
                    json={"text": text, "model_id": "eleven_flash_v2_5"},
                    timeout=60,
                )
                r.raise_for_status()
                _audio_cache[text] = r.content

        async def chunks():
            audio = _audio_cache[text]
            for i in range(0, len(audio), 4000):
                yield audio[i:i + 4000]

        await send_audio(chunks(), my_gen)

    async def speak_streaming(text: str, my_gen: int) -> None:
        """Real answers: stream audio to the caller WHILE ElevenLabs is
        still generating it — she starts talking much sooner."""
        async with httpx.AsyncClient() as hx:
            async with hx.stream(
                "POST",
                f"https://api.elevenlabs.io/v1/text-to-speech/{ELEVEN_VOICE}/stream",
                params={"output_format": "ulaw_8000", "optimize_streaming_latency": 3},
                headers={"xi-api-key": ELEVEN_KEY},
                json={"text": text, "model_id": "eleven_flash_v2_5"},
                timeout=60,
            ) as r:
                r.raise_for_status()
                await send_audio(r.aiter_bytes(4000), my_gen)

    # ----- the Brain -----

    async def handle_turn(user_text: str, my_gen: int) -> None:
        """words -> agent -> voice. The agent's answer arrives SENTENCE BY
        SENTENCE (token streaming) — the caller hears the first words while
        the model is still writing the rest."""
        nonlocal speaking
        queue: asyncio.Queue = asyncio.Queue()
        loop = asyncio.get_running_loop()

        def produce() -> None:
            """Runs the sync agent stream in a thread, feeding the queue."""
            try:
                for piece in agent.chat_stream(user_text, call_sid, customer_phone):
                    loop.call_soon_threadsafe(queue.put_nowait, piece)
            except Exception as e:
                print(f"[turn] agent stream crashed: {type(e).__name__}: {e}", flush=True)
                loop.call_soon_threadsafe(
                    queue.put_nowait,
                    "Sorry, something went wrong on my side — could you say that again?")
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, None)  # end marker

        producer = asyncio.create_task(asyncio.to_thread(produce))

        # Wait for the FIRST sentence; fill any silence like a human would.
        waits = 0
        while True:
            try:
                timeout = FILLER_AFTER_SECONDS if waits == 0 else KEEPALIVE_EVERY_SECONDS
                piece = await asyncio.wait_for(queue.get(), timeout)
                break
            except TimeoutError:
                if gen != my_gen:
                    await producer
                    return  # caller moved on while we were thinking
                speaking = True
                await speak_cached(
                    FILLERS[my_gen % len(FILLERS)] if waits == 0 else KEEPALIVE_PHRASE,
                    my_gen)
                waits += 1

        # Speak sentences as they arrive; drop everything if interrupted.
        while piece is not None:
            if gen == my_gen:
                speaking = True
                await speak_streaming(piece, my_gen)
            piece = await queue.get()
        await producer

    # ----- the Ears -----

    async def listen_to_ears(ears) -> None:
        # Background tasks swallow their own crashes — without the
        # try/except+prints below, a dead ear looks identical to silence.
        nonlocal speaking, sentence_parts, gen
        events_seen = 0
        try:
            async for event in ears:
                events_seen += 1
                if events_seen <= 3:
                    print(f"[ears] event {events_seen}: {type(event).__name__}", flush=True)
                if type(event).__name__ != "ListenV1Results":
                    continue
                alt = event.channel.alternatives[0]
                if speaking and len(alt.transcript.split()) >= BARGE_IN_MIN_WORDS:
                    # Real interruption: silence her AND invalidate pending speech.
                    gen += 1
                    await ws.send_json({"event": "clear", "streamSid": stream_sid})
                    speaking = False
                if event.is_final and alt.transcript.strip():
                    sentence_parts.append(alt.transcript)
                if event.speech_final and sentence_parts:
                    user_text = " ".join(sentence_parts).strip()
                    sentence_parts = []
                    gen += 1  # this utterance owns the conversation now
                    print(f"  CALLER: {user_text}", flush=True)
                    asyncio.create_task(handle_turn(user_text, gen))
        except Exception as e:
            print(f"[ears] CRASHED: {type(e).__name__}: {e}", flush=True)
        finally:
            print(f"[ears] stream closed after {events_seen} events", flush=True)

    # ----- Twilio protocol pump -----

    async with deepgram.listen.v1.connect(
        model="nova-3",
        encoding="mulaw",
        sample_rate=8000,
        channels=1,
        interim_results=True,   # words arrive WHILE the caller speaks (barge-in)
        endpointing=250,        # 250ms silence = "they finished a thought"
        smart_format=True,
        punctuate=True,
        # Salon vocabulary boost: the Ears heard "Urban Facial" instead of
        # "Herbal Facial" on a real call — keyterms tilt them toward our menu.
        keyterm=["threading", "balayage", "keratin", "herbal facial",
                 "brazilian", "waxing", "henna", "highlights", "blowout",
                 "eyebrow", "manicure"],
    ) as ears:
        ears_task: asyncio.Task | None = None
        try:
            while True:
                message = json.loads(await ws.receive_text())
                event = message.get("event")

                if event == "start":
                    stream_sid = message["start"]["streamSid"]
                    call_sid = message["start"].get("callSid", stream_sid)
                    customer_phone = message["start"].get(
                        "customParameters", {}).get("customer_phone", "")
                    print(f"[call] started: {call_sid} customer={customer_phone}", flush=True)
                    ears_task = asyncio.create_task(listen_to_ears(ears))
                    speaking = True
                    await speak_cached(GREETING, gen)

                elif event == "media":
                    # Only the caller's audio goes to the Ears (defensive:
                    # some stream configs also deliver our own outbound track)
                    if message["media"].get("track", "inbound") == "inbound":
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
