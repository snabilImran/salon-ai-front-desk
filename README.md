# ☎️ AI Front Desk — a complete AI employee for beauty salons

A portfolio project built from scratch: an AI receptionist that **answers real
phone calls**, chats on the web, **books appointments** (with a hard,
code-level confirmation gate), reads intake forms from photos, texts
confirmations, and reports its own quality — for about **$0.03 per
conversation-heavy day**.

Point the crawler at any salon's website and the same codebase becomes *that*
salon's front desk: identity, hours, prices, and policies all flow from the
crawled knowledge base.

## The AI employee, organ by organ

| Organ | What it does | How |
|---|---|---|
| 🧠 **Brain** | Answers only from the salon's real documents, refuses to guess | RAG: OpenAI embeddings + Qdrant (local mode) + gpt-4o-mini, web crawler (httpx + trafilatura), golden-question eval harness (16/16) |
| ✋ **Hands** | Checks availability, books, cancels — with per-visitor conversation memory | LangGraph `create_agent` + SQLite booking engine + **HumanInTheLoopMiddleware**: the graph freezes before any booking/cancel until the customer says yes |
| 🔌 **Universal plug** | The same booking tools, usable by ANY AI (Claude Desktop, etc.) | MCP server (FastMCP) with typed inputs, safety annotations, actionable errors |
| 👀 **Eyes** | Reads new-client intake forms from photos/PDFs | gpt-4o-mini vision + strict JSON schema, per-field confidence, consent gate for allergy data, human-review queue + staff UI (`/admin`) |
| 👂👄 **Ears & Mouth** | Real phone calls with barge-in, fillers, caller-ID awareness | Twilio Media Streams ⇄ Deepgram nova-3 (streaming STT) ⇄ agent ⇄ ElevenLabs flash (streaming TTS), turn-generation logic kills stale answers |
| 📱 **Texts** | Booking/cancellation SMS | Twilio (demo-outbox mode without keys) |
| 📔 **Diary** | Owner dashboard: bookings, top services, AI cost | `/admin/analytics` — computed from data the system already produces |
| 🩺 **Doctor** | Every turn traced; conversations graded; customers can rate replies | Langfuse tracing + sessions, LLM-as-judge scorer, 👍👎 feedback → scores |

## Battle-tested on real calls

The voice agent completed a **6-minute live phone call** (Pakistan ↔ US) that
included service discovery, price questions, an unavailable-service refusal, a
mid-booking name correction, and a spoken confirmation gate — ending with a
real row in the appointment book. The debugging war stories are in the git
log: the emoji that crashed a phone call, the QUIC tunnel that went deaf while
health checks passed, the model that read a phone number wrong at 100%
confidence.

## Run it

```powershell
# one-time
cd backend
python -m venv venv
venv\Scripts\pip install -r requirements.txt
copy .env.example .env        # add your keys (OpenAI required; rest optional)
venv\Scripts\python -m app.crawler https://YOUR-SALON.com --max-pages 10
venv\Scripts\python -m app.ingest
```

```powershell
# every session — web chat + admin
venv\Scripts\uvicorn app.main:app --reload --port 8000     # terminal 1
cd frontend; npm run dev                                    # terminal 2
# chat:      http://localhost:3000
# staff:     http://localhost:3000/admin  and  /admin/analytics
```

```powershell
# phone demo (needs Twilio/Deepgram/ElevenLabs keys in .env)
powershell -File scripts\start_demo.ps1     # backend + tunnel + Twilio wiring
venv\Scripts\python scripts\call_demo.py    # the AI calls your phone
```

```powershell
# quality gates
venv\Scripts\python -m app.evaluate                    # golden questions (target >=90%)
venv\Scripts\python scripts\score_conversations.py     # LLM-judge on real conversations
```

## Repo map

```
backend/app/
  rag.py            the Brain: retrieval + grounded answers + SALON_FACTS
  vector_store.py   Qdrant local mode (mini_vector_store.py = the hand-built teaching version)
  crawler.py        polite website crawler (robots.txt, same-site, menu-stripping in ingest)
  ingest.py         docs -> chunks -> embeddings -> Qdrant
  booking.py        SQLite appointment engine (overlap detection, phone-match cancel)
  agent.py          LangGraph agent + confirmation gate + conversation memory
  mcp_server.py     the booking tools as an MCP server
  intake.py         the Eyes: vision extraction + validation + review queue
  voice.py          the Ears & Mouth: Twilio <-> Deepgram <-> agent <-> ElevenLabs
  analytics.py      the Diary: owner metrics
  evaluate.py       golden-question eval harness
backend/scripts/    start_demo.ps1, call_demo.py, score_conversations.py, sample forms
frontend/app/       chat widget (+feedback), /admin intake review, /admin/analytics
ROADMAP.md          the 7-phase build plan with plain-English explanations
```

## Design principles this project demonstrates

- **Hand-write to learn, library to ship** — the vector store was built by hand
  first (40 lines), then swapped for Qdrant behind the same interface.
- **Politeness is prompts; safety is code** — the model is *asked* to confirm
  bookings, but the LangGraph middleware *physically* freezes execution until
  the customer approves.
- **Never code against memory** — every SDK surface (Deepgram v7, Langfuse v4,
  LangChain 1.x middleware) was introspected from the installed package before
  use.
- **Analyze what you already produce** — the dashboard and the judge run on
  traces and tables the system creates naturally.
- **Evals over vibes** — a golden-question suite and an LLM judge turn "it
  seems good" into numbers that catch regressions in 60 seconds.
