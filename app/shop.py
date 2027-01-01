"""Browser shopping, scheduled alerts and consent-based prescription review."""

import os
import time
from typing import Literal

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Response,
    UploadFile,
)
from pydantic import BaseModel, Field, AwareDatetime
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from database.database import get_db
from database.models import Alert, Medicine, Prescription, PushDevice, VerifiedMobile
from services import shopping, prescriptions, notifications, mobile


from app.access import customer as profile

router = APIRouter(prefix="/api/shop")


def photo_enabled():
    return bool(
        settings.PRESCRIPTION_UPLOADS
        and settings.GEMINI_API_KEY
        and os.getenv("ADMIN_PASSWORD", "") not in ("", "admin")
    )


@router.get("")
def dashboard(owner=Depends(profile), db: Session = Depends(get_db)):
    alerts = db.query(Alert, Medicine).join(Medicine).filter(Alert.owner == owner).all()
    reviews = (
        db.query(Prescription)
        .filter_by(owner=owner)
        .order_by(Prescription.id.desc())
        .limit(10)
    )
    binding = db.get(VerifiedMobile, owner)
    return dict(
        verified_mobile=mobile.mask(binding.phone) if binding else None,
        cart=shopping.snapshot(db, owner),
        receipt=shopping.last_receipt(db, owner),
        alerts=[
            dict(
                id=a.id,
                product=shopping.product(m),
                kind=a.kind,
                next_due=a.next_due,
                interval_days=a.interval_days,
                fired_at=a.fired_at,
                unread=a.unread,
            )
            for a, m in alerts
        ],
        reviews=[
            dict(id=r.id, status=r.status, note=r.note, lines=r.lines) for r in reviews
        ],
        photos=photo_enabled(),
        push_key=notifications.push_key(),
        subscribed=bool(db.get(PushDevice, owner)),
    )


@router.get("/catalog")
def catalog(q: str = "", owner=Depends(profile), db: Session = Depends(get_db)):
    query = db.query(Medicine)
    for term in q[:120].split()[:8]:
        query = query.filter(
            Medicine.name.icontains(term, autoescape=True)
            | Medicine.generic_name.icontains(term, autoescape=True)
            | Medicine.strength.icontains(term, autoescape=True)
            | Medicine.manufacturer.icontains(term, autoescape=True)
        )
    return [
        shopping.product(m)
        for m in query.order_by(Medicine.name, Medicine.id).limit(100)
    ]


class Quantity(BaseModel):
    quantity: int = Field(strict=True, ge=0, le=9999)


@router.put("/cart/{mid}")
def set_quantity(
    mid: int, item: Quantity, owner=Depends(profile), db: Session = Depends(get_db)
):
    return shopping.save_cart(db, owner, {mid: item.quantity})


@router.post("/checkout")
def checkout(
    data: shopping.Checkout, owner=Depends(profile), db: Session = Depends(get_db)
):
    return shopping.checkout(db, owner, data)


class Schedule(BaseModel):
    medicine_id: int
    kind: Literal["refill", "restock"]
    first: AwareDatetime | None = None
    interval_days: int = Field(default=0, ge=0, le=365)


@router.post("/alerts")
def subscribe(data: Schedule, owner=Depends(profile), db: Session = Depends(get_db)):
    medicine = db.get(Medicine, data.medicine_id)
    now = int(time.time())
    if not medicine:
        raise HTTPException(404, "Product unavailable.")
    if data.kind == "restock":
        if medicine.stock > 0 or data.interval_days:
            raise HTTPException(409, "Stock alerts are for unavailable products only.")
        due = now
    else:
        due = int(data.first.timestamp()) if data.first else 0
        if not now < due <= now + 730 * notifications.DAY:
            raise HTTPException(422, "Choose a future time within two years.")
    alert = (
        db.query(Alert)
        .filter_by(owner=owner, medicine_id=medicine.id, kind=data.kind)
        .first()
    )
    if not alert:
        alert = Alert(owner=owner, medicine_id=medicine.id, kind=data.kind)
        db.add(alert)
    alert.next_due, alert.interval_days = due, data.interval_days
    alert.unread, alert.fired_at, alert.push_after = False, None, None
    try:
        db.commit()
    except IntegrityError:
        raise HTTPException(409, "Alert changed. Refresh and try again.")
    return {"id": alert.id}


@router.delete("/alerts/{aid}")
def stop(aid: int, owner=Depends(profile), db: Session = Depends(get_db)):
    db.query(Alert).filter_by(id=aid, owner=owner).delete()
    db.commit()
    return {"ok": True}


@router.post("/seen")
def seen(owner=Depends(profile), db: Session = Depends(get_db)):
    db.query(Alert).filter_by(owner=owner, unread=True).update(
        {"unread": False, "push_after": None}
    )
    db.commit()
    return {"ok": True}


class PushKeys(BaseModel):
    auth: str = Field(pattern=r"^[A-Za-z0-9_-]{22}$")
    p256dh: str = Field(pattern=r"^[A-Za-z0-9_-]{87}$")


class Subscription(BaseModel):
    endpoint: str = Field(
        max_length=2048,
        pattern=r"^https://(fcm\.googleapis\.com|updates\.push\.services\.mozilla\.com|web\.push\.apple\.com)/[A-Za-z0-9_:/=.%-]+$",
    )
    keys: PushKeys


@router.put("/device")
def register(data: Subscription, owner=Depends(profile), db: Session = Depends(get_db)):
    if not notifications.push_key():
        raise HTTPException(503, "Push notifications are not configured.")
    db.merge(PushDevice(owner=owner, subscription=data.model_dump()))
    db.commit()
    return {"ok": True}


@router.delete("/device")
def unregister(owner=Depends(profile), db: Session = Depends(get_db)):
    db.query(PushDevice).filter_by(owner=owner).delete()
    db.commit()
    return {"ok": True}


@router.post("/prescriptions")
def upload(
    photo: UploadFile = File(),
    consent: bool = Form(),
    owner=Depends(profile),
    db: Session = Depends(get_db),
):
    if not consent:
        raise HTTPException(400, "Consent is required to process a photo.")
    if not photo_enabled():
        raise HTTPException(503, "Prescription review is not enabled.")
    if db.query(Prescription).filter_by(owner=owner, status="pending").count() >= 3:
        raise HTTPException(
            429, "Please wait for a pharmacist to review earlier uploads."
        )
    db.rollback()  # release connection during external recognition
    data = photo.file.read(prescriptions.MAX_BYTES + 1)
    if len(data) > prescriptions.MAX_BYTES:
        raise HTTPException(413, "Use a photo under 5 MB.")
    image, lines = prescriptions.process(data)
    review = Prescription(
        owner=owner, created=int(time.time()), image=image, lines=lines
    )
    db.add(review)
    db.commit()
    return {"id": review.id}


@router.delete("/prescriptions/{rid}")
def remove(rid: int, owner=Depends(profile), db: Session = Depends(get_db)):
    db.query(Prescription).filter_by(owner=owner, id=rid).delete()
    db.commit()
    return {"ok": True}


class Decision(BaseModel):
    lines: list[prescriptions.Entry] | None = Field(
        default=None, min_length=1, max_length=30
    )
    status: Literal["verified", "rejected"]
    note: str = Field(default="", max_length=500)


def review_routes(require_admin):
    staff = APIRouter(
        prefix="/api/admin/prescriptions", dependencies=[Depends(require_admin)]
    )

    @staff.get("")
    def pending(response: Response, db: Session = Depends(get_db)):
        response.headers["Cache-Control"] = "no-store"
        return [
            dict(
                id=r.id,
                lines=r.lines,
                created=r.created,
                hints=prescriptions.review_hints(r.lines, db),
            )
            for r in db.query(Prescription)
            .filter_by(status="pending")
            .order_by(Prescription.id)
            .limit(50)
        ]

    @staff.get("/{rid}/photo")
    def original(rid: int, db: Session = Depends(get_db)):
        review = db.query(Prescription).filter_by(id=rid, status="pending").first()
        if not review:
            raise HTTPException(404)
        return Response(
            review.image, media_type="image/jpeg", headers={"Cache-Control": "no-store"}
        )

    @staff.put("/{rid}")
    def decide(rid: int, data: Decision, db: Session = Depends(get_db)):
        changes = {"image": None, "status": data.status, "note": data.note}
        if data.status == "verified":
            if not data.lines or any(
                l.unclear or not l.medicine.strip() for l in data.lines
            ):
                raise HTTPException(
                    422, "Resolve unclear entries or reject this transcription."
                )
            changes["lines"] = [l.model_dump() for l in data.lines]
        count = (
            db.query(Prescription).filter_by(id=rid, status="pending").update(changes)
        )
        if not count:
            raise HTTPException(409, "This review is no longer pending.")
        db.commit()
        return {"ok": True}

    return staff
