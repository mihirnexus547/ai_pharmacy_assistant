"""Opaque, revocable sessions. Phone numbers and client-supplied names never grant access."""

import hashlib
import os
import secrets
import time
from collections import defaultdict, deque
from threading import Lock, BoundedSemaphore
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request, Response, Depends, Cookie
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError

from database.database import SessionLocal
from database.models import (
    Account,
    LoginSession,
    VerifiedMobile,
    Order,
    BasketLine,
    WebReceipt,
    Medicine,
)
from database.crud import cancel_order
from services import mobile

router = APIRouter(prefix="/api/account")
_attempts = defaultdict(deque)
_lock = Lock()
_hash_slots = BoundedSemaphore(2)


def limit(key, count, seconds=60):
    now = time.monotonic()
    with _lock:
        if len(_attempts) > 4096:
            for old in list(_attempts):
                if _attempts[old][-1] < now - 900:
                    del _attempts[old]
            if key not in _attempts and len(_attempts) > 4096:
                raise HTTPException(429, "Please try again later.")
        queue = _attempts[key]
        while queue and queue[0] <= now - seconds:
            queue.popleft()
        if len(queue) >= count:
            raise HTTPException(429, "Too many attempts. Please wait and retry.")
        queue.append(now)


def same_origin(req):
    origin = req.headers.get("origin")
    expected = (
        "https"
        if os.getenv("RENDER")
        else {"ws": "http", "wss": "https"}.get(req.url.scheme, req.url.scheme)
    )
    try:
        return not origin or (
            urlsplit(origin).netloc == req.headers.get("host")
            and urlsplit(origin).scheme == expected
        )
    except ValueError:
        return False


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def issue(response, owner, previous=None):
    staff = owner == "staff"
    lifetime = 1800 if staff else 86400
    token = secrets.token_urlsafe(40)
    with SessionLocal() as db:
        if previous:
            db.query(LoginSession).filter_by(digest=digest(previous)).delete()
        db.add(
            LoginSession(
                digest=digest(token), owner=owner, expires=int(time.time()) + lifetime
            )
        )
        db.commit()
    response.set_cookie(
        "admin_token" if staff else "customer_token",
        token,
        max_age=lifetime,
        httponly=True,
        samesite="strict",
        secure=bool(os.getenv("RENDER")),
    )
    return token


def identity(token):
    if token and len(token) < 128:
        with SessionLocal() as db:
            session = db.get(LoginSession, digest(token))
            if session and session.expires > time.time():
                if (
                    session.owner.startswith("web-")
                    and mobile.enabled()
                    and not db.get(VerifiedMobile, session.owner)
                ):
                    return None
                return session.owner


def require_admin(admin_token: str | None = Cookie(None)):
    if identity(admin_token) != "staff":
        raise HTTPException(401, "Staff sign-in required.")
    return "staff"


def customer_owner(connection):
    owner = identity(connection.cookies.get("customer_token"))
    if not owner or not owner.startswith("web-"):
        raise HTTPException(401, "Sign in to your customer account.")
    return owner


def customer(request: Request):
    return customer_owner(request)


def revoke(response, cookie, token):
    if token:
        with SessionLocal() as db:
            db.query(LoginSession).filter_by(digest=digest(token)).delete()
            db.commit()
    response.delete_cookie(cookie)


class Credentials(BaseModel):
    username: str = Field(pattern=r"^[A-Za-z0-9_.-]{3,60}$")
    password: str = Field(min_length=10, max_length=128)
    phone: str | None = Field(default=None, max_length=25, pattern=r"^[+0-9 ()-]+$")


def password_hash(password, salt):
    with _hash_slots:
        return hashlib.scrypt(
            password.encode(),
            salt=bytes.fromhex(salt),
            n=32768,
            r=8,
            p=3,
            maxmem=64 * 1024 * 1024,
            dklen=32,
        ).hex()


@router.post("/register")
@router.post("/login")
def authenticate(data: Credentials, request: Request, response: Response):
    username = data.username.lower()
    limit(("login", request.client.host if request.client else "-"), 15, 300)
    limit(("name", username), 8, 300)
    with SessionLocal() as db:
        account = db.query(Account).filter_by(username=username).first()
        signup = request.url.path.endswith("register")
        if signup:
            if account:
                raise HTTPException(409, "Choose another username or sign in.")
            if mobile.enabled() and not data.phone:
                return {"step": "phone"}
            salt = secrets.token_hex(16)
            account = Account(
                owner="web-" + secrets.token_hex(32),
                username=username,
                password_hash=salt + ":" + password_hash(data.password, salt),
            )
            if not mobile.enabled():
                db.add(account)
                try:
                    db.commit()
                except IntegrityError:
                    raise HTTPException(
                        409, "Choose another username or sign in."
                    ) from None
        else:
            salt, expected = (
                account.password_hash.split(":") if account else ("00" * 16, "00" * 32)
            )
            if (
                not secrets.compare_digest(password_hash(data.password, salt), expected)
                or not account
            ):
                raise HTTPException(401, "Incorrect username or password.")
        owner = account.owner
        binding = None if signup else db.get(VerifiedMobile, owner)
        # Ignore any alternate phone supplied during a returning user's login.
        phone = binding.phone if binding else data.phone
        signup_hash = account.password_hash if signup else None
    if mobile.enabled() or binding:
        if not mobile.enabled():
            raise HTTPException(503, mobile.UNAVAILABLE)
        if not phone:
            return {"step": "phone"}
        return mobile.begin(request, response, username, owner, phone, signup_hash)
    issue(response, owner, request.cookies.get("customer_token"))
    return {"username": username}


class OneTimeCode(BaseModel):
    code: str = Field(pattern=r"^[0-9]{4,10}$")


@router.post("/otp/verify")
def verify(data: OneTimeCode, request: Request, response: Response):
    limit(("otp-check", request.client.host if request.client else "-"), 30, 300)
    owner, username, masked = mobile.approve(request, data.code)
    response.delete_cookie(mobile.COOKIE, path="/api/account")
    issue(response, owner, request.cookies.get("customer_token"))
    return {"username": username, "mobile": masked}


@router.post("/otp/resend")
def resend(request: Request):
    return mobile.resend(request)


@router.get("")
def me(request: Request):
    owner = identity(request.cookies.get("customer_token"))
    with SessionLocal() as db:
        account = db.get(Account, owner) if owner else None
        binding = db.get(VerifiedMobile, owner) if account else None
        return {
            "username": account.username if account else None,
            "otp_enabled": mobile.enabled(),
            "mobile": mobile.mask(binding.phone) if binding else None,
        }


@router.post("/logout")
def logout(request: Request, response: Response):
    mobile.cancel(request, response)
    revoke(response, "customer_token", request.cookies.get("customer_token"))
    return {"ok": True}


def owned_orders(db, owner):
    return (
        db.query(Order)
        .join(BasketLine, Order.id == BasketLine.order_id)
        .join(WebReceipt, WebReceipt.reference == BasketLine.reference)
        .filter(WebReceipt.owner == owner)
    )


@router.get("/orders")
def history(owner=Depends(customer)):
    with SessionLocal() as db:
        return [
            dict(
                id=o.id,
                name=m.name,
                manufacturer=m.manufacturer,
                strength=m.strength,
                quantity=o.quantity,
                status=o.status.value,
            )
            for o, m in owned_orders(db, owner)
            .add_entity(Medicine)
            .join(Medicine, Medicine.id == Order.medicine_id)
            .order_by(Order.id.desc())
            .limit(100)
        ]


@router.post("/orders/{oid}/cancel")
def cancel(oid: int, owner=Depends(customer)):
    with SessionLocal() as db:
        if not owned_orders(db, owner).filter(Order.id == oid).first():
            raise HTTPException(404, "Reservation not found.")
        if not cancel_order(db, oid):
            raise HTTPException(409, "This reservation is no longer open.")
        return {"ok": True}


@router.delete("/memory")
def forget(owner=Depends(customer)):
    from services.checkpoints import store
    from services.conversation import thread_lock

    with thread_lock(owner):
        store.saver.delete_thread(owner)
    return {"ok": True}
