"""The Diary — Phase 5: turning raw data into business numbers. 📔

ELI10: the salon owner doesn't care about websockets and vector stores —
they care about three questions:
    1. How busy is my AI receptionist?   (conversations per day, cost)
    2. Is it actually booking people?    (bookings, cancellations, top services)
    3. What do customers keep asking?    (so the owner can improve the salon)

This module reads what we ALREADY collect — the appointment book
(salon.db), the intake records, and the Langfuse flight recorder — and
sums it into one JSON the dashboard can draw. No new tracking needed:
good systems analyze the data they naturally produce.
"""

import json
import os
import sqlite3
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

import httpx

from .booking import DB_FILE
from .rag import LANGFUSE_ENABLED

SMS_OUTBOX = Path(__file__).parent.parent / "data" / "sms_outbox.jsonl"


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    return conn


def booking_stats() -> dict:
    """Everything the owner wants to know about appointments."""
    with _connect() as conn:
        tables = {r["name"] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        if "appointments" not in tables:
            return {"total": 0, "booked": 0, "cancelled": 0,
                    "upcoming": [], "top_services": [], "by_day": []}

        by_status = dict(conn.execute(
            "SELECT status, COUNT(*) FROM appointments GROUP BY status").fetchall())

        upcoming = [dict(r) for r in conn.execute(
            "SELECT a.id, a.customer_name, a.date, a.start_min, s.name AS service, "
            "st.name AS stylist FROM appointments a "
            "JOIN services s ON s.id = a.service_id "
            "JOIN stylists st ON st.id = a.stylist_id "
            "WHERE a.status = 'booked' AND a.date >= ? ORDER BY a.date, a.start_min LIMIT 10",
            (date.today().isoformat(),)).fetchall()]
        for u in upcoming:
            minutes = u.pop("start_min")
            u["time"] = f"{minutes // 60:02d}:{minutes % 60:02d}"

        top_services = [
            {"service": r[0], "bookings": r[1]}
            for r in conn.execute(
                "SELECT s.name, COUNT(*) c FROM appointments a "
                "JOIN services s ON s.id = a.service_id "
                "GROUP BY s.name ORDER BY c DESC LIMIT 5").fetchall()
        ]

        fortnight_ago = (date.today() - timedelta(days=13)).isoformat()
        by_day = [
            {"day": r[0], "bookings": r[1]}
            for r in conn.execute(
                "SELECT substr(created_at, 1, 10) d, COUNT(*) c FROM appointments "
                "WHERE created_at >= ? GROUP BY d ORDER BY d", (fortnight_ago,)).fetchall()
        ]

    return {
        "total": sum(by_status.values()),
        "booked": by_status.get("booked", 0),
        "cancelled": by_status.get("cancelled", 0),
        "upcoming": upcoming,
        "top_services": top_services,
        "by_day": by_day,
    }


def intake_stats() -> dict:
    """The Eyes' scoreboard: forms read, auto-approved vs human-reviewed."""
    with _connect() as conn:
        tables = {r["name"] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        if "client_intake" not in tables:
            return {"total": 0, "approved": 0, "needs_review": 0, "rejected": 0}
        by_status = dict(conn.execute(
            "SELECT status, COUNT(*) FROM client_intake GROUP BY status").fetchall())
    return {
        "total": sum(by_status.values()),
        "approved": by_status.get("approved", 0),
        "needs_review": by_status.get("needs_review", 0),
        "rejected": by_status.get("rejected", 0),
    }


def sms_stats() -> dict:
    """Messages sent (demo outbox counts as sent for the dashboard)."""
    if not SMS_OUTBOX.exists():
        return {"outbox_messages": 0}
    return {"outbox_messages": sum(1 for _ in SMS_OUTBOX.open(encoding="utf-8"))}


def ai_usage_stats() -> dict:
    """Ask the Langfuse flight recorder for daily AI usage and cost."""
    if not LANGFUSE_ENABLED:
        return {"enabled": False, "days": []}
    try:
        r = httpx.get(
            f"{os.getenv('LANGFUSE_BASE_URL', 'https://cloud.langfuse.com').strip()}/api/public/metrics/daily",
            params={"limit": 7},
            auth=(os.getenv("LANGFUSE_PUBLIC_KEY", ""), os.getenv("LANGFUSE_SECRET_KEY", "")),
            timeout=20,
        )
        r.raise_for_status()
        days = [
            {
                "day": d["date"],
                "traces": d.get("countTraces", 0),
                "cost_usd": round(d.get("totalCost", 0.0), 4),
            }
            for d in r.json().get("data", [])
        ]
        return {"enabled": True, "days": days}
    except Exception as e:
        return {"enabled": True, "error": f"{type(e).__name__}", "days": []}


def summary() -> dict:
    """One JSON with every number the dashboard draws."""
    return {
        "bookings": booking_stats(),
        "intake": intake_stats(),
        "sms": sms_stats(),
        "ai_usage": ai_usage_stats(),
    }
