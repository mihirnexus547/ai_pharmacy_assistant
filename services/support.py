"""Private, asynchronous inbox for customers and pharmacy staff."""

import time
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from database.database import SessionLocal
from database.models import Consultation, SupportMessage
from app.access import customer, require_admin, limit

router = APIRouter()
staff = APIRouter(prefix="/api/admin/support", dependencies=[Depends(require_admin)])


class Message(BaseModel):
    text: str = Field(min_length=1, max_length=2000, pattern=r".*\S.*")


def describe(db, ticket):
    if not ticket:
        return None
    rows = (
        db.query(SupportMessage)
        .filter_by(ticket=ticket.id)
        .order_by(SupportMessage.id.desc())
        .limit(100)
        .all()
    )
    return dict(
        id=ticket.id,
        status=ticket.state,
        changed=ticket.changed,
        messages=[
            dict(id=m.id, staff=m.staff, text=m.body, created=m.created)
            for m in reversed(rows)
        ],
    )


def send(db, ticket, body, is_staff):
    now = int(time.time())
    ticket.changed = now
    db.add(
        SupportMessage(ticket=ticket.id, staff=is_staff, body=body.strip(), created=now)
    )
    db.commit()


def request_help(owner, text):
    limit(("support", owner), 20)
    with SessionLocal() as db:
        ticket = (
            db.query(Consultation).filter_by(active=owner).with_for_update().first()
        )
        if not ticket:
            ticket = Consultation(owner=owner, active=owner, changed=int(time.time()))
            db.add(ticket)
            try:
                db.flush()
            except IntegrityError:
                raise HTTPException(
                    409, "A request is already open. Refresh the chat."
                ) from None
        send(db, ticket, text, False)
        return describe(db, ticket)


@router.post("/api/support")
def write(data: Message, owner=Depends(customer)):
    return request_help(owner, data.text)


@router.get("/api/support")
def read(owner=Depends(customer)):
    with SessionLocal() as db:
        ticket = (
            db.query(Consultation)
            .filter_by(owner=owner)
            .order_by(Consultation.id.desc())
            .first()
        )
        return describe(db, ticket)


@staff.get("")
def inbox():
    with SessionLocal() as db:
        return [
            describe(db, t)
            for t in db.query(Consultation)
            .filter(Consultation.active.isnot(None))
            .order_by(Consultation.changed)
            .limit(50)
        ]


def open_ticket(db, tid, owner=None):
    query = db.query(Consultation).filter(
        Consultation.id == tid, Consultation.active.isnot(None)
    )
    if owner:
        query = query.filter_by(owner=owner)
    t = query.with_for_update().first()
    if not t:
        raise HTTPException(404, "No open conversation found.")
    return t


@staff.post("/{tid}/accept")
def accept(tid: int):
    with SessionLocal() as db:
        ticket = open_ticket(db, tid)
        ticket.state = "connected"
        ticket.changed = int(time.time())
        db.commit()
        return describe(db, ticket)


@staff.post("/{tid}/reply")
def reply(tid: int, data: Message):
    with SessionLocal() as db:
        ticket = open_ticket(db, tid)
        if ticket.state != "connected":
            raise HTTPException(409, "Accept the request first.")
        send(db, ticket, data.text, True)
        return describe(db, ticket)


def close_ticket(tid, owner=None):
    with SessionLocal() as db:
        ticket = open_ticket(db, tid, owner)
        ticket.active = None
        ticket.state = "closed"
        ticket.changed = int(time.time())
        db.commit()
        return {"ok": True}


@router.post("/api/support/{tid}/close")
def end(tid: int, owner=Depends(customer)):
    return close_ticket(tid, owner)


@staff.post("/{tid}/close")
def finish(tid: int):
    return close_ticket(tid)
