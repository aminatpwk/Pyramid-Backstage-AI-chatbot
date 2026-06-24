"""
Main FastAPI app. Single endpoint: POST /chat

Flow per message:
1. Detect language (sq/en)
2. Build/append to conversation history (in-memory here; swap for Redis/DB in prod)
3. Call the LLM with tools available
4. If the LLM requests a tool call, execute it against the REAL database
5. Feed the tool result back to the LLM so it can phrase a natural reply
6. Return the final reply in the user's language
"""
import json
import uuid
from datetime import datetime
from fastapi import FastAPI, Depends
from sqlalchemy.orm import Session

from .database import get_db, engine, Base
from .schemas import ChatRequest, ChatResponse
from .language import detect_language
from .prompts import get_system_prompt
from .llm_client import call_llm
from . import availability
from . import booking_creation

app = FastAPI(title="Booking Chatbot (AL/EN)")

# Creates tables on startup if they don't exist yet (remove in prod, use Alembic instead)
Base.metadata.create_all(bind=engine)

# Simple in-memory session store: {session_id: [messages]}
# Replace with Redis or a DB table for production / multi-worker deployments.
SESSIONS: dict[str, list[dict]] = {}


def execute_tool_call(tool_name: str, args: dict, db: Session) -> dict:
    """Runs the actual DB lookup for whichever tool the model called."""
    if tool_name == "check_availability":
        date = datetime.fromisoformat(args["date"])
        return availability.check_specific_date(
            db,
            date,
            headcount=args.get("headcount"),
            event_type=args.get("event_type"),
        )

    if tool_name == "suggest_slots":
        search_from = (
            datetime.fromisoformat(args["search_from"])
            if args.get("search_from") else datetime.now()
        )
        slots = availability.suggest_available_slots(
            db,
            headcount=args["headcount"],
            duration_hours=args["duration_hours"],
            search_from=search_from,
            event_type=args.get("event_type"),
        )
        # datetimes aren't JSON serializable by default
        return {"suggestions": [
            {**s, "starts_at": s["starts_at"].isoformat(), "ends_at": s["ends_at"].isoformat()}
            for s in slots
        ]}

    if tool_name == "list_available_days":
        days = availability.get_all_available_days(
            db,
            headcount=args["headcount"],
            search_from=datetime.now(),
            event_type=args.get("event_type"),
        )
        return {"available_days": days}

    if tool_name == "create_event_request":
        starts_at = datetime.fromisoformat(f"{args['date']}T{args['start_time']}:00")
        try:
            return booking_creation.create_booking(
                db,
                organizer_name=args["organizer_name"],
                starts_at=starts_at,
                duration_hours=args["duration_hours"],
                headcount=args["headcount"],
                event_type=args.get("event_type") or "Other",
                organizer_email=args.get("organizer_email"),
                raw_text=None,
            )
        except booking_creation.BookingCreationError as e:
            return {"success": False, "error": str(e)}

    return {"error": f"unknown tool {tool_name}"}


@app.post("/chat", response_model=ChatResponse)
async def chat(request: ChatRequest, db: Session = Depends(get_db)):
    language = detect_language(request.message)
    session_id = request.session_id or str(uuid.uuid4())

    # Initialize or fetch existing conversation
    if session_id not in SESSIONS:
        SESSIONS[session_id] = [
            {"role": "system", "content": get_system_prompt(language)}
        ]
    else:
        # Update system prompt in case the user switched language mid-conversation
        SESSIONS[session_id][0] = {"role": "system", "content": get_system_prompt(language)}

    SESSIONS[session_id].append({"role": "user", "content": request.message})

    # Tool-calling loop: the model may need multiple round trips
    # (e.g. check_availability -> unavailable -> suggest_slots)
    for _ in range(4):  # hard cap to avoid infinite loops
        assistant_message = await call_llm(SESSIONS[session_id])

        tool_calls = assistant_message.get("tool_calls")
        if not tool_calls:
            # Final natural-language answer
            reply_text = assistant_message["content"]
            SESSIONS[session_id].append({"role": "assistant", "content": reply_text})
            return ChatResponse(reply=reply_text, detected_language=language, session_id=session_id)

        # Model wants to call one or more tools
        SESSIONS[session_id].append(assistant_message)
        for tool_call in tool_calls:
            fn_name = tool_call["function"]["name"]
            fn_args = json.loads(tool_call["function"]["arguments"])
            result = execute_tool_call(fn_name, fn_args, db)

            SESSIONS[session_id].append({
                "role": "tool",
                "tool_call_id": tool_call["id"],
                "content": json.dumps(result),
            })
        # loop again so the model can read tool results and respond

    fallback = (
        "Më vjen keq, diçka shkoi keq. Provoni përsëri." if language == "sq"
        else "Sorry, something went wrong. Please try again."
    )
    return ChatResponse(reply=fallback, detected_language=language, session_id=session_id)


@app.get("/health")
def health():
    return {"status": "ok"}
