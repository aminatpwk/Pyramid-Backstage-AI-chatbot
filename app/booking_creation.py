"""
Booking creation logic — the ONLY place in this app that writes to the
database (everything in availability.py is read-only).

Flow this supports: once the LLM has gathered organizer name, date,
headcount, and duration from the user, and the user has given an EXPLICIT
final confirmation (handled in main.py / prompts.py, not here), this module:

1. Re-checks availability one more time (race-condition guard — time may
   have passed, or another booking may have been made, since the LLM last
   checked) using the SAME logic as availability.py.
2. Picks the best-fit Space (smallest one that satisfies headcount/event_type).
3. Inserts one EventRequest row (Status = "New").
4. Inserts one Booking row (Status = "Held") linked to that EventRequest.
5. Commits both in a single transaction — if anything fails, nothing is
   written (no orphaned EventRequest without a Booking, etc).

This mirrors the reference app's own EventBookingRepository pattern
mentioned in the schema's comments: availability is enforced in application
code, not a DB constraint.
"""
from datetime import datetime, timedelta
from typing import Optional
from sqlalchemy.orm import Session

from .models import EventRequest, Booking
from .availability import find_suitable_spaces, is_space_available


class BookingCreationError(Exception):
    """Raised when a booking can't be created (e.g. slot became unavailable)."""
    pass


def create_booking(
    db: Session,
    organizer_name: str,
    starts_at: datetime,
    duration_hours: float,
    headcount: int,
    event_type: str = "Other",
    organizer_email: Optional[str] = None,
    raw_text: Optional[str] = None,
) -> dict:
    """
    Creates an EventRequest + Booking (Status="Held") in a single transaction.

    Raises BookingCreationError if no suitable Space is free for the
    requested window — this re-checks availability at write time, since
    time may have passed since the LLM last called check_availability.

    Returns a dict describing what was created, suitable for returning to
    the LLM as a tool result.
    """
    ends_at = starts_at + timedelta(hours=duration_hours)

    suitable_spaces = find_suitable_spaces(db, headcount, event_type)
    if not suitable_spaces:
        raise BookingCreationError(
            f"No active Space has capacity for {headcount} people"
            + (f" matching event type '{event_type}'" if event_type else "") + "."
        )

    chosen_space = next(
        (s for s in suitable_spaces if is_space_available(db, s.Id, starts_at, ends_at)),
        None,
    )
    if chosen_space is None:
        raise BookingCreationError(
            "The requested time slot is no longer available — it may have just been "
            "booked. Please check availability again for an alternative."
        )

    event_request = EventRequest(
        OrganizerName=organizer_name,
        OrganizerEmail=organizer_email,
        EventType=event_type or "Other",
        Headcount=headcount,
        RawText=raw_text,
        Status="New",
        SpaceId=chosen_space.Id,
    )
    db.add(event_request)
    db.flush()  # populates event_request.Id without committing yet

    booking = Booking(
        EventRequestId=event_request.Id,
        SpaceId=chosen_space.Id,
        StartsAtUtc=starts_at,
        EndsAtUtc=ends_at,
        Status="Held",
    )
    db.add(booking)

    # Single transaction: if either insert fails, both roll back together.
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise BookingCreationError("Could not save the booking due to a database error.")

    db.refresh(event_request)
    db.refresh(booking)

    return {
        "success": True,
        "event_request_id": str(event_request.Id),
        "booking_id": str(booking.Id),
        "space_name": chosen_space.Name,
        "starts_at": booking.StartsAtUtc.isoformat(),
        "ends_at": booking.EndsAtUtc.isoformat(),
        "status": booking.Status,
        "event_request_status": event_request.Status,
    }
