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

_client: OpenAI | None = None


def _get_client() -> OpenAI:
    global _client
    if _client is None:
        _client = OpenAI()
    return _client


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
    results = vector_store.search(q_embedding, top_k=4)  # Qdrant does the similarity math now

    if LANGFUSE_ENABLED:
        # Record WHAT was retrieved (readable in the UI) without the embeddings
        get_client().update_current_span(
            output=[
                {"source": c.source, "section": c.section, "score": round(s, 3)}
                for c, s in results
            ]
        )
    return results


def _fetch_salon_facts() -> str:
    """Pull THIS salon's own name/hours/address/phone straight out of whatever
    has actually been crawled or curated, instead of hardcoding one specific
    salon's facts into the prompt forever. Runs once at import — restart the
    backend after re-running `python -m app.ingest` to pick up fresh facts.
    """
    try:
        results = _retrieve("business name, opening hours, address, phone number")
    except Exception:
        return "(no salon facts indexed yet — knowledge base may be empty)"
    if not results or results[0][1] < MIN_SIMILARITY:
        return "(no salon facts indexed yet — knowledge base may be empty)"
    return "\n\n".join(f"[{c.source} — {c.section}]\n{c.text}" for c, _ in results[:3])


SALON_FACTS = _fetch_salon_facts()

SYSTEM_PROMPT = f"""You are the friendly virtual receptionist for this salon.

SALON FACTS (name, hours, address, contact — ground truth, do not guess beyond this):
{SALON_FACTS}

Rules:
- Answer ONLY using the SALON FACTS above and the salon information provided in the context below. Never invent prices, durations, policies, or availability.
- If neither the SALON FACTS nor the context has the answer, say you are not sure. If SALON_FACTS includes a phone number, suggest calling it; otherwise say a team member will follow up.
- Keep answers short, warm, and helpful — 1 to 3 sentences, like a great front-desk person.
- Always mention relevant policies proactively (e.g. if someone asks about color services, mention the patch test; if a service needs a deposit, say so).
"""

FALLBACK_ANSWER = (
    "I'm not sure about that one — I don't want to guess! "
    "Please contact us directly and our team will help you right away."
)


@observe(name="salon-chat")  # descriptive trace name — "answer" would be unfindable
def _answer(question: str) -> dict:
    results = _retrieve(question)

    # Guardrail, softened: weak retrieval no longer short-circuits to the
    # fallback — questions like "what's your phone number?" embed far from
    # every chunk, yet SALON_FACTS in the system prompt knows the answer.
    # The prompt's own rules still forbid guessing beyond FACTS + context.
    if not results or results[0][1] < MIN_SIMILARITY:
        results = []
        context = ("(no matching knowledge-base sections — answer ONLY if the "
                   "SALON FACTS cover it, otherwise say you are not sure)")
    else:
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
