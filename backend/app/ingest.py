"""Ingestion: read the salon's documents → chunk → embed → save the index.

ELI10: this script takes the salon's "binder" (the markdown files in
data/knowledge/), cuts it into flash cards (one per ## heading — one
service, one policy, one FAQ each), asks OpenAI for each card's meaning
fingerprint, and saves everything into data/index/vectors.json.

Run it once at setup, and again whenever the salon changes its documents:
    venv\\Scripts\\python -m app.ingest
"""

import os
from pathlib import Path

from dotenv import load_dotenv

from .vector_store import Chunk, save

# Load .env BEFORE importing Langfuse/OpenAI so keys are in the environment
load_dotenv(Path(__file__).parent.parent / ".env")

LANGFUSE_ENABLED = bool(os.getenv("LANGFUSE_SECRET_KEY"))
if LANGFUSE_ENABLED:
    from langfuse import get_client
    from langfuse.openai import OpenAI  # traces the embedding call too
else:
    from openai import OpenAI

KNOWLEDGE_DIR = Path(__file__).parent.parent / "data" / "knowledge"
EMBEDDING_MODEL = "text-embedding-3-small"  # cheapest good embedding model: $0.02 per MILLION tokens


def split_into_sections(markdown: str, source: str) -> list[dict]:
    """Cut a markdown file into one card per '## ' heading.

    Salon docs are naturally atomic — one FAQ answer or one service per
    heading — so heading-based chunks beat fixed-size chunks here.
    """
    sections = []
    current_heading = "Intro"
    current_lines: list[str] = []

    for line in markdown.splitlines():
        if line.startswith("## "):
            if current_lines and any(l.strip() for l in current_lines):
                sections.append({
                    "section": current_heading,
                    "text": "\n".join(current_lines).strip(),
                    "source": source,
                })
            current_heading = line[3:].strip()
            current_lines = [line]  # keep the heading inside the text — it helps retrieval
        else:
            current_lines.append(line)

    if current_lines and any(l.strip() for l in current_lines):
        sections.append({
            "section": current_heading,
            "text": "\n".join(current_lines).strip(),
            "source": source,
        })
    return sections


def main() -> None:
    client = OpenAI()  # reads OPENAI_API_KEY from the environment

    # 1. Read every markdown file in the knowledge folder
    raw_sections: list[dict] = []
    for md_file in sorted(KNOWLEDGE_DIR.glob("*.md")):
        raw_sections.extend(split_into_sections(md_file.read_text(encoding="utf-8"), md_file.name))
    print(f"Chunked {len(raw_sections)} sections from {len(list(KNOWLEDGE_DIR.glob('*.md')))} documents")

    # 2. Embed ALL chunks in one API call (batching = faster + same price)
    response = client.embeddings.create(
        model=EMBEDDING_MODEL,
        input=[s["text"] for s in raw_sections],
    )

    # 3. Pair each chunk with its fingerprint and save
    chunks = [
        Chunk(
            text=s["text"],
            source=s["source"],
            section=s["section"],
            embedding=item.embedding,
        )
        for s, item in zip(raw_sections, response.data)
    ]
    save(chunks)
    print(f"Saved {len(chunks)} embedded chunks to data/index/vectors.json — the brain is loaded!")

    if LANGFUSE_ENABLED:
        # Scripts exit immediately — flush pushes queued traces out first.
        # (Long-running servers flush in the background; scripts must do it.)
        get_client().flush()


if __name__ == "__main__":
    main()
