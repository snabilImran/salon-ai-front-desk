"""SMS confirmations — Phase 2, final bite. 📱

ELI10: after a booking, customers expect a text: "You're booked for
Tuesday 2pm!" Twilio is the phone company for programs — you rent a
phone number from them and your code can text (and later, in Phase 4,
CALL) people through it.

Same trick as Langfuse: this module works in two modes.
  - REAL mode: if Twilio keys are in .env, texts actually send.
  - DEMO mode: no keys → every "text" is written to data/sms_outbox.jsonl
    instead, so you can SEE what would have been sent without paying a
    cent. Booking must never fail because texting failed — callers wrap
    us in try/except.

To go real later: twilio.com → free trial number → paste 3 keys in .env.
"""

import json
import os
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).parent.parent / ".env")

OUTBOX = Path(__file__).parent.parent / "data" / "sms_outbox.jsonl"

TWILIO_SID = os.getenv("TWILIO_ACCOUNT_SID")
TWILIO_TOKEN = os.getenv("TWILIO_AUTH_TOKEN")
TWILIO_FROM = os.getenv("TWILIO_FROM_NUMBER")
TWILIO_ENABLED = bool(TWILIO_SID and TWILIO_TOKEN and TWILIO_FROM)


def send_sms(to: str, body: str) -> dict:
    """Send a text (real mode) or record it in the outbox (demo mode)."""
    if TWILIO_ENABLED:
        from twilio.rest import Client

        message = Client(TWILIO_SID, TWILIO_TOKEN).messages.create(
            to=to, from_=TWILIO_FROM, body=body
        )
        return {"sent": True, "mode": "twilio", "sid": message.sid}

    OUTBOX.parent.mkdir(parents=True, exist_ok=True)
    with OUTBOX.open("a", encoding="utf-8") as f:
        f.write(json.dumps({
            "at": datetime.now().isoformat(timespec="seconds"),
            "to": to,
            "body": body,
        }) + "\n")
    return {"sent": False, "mode": "demo-outbox", "outbox": str(OUTBOX)}
