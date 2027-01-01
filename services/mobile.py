"""Two-step customer authentication. Never expose or persist an SMS code."""

import hashlib
import os
import secrets
import time

from fastapi import HTTPException
from sqlalchemy import delete, update
from sqlalchemy.exc import IntegrityError

from app.config import settings
from database.database import SessionLocal
from database.models import Account, LoginSession, MobileChallenge, VerifiedMobile
from utils.phone import validate_and_normalize_phone

COOKIE = "mobile_challenge"
LIFETIME = 300
RESEND_DELAY = 60
MAX_CHECKS = 5
EXPIRED = "Verification expired. Start sign-in or registration again."
UNAVAILABLE = "SMS verification is unavailable. Please try again later."


def enabled():
    # Voice can use the same account without enabling Verify.
    return all(
        value.strip()
        for value in (
            settings.TWILIO_ACCOUNT_SID,
            settings.TWILIO_AUTH_TOKEN,
            settings.TWILIO_VERIFY_SERVICE_SID,
        )
    )


def mask(phone):
    return "+91 ••••••" + phone[-4:]


def _provider(action, **payload):
    if not enabled():
        raise HTTPException(503, UNAVAILABLE)
    from twilio.rest import Client
    from twilio.base.exceptions import TwilioRestException
    from twilio.http.http_client import TwilioHttpClient

    try:
        client = Client(
            settings.TWILIO_ACCOUNT_SID,
            settings.TWILIO_AUTH_TOKEN,
            http_client=TwilioHttpClient(timeout=8, pool_connections=False),
        )
        service = client.verify.v2.services(settings.TWILIO_VERIFY_SERVICE_SID)
        if action == "send":
            return service.verifications.create(channel="sms", **payload)
        return service.verification_checks.create(**payload)
    except TwilioRestException as exc:
        if exc.status == 429:
            raise HTTPException(
                429, "Too many verification requests. Try again later."
            ) from None
        if action == "check" and exc.status == 404:
            raise HTTPException(410, EXPIRED) from None
        raise HTTPException(503, UNAVAILABLE) from None
    except Exception:
        # SDK exceptions can contain personal data. Do not log or echo them.
        raise HTTPException(503, UNAVAILABLE) from None


def _key(request):
    value = request.cookies.get(COOKIE, "")
    if len(value) != 43:
        raise HTTPException(410, EXPIRED)
    return hashlib.sha256(value.encode()).hexdigest()


def cancel(request, response):
    response.delete_cookie(COOKIE, path="/api/account")
    if request.cookies.get(COOKIE):
        with SessionLocal() as db:
            key = hashlib.sha256(request.cookies[COOKIE].encode()).hexdigest()
            db.execute(delete(MobileChallenge).where(MobileChallenge.digest == key))
            db.commit()


def _send_limits(request, phone):
    from app.access import limit

    limit(("sms-ip", request.client.host if request.client else "-"), 10, 900)
    limit(("sms-phone", phone), 3, 900)
    limit(("sms-total",), 100, 3600)


def _dispatch(key, phone, expires, resend_at):
    result = _provider("send", to="+91" + phone)
    if result.status != "pending" or not result.sid or result.to != "+91" + phone:
        raise HTTPException(503, UNAVAILABLE)
    with SessionLocal() as db:
        saved = db.execute(
            update(MobileChallenge)
            .where(
                MobileChallenge.digest == key,
                MobileChallenge.expires > int(time.time()),
            )
            .values(provider_sid=result.sid)
        )
        if saved.rowcount != 1:
            raise HTTPException(410, EXPIRED)
        db.commit()
    return {
        "step": "otp",
        "mobile": mask(phone),
        "expires_in": max(0, expires - int(time.time())),
        "resend_in": max(0, resend_at - int(time.time())),
    }


def begin(request, response, username, owner, phone, signup_hash=None):
    try:
        phone = validate_and_normalize_phone(phone)
    except ValueError:
        raise HTTPException(422, "Enter a valid Indian mobile number.") from None
    token = secrets.token_urlsafe(32)
    key = hashlib.sha256(token.encode()).hexdigest()
    now = int(time.time())
    with SessionLocal() as db:
        binding = db.query(VerifiedMobile).filter_by(phone=phone).first()
        if binding and binding.owner != owner:
            raise HTTPException(409, "This number cannot be linked to the account.")
        # A unique row per destination coordinates cooldowns even across workers.
        db.execute(
            delete(MobileChallenge).where(
                MobileChallenge.phone == phone, MobileChallenge.resend_at <= now
            )
        )
        if db.query(MobileChallenge).filter_by(phone=phone).first():
            raise HTTPException(
                429, "Please wait one minute before requesting another code."
            )
        _send_limits(request, phone)
        db.add(
            MobileChallenge(
                digest=key,
                username=username,
                owner=owner,
                signup_hash=signup_hash,
                phone=phone,
                expires=now + LIFETIME,
                resend_at=now + RESEND_DELAY,
            )
        )
        try:
            db.commit()
        except IntegrityError:
            raise HTTPException(
                429, "A code was already requested. Please wait."
            ) from None
    result = _dispatch(key, phone, now + LIFETIME, now + RESEND_DELAY)
    response.set_cookie(
        COOKIE,
        token,
        path="/api/account",
        max_age=LIFETIME,
        httponly=True,
        secure=bool(os.getenv("RENDER")),
        samesite="strict",
    )
    return result


def resend(request):
    now = int(time.time())
    key = _key(request)
    with SessionLocal() as db:
        row = db.get(MobileChallenge, key)
        if not row or row.expires <= now or row.attempts >= MAX_CHECKS:
            raise HTTPException(410, EXPIRED)
        changed = db.execute(
            update(MobileChallenge)
            .where(
                MobileChallenge.digest == key,
                MobileChallenge.resend_at <= now,
                MobileChallenge.expires > now,
                MobileChallenge.attempts < MAX_CHECKS,
            )
            .values(resend_at=now + RESEND_DELAY)
        )
        if changed.rowcount != 1:
            raise HTTPException(429, "Please wait one minute before resending.")
        _send_limits(request, row.phone)
        phone, expires = row.phone, row.expires
        db.commit()
    return _dispatch(key, phone, expires, now + RESEND_DELAY)


def approve(request, code):
    key = _key(request)
    with SessionLocal() as db:
        # Charge an attempt atomically before contacting the provider. Release
        # the database connection during both outbound calls.
        changed = db.execute(
            update(MobileChallenge)
            .where(
                MobileChallenge.digest == key,
                MobileChallenge.expires > int(time.time()),
                MobileChallenge.attempts < MAX_CHECKS,
                MobileChallenge.provider_sid.isnot(None),
            )
            .values(attempts=MobileChallenge.attempts + 1)
        )
        if changed.rowcount != 1:
            raise HTTPException(410, EXPIRED)
        row = db.get(MobileChallenge, key)
        db.commit()
    result = _provider("check", verification_sid=row.provider_sid, code=code)
    if (
        result.status != "approved"
        or result.to != "+91" + row.phone
        or result.sid != row.provider_sid
    ):
        if row.attempts >= MAX_CHECKS or result.status in {
            "expired",
            "canceled",
            "max_attempts_reached",
        }:
            raise HTTPException(410, EXPIRED)
        raise HTTPException(
            400, "That code was not accepted. Check your SMS and try again."
        )
    with SessionLocal() as db:
        now = int(time.time())
        consumed = db.execute(
            delete(MobileChallenge).where(
                MobileChallenge.digest == key,
                MobileChallenge.provider_sid == row.provider_sid,
                MobileChallenge.expires > now,
            )
        )
        if consumed.rowcount != 1:
            raise HTTPException(410, EXPIRED)
        try:
            if row.signup_hash:
                db.add(
                    Account(
                        owner=row.owner,
                        username=row.username,
                        password_hash=row.signup_hash,
                    )
                )
                db.flush()
            else:
                account = (
                    db.query(Account)
                    .filter_by(owner=row.owner, username=row.username)
                    .with_for_update()
                    .first()
                )
                if not account:
                    raise HTTPException(410, EXPIRED)
            binding = db.get(VerifiedMobile, row.owner)
            if binding and binding.phone != row.phone:
                raise HTTPException(409, "This account already has a verified number.")
            if not binding:
                db.add(
                    VerifiedMobile(owner=row.owner, phone=row.phone, verified_at=now)
                )
                # Remove sessions issued before enrollment, including on other devices.
                db.execute(delete(LoginSession).where(LoginSession.owner == row.owner))
                db.execute(
                    delete(MobileChallenge).where(MobileChallenge.owner == row.owner)
                )
            db.commit()
        except IntegrityError:
            raise HTTPException(
                409, "The account or number is already in use. Please sign in."
            ) from None
    return row.owner, row.username, mask(row.phone)
