"""FastAPI server — the front door the React chat widget knocks on.

ELI10: a web server is a waiter. The React app (the customer's menu)
sends an order to POST /api/chat, the waiter carries it to the kitchen
(rag.answer), and brings the dish back as JSON.

Run:  venv\\Scripts\\uvicorn app.main:app --reload --port 8000
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from . import agent, rag


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    # On shutdown, push any queued Langfuse traces out before the process
    # dies — otherwise the last few recordings are silently lost.
    if rag.LANGFUSE_ENABLED:
        rag.get_client().shutdown()


app = FastAPI(title="Glow & Grace AI Front Desk", lifespan=lifespan)

# CORS = browser security rule. Without this, a page on localhost:3000
# (React) is not allowed to call an API on localhost:8000 (this server).
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class ChatRequest(BaseModel):
    message: str
    session_id: str | None = None  # conversation memory key + Langfuse session


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.post("/api/chat")
def chat(request: ChatRequest):
    """The full agent: RAG brain + booking hands + conversation memory."""
    # No session_id → no memory to key on; treat each message independently
    session = request.session_id or "one-off"
    return agent.chat(request.message, session_id=session)


@app.post("/api/ask")
def ask(request: ChatRequest):
    """Phase 1 pure RAG Q&A (no tools, no memory) — kept for comparison."""
    return rag.answer(request.message, session_id=request.session_id)
