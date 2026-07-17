"""Vector store — now powered by Qdrant. 📦 (You've graduated!)

ELI10: in Phase 1 we hand-built a 40-line "meaning fingerprint" box so
you could SEE how vector databases work (that lesson lives on in
mini_vector_store.py — the museum piece). Now we follow the grown-up
rule: hand-write to learn, library to ship. Qdrant is a real vector
database used in production by huge companies.

The magic: Qdrant here runs in "local mode" — the library stores
everything in a folder (data/qdrant/), no server, no account, no cost.
When the salon grows, we change ONE line (point QdrantClient at Qdrant
Cloud's free tier) and nothing else in the app changes. That's the
payoff of keeping the same interface: ingest.py and rag.py don't care
what's behind these three functions.

One quirk of local mode: only ONE program may hold the folder at a time
(it locks it). If ingest fails with a lock error, stop the backend
server first, re-run ingest, then start it again.
"""

from dataclasses import dataclass
from pathlib import Path

from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams

QDRANT_PATH = Path(__file__).parent.parent / "data" / "qdrant"
COLLECTION = "salon_knowledge"

_client: QdrantClient | None = None


@dataclass
class Chunk:
    text: str          # the actual salon text
    source: str        # which document it came from, e.g. "services.md"
    section: str       # the heading, e.g. "Balayage"
    embedding: list[float] | None = None  # only needed at save time


def _get_client() -> QdrantClient:
    global _client
    if _client is None:
        QDRANT_PATH.mkdir(parents=True, exist_ok=True)
        try:
            _client = QdrantClient(path=str(QDRANT_PATH))
        except RuntimeError as e:
            raise RuntimeError(
                "Qdrant's local storage is locked by another process. "
                "Stop the backend server (Ctrl+C), run this again, then restart it."
            ) from e
    return _client


def save(chunks: list[Chunk]) -> None:
    """Rebuild the collection from scratch with the given chunks."""
    client = _get_client()
    if client.collection_exists(COLLECTION):
        client.delete_collection(COLLECTION)
    client.create_collection(
        COLLECTION,
        vectors_config=VectorParams(size=len(chunks[0].embedding), distance=Distance.COSINE),
    )
    client.upsert(
        COLLECTION,
        points=[
            PointStruct(
                id=i,
                vector=c.embedding,
                payload={"text": c.text, "source": c.source, "section": c.section},
            )
            for i, c in enumerate(chunks)
        ],
    )


def search(question_embedding: list[float], top_k: int = 4) -> list[tuple[Chunk, float]]:
    """Return the top_k chunks most similar in meaning to the question."""
    hits = _get_client().query_points(COLLECTION, query=question_embedding, limit=top_k).points
    return [(Chunk(**hit.payload), hit.score) for hit in hits]


def collection_ready() -> bool:
    """Does the knowledge index exist yet? (Used by startup self-healing.)"""
    try:
        return _get_client().collection_exists(COLLECTION)
    except RuntimeError:
        return True  # folder locked by another process — that one manages it


def close() -> None:
    """Release the local-mode folder lock (scripts should call this at exit)."""
    global _client
    if _client is not None:
        _client.close()
        _client = None
