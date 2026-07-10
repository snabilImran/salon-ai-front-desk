"""The RAG answer pipeline: question → retrieve → grounded answer.

ELI10: when a customer asks something, we
  1. get the question's meaning fingerprint (embedding),
  2. find the 4 most similar flash cards in our index (retrieval),
  3. hand those cards + the question to the LLM with strict instructions:
     "answer ONLY from these cards" (generation).

The strict instructions are the safety net: an AI that invents a price or
a policy is worse than no AI. If no card is similar enough, we don't even
ask the LLM — we hand off to a human.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

from . import vector_store

# Load .env BEFORE importing Langfuse: the Langfuse client reads its keys
# from the environment at import time (wrong order = silent misconfig).
load_dotenv(Path(__file__).parent.parent / ".env")

# Langfuse = the "flight recorder" for the AI (Phase 6, started early).
# ELI10: every question gets recorded like a plane's black box — what came
# in, which flash cards were retrieved, what the LLM said, how long it took,
# and what it cost. When the bot gives a weird answer, you replay the tape.
#
# If Langfuse keys are set in .env we trace everything; if not, the app
# runs exactly the same, just without recording.
# Both keys required — with only one set, the SDK starts but silently drops
# every trace, which is worse than tracing being off.
LANGFUSE_ENABLED = bool(
    os.getenv("LANGFUSE_SECRET_KEY") and os.getenv("LANGFUSE_PUBLIC_KEY")
)

if LANGFUSE_ENABLED:
    from langfuse import get_client, observe, propagate_attributes
    from langfuse.openai import OpenAI  # drop-in OpenAI client that auto-logs every call
else:
    from contextlib import nullcontext

    from openai import OpenAI

    def observe(*args, **_kwargs):
        """No-op stand-in so @observe(...) still works with Langfuse off."""
        if args and callable(args[0]):
            return args[0]

        def wrap(fn):
            return fn

        return wrap

    def propagate_attributes(**_kwargs):
        return nullcontext()

    def get_client():
        return None


EMBEDDING_MODEL = "text-embedding-3-small"
CHAT_MODEL = "gpt-4o-mini"  # cheap + fast — perfect for grounded Q&A
MIN_SIMILARITY = 0.30       # below this, the best match is probably irrelevant

FALLBACK_ANSWER = (
    "I'm not sure about that one — I don't want to guess! "
    "Please call us at (555) 210-4488 and our team will help you right away."
)

SYSTEM_PROMPT = """You are the friendly virtual receptionist for Glow & Grace Beauty Salon.

Rules:
- Answer ONLY using the salon information provided in the context below. Never invent prices, durations, policies, or availability.
- If the context does not contain the answer, say you are not sure and suggest calling the salon at (555) 210-4488.
- Keep answers short, warm, and helpful — 1 to 3 sentences, like a great front-desk person.
- Always mention relevant policies proactively (e.g. if someone asks about color services, mention the patch test; if a service needs a deposit, say so).
"""

_client: OpenAI | None = None
_chunks: list[vector_store.Chunk] | None = None


def _get_client() -> OpenAI:
    global _client
    if _client is None:
        _client = OpenAI()
    return _client


def _get_chunks() -> list[vector_store.Chunk]:
    global _chunks
    if _chunks is None:
        _chunks = vector_store.load()  # load the index once, keep it in memory
    return _chunks


# as_type="retriever" tells Langfuse this span is a retrieval step, so the
# UI shows it with retrieval-specific analytics. capture_output=False because
# the raw return value contains 1536-number embeddings — we record a compact
# summary below instead of megabytes of floats.
@observe(name="retrieve-knowledge", as_type="retriever", capture_output=False)
def _retrieve(question: str) -> list[tuple[vector_store.Chunk, float]]:
    """Steps 1+2: fingerprint the question, find the most similar cards."""
    q_embedding = (
        _get_client().embeddings.create(model=EMBEDDING_MODEL, input=question).data[0].embedding
    )
    results = vector_store.search(q_embedding, _get_chunks(), top_k=4)

    if LANGFUSE_ENABLED:
        # Record WHAT was retrieved (readable in the UI) without the embeddings
        get_client().update_current_span(
            output=[
                {"source": c.source, "section": c.section, "score": round(s, 3)}
                for c, s in results
            ]
        )
    return results


@observe(name="salon-chat")  # descriptive trace name — "answer" would be unfindable
def _answer(question: str) -> dict:
    results = _retrieve(question)

    # Guardrail: if even the BEST match is weak, don't let the LLM guess
    if not results or results[0][1] < MIN_SIMILARITY:
        return {"answer": FALLBACK_ANSWER, "sources": []}

    # Step 3: build the context block the LLM is allowed to use
    context = "\n\n---\n\n".join(
        f"[{chunk.source} — {chunk.section}]\n{chunk.text}" for chunk, _ in results
    )

    completion = _get_client().chat.completions.create(
        model=CHAT_MODEL,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"Salon information (context):\n{context}\n\nCustomer question: {question}"},
        ],
        temperature=0.3,  # low temperature = stick to the facts, less creativity
    )

    return {
        "answer": completion.choices[0].message.content,
        "sources": [
            {"source": chunk.source, "section": chunk.section, "score": round(score, 3)}
            for chunk, score in results
        ],
    }


def answer(question: str, session_id: str | None = None) -> dict:
    """Public entry point. Returns {"answer": str, "sources": [...]}.

    session_id groups all messages from one website visitor into a single
    conversation in Langfuse's Sessions view — without it, a 5-message chat
    shows up as 5 unrelated traces. The attributes set here are inherited
    by every span created inside the `with` block.
    """
    attributes: dict = {"tags": ["rag", "chat-widget"]}
    if session_id:
        # Clip whatever the client sent — Langfuse session ids max out at 200 chars.
        # No session_id → no session at all (better than fake one-message sessions).
        attributes["session_id"] = str(session_id)[:200]
    with propagate_attributes(**attributes):
        return _answer(question)
