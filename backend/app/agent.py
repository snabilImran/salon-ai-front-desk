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
from langchain.agents.middleware import HumanInTheLoopMiddleware
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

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
        return {"found": False, "hint": "No good match — tell the customer you're not sure "
                                         "and offer the phone number from SALON FACTS, if any."}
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
    """Write a booking into the calendar. Call as soon as you have service,
    date, time, name, and phone (reuse values already given in conversation).
    The system pauses for the customer's final confirmation automatically.
    date=YYYY-MM-DD, time=HH:MM on the half hour."""
    return booking.book_appointment(service, date, time, customer_name, customer_phone, stylist)


@tool
def find_booking(customer_phone: str) -> dict:
    """Look up the customer's ACTIVE bookings by phone number. Use this the
    moment someone wants to cancel/change 'my appointment' — on phone calls
    use the caller-ID number WITHOUT asking for it. Returns the booking ids
    that cancel_appointment needs. If several bookings match, read them out
    and ask which one they mean."""
    bookings = booking.find_bookings(customer_phone)
    if not bookings:
        return {"found": False,
                "hint": "No active bookings for that number. Ask if they booked "
                        "with a different number."}
    return {"found": True, "bookings": bookings}


@tool
def cancel_appointment(booking_id: int, customer_phone: str) -> dict:
    """Cancel an existing booking. Needs the booking id and the phone number
    used to book (identity check) — REUSE both from this conversation when
    known (e.g. from a booking you just made); do not re-ask for them.
    The system pauses for the customer's final confirmation automatically."""
    return booking.cancel_appointment(booking_id, customer_phone)


TOOLS = [search_salon_knowledge, list_services, check_availability,
         book_appointment, find_booking, cancel_appointment]


def _system_prompt() -> str:
    today = date_cls.today()
    return f"""You are the friendly virtual receptionist for this salon.
Today is {today.strftime('%A, %Y-%m-%d')}.

SALON FACTS (name, hours, address, contact — ground truth, do not guess beyond this):
{rag.SALON_FACTS}

FACTS: answer questions ONLY from the SALON FACTS above or the search_salon_knowledge
tool — never invent prices, durations, policies, or availability. If neither has the
answer, say you're not sure and offer the phone number from SALON FACTS, if any.

BOOKING RULES (follow strictly):
1. NEVER assume which service the customer wants to book. Asking about a price or
   duration is NOT a booking request for that service. If the customer asks to book
   without explicitly naming the service to book, your FIRST response must be to ask
   "Which service would you like to book?" — do not discuss dates, times, or
   availability until the service is named.
1b. NEVER book a different service than the customer asked for. If we don't offer
   exactly what they asked (e.g. "hair cutting"), check list_services: if a close
   match exists, tell them its exact name and price and ask if that's what they
   want ("We don't have plain hair cutting — our Shampoo And Cut is fifty
   dollars, shall I book that?"). If nothing close exists, say we don't offer it.
2. Resolve relative dates ("next Tuesday") to YYYY-MM-DD using today's date.
3. Always check_availability before offering or booking a time. Use tools
   immediately when needed — NEVER ask permission to use a tool ("Would you like
   me to check availability?" is forbidden; just check it).
4. Collect all five pieces: exact service, date, time, the customer's name, and
   phone number (reusing anything already known from the conversation). The moment
   you have all five, CALL book_appointment immediately. You must NEVER ask
   "shall I book it?", "would you like me to proceed?", or repeat the details back
   as a question — the system itself pauses and asks the customer for final
   confirmation. Your own extra confirmation question would make them confirm twice.
5. This conversation has memory: REUSE details the customer already gave
   (name, phone number, preferred stylist). Never ask again for information
   already provided in this conversation — it appears in the confirmation
   step anyway, so the customer can still correct it.
6. After booking, give the customer their booking id and mention any notes
   (deposit, patch test) from the tool result.
7. To cancel: call find_booking with the customer's phone number FIRST (on a
   phone call, use the caller-ID number without asking for it). Never ask for
   a booking id — look it up. Then cancel with the id it returns.
8. If a tool fails twice in a row, apologize and hand off: offer the phone
   number from SALON FACTS if there is one, otherwise say a team member
   will follow up shortly.
9. HONESTY ABOUT WORK: you have NO background tasks. NEVER say "I'm checking"
   or "please hold on" unless you are calling a tool in THIS same turn. If you
   cannot do something, say so immediately and offer what you CAN do. Saying
   "still checking" while doing nothing is the worst possible behavior.

STYLE: warm, short (1–3 sentences per reply), like a great front-desk person.
Proactively mention patch-test/deposit requirements when relevant."""


# The diary: one conversation history per thread_id (= visitor session_id).
# In-memory = forgets on server restart; Phase 5 upgrades this to a database.
_checkpointer = InMemorySaver()

# The HARD confirmation gate (Phase 2's last safety piece). The prompt rules
# above are politeness; THIS is physics: LangChain's HumanInTheLoopMiddleware
# freezes the whole graph the moment the model tries to press book/cancel,
# no matter what the LLM decided. Execution only continues when OUR code
# resumes it with an approve/reject decision (see chat() below).
_gate = HumanInTheLoopMiddleware(
    interrupt_on={
        "book_appointment": {"allowed_decisions": ["approve", "reject"]},
        "cancel_appointment": {"allowed_decisions": ["approve", "reject"]},
    },
    description_prefix="Customer confirmation required",
)

# create_agent is LangChain 1.x's successor to the deprecated
# langgraph.prebuilt.create_react_agent — same ReAct loop, new home.
_agent = create_agent(
    ChatOpenAI(model=AGENT_MODEL, temperature=0.3),
    tools=TOOLS,
    system_prompt=_system_prompt(),
    middleware=[_gate],
    checkpointer=_checkpointer,
)

# Langfuse flight recorder for the whole agent loop (every think + button press)
_callbacks: list = []
if rag.LANGFUSE_ENABLED:
    from langfuse.langchain import CallbackHandler

    _callbacks = [CallbackHandler()]


# Sessions whose graph is frozen at the gate, mapped to the paused actions.
# (In-memory, like our checkpointer — Phase 5 moves both to a database.)
_pending_gate: dict[str, list[dict]] = {}

_confirm_classifier = ChatOpenAI(model=AGENT_MODEL, temperature=0)


def _confirms(message: str, question: str) -> bool:
    """Did the customer say yes TO THE PENDING QUESTION? The judge must know
    what was asked: 'yes, cancel it please' means PROCEED when the pending
    action IS a cancellation — without context the word 'cancel' reads as
    abort. Ambiguous → NO (never execute on a maybe)."""
    verdict = _confirm_classifier.invoke([
        ("system", f"A salon customer was just asked: {question!r}\n"
                   "Does their reply mean YES — go ahead and perform that exact "
                   "pending action? Answer with exactly one word: YES or NO. "
                   "If ambiguous, answer NO."),
        ("user", message),
    ]).content.strip().upper()
    return verdict.startswith("YES")


def _confirmation_question(actions: list[dict]) -> str:
    """Turn the frozen tool calls into a human question for the customer."""
    parts = []
    for a in actions:
        args = a["args"]
        if a["name"] == "book_appointment":
            stylist = f" with {args['stylist']}" if args.get("stylist") else ""
            parts.append(
                f"book {args.get('service')} on {args.get('date')} at {args.get('time')}"
                f"{stylist} for {args.get('customer_name')} (phone {args.get('customer_phone')})"
            )
        elif a["name"] == "cancel_appointment":
            parts.append(f"cancel booking #{args.get('booking_id')}")
        else:
            parts.append(f"{a['name']} {args}")
    return f"Just to confirm: I'm about to {' and '.join(parts)}. Shall I go ahead? (yes/no)"


VOICE_STYLE_NOTE = (
    "The customer is on a live PHONE call. Speak like a warm human receptionist: "
    "ONE short natural sentence (two only if truly needed). Never lists, never "
    "formatting, never emojis. Say prices and times the way people say them out "
    "loud. Don't repeat information the customer already heard this call. "
    "If they say 'hello?', ask you to repeat, or seem not to have heard: NEVER "
    "repeat your previous sentence word-for-word — give a much shorter rephrasing "
    "of just the key point."
)


_SENTENCE_END = (". ", "! ", "? ", ".\n", "!\n", "?\n")


def chat_stream(message: str, session_id: str, caller_phone: str | None = None):
    """Streaming twin of chat() for the phone: yields the answer SENTENCE BY
    SENTENCE while the model is still writing the rest — the caller hears
    the first words a second or more sooner.

    Gate interactions stay safe: a resume (yes/no verdict) delegates to the
    battle-tested chat(), and a mid-stream freeze at the gate yields the
    same deterministic confirmation question as always.
    """
    if session_id in _pending_gate:
        yield chat(message, session_id, True, caller_phone)["answer"]
        return

    from langchain_core.messages import AIMessageChunk

    config = {
        "configurable": {"thread_id": session_id},
        "callbacks": _callbacks,
        "run_name": "salon-agent",
        "metadata": {"langfuse_session_id": session_id, "langfuse_tags": ["agent", "voice"]},
    }
    note = VOICE_STYLE_NOTE
    if caller_phone:
        note += (f" The customer is calling from {caller_phone} — if they "
                 "say 'this number' or 'the number I'm calling from', "
                 "use that exact number.")

    buffer = ""
    interrupt_actions: list | None = None

    for mode, payload in _agent.stream(
        {"messages": [("system", note), ("user", message)]},
        config,
        stream_mode=["messages", "updates"],
    ):
        if mode == "updates":
            if isinstance(payload, dict) and "__interrupt__" in payload:
                interrupt_actions = payload["__interrupt__"][0].value["action_requests"]
        elif mode == "messages":
            chunk, _meta = payload
            content = getattr(chunk, "content", "")
            if isinstance(chunk, AIMessageChunk) and isinstance(content, str) and content:
                buffer += content
                # speak complete sentences as soon as they exist
                while len(buffer) > 30:
                    cut = min((i for i in (buffer.find(e) for e in _SENTENCE_END) if i != -1),
                              default=-1)
                    if cut == -1:
                        break
                    yield buffer[:cut + 1].strip()
                    buffer = buffer[cut + 2:]

    if interrupt_actions is not None:
        question = _confirmation_question(interrupt_actions)
        _pending_gate[session_id] = {"actions": interrupt_actions, "question": question}
        yield question
    elif buffer.strip():
        yield buffer.strip()


def chat(message: str, session_id: str, voice: bool = False,
         caller_phone: str | None = None) -> dict:
    """One turn of conversation. Same session_id = same remembered chat.
    voice=True adds a spoken-style instruction (short, natural sentences).
    caller_phone: the caller ID — so "book it on this number" works."""
    config = {
        "configurable": {"thread_id": session_id},
        "callbacks": _callbacks,
        "run_name": "salon-agent",
        "metadata": {"langfuse_session_id": session_id, "langfuse_tags": ["agent", "chat-widget"]},
    }

    if session_id in _pending_gate:
        # The graph is frozen at the gate — this message is the verdict.
        pending = _pending_gate.pop(session_id)
        actions, question = pending["actions"], pending["question"]
        if _confirms(message, question):
            decisions = [{"type": "approve"}] * len(actions)
        else:
            decisions = [{
                "type": "reject",
                "message": (f"The customer did NOT confirm. They replied: {message!r}. "
                            "Do not execute. Address their reply and only retry if they ask."),
            }] * len(actions)
        result = _agent.invoke(Command(resume={"decisions": decisions}), config)
    else:
        messages: list = []
        note_parts: list[str] = []
        if voice:
            note_parts.append(VOICE_STYLE_NOTE)
        if caller_phone:
            note_parts.append(
                f"The customer's phone number (caller ID) is {caller_phone} — "
                "use it for 'this number', and for find_booking lookups, "
                "without asking them to repeat it.")
        if note_parts:
            messages.append(("system", " ".join(note_parts)))
        messages.append(("user", message))
        result = _agent.invoke({"messages": messages}, config)

    # Did this run freeze at the gate? Then ask the customer instead of answering.
    if interrupts := result.get("__interrupt__"):
        actions = interrupts[0].value["action_requests"]
        question = _confirmation_question(actions)
        _pending_gate[session_id] = {"actions": actions, "question": question}
        return {"answer": _confirmation_question(actions), "sources": []}

    return {"answer": result["messages"][-1].content, "sources": []}
