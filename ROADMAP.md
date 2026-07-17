# AI Front Desk for Beauty Salons — Build Roadmap

A portfolio project: a complete "AI employee" for a beauty salon that answers questions,
books appointments, reads documents, and talks on the phone.

Think of the finished agent as a person:

| Body part | What it does | Phase |
|---|---|---|
| 🧠 Brain | Knows everything about the salon (prices, policies, hours) | **Phase 1 — RAG** |
| ✋ Hands | Can DO things: book appointments, send SMS, update the CRM | **Phase 2 — MCP tools** |
| 👀 Eyes | Reads uploaded documents (intake forms, gift cards) with OCR | **Phase 3 — Document Intelligence** |
| 👂👄 Ears & Mouth | Answers real phone calls (speech-to-text + text-to-speech) | **Phase 4 — Voice Agent** |
| 📔 Diary | Remembers every conversation, shows stats on a dashboard | **Phase 5 — Analytics** |
| 🩺 Doctor | Watches the agent for mistakes and slowness | **Phase 6 — Observability (Langfuse)** |
| 🏠 House | Lives on the internet 24/7, not just your laptop | **Phase 7 — Deployment (Docker + cloud)** |

---

## Phase 1 — The Brain (RAG) ✅ DONE

**RAG = Retrieval-Augmented Generation.** ELI10: the AI is a smart new employee who
knows nothing about YOUR salon. Instead of making them memorize everything (impossible),
you give them a **binder of salon documents**. When a customer asks a question, the AI
first *flips to the right page* (Retrieval), then *answers using that page* (Generation).
No page found → it says "let me connect you to the salon" instead of guessing. Guessed
prices = angry customers, so this matters.

**The pieces:**
1. **Knowledge docs** (`backend/data/knowledge/`) — the binder: services, prices, policies, FAQ, staff.
2. **Chunking** — cut the binder into bite-size cards (one FAQ, one service each).
3. **Embeddings** (OpenAI `text-embedding-3-small`) — turn each card into a list of ~1500
   numbers that captures its *meaning*. Cards about similar things get similar numbers.
   ELI10: a "meaning fingerprint". Cost: pennies for a whole salon.
4. **Vector store** — a box that holds all fingerprints and can instantly find the cards
   closest in meaning to a question. We build our own tiny one first (~40 lines!) so you
   SEE how it works, then swap in Qdrant (a real one) later.
5. **The LLM** (`gpt-4o-mini`) — reads the retrieved cards + the question, writes the answer.
6. **FastAPI** — a Python web server: the "front door" the React app knocks on.
7. **Next.js frontend** — the chat widget a salon would embed on their website.

Later in Phase 1: **web crawler** — point the bot at any salon's real website and it
builds its own binder automatically.

## Phase 2 — The Hands (MCP + booking) ✅ DONE

✅ PHASE 2 COMPLETE: Bite 1 appointment book (SQLite) · Bite 2 MCP server · Bite 3 LangGraph agent with conversation memory (+ never-assume-the-service rule) · web crawler (httpx + trafilatura) · Qdrant vector store (local mode; mini_vector_store.py kept as the teaching artifact) · golden-question eval harness (18/18 = 100%) · Bite 4 hard confirmation gate (HumanInTheLoopMiddleware — code-level freeze before book/cancel) · Bite 5 SMS confirmations (Twilio, demo-outbox mode without keys).
**MCP (Model Context Protocol)** = a universal "USB port" for AI tools. We build an MCP
server exposing tools like `check_availability`, `book_appointment`, `send_sms`.
Any AI (Claude, our agent) can plug in and use them. Stack: MCP Python SDK,
Google Calendar/Cal.com API, Twilio (SMS), Airtable (free CRM).
Rules: always confirm before booking, log every tool call, hand off to a human after 2 failures.

## Phase 3 — The Eyes (Document Intelligence) ✅ DONE
Built with a vision LLM (gpt-4o-mini reads AND understands the form in one step —
the 2026 approach; classic OCR like Textract/Tesseract remains for huge scale):
intake.py (per-field confidence + strict JSON schema), validation rules (consent
gate for allergy data!), human-review queue (FR3.3), /api/intake/* endpoints,
staff admin page at /admin, synthetic test forms + PDF path verified (FR3.1).
Hard-won prompt lessons: digit-by-digit phone transcription, empty-checkbox
detection, string-"null" normalization.
**OCR = Optical Character Recognition** — turning a photo of a form into text a computer
can use. Salon use case: new-client intake forms, allergy/patch-test consent forms.
Stack: AWS Textract (or free Tesseract), confidence scores, human review queue for
low-confidence reads. ⚠️ Allergy data is legally "special" — we design consent in from day 1.

## Phase 4 — Ears & Mouth (Voice) ✅ DONE
Proven on real calls: Twilio Media Streams + Deepgram nova-3 + our agent +
ElevenLabs streaming TTS. Turn generations (no stale-answer monologues),
rotating fillers + keep-alive, tuned barge-in, caller-ID injection, keyterm
boost. 6-minute live call completed a full voice booking with the spoken
confirmation gate. Ops lesson: cloudflared quick tunnels need --protocol
http2 (QUIC drops call audio on slow networks); scripts/start_demo.ps1 +
scripts/call_demo.py = self-serve demo kit. Remaining polish: token
streaming toward <1.5s turns.
The showpiece. Caller speaks → **ASR/STT** (Deepgram) turns speech to text → our agent
(brain + hands) decides → **TTS** (ElevenLabs/Cartesia) turns the reply into a voice →
**Twilio** carries the phone call. Orchestrated with **Pipecat or LiveKit** so the caller
can interrupt the AI mid-sentence (barge-in) and each turn stays under ~1.5s.

## Phase 5 — Memory at Scale ✅ DONE (lite)
analytics.py + /api/analytics + /admin/analytics dashboard: KPI tiles
(bookings, forms, texts, AI conversations, AI cost), bookings-per-day chart,
upcoming appointments, top services, Langfuse daily usage. All computed from
data the system already produces (salon.db + outbox + Langfuse metrics API).

## OLD Phase 5 notes (original plan)
Every call transcript and booking gets processed into analytics tables.
Dashboard: calls answered, bookings made, most-asked questions. Stack: Postgres + Metabase/Streamlit.

## Phase 6 — Observability ✅ DONE
Langfuse has traced every turn since day 2 (sessions, tags, costs, retrieval
spans). Completed with: 👍👎 feedback in the widget → session scores via
/api/feedback, and scripts/score_conversations.py — an LLM-as-judge that
grades real conversations (helpfulness/resolution/tone) and writes scores
back onto traces. First real call scored 0.92/0.89/0.95.

## OLD Phase 6 notes (original plan)
**Langfuse** records every agent run like a flight recorder: what came in, which tools
fired, what went out, how long it took, what it cost. This is how you debug an AI.

## Phase 7 — Deployment
**Docker** packs the app into a shipping container that runs the same everywhere.
**GitHub Actions** auto-tests and auto-deploys on every push. Host on a cloud
(AWS/Railway/Fly.io) so the salon's phone line works while you sleep.

---

## Decoding your voice-note wishlist 🙂
- "Lankton" → **LangChain/LangGraph** (agent framework — arrives Phase 2)
- "DDS / STDs" → **TTS / STT** (text-to-speech / speech-to-text — Phase 4)
- "Ring" → **Twilio** telephony (Phase 4)
- "AWS crawl" → **web crawler** (Phase 1b) + **AWS** cloud services (Phases 3 & 7)
- "Setter" → **appointment setter** (Phase 2 booking tools)
- "OCR" → Phase 3 ✔ · "MCP server" → Phase 2 ✔ · "ASR model" → Phase 4 ✔
