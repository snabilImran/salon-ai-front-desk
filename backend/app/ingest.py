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
from .vector_store import close as close_store

# Load .env BEFORE importing Langfuse/OpenAI so keys are in the environment
load_dotenv(Path(__file__).parent.parent / ".env")

LANGFUSE_ENABLED = bool(os.getenv("LANGFUSE_SECRET_KEY"))
if LANGFUSE_ENABLED:
    from langfuse import get_client
    from langfuse.openai import OpenAI  # traces the embedding call too
else:
    from openai import OpenAI

KNOWLEDGE_DIR = Path(__file__).parent.parent / "data" / "knowledge"
CRAWLED_DIR = Path(__file__).parent.parent / "data" / "knowledge_crawled"  # filled by app.crawler
EMBEDDING_MODEL = "text-embedding-3-small"  # cheapest good embedding model: $0.02 per MILLION tokens
MAX_SECTION_CHARS = 2000  # crawled pages may lack headings — slice anything bigger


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
    return [piece for s in sections for piece in _slice_if_long(s)]


def _slice_if_long(section: dict) -> list[dict]:
    """Crawled pages often have no '## ' headings, so a whole page lands in
    one giant section. Giant chunks retrieve badly (their fingerprint is a
    blur of many topics) — slice them into ~1200-char pieces on paragraph
    boundaries instead."""
    text = section["text"]
    if len(text) <= MAX_SECTION_CHARS:
        return [section]
    pieces, current = [], ""
    for para in text.split("\n\n"):
        if current and len(current) + len(para) > 1200:
            pieces.append(current.strip())
            current = ""
        current += para + "\n\n"
    if current.strip():
        pieces.append(current.strip())
    return [
        {**section, "section": f"{section['section']} (part {i + 1})", "text": p}
        for i, p in enumerate(pieces)
    ]


def main() -> None:
    client = OpenAI()  # reads OPENAI_API_KEY from the environment

    # 1. Read every markdown file: curated docs + anything the crawler saved
    md_files = sorted(KNOWLEDGE_DIR.glob("*.md"))
    if CRAWLED_DIR.exists():
        md_files += sorted(CRAWLED_DIR.glob("*.md"))
    raw_sections: list[dict] = []
    for md_file in md_files:
        raw_sections.extend(split_into_sections(md_file.read_text(encoding="utf-8"), md_file.name))
    print(f"Chunked {len(raw_sections)} sections from {len(md_files)} documents")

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
    close_store()
    print(f"Saved {len(chunks)} embedded chunks into Qdrant (data/qdrant) — the brain is loaded!")

    if LANGFUSE_ENABLED:
        # Scripts exit immediately — flush pushes queued traces out first.
        # (Long-running servers flush in the background; scripts must do it.)
        get_client().flush()


if __name__ == "__main__":
    main()
