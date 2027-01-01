"""Store aggregate-ready operational samples without prompt text or customer IDs."""

import math
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends
from database.database import SessionLocal
from database.models import (
    Activity,
    Medicine,
    Order,
    OrderStatus,
    Prescription,
    Consultation,
)
from services.logger import logger
from app.access import require_admin

router = APIRouter()
IST = timezone(timedelta(hours=5, minutes=30))


def record(event, start, success=True):
    try:
        with SessionLocal() as db:
            db.add(
                Activity(
                    created=int(time.time()),
                    event=event,
                    duration=round((time.perf_counter() - start) * 1000),
                    success=success,
                )
            )
            db.commit()
    except Exception:
        logger.warning("Skipped activity sample.")


def project(weekly, stock):
    # Newest first. Ignore empty histories rather than fabricating recommendations.
    if not sum(weekly):
        return {"forecast": None, "shortage": None, "evidence": "No collections"}
    demand = math.ceil(sum(w * n for w, n in zip((4, 3, 2, 1), weekly)) / 10)
    return dict(
        forecast=demand,
        shortage=max(0, demand - stock),
        evidence="Limited" if sum(n > 0 for n in weekly) < 3 else "3+ active weeks",
    )


@router.get("/api/admin/analytics", dependencies=[Depends(require_admin)])
def dashboard():
    today = datetime.now(IST).date()
    start = datetime.combine(today - timedelta(days=27), datetime.min.time(), IST)
    with SessionLocal() as db:
        days = [(start.date() + timedelta(days=i)).isoformat() for i in range(28)]
        trend = Counter()
        weeks = defaultdict(lambda: [0] * 4)
        counts = Counter()
        for mid, qty, stamp, status in db.query(
            Order.medicine_id, Order.quantity, Order.reserved_at, Order.status
        ).filter(Order.reserved_at >= start):
            date = (
                (stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc))
                .astimezone(IST)
                .date()
            )
            age = (today - date).days
            if 0 <= age < 28:
                counts[status.value] += 1
                if status == OrderStatus.COLLECTED:
                    trend[date.isoformat()] += qty
                    weeks[mid][age // 7] += qty
        forecasts = []
        for m in db.query(Medicine):
            forecasts.append(
                dict(
                    id=m.id,
                    name=m.name,
                    strength=m.strength,
                    manufacturer=m.manufacturer,
                    stock=m.stock,
                    weekly=weeks[m.id],
                    **project(weeks[m.id], m.stock)
                )
            )
        forecasts.sort(
            key=lambda x: (
                x["forecast"] is None,
                -(x["shortage"] or 0),
                -(x["forecast"] or 0),
                x["name"],
            )
        )
        activity = (
            db.query(Activity.event, Activity.duration, Activity.success)
            .filter(Activity.created >= int(start.timestamp()))
            .all()
        )
        timings = sorted(d for _, d, _ in activity)

        def percentile(p):
            return timings[math.ceil(len(timings) * p) - 1] if timings else None

        return dict(
            trend=[dict(day=d, units=trend[d]) for d in days],
            orders=counts,
            forecasts=forecasts,
            units=sum(trend.values()),
            routes=Counter(e for e, _, _ in activity),
            failures=sum(not s for _, _, s in activity),
            turns=len(activity),
            p50=percentile(0.5),
            p95=percentile(0.95),
            pending=db.query(Prescription).filter_by(status="pending").count(),
            waiting=db.query(Consultation).filter_by(state="waiting").count(),
        )
