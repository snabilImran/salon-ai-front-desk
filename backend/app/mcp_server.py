"""Salon booking MCP server — Phase 2, Bite 2.

ELI10: MCP (Model Context Protocol) is the universal plug 🔌. This file
takes the three buttons from our appointment book (booking.py) and mounts
them on a standard socket. ANY AI that speaks MCP — Claude Desktop, our
own agent in Bite 3, the Phase 4 voice agent — can now plug in and press:

    salon_list_services       what can I book here?
    salon_check_availability  which slots are free?
    salon_book_appointment    write a booking (a real action!)
    salon_cancel_appointment  cancel one (needs the matching phone number)

The AI never touches salon.db — it sends a "wish note" over the socket,
THIS server presses the real button, and mails the result back.

Run it (Claude Desktop launches it for you, or by hand for testing):
    venv\\Scripts\\python -m app.mcp_server
"""

from datetime import datetime
from typing import Annotated, Any

from pydantic import Field
from mcp.server.fastmcp import FastMCP

from . import booking

# Server name follows the MCP convention: {service}_mcp
mcp = FastMCP("salon_booking_mcp")

DATE_DESC = "Date in YYYY-MM-DD format, e.g. '2026-07-14'. The salon is closed on Sundays."
SERVICE_DESC = (
    "Service name, e.g. 'Eyebrow Threading', 'Balayage'. Partial names are matched "
    "forgivingly ('threading' finds 'Eyebrow Threading'). Use salon_list_services to see all options."
)


def _validate_date(date: str) -> str | None:
    """Returns an actionable error message, or None if the date is fine."""
    try:
        datetime.strptime(date, "%Y-%m-%d")
        return None
    except ValueError:
        return (
            f"Error: '{date}' is not a valid date. Use YYYY-MM-DD format, "
            "e.g. '2026-07-14'. If the customer said 'next Tuesday', convert "
            "it to a concrete date first."
        )


@mcp.tool(
    name="salon_list_services",
    annotations={
        "title": "List Salon Services",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    },
)
def salon_list_services() -> dict[str, Any]:
    """List every bookable service with duration, starting price, and flags.

    Use this first when the customer's wording doesn't obviously match a
    service name, or to quote prices/durations.

    Returns:
        dict: {"services": [{"name", "duration_min", "price_from",
               "needs_deposit", "needs_patch_test"}, ...]}
    """
    booking.ensure_db()
    with booking._connect() as conn:
        rows = conn.execute("SELECT * FROM services ORDER BY name").fetchall()
    return {
        "services": [
            {
                "name": r["name"],
                "duration_min": r["duration_min"],
                "price_from": r["price_from"],
                "needs_deposit": bool(r["needs_deposit"]),
                "needs_patch_test": bool(r["needs_patch_test"]),
            }
            for r in rows
        ]
    }


@mcp.tool(
    name="salon_check_availability",
    annotations={
        "title": "Check Free Appointment Slots",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    },
)
def salon_check_availability(
    service: Annotated[str, Field(description=SERVICE_DESC, min_length=2)],
    date: Annotated[str, Field(description=DATE_DESC)],
    stylist: Annotated[
        str | None,
        Field(description="Optional stylist first or full name, e.g. 'Mai' or 'Amara Silva'."),
    ] = None,
) -> dict[str, Any]:
    """Check which time slots are free for a service on a given date.

    Read-only — safe to call as often as needed. Always call this BEFORE
    booking, and offer the customer real free slots.

    Returns:
        dict: on success {"ok": true, "service", "date", "duration_min",
              "price_from", "availability": [{"stylist", "free_slots":
              ["09:00", ...]}], "notes": [patch-test/deposit warnings]}.
              On failure {"ok": false, "error": "<actionable reason>"}.
    """
    if err := _validate_date(date):
        return {"ok": False, "error": err}
    return booking.check_availability(service, date, stylist)


@mcp.tool(
    name="salon_book_appointment",
    annotations={
        "title": "Book an Appointment",
        "readOnlyHint": False,
        "destructiveHint": False,  # additive: creates a booking, destroys nothing
        "idempotentHint": False,   # calling twice books twice!
        "openWorldHint": False,
    },
)
def salon_book_appointment(
    service: Annotated[str, Field(description=SERVICE_DESC, min_length=2)],
    date: Annotated[str, Field(description=DATE_DESC)],
    time: Annotated[str, Field(description="Start time HH:MM (24h) on a half hour, e.g. '14:00' or '14:30'.", pattern=r"^\d{2}:\d{2}$")],
    customer_name: Annotated[str, Field(description="Customer's name for the booking.", min_length=1, max_length=100)],
    customer_phone: Annotated[str, Field(description="Customer's phone number — required to cancel later.", min_length=5, max_length=30)],
    stylist: Annotated[
        str | None,
        Field(description="Optional preferred stylist. If omitted, the first available qualified stylist is chosen."),
    ] = None,
) -> dict[str, Any]:
    """Book an appointment. THIS WRITES TO THE CALENDAR — get the customer's
    explicit confirmation of service, date, time, and name BEFORE calling.

    Not idempotent: calling twice creates two bookings. If the slot was
    taken meanwhile, the response is ok=false with alternative times.

    Returns:
        dict: on success {"ok": true, "booking_id": int, "service",
              "stylist", "date", "time", "duration_min", "price_from",
              "customer", "notes": [...]}. Tell the customer the
              booking_id and any notes (deposit / patch test).
              On failure {"ok": false, "error", "alternatives": [...]?}.
    """
    if err := _validate_date(date):
        return {"ok": False, "error": err}
    return booking.book_appointment(service, date, time, customer_name, customer_phone, stylist)


@mcp.tool(
    name="salon_cancel_appointment",
    annotations={
        "title": "Cancel an Appointment",
        "readOnlyHint": False,
        "destructiveHint": True,   # removes a booking someone made
        "idempotentHint": True,    # cancelling twice → second call errors harmlessly
        "openWorldHint": False,
    },
)
def salon_cancel_appointment(
    booking_id: Annotated[int, Field(description="The booking id returned when the appointment was made.", ge=1)],
    customer_phone: Annotated[str, Field(description="Phone number used at booking — must match, this is the identity check.", min_length=5, max_length=30)],
) -> dict[str, Any]:
    """Cancel an existing appointment. Destructive — confirm with the
    customer before calling. The phone number must match the booking;
    if it doesn't, ask the customer to double-check their number.

    Returns:
        dict: {"ok": true, "cancelled": id, "service", "stylist", "date",
              "time"} or {"ok": false, "error": "<reason>"}.
    """
    return booking.cancel_appointment(booking_id, customer_phone)


if __name__ == "__main__":
    mcp.run()  # stdio transport: talks over stdin/stdout with whoever launched us
