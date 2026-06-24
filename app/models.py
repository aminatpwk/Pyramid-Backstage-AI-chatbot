"""
SQLAlchemy models mirroring schema-pyramid-backstage.sql exactly.
Table/column names match 1:1 so this works against the real PyramidBackstage
database without any translation layer. If you later regenerate the schema
via `dotnet ef migrations add InitialCreate` from PyramidContext, diff this
file against the new migration's Up() method and adjust if anything drifted.
"""
import uuid
from datetime import datetime
from sqlalchemy import (
    Column, String, Integer, Numeric, Boolean, DateTime, ForeignKey, CheckConstraint, Uuid
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from .database import Base


def new_guid():
    return uuid.uuid4()


class Space(Base):
    __tablename__ = "Spaces"

    Id = Column(Uuid, primary_key=True, default=new_guid)
    Name = Column(String(200), nullable=False, unique=True)
    Floor = Column(Integer, nullable=True)
    Capacity = Column(Integer, nullable=False)
    Type = Column(String(20), nullable=False)              # Main | Spillover
    EventTypes = Column(String(500), nullable=False, default="")  # comma-joined
    Features = Column(String(500), nullable=False, default="")    # comma-joined
    HourlyRate = Column(Numeric(10, 2), nullable=False)
    DailyRate = Column(Numeric(10, 2), nullable=False)
    IsActive = Column(Boolean, nullable=False, default=True)

    bookings = relationship("Booking", back_populates="space")
    event_requests = relationship("EventRequest", back_populates="space")

    def event_types_list(self) -> list[str]:
        return [t.strip() for t in self.EventTypes.split(",") if t.strip()]

    def features_list(self) -> list[str]:
        return [f.strip() for f in self.Features.split(",") if f.strip()]


class Equipment(Base):
    __tablename__ = "Equipment"

    Id = Column(Uuid, primary_key=True, default=new_guid)
    Name = Column(String(200), nullable=False)
    Category = Column(String(20), nullable=False)  # Seating | Tables | Av | Technical
    TotalQty = Column(Integer, nullable=False)
    HomeLocation = Column(String(200), nullable=False)
    UnitRate = Column(Numeric(10, 2), nullable=False)

    reservations = relationship("EquipmentReservation", back_populates="equipment")


class EventRequest(Base):
    __tablename__ = "EventRequests"

    Id = Column(Uuid, primary_key=True, default=new_guid)
    OrganizerName = Column(String(200), nullable=False)
    OrganizerEmail = Column(String(320), nullable=True)
    EventType = Column(String(50), nullable=False)
    Headcount = Column(Integer, nullable=False)
    RawText = Column(String, nullable=True)
    Status = Column(String(20), nullable=False, default="New")
    # New|Matched|Quoted|Confirmed|Rejected|Cancelled
    SpaceId = Column(Uuid, ForeignKey("Spaces.Id"), nullable=True)
    CreatedOnUtc = Column(DateTime, nullable=False, default=datetime.utcnow, server_default=func.sysutcdatetime())
    MatchedOnUtc = Column(DateTime, nullable=True)
    QuotedOnUtc = Column(DateTime, nullable=True)
    ConfirmedOnUtc = Column(DateTime, nullable=True)
    RejectedOnUtc = Column(DateTime, nullable=True)
    CancelledOnUtc = Column(DateTime, nullable=True)

    space = relationship("Space", back_populates="event_requests")
    bookings = relationship("Booking", back_populates="event_request", cascade="all, delete")
    equipment_reservations = relationship(
        "EquipmentReservation", back_populates="event_request", cascade="all, delete"
    )
    quotations = relationship("Quotation", back_populates="event_request", cascade="all, delete")
    tasks = relationship("Task", back_populates="event_request", cascade="all, delete")


class Booking(Base):
    __tablename__ = "Bookings"
    __table_args__ = (
        CheckConstraint("EndsAtUtc > StartsAtUtc", name="CK_Bookings_EndAfterStart"),
    )

    Id = Column(Uuid, primary_key=True, default=new_guid)
    EventRequestId = Column(Uuid, ForeignKey("EventRequests.Id"), nullable=False)
    SpaceId = Column(Uuid, ForeignKey("Spaces.Id"), nullable=False)
    StartsAtUtc = Column(DateTime, nullable=False)
    EndsAtUtc = Column(DateTime, nullable=False)
    Status = Column(String(20), nullable=False, default="Held")
    # Held|Confirmed|Rejected|Cancelled|Completed
    ConfirmationToken = Column(String(64), nullable=True)
    ConfirmationTokenExpirationUtc = Column(DateTime, nullable=True)
    CreatedOnUtc = Column(DateTime, nullable=False, default=datetime.utcnow, server_default=func.sysutcdatetime())
    ConfirmedOnUtc = Column(DateTime, nullable=True)
    RejectedOnUtc = Column(DateTime, nullable=True)
    CancelledOnUtc = Column(DateTime, nullable=True)
    CompletedOnUtc = Column(DateTime, nullable=True)

    event_request = relationship("EventRequest", back_populates="bookings")
    space = relationship("Space", back_populates="bookings")


# Booking statuses that actually occupy a space (used everywhere availability
# is computed). Held = a tentative slot still counts as occupied so two people
# can't double-book while one is mid-checkout. Rejected/Cancelled free it up.
BLOCKING_BOOKING_STATUSES = ("Held", "Confirmed")


class EquipmentReservation(Base):
    __tablename__ = "EquipmentReservations"
    __table_args__ = (
        CheckConstraint("EndsAtUtc > StartsAtUtc", name="CK_EquipmentReservations_EndAfterStart"),
        CheckConstraint("Qty > 0", name="CK_EquipmentReservations_QtyPositive"),
    )

    Id = Column(Uuid, primary_key=True, default=new_guid)
    EventRequestId = Column(Uuid, ForeignKey("EventRequests.Id"), nullable=False)
    EquipmentId = Column(Uuid, ForeignKey("Equipment.Id"), nullable=False)
    Qty = Column(Integer, nullable=False)
    StartsAtUtc = Column(DateTime, nullable=False)
    EndsAtUtc = Column(DateTime, nullable=False)
    Status = Column(String(20), nullable=False, default="Held")  # Held|Confirmed|Cancelled

    event_request = relationship("EventRequest", back_populates="equipment_reservations")
    equipment = relationship("Equipment", back_populates="reservations")


class Quotation(Base):
    __tablename__ = "Quotations"

    Id = Column(Uuid, primary_key=True, default=new_guid)
    EventRequestId = Column(Uuid, ForeignKey("EventRequests.Id"), nullable=False)
    Total = Column(Numeric(10, 2), nullable=False)
    Version = Column(Integer, nullable=False, default=1)
    Status = Column(String(20), nullable=False, default="Draft")  # Draft|Sent|Accepted
    CreatedOnUtc = Column(DateTime, nullable=False, default=datetime.utcnow, server_default=func.sysutcdatetime())

    event_request = relationship("EventRequest", back_populates="quotations")
    line_items = relationship("QuotationLineItem", back_populates="quotation", cascade="all, delete")


class QuotationLineItem(Base):
    __tablename__ = "QuotationLineItems"

    Id = Column(Uuid, primary_key=True, default=new_guid)
    QuotationId = Column(Uuid, ForeignKey("Quotations.Id"), nullable=False)
    Label = Column(String(200), nullable=False)
    Qty = Column(Integer, nullable=False)
    UnitRate = Column(Numeric(10, 2), nullable=False)
    Total = Column(Numeric(10, 2), nullable=False)

    quotation = relationship("Quotation", back_populates="line_items")


class Task(Base):
    __tablename__ = "Tasks"

    Id = Column(Uuid, primary_key=True, default=new_guid)
    EventRequestId = Column(Uuid, ForeignKey("EventRequests.Id"), nullable=False)
    Title = Column(String(300), nullable=False)
    Team = Column(String(20), nullable=False)  # Setup|Teardown|Av|Logistics|Security|FrontOfHouse
    DueAtUtc = Column(DateTime, nullable=False)
    Status = Column(String(20), nullable=False, default="Pending")  # Pending|InProgress|Done
    SortOrder = Column(Integer, nullable=False, default=0)

    event_request = relationship("EventRequest", back_populates="tasks")


class User(Base):
    __tablename__ = "Users"

    Id = Column(Uuid, primary_key=True, default=new_guid)
    FirstName = Column(String(100), nullable=False)
    LastName = Column(String(100), nullable=False)
    Email = Column(String(320), nullable=False, unique=True)
    PasswordHash = Column(String(300), nullable=False)
    Role = Column(String(20), nullable=False, default="Staff")  # Admin|Staff
    CreatedOnUtc = Column(DateTime, nullable=False, default=datetime.utcnow, server_default=func.sysutcdatetime())
