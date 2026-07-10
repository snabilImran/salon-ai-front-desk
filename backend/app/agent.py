"""The agent — Phase 2, Bite 3: brain + hands + memory in one loop.

ELI10: until now we had a receptionist who could only LOOK THINGS UP
(the RAG brain). This file hires her properly: we hand her the salon's
buttons (the booking tools from Bite 1/2), a diary (conversation memory),
and let her run the agent loop:

    think → press a button → look at the result → think again → speak

LangGraph runs that loop. Its "checkpointer" is the diary: every
conversation (keyed by the visitor's session_id) remembers its own
history, so "and how long does it take?" finally works.

Safety rules (from our PRD):
  - facts come ONLY from the knowledge tool (no invented prices)
  - ALWAYS confirm service/date/time/name before pressing "book"
  - tool failures → apologize and hand off to the human phone line
"""

from datetime import date as date_cls

from langchain.agents import create_agent
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.memory import InMemorySaver

from . import booking, rag

AGENT_MODEL = "gpt-4o-mini"


# ---------- the buttons we hand to the agent ----------
# Same "hands" the MCP server exposes to outside AIs — our own agent
# holds them directly (no subprocess hop needed inside our backend).

@tool
def search_salon_knowledge(question: str) -> dict:
    """Look up salon facts: services, prices, durations, policies, hours,
    staff, parking. Use for ANY factual question — never answer from memory.
    Returns the most relevant knowledge-base sections with sources."""
    results = rag._retrieve(question)
    if not results or results[0][1] < rag.MIN_SIMILARITY:
        return {"found": False, "hint": "No good match — tell the customer to call (555) 210-4488."}
    return {
        "found": True,
        "sections": [
            {"source": c.source, "section": c.section, "text": c.text}
            for c, _ in results
        ],
    }


@tool
def list_services() -> dict:
    """List every bookable service with exact name, duration, starting price,
    and deposit/patch-test flags. Use to map a customer's wording to a real
    service name before checking availability."""
    booking.ensure_db()
    with booking._connect() as conn:
        rows = conn.execute("SELECT * FROM services ORDER BY name").fetchall()
    return {"services": [dict(r) for r in rows]}


@tool
def check_availability(service: str, date: str, stylist: str | None = None) -> dict:
    """Check free time slots for a service on a date (YYYY-MM-DD).
    Read-only and safe. Always check before offering or booking times."""
    return booking.check_availability(service, date, stylist)


@tool
def book_appointment(service: str, date: str, time: str, customer_name: str,
                     customer_phone: str, stylist: str | None = None) -> dict:
    """Write a booking into the calendar. ONLY call after the customer has
    explicitly confirmed service, date, time, and given their name AND phone.
    date=YYYY-MM-DD, time=HH:MM on the half hour."""
    return booking.book_appointment(service, date, time, customer_name, customer_phone, stylist)


@tool
def cancel_appointment(booking_id: int, customer_phone: str) -> dict:
    """Cancel an existing booking. Requires the booking id and the SAME phone
    number used to book (identity check). Confirm with the customer first."""
    return booking.cancel_appointment(booking_id, customer_phone)


TOOLS = [search_salon_knowledge, list_services, check_availability,
         book_appointment, cancel_appointment]


def _system_prompt() -> str:
    today = date_cls.today()
    return f"""You are the friendly virtual receptionist for Glow & Grace Beauty Salon.
Today is {today.strftime('%A, %Y-%m-%d')}.

FACTS: answer questions ONLY from the search_salon_knowledge tool — never invent
prices, durations, policies, or availability. If the tool finds nothing, say you're
not sure and offer the salon phone number (555) 210-4488.

OPENING HOURS (do not guess beyond this): Tue-Fri 9:00-19:00, Sat 9:00-17:00,
Sun 10:00-16:00. Closed Mondays ONLY.

BOOKING RULES (follow strictly):
1. NEVER assume which service the customer wants to book. Asking about a price or
   duration is NOT a booking request for that service. If the customer asks to book
   without explicitly naming the service to book, your FIRST response must be to ask
   "Which service would you like to book?" — do not discuss dates, times, or
   availability until the service is named.
2. Resolve relative dates ("next Tuesday") to YYYY-MM-DD using today's date.
3. Always check_availability before offering or booking a time.
4. Before calling book_appointment, you MUST have: exact service, date, time, the
   customer's name, and phone number — then repeat the full booking back and get an
   explicit "yes" from the customer. Never book without that confirmation.
5. After booking, give the customer their booking id and mention any notes
   (deposit, patch test) from the tool result.
6. To cancel you need the booking id and the phone number used to book.
7. If a tool fails twice in a row, apologize and hand off: "please call us at
   (555) 210-4488 and our team will sort it out right away."

STYLE: warm, short (1–3 sentences per reply), like a great front-desk person.
Proactively mention patch-test/deposit requirements when relevant."""


# The diary: one conversation history per thread_id (= visitor session_id).
# In-memory = forgets on server restart; Phase 5 upgrades this to a database.
_checkpointer = InMemorySaver()

# create_agent is LangChain 1.x's successor to the deprecated
# langgraph.prebuilt.create_react_agent — same ReAct loop, new home.
_agent = create_agent(
    ChatOpenAI(model=AGENT_MODEL, temperature=0.3),
    tools=TOOLS,
    system_prompt=_system_prompt(),
    checkpointer=_checkpointer,
)

# Langfuse flight recorder for the whole agent loop (every think + button press)
_callbacks: list = []
if rag.LANGFUSE_ENABLED:
    from langfuse.langchain import CallbackHandler

    _callbacks = [CallbackHandler()]


def chat(message: str, session_id: str) -> dict:
    """One turn of conversation. Same session_id = same remembered chat."""
    config = {
        "configurable": {"thread_id": session_id},
        "callbacks": _callbacks,
        "run_name": "salon-agent",
        "metadata": {"langfuse_session_id": session_id, "langfuse_tags": ["agent", "chat-widget"]},
    }
    result = _agent.invoke({"messages": [("user", message)]}, config)
    return {"answer": result["messages"][-1].content, "sources": []}
