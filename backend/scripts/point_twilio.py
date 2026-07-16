"""Point the Twilio number's incoming-call webhook at a public URL.

Usage:  venv\\Scripts\\python scripts\\point_twilio.py https://something.trycloudflare.com
"""

import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from twilio.rest import Client

load_dotenv(Path(__file__).parent.parent / ".env")

if len(sys.argv) < 2:
    raise SystemExit("Usage: point_twilio.py <public-https-url>")
public = sys.argv[1].rstrip("/")

client = Client(os.getenv("TWILIO_ACCOUNT_SID"), os.getenv("TWILIO_AUTH_TOKEN"))
for n in client.incoming_phone_numbers.list():
    n.update(voice_url=f"{public}/voice/incoming", voice_method="POST")
    print(f"{n.phone_number}: incoming calls -> {public}/voice/incoming")
