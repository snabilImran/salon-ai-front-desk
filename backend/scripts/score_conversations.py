"""LLM-as-judge — Phase 6: score real conversations for quality. 🩺

ELI10: the golden questions test the brain with OUR questions; this
scores what REAL customers actually experienced. A judge model reads
each recent conversation turn and grades it 0–1 on three things:

  helpfulness  did the reply actually help with what was asked?
  resolution   did it move the customer toward done (answer/booking)?
  tone         warm professional receptionist, or robot?

The grades are written back onto each trace in Langfuse, so the owner
can filter for low-scoring conversations and read exactly what went
wrong — turning "I think it's good" into a measured number.

Run whenever you want a quality report:
    venv\\Scripts\\python scripts\\score_conversations.py [--limit 20]
"""

import argparse
import json
import os
import sys
from pathlib import Path

import httpx
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent.parent / ".env")

from langfuse import Langfuse          # noqa: E402
from openai import OpenAI              # noqa: E402

JUDGE_MODEL = "gpt-4o-mini"

JUDGE_SCHEMA = {
    "name": "conversation_grades",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {
            "helpfulness": {"type": "number", "description": "0-1"},
            "resolution": {"type": "number", "description": "0-1"},
            "tone": {"type": "number", "description": "0-1"},
            "reasoning": {"type": "string", "description": "one short sentence"},
        },
        "required": ["helpfulness", "resolution", "tone", "reasoning"],
        "additionalProperties": False,
    },
}

JUDGE_PROMPT = """You are grading ONE turn of a beauty-salon AI receptionist conversation.
Grade 0.0-1.0 on three axes:
- helpfulness: did the reply genuinely address what the customer said?
- resolution: did it move the customer toward their goal (an answer, a booking, a clear next step)? Asking a NEEDED clarifying question counts as progress.
- tone: warm, short, human receptionist = 1.0; cold, rambling, or robotic = low.
Judge only what you see; a reasonable refusal ("we don't offer that") can score high."""


def turn_text(trace: dict) -> tuple[str, str] | None:
    """Extract (customer_message, agent_reply) from a trace, or None."""
    inp, out = trace.get("input"), trace.get("output")
    msg = reply = ""
    if isinstance(inp, dict):
        msgs = inp.get("messages", [])
        if msgs:
            last = msgs[-1]
            msg = str(last.get("content", last) if isinstance(last, dict) else last)
    if isinstance(out, dict):
        m = out.get("messages")
        if isinstance(m, list) and m:
            last = m[-1]
            reply = str(last.get("content", last) if isinstance(last, dict) else last)
    if not msg or not reply:
        return None
    return msg[:500], reply[:800]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args()

    host = os.getenv("LANGFUSE_BASE_URL", "https://cloud.langfuse.com").strip()
    auth = (os.getenv("LANGFUSE_PUBLIC_KEY", ""), os.getenv("LANGFUSE_SECRET_KEY", ""))
    if not auth[0]:
        sys.exit("Langfuse keys missing in .env")

    r = httpx.get(f"{host}/api/public/traces",
                  params={"name": "salon-agent", "limit": args.limit},
                  auth=auth, timeout=30)
    r.raise_for_status()
    traces = r.json()["data"]
    print(f"Judging {len(traces)} recent conversation turns...\n")

    judge = OpenAI()
    langfuse = Langfuse()
    graded = 0
    totals = {"helpfulness": 0.0, "resolution": 0.0, "tone": 0.0}

    for t in traces:
        pair = turn_text(t)
        if pair is None:
            continue
        customer, agent_reply = pair
        completion = judge.chat.completions.create(
            model=JUDGE_MODEL,
            response_format={"type": "json_schema", "json_schema": JUDGE_SCHEMA},
            messages=[
                {"role": "system", "content": JUDGE_PROMPT},
                {"role": "user",
                 "content": f"CUSTOMER: {customer}\n\nAGENT: {agent_reply}"},
            ],
            temperature=0,
        )
        grades = json.loads(completion.choices[0].message.content)
        for axis in ("helpfulness", "resolution", "tone"):
            langfuse.create_score(
                name=f"judge-{axis}",
                value=float(grades[axis]),
                trace_id=t["id"],
                comment=grades["reasoning"][:300],
            )
            totals[axis] += float(grades[axis])
        graded += 1
        flag = "" if min(grades["helpfulness"], grades["tone"]) >= 0.7 else "  <-- LOW"
        print(f"  h={grades['helpfulness']:.1f} r={grades['resolution']:.1f} "
              f"t={grades['tone']:.1f}  {customer[:60]!r}{flag}")

    langfuse.flush()
    if graded:
        print(f"\nAverages over {graded} turns: " + ", ".join(
            f"{k}={v / graded:.2f}" for k, v in totals.items()))
        print("Scores are attached to each trace in Langfuse - filter by 'judge-helpfulness'.")


if __name__ == "__main__":
    main()
