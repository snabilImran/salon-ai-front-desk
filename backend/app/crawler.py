"""Web crawler — point the brain at any salon's real website. 🕷️

ELI10: a crawler is a very polite robot librarian. You give it ONE page
(the salon's homepage). It reads the page, writes down the useful text,
notes every link to other pages ON THE SAME SITE, then visits those too —
breadth-first, like ripples in a pond — until it hits the page limit.

The polite part matters:
  - it checks robots.txt first (the site's "robots welcome/not welcome" sign)
  - it never leaves the site it was pointed at
  - it stops at max_pages so it can't run away

Libraries doing the heavy lifting (not hand-written!):
  - httpx        downloads pages
  - trafilatura  extracts the ARTICLE text from messy HTML (menus, cookie
                 banners, footers stripped automatically — this is a whole
                 research field and we get it in one function call)

Usage:
    venv\\Scripts\\python -m app.crawler https://somesalon.com --max-pages 10
    venv\\Scripts\\python -m app.ingest      # then rebuild the brain
"""

import argparse
import re
import sys
from collections import deque
from pathlib import Path
from urllib import robotparser
from urllib.parse import urljoin, urlparse

import httpx
import trafilatura

DEFAULT_OUT = Path(__file__).parent.parent / "data" / "knowledge_crawled"
USER_AGENT = "GlowGraceKnowledgeBot/1.0 (+salon knowledge indexing)"


def _slugify(url: str) -> str:
    """Turn a URL into a safe filename: /services/hair → services-hair.md"""
    path = urlparse(url).path.strip("/") or "home"
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", path).strip("-").lower()
    return f"{slug[:80]}.md"


def _same_site(url: str, root: str) -> bool:
    return urlparse(url).netloc == urlparse(root).netloc


def crawl_site(start_url: str, max_pages: int = 10, out_dir: Path = DEFAULT_OUT) -> list[dict]:
    """Breadth-first crawl. Returns a report: one entry per page saved."""
    out_dir.mkdir(parents=True, exist_ok=True)

    # Politeness check: does the site allow robots on these pages?
    robots = robotparser.RobotFileParser()
    robots.set_url(urljoin(start_url, "/robots.txt"))
    try:
        robots.read()
    except Exception:
        pass  # no readable robots.txt → default to allowed

    queue = deque([start_url])   # pages waiting to be visited (the ripple front)
    seen = {start_url}           # never visit the same page twice
    report = []

    with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=15,
                      follow_redirects=True) as client:
        while queue and len(report) < max_pages:
            url = queue.popleft()
            try:
                if not robots.can_fetch(USER_AGENT, url):
                    print(f"  skip (robots.txt says no): {url}")
                    continue
                resp = client.get(url)
                if resp.status_code != 200 or "text/html" not in resp.headers.get("content-type", ""):
                    continue
                html = resp.text
            except httpx.HTTPError as e:
                print(f"  skip ({type(e).__name__}): {url}")
                continue

            # trafilatura strips menus/banners/footers and keeps the real content
            text = trafilatura.extract(html, output_format="markdown",
                                       include_links=False, url=url)
            if text and len(text.strip()) > 100:  # ignore near-empty pages
                fname = out_dir / _slugify(url)
                fname.write_text(f"<!-- source: {url} -->\n\n{text.strip()}\n",
                                 encoding="utf-8")
                report.append({"url": url, "file": fname.name, "chars": len(text)})
                print(f"  saved: {url} -> {fname.name} ({len(text)} chars)")

            # collect same-site links for the next ripple
            for link in set(re.findall(r'href=["\']([^"\'#?]+)', html)):
                absolute = urljoin(url, link)
                if (_same_site(absolute, start_url) and absolute not in seen
                        and not re.search(r"\.(jpg|png|gif|pdf|css|js|ico|svg|webp)$", absolute, re.I)):
                    seen.add(absolute)
                    queue.append(absolute)

    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Crawl a salon website into the knowledge base")
    parser.add_argument("url", help="Start URL, e.g. https://somesalon.com")
    parser.add_argument("--max-pages", type=int, default=10)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    print(f"Crawling {args.url} (max {args.max_pages} pages)...")
    pages = crawl_site(args.url, args.max_pages, args.out)
    print(f"\nDone: {len(pages)} pages saved to {args.out}")
    if pages:
        print("Now rebuild the brain:  venv\\Scripts\\python -m app.ingest")
    else:
        sys.exit("No usable pages found - check the URL.")
