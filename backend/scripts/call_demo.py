"""Demo call: make Grace phone any (verified) number. 📞

ELI10: this is your demo button. Run it, a phone rings, Grace talks.
It reuses whatever webhook the Twilio number currently points at
(set by start_demo.ps1), so there is nothing to configure here.

Usage (from the backend folder):
    venv\\Scripts\\python scripts\\call_demo.py                  # calls the default number
    venv\\Scripts\\python scripts\\call_demo.py +923001234567    # calls someone else*

* Twilio trial accounts can only call VERIFIED numbers — verify a
  client's number first in Twilio Console -> Verified Caller IDs,
  or upgrade the account (~$20) to call anyone.
"""

import sys
from pathlib import Path

import httpx
from dotenv import load_dotenv
from twilio.rest import Client

load_dotenv(Path(__file__).parent.parent / ".env")
import os  # noqa: E402  (after load_dotenv on purpose)

DEFAULT_TO = "+923271996833"

to_number = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_TO

client = Client(os.getenv("TWILIO_ACCOUNT_SID"), os.getenv("TWILIO_AUTH_TOKEN"))
numbers = client.incoming_phone_numbers.list()
if not numbers:
    raise SystemExit("No Twilio phone number on this account.")
number = numbers[0]

webhook = number.voice_url
if not webhook or "trycloudflare" not in webhook and "ngrok" not in webhook:
    print(f"Warning: webhook looks unusual: {webhook}")

# Sanity check: is the tunnel + backend actually alive right now?
base = webhook.rsplit("/voice/", 1)[0]
try:
    ok = httpx.get(f"{base}/api/health", timeout=15).json().get("status") == "ok"
except Exception:
    ok = False
if not ok:
    raise SystemExit(
        f"The backend behind {base} is NOT reachable.\n"
        "Run scripts\\start_demo.ps1 first (starts backend + tunnel + points Twilio)."
    )

call = client.calls.create(to=to_number, from_=number.phone_number,
                           url=webhook, method="POST")
print(f"Calling {to_number} from {number.phone_number} ... (sid {call.sid})")
print("Pick up and talk to Grace!")
