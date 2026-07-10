"""Our own tiny vector store — so you SEE how vector databases work.

ELI10: every chunk of salon text gets a "meaning fingerprint" (a list of
1536 numbers, called an *embedding*). Questions get a fingerprint too.
To find relevant chunks, we measure how similar each chunk's fingerprint
is to the question's fingerprint. That similarity measure is *cosine
similarity*: 1.0 = same meaning, 0.0 = unrelated.

Real vector DBs (Qdrant, Pinecone) do exactly this, just faster and for
millions of chunks. One salon has ~60 chunks, so plain Python is plenty.
We'll swap this file for Qdrant later — the rest of the app won't change.
"""

import json
import math
from dataclasses import dataclass, asdict
from pathlib import Path

INDEX_FILE = Path(__file__).parent.parent / "data" / "index" / "vectors.json"


@dataclass
class Chunk:
    text: str          # the actual salon text, e.g. "## Balayage\nDuration: 3 hours..."
    source: str        # which document it came from, e.g. "services.md"
    section: str       # the heading, e.g. "Balayage"
    embedding: list[float]  # the 1536-number meaning fingerprint


def cosine_similarity(a: list[float], b: list[float]) -> float:
    """How close in meaning are two fingerprints? Returns 0..1-ish."""
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(x * x for x in b))
    return dot / (norm_a * norm_b)


def save(chunks: list[Chunk]) -> None:
    INDEX_FILE.parent.mkdir(parents=True, exist_ok=True)
    INDEX_FILE.write_text(
        json.dumps([asdict(c) for c in chunks]), encoding="utf-8"
    )


def load() -> list[Chunk]:
    data = json.loads(INDEX_FILE.read_text(encoding="utf-8"))
    return [Chunk(**c) for c in data]


def search(question_embedding: list[float], chunks: list[Chunk], top_k: int = 4) -> list[tuple[Chunk, float]]:
    """Return the top_k chunks most similar in meaning to the question."""
    scored = [(c, cosine_similarity(question_embedding, c.embedding)) for c in chunks]
    scored.sort(key=lambda pair: pair[1], reverse=True)
    return scored[:top_k]
