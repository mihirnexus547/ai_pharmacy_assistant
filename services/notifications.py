"""Durable in-app alerts with optional, generic Web Push delivery."""

import asyncio
import time

from sqlalchemy import or_, update, delete

from app.config import settings
from database.database import SessionLocal
from database.models import Alert, Medicine, Prescription, PushDevice
from services.logger import logger

DAY = 86400


def push_key():
    if settings.VAPID_PRIVATE_KEY and settings.VAPID_SUBJECT:
        return settings.VAPID_PUBLIC_KEY
    return ""


def collect_due(db, now):
    # A conditional update keeps overlapping workers from firing the same due time.
    due = (
        db.query(Alert)
        .join(Medicine)
        .filter(Alert.next_due <= now, or_(Alert.kind == "refill", Medicine.stock > 0))
        .all()
    )
    for alert in due:
        period = alert.interval_days * DAY
        following = None
        if period:
            following = alert.next_due + ((now - alert.next_due) // period + 1) * period
        db.execute(
            update(Alert)
            .where(Alert.id == alert.id, Alert.next_due == alert.next_due)
            .values(
                next_due=following,
                fired_at=now,
                unread=True,
                attempts=0,
                push_after=(
                    now if push_key() and db.get(PushDevice, alert.owner) else None
                ),
            )
        )
    from database.models import LoginSession, Activity, Consultation, MobileChallenge

    db.execute(delete(MobileChallenge).where(MobileChallenge.expires <= now))
    db.execute(delete(LoginSession).where(LoginSession.expires <= now))
    db.execute(delete(Activity).where(Activity.created <= now - 35 * DAY))
    db.execute(delete(Consultation).where(Consultation.changed <= now - 7 * DAY))
    db.execute(delete(Prescription).where(Prescription.created <= now - 7 * DAY))
    db.commit()


def deliver(subscription):
    import requests
    from pywebpush import webpush

    class DirectSession(requests.Session):
        def post(self, *args, **kwargs):
            return super().post(*args, **kwargs, allow_redirects=False)

    with DirectSession() as session:
        webpush(
            subscription_info=subscription,
            data="New pharmacy alert",
            vapid_private_key=settings.VAPID_PRIVATE_KEY,
            vapid_claims={"sub": settings.VAPID_SUBJECT},
            ttl=3600,
            timeout=6,
            requests_session=session,
        )


def tick():
    now = int(time.time())
    with SessionLocal() as db:
        collect_due(db, now)
        if not push_key():
            return
        ids = db.query(Alert.id).filter(Alert.push_after <= now).limit(20).all()
        for (aid,) in ids:
            claimed = db.execute(
                update(Alert)
                .where(Alert.id == aid, Alert.push_after <= now)
                .values(push_after=now + 300)
            )
            if not claimed.rowcount:
                db.rollback()
                continue
            alert = db.get(Alert, aid)
            device = db.get(PushDevice, alert.owner)
            subscription = device.subscription if device else None
            attempt, fired = alert.attempts + 1, alert.fired_at
            db.commit()
            retry = None
            if subscription:
                try:
                    deliver(subscription)
                except Exception as exc:
                    status = getattr(
                        getattr(exc, "response", None), "status_code", None
                    )
                    if status in (404, 410):
                        if (
                            db.get(PushDevice, alert.owner)
                            and device.subscription == subscription
                        ):
                            db.delete(device)
                    elif attempt < 4:
                        retry = now + 60 * 2**attempt
                    logger.warning(
                        "Push delivery failed (status %s). In-app alert available.",
                        status,
                    )
            db.execute(
                update(Alert)
                .where(
                    Alert.id == aid,
                    Alert.fired_at == fired,
                    Alert.push_after == now + 300,
                )
                .values(push_after=retry, attempts=attempt)
            )
            db.commit()


async def run_notifications():
    while True:
        try:
            await asyncio.to_thread(tick)
        except Exception:
            logger.error("Alert sweep failed. Retrying in one minute.")
        await asyncio.sleep(60)


if __name__ == "__main__":
    tick()
