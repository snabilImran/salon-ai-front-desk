"""Golden-question evals — measuring accuracy instead of vibing it. 🗳️

ELI10: how do you know your AI receptionist is good? Not by chatting
with it until you feel happy — by giving it a TEST with an answer key.
This file is the test: 18 real customer questions where we know the
facts the answer must contain ("balayage" must mention "185"), plus
trick questions where the ONLY correct move is refusing and giving the
salon's phone number.

Run it after every change to the brain (new docs, new chunking, new
prompt, new vector store). If the score drops, you broke something —
you'll know in 60 seconds instead of hearing it from an angry salon
owner. Professionals call this an "eval harness"; it's the #1 thing
separating real AI products from demos.

Usage (backend server must be running):
    venv\\Scripts\\python -m app.evaluate
"""

import argparse
import json
import sys
from pathlib import Path

import httpx

GOLDEN_FILE = Path(__file__).parent.parent / "evals" / "golden_questions.json"


def run(url: str) -> bool:
    # utf-8-sig: tolerates the BOM marker Windows editors/PowerShell often add
    questions = json.loads(GOLDEN_FILE.read_text(encoding="utf-8-sig"))["questions"]
    passed = 0
    failures = []

    print(f"Running {len(questions)} golden questions against {url}\n")
    for i, q in enumerate(questions, 1):
        try:
            resp = httpx.post(url, json={"message": q["question"]}, timeout=60)
            answer = resp.json()["answer"]
        except Exception as e:
            answer = f"<request failed: {e}>"

        ok = all(need.lower() in answer.lower() for need in q["must_contain"])
        passed += ok
        mark = "PASS" if ok else "FAIL"
        print(f"  {i:2}. [{mark}] ({q['type']:7}) {q['question']}")
        if not ok:
            failures.append((q, answer))

    rate = passed / len(questions)
    print(f"\nScore: {passed}/{len(questions)} = {rate:.0%}  (target from our PRD: >= 90%)")

    for q, answer in failures:
        print(f"\nFAILED: {q['question']}\n  expected to contain: {q['must_contain']}\n  got: {answer[:300]}")

    return rate >= 0.9


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run the golden-question eval set")
    parser.add_argument("--url", default="http://localhost:8000/api/ask",
                        help="Endpoint to test (default: the pure-RAG /api/ask)")
    args = parser.parse_args()
    sys.exit(0 if run(args.url) else 1)
