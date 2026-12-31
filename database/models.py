"""
SQLAlchemy ORM models for the AI Pharmacy Assistant.
"""

from __future__ import annotations

import enum
from datetime import datetime

from sqlalchemy import (
    JSON,
    LargeBinary,
    UniqueConstraint,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    String,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship, deferred

from database.database import Base

# ==========================================================
# Enum
# ==========================================================


class OrderStatus(str, enum.Enum):
    """Available order statuses."""

    RESERVED = "Reserved"
    COLLECTED = "Collected"
    CANCELLED = "Cancelled"


# ==========================================================
# Medicine Model
# ==========================================================


class Medicine(Base):
    """Represents a medicine available in the pharmacy."""

    __tablename__ = "medicines"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        index=True,
    )

    name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        index=True,
    )

    generic_name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    strength: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )

    manufacturer: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    price: Mapped[float] = mapped_column(
        Float,
        nullable=False,
    )

    stock: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )

    # Relationships
    orders: Mapped[list["Order"]] = relationship(
        back_populates="medicine",
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:
        return f"<Medicine(name={self.name}, stock={self.stock})>"


# ==========================================================
# Customer Model
# ==========================================================


class Customer(Base):
    """Represents a pharmacy customer."""

    __tablename__ = "customers"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        index=True,
    )

    name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    phone: Mapped[str] = mapped_column(
        String(20),
        unique=True,
        nullable=False,
        index=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )

    # Relationships
    orders: Mapped[list["Order"]] = relationship(
        back_populates="customer",
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:
        return f"<Customer(name={self.name})>"


# ==========================================================
# Order Model
# ==========================================================


class Order(Base):
    """Represents a medicine reservation."""

    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        index=True,
    )

    customer_id: Mapped[int] = mapped_column(
        ForeignKey("customers.id"),
        nullable=False,
    )

    medicine_id: Mapped[int] = mapped_column(
        ForeignKey("medicines.id"),
        nullable=False,
    )

    quantity: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    status: Mapped[OrderStatus] = mapped_column(
        Enum(OrderStatus),
        default=OrderStatus.RESERVED,
        nullable=False,
    )

    reserved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )

    # Relationships
    customer: Mapped["Customer"] = relationship(
        back_populates="orders",
    )

    medicine: Mapped["Medicine"] = relationship(
        back_populates="orders",
    )

    def __repr__(self) -> str:
        return (
            f"<Order(id={self.id}, "
            f"medicine={self.medicine_id}, "
            f"quantity={self.quantity})>"
        )


# Additive tables so an existing Render database needs no column changes.


class Cart(Base):
    __tablename__ = "shopping_carts"
    owner: Mapped[str] = mapped_column(String(80), primary_key=True)
    version: Mapped[str] = mapped_column(String(32))
    items: Mapped[dict] = mapped_column(JSON)  # medicine id -> units
    __mapper_args__ = {"version_id_col": version, "version_id_generator": False}


class WebReceipt(Base):
    """Associate web checkouts with the device profile that confirmed them."""
    __tablename__ = "web_receipts"
    reference: Mapped[str] = mapped_column(String(32), primary_key=True)
    owner: Mapped[str] = mapped_column(String(80), index=True)


class BasketLine(Base):
    __tablename__ = "basket_lines"
    order_id: Mapped[int] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"), primary_key=True
    )
    reference: Mapped[str] = mapped_column(String(32), index=True)


class Alert(Base):
    __tablename__ = "medicine_alerts"
    __table_args__ = (UniqueConstraint("owner", "medicine_id", "kind"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    owner: Mapped[str] = mapped_column(String(80), index=True)
    medicine_id: Mapped[int] = mapped_column(
        ForeignKey("medicines.id", ondelete="CASCADE")
    )
    kind: Mapped[str] = mapped_column(String(10))
    next_due: Mapped[int | None] = mapped_column(index=True)
    interval_days: Mapped[int]
    fired_at: Mapped[int | None]
    unread: Mapped[bool] = mapped_column(default=False)
    push_after: Mapped[int | None] = mapped_column(index=True)
    attempts: Mapped[int] = mapped_column(default=0)


class PushDevice(Base):
    __tablename__ = "push_devices"
    owner: Mapped[str] = mapped_column(String(80), primary_key=True)
    subscription: Mapped[dict] = mapped_column(JSON)


class Prescription(Base):
    __tablename__ = "prescription_reviews"
    id: Mapped[int] = mapped_column(primary_key=True)
    owner: Mapped[str] = mapped_column(String(80), index=True)
    created: Mapped[int] = mapped_column(index=True)
    image: Mapped[bytes | None] = deferred(mapped_column(LargeBinary))
    lines: Mapped[list] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    note: Mapped[str] = mapped_column(String(500), default="")
