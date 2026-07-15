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


def strip_repeated_lines(markdown: str) -> str:
    """Crawled pages repeat their navigation menu ("Home", "Services", "MENU"…)
    several times per page. Those junk lines dilute a chunk's meaning
    fingerprint so badly that real content (like the phone number sitting
    under two copies of the menu) becomes unfindable. Rule: any SHORT line
    that appears 2+ times in the same page is navigation, not content."""
    counts: dict[str, int] = {}
    for line in markdown.splitlines():
        key = line.strip()
        if key:
            counts[key] = counts.get(key, 0) + 1
    kept = [
        line for line in markdown.splitlines()
        if not (line.strip() and len(line.strip()) < 40 and counts[line.strip()] >= 2)
    ]
    return "\n".join(kept)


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
    # (either folder may be absent — e.g. curated docs moved aside for a
    # crawled-only brain, or no crawl done yet)
    md_files: list[Path] = []
    for folder in (KNOWLEDGE_DIR, CRAWLED_DIR):
        if folder.exists():
            md_files += sorted(folder.glob("*.md"))
    if not md_files:
        raise SystemExit("No knowledge documents found - nothing to ingest.")
    raw_sections: list[dict] = []
    for md_file in md_files:
        text = strip_repeated_lines(md_file.read_text(encoding="utf-8"))
        raw_sections.extend(split_into_sections(text, md_file.name))

    # Dedupe: crawlers often save the same page twice (/ and /index.html).
    # Identical chunks waste retrieval slots on copies of one fact.
    seen: set[str] = set()
    unique_sections = []
    for s in raw_sections:
        key = s["text"].strip().lower()
        if key not in seen:
            seen.add(key)
            unique_sections.append(s)
    dropped = len(raw_sections) - len(unique_sections)
    raw_sections = unique_sections
    print(f"Chunked {len(raw_sections)} sections from {len(md_files)} documents"
          + (f" ({dropped} duplicate chunks dropped)" if dropped else ""))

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
