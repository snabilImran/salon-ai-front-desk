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

load_dotenv(Path(__file__).parent.parent / ".env")

# Langfuse = the "flight recorder" for the AI (Phase 6, started early).
# ELI10: every question gets recorded like a plane's black box — what came
# in, which flash cards were retrieved, what the LLM said, how long it took,
# and what it cost. When the bot gives a weird answer, you replay the tape.
#
# If Langfuse keys are set in .env we trace everything; if not, the app
# runs exactly the same, just without recording.
if os.getenv("LANGFUSE_SECRET_KEY"):
    from langfuse import observe
    from langfuse.openai import OpenAI  # drop-in OpenAI client that auto-logs every call
else:
    from openai import OpenAI

    def observe(**_kwargs):
        """No-op stand-in so @observe() still works with Langfuse off."""
        def wrap(fn):
            return fn
        return wrap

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


@observe()  # records this whole function as one trace in Langfuse
def answer(question: str) -> dict:
    """Returns {"answer": str, "sources": [{"source", "section", "score"}]}"""
    client = _get_client()

    # Step 1: fingerprint the question
    q_embedding = client.embeddings.create(model=EMBEDDING_MODEL, input=question).data[0].embedding

    # Step 2: retrieve the most relevant cards
    results = vector_store.search(q_embedding, _get_chunks(), top_k=4)

    # Guardrail: if even the BEST match is weak, don't let the LLM guess
    if not results or results[0][1] < MIN_SIMILARITY:
        return {"answer": FALLBACK_ANSWER, "sources": []}

    # Step 3: build the context block the LLM is allowed to use
    context = "\n\n---\n\n".join(
        f"[{chunk.source} — {chunk.section}]\n{chunk.text}" for chunk, _ in results
    )

    completion = client.chat.completions.create(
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
