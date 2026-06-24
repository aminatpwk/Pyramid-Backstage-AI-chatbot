"""
Availability logic against the real PyramidBackstage schema.

Mirrors the overlap-check approach the reference repo's
EventBookingRepository.IsSpaceAvailable uses (per the comment in the .sql
file): no native EXCLUDE constraint in SQL Server, so overlap is checked
here in application code, scoped to Bookings rows whose Status is
Held or Confirmed (BLOCKING_BOOKING_STATUSES) — Rejected/Cancelled bookings
don't occupy the space.
"""
from datetime import datetime, timedelta
from typing import Optional
from sqlalchemy.orm import Session
from sqlalchemy import and_, or_
from .models import Space, Booking, BLOCKING_BOOKING_STATUSES


def is_space_available(
    db: Session,
    space_id,
    starts_at: datetime,
    ends_at: datetime,
) -> bool:
    """Check if a Space is free for the given UTC time window."""
    overlap = db.query(Booking).filter(
        Booking.SpaceId == space_id,
        Booking.Status.in_(BLOCKING_BOOKING_STATUSES),
        or_(
            and_(Booking.StartsAtUtc <= starts_at, Booking.EndsAtUtc > starts_at),
            and_(Booking.StartsAtUtc < ends_at, Booking.EndsAtUtc >= ends_at),
            and_(Booking.StartsAtUtc >= starts_at, Booking.EndsAtUtc <= ends_at),
        )
    ).first()
    return overlap is None


def find_suitable_spaces(
    db: Session,
    headcount: int,
    event_type: Optional[str] = None,
) -> list[Space]:
    """
    Active spaces with enough Capacity for headcount, optionally filtered by
    EventType (matched against the comma-joined EventTypes column).
    Ordered smallest-first so suggestions favor the best-fit space, not just
    the biggest available one.
    """
    query = db.query(Space).filter(Space.IsActive == True, Space.Capacity >= headcount)
    spaces = query.order_by(Space.Capacity.asc()).all()

    if event_type:
        # EventTypes is stored comma-joined (e.g. "Wedding,Conference"), so we
        # filter in Python rather than with a fragile SQL LIKE on a CSV column.
        spaces = [s for s in spaces if event_type in s.event_types_list()] or spaces

    return spaces


def suggest_available_slots(
    db: Session,
    headcount: int,
    duration_hours: float,
    search_from: datetime,
    event_type: Optional[str] = None,
    search_days_ahead: int = 14,
    business_start_hour: int = 9,
    business_end_hour: int = 22,
) -> list[dict]:
    """
    Scans the next `search_days_ahead` days for open slots that fit a Space
    of suitable Capacity and the requested duration. Returns up to 5 suggestions,
    each priced using the Space's HourlyRate.
    """
    suitable_spaces = find_suitable_spaces(db, headcount, event_type)
    if not suitable_spaces:
        return []

    suggestions = []
    duration = timedelta(hours=duration_hours)

    for day_offset in range(search_days_ahead):
        day = (search_from + timedelta(days=day_offset)).replace(
            hour=business_start_hour, minute=0, second=0, microsecond=0
        )
        day_end = day.replace(hour=business_end_hour)

        slot_start = day
        while slot_start + duration <= day_end:
            slot_end = slot_start + duration
            for space in suitable_spaces:
                if is_space_available(db, space.Id, slot_start, slot_end):
                    suggestions.append({
                        "space_id": str(space.Id),
                        "space_name": space.Name,
                        "capacity": space.Capacity,
                        "hourly_rate": float(space.HourlyRate),
                        "estimated_total": float(space.HourlyRate) * duration_hours,
                        "starts_at": slot_start,
                        "ends_at": slot_end,
                    })
                    break  # one suggestion per time slot is enough
            if len(suggestions) >= 5:
                return suggestions
            slot_start += timedelta(hours=1)

    return suggestions


def get_all_available_days(
    db: Session,
    headcount: int,
    search_from: datetime,
    event_type: Optional[str] = None,
    search_days_ahead: int = 14,
) -> list[dict]:
    """
    Day-by-day summary of which days have ANY suitable Space free for at
    least part of the business day (09:00-22:00 UTC by default).
    """
    suitable_spaces = find_suitable_spaces(db, headcount, event_type)
    if not suitable_spaces:
        return []

    results = []
    for day_offset in range(search_days_ahead):
        day = search_from + timedelta(days=day_offset)
        day_start = day.replace(hour=9, minute=0, second=0, microsecond=0)
        day_end = day.replace(hour=22, minute=0, second=0, microsecond=0)

        free_spaces = [
            space.Name for space in suitable_spaces
            if is_space_available(db, space.Id, day_start, day_end)
        ]
        if free_spaces:
            results.append({
                "date": day.date().isoformat(),
                "free_spaces": free_spaces,
            })

    return results


def check_specific_date(
    db: Session,
    requested_date: datetime,
    headcount: Optional[int] = None,
    event_type: Optional[str] = None,
) -> dict:
    """
    Main entry point for 'is this day available' queries. Returns a
    structured dict — the LLM translates this into natural language but
    never decides availability itself.
    """
    day_start = requested_date.replace(hour=9, minute=0, second=0, microsecond=0)
    day_end = requested_date.replace(hour=22, minute=0, second=0, microsecond=0)

    spaces = find_suitable_spaces(db, headcount or 1, event_type)

    free_spaces = [
        {
            "space_id": str(s.Id),
            "space_name": s.Name,
            "capacity": s.Capacity,
            "hourly_rate": float(s.HourlyRate),
            "daily_rate": float(s.DailyRate),
        }
        for s in spaces
        if is_space_available(db, s.Id, day_start, day_end)
    ]

    return {
        "date": requested_date.date().isoformat(),
        "available": len(free_spaces) > 0,
        "free_spaces": free_spaces,
    }
