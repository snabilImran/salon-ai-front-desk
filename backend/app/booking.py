"""The salon's appointment book — Phase 2, Bite 1.

ELI10: a database is a super-organized notebook that answers questions
instantly. Ours (SQLite) lives in ONE file: data/salon.db. Python can
talk to it without installing anything — it's built in.

Our notebook has 4 sections (called *tables*):
  services       what we offer, how long it takes, what it costs
  stylists       who works here and which days
  stylist_skills which stylist can do which service (Mai does nails,
                 not balayage!)
  appointments   the actual bookings — the page everyone fights over

The three actions the AI agent will get as "buttons" in Bite 2 (MCP):
  check_availability(service, date)      → list of free time slots
  book_appointment(...)                  → writes a booking, returns a receipt
  cancel_appointment(booking_id, phone)  → frees the slot (phone must match!)

Try it yourself:  venv\\Scripts\\python -m app.booking
"""

import sqlite3
from datetime import date as date_cls
from datetime import datetime
from pathlib import Path

DB_FILE = Path(__file__).parent.parent / "data" / "salon.db"

# Salon opening hours — minutes since midnight (10:00 = 600).
# MUST match what the knowledge base says (crawled contact page): an agent
# that BOOKS outside the hours it TELLS customers looks broken.
# Wakeup Beauty Salon: Mon-Fri 10-6, Sat 10-5, Sun closed.
OPENING_HOURS = {
    "Mon": (600, 1080),   # 10:00 – 18:00
    "Tue": (600, 1080),
    "Wed": (600, 1080),
    "Thu": (600, 1080),
    "Fri": (600, 1080),
    "Sat": (600, 1020),   # 10:00 – 17:00
    "Sun": None,          # closed
}
SLOT_MINUTES = 30  # customers can book on every half hour

# name, duration_min, price_from, needs_deposit, needs_patch_test
# Real menu from the crawled Wakeup Beauty Salon price list. Durations are
# sensible industry estimates (the website lists prices only) — a real
# client would confirm these in onboarding.
SERVICES = [
    # Threading
    ("Eyebrow Threading", 15, 12, False, False),
    ("Upper Lip Threading", 10, 6, False, False),
    ("Full Face Threading", 30, 33, False, False),
    # Waxing
    ("Eyebrow Waxing", 15, 16, False, False),
    ("Full Face Waxing", 30, 38, False, False),
    ("Under Arms Waxing", 15, 20, False, False),
    ("Full Arms Waxing", 30, 46, False, False),
    ("Full Legs Waxing", 45, 55, False, False),
    ("Regular Bikini Wax", 30, 35, False, False),
    ("Full Brazilian Wax", 45, 55, False, False),
    ("Full Back Wax", 30, 50, False, False),
    # Hair
    ("Shampoo And Cut", 45, 50, False, False),
    ("Shampoo Cut And Style", 60, 60, False, False),
    ("Shampoo And Blowout", 45, 50, False, False),
    ("Hair Styling", 60, 70, False, False),
    ("Deep Conditioning Treatment", 45, 65, False, False),
    ("Keratin Treatment", 150, 240, True, False),   # ≥$200 → deposit
    # Hair color (dyes → patch test)
    ("Root Touch Up", 90, 75, False, True),
    ("Full Color", 120, 80, False, True),
    ("Partial Highlights", 120, 120, False, True),
    ("Full Highlights", 150, 150, False, True),
    ("Balayage", 180, 180, False, True),
    # Skin care
    ("One Hour Dermatological Facial", 60, 70, False, False),
    ("One Hour Herbal Facial", 60, 75, False, False),
    ("Thirty Minute Mini Facial", 30, 45, False, False),
    ("Eyebrow Henna Tint", 30, 30, False, True),
    ("Eyelash Tint", 30, 40, False, True),
    ("Eyelash Lift", 60, 50, False, False),
    # Henna
    ("Henna Tattoo", 30, 20, False, False),
]

_HAIR = ["Shampoo And Cut", "Shampoo Cut And Style", "Shampoo And Blowout",
         "Hair Styling", "Deep Conditioning Treatment", "Keratin Treatment",
         "Root Touch Up", "Full Color", "Partial Highlights", "Full Highlights",
         "Balayage"]
_BEAUTY = ["Eyebrow Threading", "Upper Lip Threading", "Full Face Threading",
           "Eyebrow Waxing", "Full Face Waxing", "Under Arms Waxing",
           "Full Arms Waxing", "Full Legs Waxing", "Regular Bikini Wax",
           "Full Brazilian Wax", "Full Back Wax",
           "One Hour Dermatological Facial", "One Hour Herbal Facial",
           "Thirty Minute Mini Facial", "Eyebrow Henna Tint", "Eyelash Tint",
           "Eyelash Lift", "Henna Tattoo"]

# Placeholder team (the website doesn't list staff — a real client would
# provide names/schedules at onboarding; swap these then).
STYLISTS = [
    ("Mia", "Mon,Tue,Wed,Thu,Fri,Sat", _HAIR),
    ("Zara", "Mon,Tue,Wed,Thu,Fri,Sat", _BEAUTY),
    ("Ayla", "Wed,Thu,Fri,Sat", _BEAUTY),
]


# ---------- tiny helpers ----------

def _to_minutes(hhmm: str) -> int:
    """'14:30' → 870 (numbers are easier to compare than clock strings)."""
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def _to_hhmm(minutes: int) -> str:
    """870 → '14:30'."""
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _weekday(date_str: str) -> str:
    """'2026-07-14' → 'Tue'."""
    return datetime.strptime(date_str, "%Y-%m-%d").strftime("%a")


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row  # rows behave like dicts: row["name"]
    return conn


# ---------- setup: create + seed the notebook ----------

def ensure_db() -> None:
    """Create the tables and fill in the salon's data (only once)."""
    DB_FILE.parent.mkdir(parents=True, exist_ok=True)
    with _connect() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS services (
                id INTEGER PRIMARY KEY,
                name TEXT UNIQUE NOT NULL,
                duration_min INTEGER NOT NULL,
                price_from REAL NOT NULL,
                needs_deposit INTEGER NOT NULL,
                needs_patch_test INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS stylists (
                id INTEGER PRIMARY KEY,
                name TEXT UNIQUE NOT NULL,
                workdays TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS stylist_skills (
                stylist_id INTEGER NOT NULL REFERENCES stylists(id),
                service_id INTEGER NOT NULL REFERENCES services(id)
            );
            CREATE TABLE IF NOT EXISTS appointments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_name TEXT NOT NULL,
                customer_phone TEXT NOT NULL,
                service_id INTEGER NOT NULL REFERENCES services(id),
                stylist_id INTEGER NOT NULL REFERENCES stylists(id),
                date TEXT NOT NULL,
                start_min INTEGER NOT NULL,
                end_min INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'booked',
                created_at TEXT NOT NULL
            );
        """)
        if conn.execute("SELECT COUNT(*) FROM services").fetchone()[0] == 0:
            for name, dur, price, dep, patch in SERVICES:
                conn.execute(
                    "INSERT INTO services (name, duration_min, price_from, needs_deposit, needs_patch_test) VALUES (?,?,?,?,?)",
                    (name, dur, price, int(dep), int(patch)),
                )
            for name, days, skills in STYLISTS:
                cur = conn.execute(
                    "INSERT INTO stylists (name, workdays) VALUES (?,?)", (name, days)
                )
                for skill in skills:
                    conn.execute(
                        "INSERT INTO stylist_skills (stylist_id, service_id) "
                        "SELECT ?, id FROM services WHERE name = ?",
                        (cur.lastrowid, skill),
                    )


def _find_service(conn: sqlite3.Connection, name: str) -> sqlite3.Row | None:
    """Forgiving lookup: 'gel manicure' and 'Gel Manicure' both work."""
    row = conn.execute(
        "SELECT * FROM services WHERE LOWER(name) = LOWER(?)", (name,)
    ).fetchone()
    if row is None:
        row = conn.execute(
            "SELECT * FROM services WHERE LOWER(name) LIKE LOWER(?) ORDER BY LENGTH(name) LIMIT 1",
            (f"%{name}%",),
        ).fetchone()
    return row


def _try_sms(to: str, body: str) -> None:
    """Confirmation texts are a courtesy — a booking must NEVER fail
    because the text couldn't send."""
    try:
        from . import sms

        sms.send_sms(to, body)
    except Exception as e:
        print(f"  (sms skipped: {type(e).__name__}: {e})")


# ---------- the three actions the agent will use ----------

def check_availability(service: str, date: str, stylist: str | None = None) -> dict:
    """Which time slots are free for this service on this date?"""
    ensure_db()
    weekday = _weekday(date)
    hours = OPENING_HOURS[weekday]
    if hours is None:
        return {"ok": False, "error": f"The salon is closed on {weekday} ({date})."}
    if datetime.strptime(date, "%Y-%m-%d").date() < date_cls.today():
        return {"ok": False, "error": "That date is in the past."}

    with _connect() as conn:
        svc = _find_service(conn, service)
        if svc is None:
            return {"ok": False, "error": f"No service found matching '{service}'."}

        # Everyone qualified for this service who works that weekday
        rows = conn.execute(
            "SELECT s.* FROM stylists s JOIN stylist_skills k ON k.stylist_id = s.id "
            "WHERE k.service_id = ? AND instr(s.workdays, ?) > 0",
            (svc["id"], weekday),
        ).fetchall()
        if stylist:
            rows = [r for r in rows if stylist.lower() in r["name"].lower()]
            if not rows:
                return {"ok": False, "error": f"{stylist} doesn't do {svc['name']} or doesn't work {weekday}s."}

        open_min, close_min = hours
        result = []
        for r in rows:
            taken = conn.execute(
                "SELECT start_min, end_min FROM appointments "
                "WHERE stylist_id = ? AND date = ? AND status = 'booked'",
                (r["id"], date),
            ).fetchall()
            free = []
            for start in range(open_min, close_min - svc["duration_min"] + 1, SLOT_MINUTES):
                end = start + svc["duration_min"]
                # overlap test: two blocks collide unless one ends before the other starts
                if all(end <= t["start_min"] or start >= t["end_min"] for t in taken):
                    free.append(_to_hhmm(start))
            if free:
                result.append({"stylist": r["name"], "free_slots": free})

        notes = []
        if svc["needs_patch_test"]:
            notes.append("Patch test required 24–48h before a first-time appointment.")
        if svc["needs_deposit"]:
            notes.append("A deposit is required to book this service.")
        return {
            "ok": True, "service": svc["name"], "date": date, "weekday": weekday,
            "duration_min": svc["duration_min"], "price_from": svc["price_from"],
            "availability": result, "notes": notes,
        }


def book_appointment(service: str, date: str, time: str, customer_name: str,
                     customer_phone: str, stylist: str | None = None) -> dict:
    """Write a booking into the book — only if the slot is really free."""
    avail = check_availability(service, date, stylist)
    if not avail["ok"]:
        return avail

    # Find a stylist (the requested one, or the first) with this exact slot free
    chosen = next(
        (a["stylist"] for a in avail["availability"] if time in a["free_slots"]), None
    )
    if chosen is None:
        alternatives = sorted({t for a in avail["availability"] for t in a["free_slots"]})[:6]
        return {"ok": False, "error": f"{time} is not available on {date}.",
                "alternatives": alternatives}

    with _connect() as conn:
        svc = _find_service(conn, service)
        sty = conn.execute("SELECT * FROM stylists WHERE name = ?", (chosen,)).fetchone()
        start = _to_minutes(time)
        cur = conn.execute(
            "INSERT INTO appointments (customer_name, customer_phone, service_id, "
            "stylist_id, date, start_min, end_min, created_at) VALUES (?,?,?,?,?,?,?,?)",
            (customer_name, customer_phone, svc["id"], sty["id"], date,
             start, start + svc["duration_min"], datetime.now().isoformat(timespec="seconds")),
        )
        receipt = {
            "ok": True, "booking_id": cur.lastrowid, "service": svc["name"],
            "stylist": chosen, "date": date, "time": time,
            "duration_min": svc["duration_min"], "price_from": svc["price_from"],
            "customer": customer_name, "notes": avail["notes"],
        }
    _try_sms(customer_phone,
             f"Glow & Grace: your {receipt['service']} is booked for {date} at {time} "
             f"with {chosen}. Booking #{receipt['booking_id']}. "
             f"Questions? Call (555) 210-4488.")
    return receipt


def _digits(s: str) -> str:
    return "".join(ch for ch in s if ch.isdigit())


def find_bookings(customer_phone: str) -> list[dict]:
    """Active bookings for a phone number — so 'cancel my appointment, use
    this number' works without the customer memorizing a booking ID.
    Phone matching is forgiving: '+92 327...' and '0327...' both match."""
    ensure_db()
    target = _digits(customer_phone)[-10:]
    if not target:
        return []
    out = []
    with _connect() as conn:
        rows = conn.execute(
            "SELECT a.id, a.customer_name, a.customer_phone, a.date, a.start_min, "
            "s.name AS service, st.name AS stylist FROM appointments a "
            "JOIN services s ON s.id = a.service_id "
            "JOIN stylists st ON st.id = a.stylist_id "
            "WHERE a.status = 'booked' ORDER BY a.date, a.start_min").fetchall()
    for r in rows:
        stored = _digits(r["customer_phone"])[-10:]
        if stored and (stored == target or stored.endswith(target) or target.endswith(stored)):
            out.append({"booking_id": r["id"], "customer_name": r["customer_name"],
                        "service": r["service"], "stylist": r["stylist"],
                        "date": r["date"], "time": _to_hhmm(r["start_min"])})
    return out


def cancel_appointment(booking_id: int, customer_phone: str) -> dict:
    """Cancel a booking. The phone number must match the one used to book —
    a simple identity check so strangers can't cancel your appointment."""
    ensure_db()
    with _connect() as conn:
        row = conn.execute(
            "SELECT a.*, s.name AS service_name, st.name AS stylist_name "
            "FROM appointments a JOIN services s ON s.id = a.service_id "
            "JOIN stylists st ON st.id = a.stylist_id WHERE a.id = ?",
            (booking_id,),
        ).fetchone()
        if row is None:
            return {"ok": False, "error": f"No booking #{booking_id} found."}
        if row["customer_phone"] != customer_phone:
            return {"ok": False, "error": "Phone number doesn't match this booking."}
        if row["status"] == "cancelled":
            return {"ok": False, "error": f"Booking #{booking_id} is already cancelled."}
        conn.execute("UPDATE appointments SET status = 'cancelled' WHERE id = ?", (booking_id,))
        result = {"ok": True, "cancelled": booking_id, "service": row["service_name"],
                  "stylist": row["stylist_name"], "date": row["date"],
                  "time": _to_hhmm(row["start_min"])}
    _try_sms(customer_phone,
             f"Glow & Grace: your {result['service']} on {result['date']} at "
             f"{result['time']} has been cancelled. Booking #{booking_id}.")
    return result


# ---------- demo: watch the appointment book work ----------

if __name__ == "__main__":
    import json

    def show(title, obj):
        print(f"\n=== {title} ===")
        print(json.dumps(obj, indent=2))

    ensure_db()
    day = "2026-07-14"  # a Tuesday
    a1 = check_availability("gel manicure", day)
    show(f"1. Free slots for Gel Manicure on {day}", {**a1, "availability": [
        {**a, "free_slots": a["free_slots"][:5] + ["..."]} for a in a1["availability"]]})
    show("2. Booking 14:00 for Sara", b := book_appointment(
        "gel manicure", day, "14:00", "Sara Khan", "555-0101"))
    a2 = check_availability("gel manicure", day)
    slot_gone = all("14:00" not in a["free_slots"] for a in a2["availability"])
    show("3. Is 14:00 gone now?", {"14:00 removed from free slots": slot_gone})
    show("4. Stranger tries to cancel with wrong phone", cancel_appointment(b["booking_id"], "555-9999"))
    show("5. Sara cancels with her real phone", cancel_appointment(b["booking_id"], "555-0101"))
    a3 = check_availability("gel manicure", day)
    slot_back = any("14:00" in a["free_slots"] for a in a3["availability"])
    show("6. Is 14:00 free again?", {"14:00 back in free slots": slot_back})
    show("7. Salon closed on Monday", check_availability("balayage", "2026-07-13"))
    show("8. Mai can't do balayage", check_availability("balayage", day, stylist="Mai"))
