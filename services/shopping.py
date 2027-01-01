"""One checkout transaction across all product variants and legacy order rows."""

import secrets
from typing import Literal
from pydantic import BaseModel, Field, field_validator
from decimal import Decimal, ROUND_HALF_UP
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError

from database.models import (
    BasketLine,
    Cart,
    Customer,
    Medicine,
    Order,
    OrderStatus,
    WebReceipt,
)
from utils.phone import validate_and_normalize_phone


def product(m):
    return dict(
        id=m.id,
        name=m.name,
        generic=m.generic_name,
        strength=m.strength,
        manufacturer=m.manufacturer,
        stock=m.stock,
        paise=int(
            (Decimal(str(m.price)) * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP)
        ),
    )


def snapshot(db, owner):
    cart = db.get(Cart, owner)
    lines = []
    if cart:
        for key, qty in cart.items.items():
            m = db.get(Medicine, int(key))
            item = (
                product(m)
                if m
                else dict(
                    id=int(key),
                    name="Removed product",
                    stock=0,
                    strength="",
                    manufacturer="",
                    paise=0,
                )
            )
            lines.append(dict(**item, quantity=qty))
    return dict(
        version=cart.version if cart else "",
        lines=lines,
        total=sum(p["paise"] * p["quantity"] for p in lines),
    )


def save_cart(db, owner, changes):
    cart = db.get(Cart, owner)
    items = dict(cart.items) if cart else {}
    for mid, qty in changes.items():
        if qty == 0:
            items.pop(str(mid), None)
            continue
        m = db.get(Medicine, mid)
        if not m or not 1 <= qty <= min(9999, m.stock) or m.price < 0:
            raise HTTPException(409, "Check the available quantity for each medicine.")
        items[str(mid)] = qty
    if len(items) > 50:
        raise HTTPException(400, "Limit each basket to 50 products.")
    if items:
        if not cart:
            cart = Cart(owner=owner)
            db.add(cart)
        cart.items = items
        cart.version = uuid4().hex
    elif cart:
        db.delete(cart)
    try:
        db.commit()
    except (StaleDataError, IntegrityError):
        db.rollback()
        raise HTTPException(409, "Your cart changed. Refresh and try again.")
    return snapshot(db, owner)


def take_stock(db, mid, quantity):
    if quantity <= 0:
        raise HTTPException(422, "Choose a positive quantity.")
    result = db.execute(
        update(Medicine)
        .where(Medicine.id == mid, Medicine.stock >= quantity)
        .values(stock=Medicine.stock - quantity)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        raise HTTPException(409, "Stock changed. Review your cart before trying again.")


class Checkout(BaseModel):
    name: str = Field(min_length=1, max_length=100, pattern=r"^[^<>]+$")
    phone: str | None = Field(default=None, max_length=25, pattern=r"^[+0-9 ()-]+$")
    version: str = Field(min_length=32, max_length=32)
    prices: dict[str, int]
    confirmed: Literal[True]

    @field_validator("name")
    @classmethod
    def trim_name(cls, value):
        if not value.strip():
            raise ValueError("Enter your name.")
        return value.strip()


def last_receipt(db, owner):
    """Look up current order statuses instead of relying on a chat transcript."""
    lines = (
        db.query(BasketLine.reference, Order.id, Order.status)
        .join(Order, Order.id == BasketLine.order_id)
        .join(WebReceipt, WebReceipt.reference == BasketLine.reference)
        .filter(WebReceipt.owner == owner)
    )
    latest = lines.order_by(Order.id.desc()).first()
    if not latest:
        return None
    return {
        "reference": latest.reference,
        "orders": [
            {"id": row.id, "status": row.status.value}
            for row in lines.filter(BasketLine.reference == latest.reference).order_by(
                Order.id
            )
        ],
    }


def checkout(db, owner, request: Checkout, existing_only=False):
    from database.models import VerifiedMobile
    from services import mobile

    binding = db.get(VerifiedMobile, owner) if owner.startswith("web-") else None
    if owner.startswith("web-") and mobile.enabled() and not binding:
        raise HTTPException(403, "Verify your mobile number before checkout.")
    try:
        phone = validate_and_normalize_phone(
            request.phone or (binding.phone if binding else "")
        )
        if binding and binding.phone != phone:
            raise HTTPException(403, "Checkout requires the verified mobile number.")
    except ValueError:
        raise HTTPException(422, "Enter a valid Indian mobile number.")
    try:
        cart = db.get(Cart, owner)
        if not cart or not cart.items or cart.version != request.version:
            raise HTTPException(409, "This cart has changed or was already reserved.")
        db.delete(cart)
        db.flush()  # versioned DELETE claims this cart once, even across workers
        customer = db.query(Customer).filter_by(phone=phone).first()
        if not customer:
            if existing_only:
                raise HTTPException(409, "Registration changed.")
            customer = Customer(name=request.name, phone=phone)
            db.add(customer)
            db.flush()
        reference = secrets.token_hex(8).upper()
        if owner.startswith("web-"):
            db.add(WebReceipt(owner=owner, reference=reference))
        ids = []
        for key, qty in sorted(cart.items.items(), key=lambda entry: int(entry[0])):
            mid = int(key)
            take_stock(db, mid, qty)
            m = db.get(Medicine, mid, populate_existing=True)
            if product(m)["paise"] != request.prices.get(key) or m.price < 0:
                raise HTTPException(409, "Prices changed. Check the updated total.")
            order = Order(
                medicine_id=mid,
                customer_id=customer.id,
                quantity=qty,
                status=OrderStatus.RESERVED,
            )
            db.add(order)
            db.flush()
            ids.append(order.id)
            db.add(BasketLine(reference=reference, order_id=order.id))
        db.commit()
        return dict(reference=reference, orders=ids)
    except (StaleDataError, IntegrityError):
        db.rollback()
        raise HTTPException(409, "Reservation changed. Refresh before retrying.")
    except Exception:
        db.rollback()
        raise
