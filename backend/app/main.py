"""FastAPI server — the front door the React chat widget knocks on.

ELI10: a web server is a waiter. The React app (the customer's menu)
sends an order to POST /api/chat, the waiter carries it to the kitchen
(rag.answer), and brings the dish back as JSON.

Run:  venv\\Scripts\\uvicorn app.main:app --reload --port 8000
"""

import os
import sys
from contextlib import asynccontextmanager

from fastapi import FastAPI, File, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from . import agent, analytics, intake, rag, voice

# Windows consoles default to cp1252 encoding — a single emoji or special
# character in ANY log line would crash the request that printed it
# (this literally killed our first phone call). Force UTF-8, never crash.
for stream in (sys.stdout, sys.stderr):
    if stream and hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8", errors="replace")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Cloud boxes (Render free tier) have EPHEMERAL disks — the vector index
    # may not exist after a deploy/restart. Self-heal: rebuild the brain on
    # boot from the committed knowledge docs (a few seconds, pennies).
    import asyncio

    from . import vector_store
    if not vector_store.collection_ready():
        print("[startup] knowledge index missing - ingesting...", flush=True)
        from . import ingest as ingest_module
        await asyncio.to_thread(ingest_module.main)
        print("[startup] brain rebuilt", flush=True)
    yield
    # On shutdown, push any queued Langfuse traces out before the process
    # dies — otherwise the last few recordings are silently lost.
    if rag.LANGFUSE_ENABLED:
        rag.get_client().shutdown()


app = FastAPI(title="Glow & Grace AI Front Desk", lifespan=lifespan)

# CORS = browser security rule. Without this, the chat page is not allowed
# to call this API from a different address. Locally that page is
# localhost:3000; in production it's the Vercel domain (FRONTEND_ORIGIN).
app.add_middleware(
    CORSMiddleware,
    allow_origins=list({os.getenv("FRONTEND_ORIGIN", "http://localhost:3000"),
                        "http://localhost:3000"}),
    allow_methods=["*"],
    allow_headers=["*"],
)

# Phase 4: /voice/incoming (Twilio webhook) + /voice/stream (call audio)
app.include_router(voice.router)


class ChatRequest(BaseModel):
    message: str
    session_id: str | None = None    # conversation memory key + Langfuse session
    caller_phone: str | None = None  # optional caller identity for lookups


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/info")
def info():
    """Public bits the widget displays: the salon's AI phone line."""
    return {
        "salon_phone": os.getenv("TWILIO_FROM_NUMBER"),
        "voice_ready": voice.VOICE_READY,
    }


@app.post("/api/chat")
def chat(request: ChatRequest):
    """The full agent: RAG brain + booking hands + conversation memory."""
    # No session_id → no memory to key on; treat each message independently
    session = request.session_id or "one-off"
    return agent.chat(request.message, session_id=session,
                      caller_phone=request.caller_phone)


@app.post("/api/ask")
def ask(request: ChatRequest):
    """Phase 1 pure RAG Q&A (no tools, no memory) — kept for comparison."""
    return rag.answer(request.message, session_id=request.session_id)


# ---------- Phase 3: intake form document intelligence ----------

class ReviewRequest(BaseModel):
    action: str                      # 'approve' | 'reject'
    corrections: dict | None = None  # optional human-fixed field values


@app.post("/api/intake/upload")
async def intake_upload(file: UploadFile = File(...)):
    """Photo/scan/PDF of an intake form in → structured record out."""
    data = await file.read()
    return intake.process_upload(file.filename or "upload", data)


@app.get("/api/intake/records")
def intake_records(status: str | None = None):
    """All intake records, optionally filtered (?status=needs_review)."""
    return {"records": intake.list_records(status)}


@app.post("/api/intake/{record_id}/review")
def intake_review(record_id: int, review: ReviewRequest):
    """Human verdict on a queued record (FR3.3)."""
    return intake.review(record_id, review.action, review.corrections)


# ---------- Phase 5: the owner's dashboard numbers ----------

@app.get("/api/analytics")
def analytics_summary():
    """Bookings, intake, SMS, and AI usage — one JSON for the dashboard."""
    return analytics.summary()


# ---------- Phase 6: quality signals ----------

class FeedbackRequest(BaseModel):
    session_id: str
    helpful: bool
    comment: str | None = None


@app.post("/api/feedback")
def feedback(req: FeedbackRequest):
    """Customer thumbs up/down on the chat — stored as a Langfuse score
    attached to the conversation (session), so quality is filterable in
    the flight recorder, not buried in a spreadsheet."""
    if not rag.LANGFUSE_ENABLED:
        return {"ok": False, "reason": "tracing disabled"}
    from langfuse import get_client

    get_client().create_score(
        name="user-feedback",
        value=1.0 if req.helpful else 0.0,
        session_id=req.session_id[:200],
        comment=(req.comment or "")[:500] or None,
    )
    return {"ok": True}
