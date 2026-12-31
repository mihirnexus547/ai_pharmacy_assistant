"""Keypad checkout. Only the caller can confirm an unchanged, played-back cart."""

import time
from uuid import uuid4

from fastapi import HTTPException
from pydantic import ValidationError
from database.database import SessionLocal
from database.models import Cart, Customer
from services.shopping import checkout, snapshot, Checkout

# Registration, empty, readback, stale review and successful checkout prompts.
PROMPTS = {
    "en": (
        "Please register your calling number first, or use the web cart.",
        "Your cart is empty.",
        "Total {total} rupees. Press 1 to reserve or 0 to go back.",
        "No new reservation. Press 2 to review your cart again.",
        "Reserved. Order numbers {ids}.",
    ),
    "hi": (
        "पहले अपना फ़ोन नंबर दर्ज कराएँ या वेबसाइट पर कार्ट खोलें।",
        "आपका कार्ट खाली है।",
        "कुल {total} रुपये। बुक करने के लिए 1 या वापस जाने के लिए 0 दबाएँ।",
        "नई बुकिंग नहीं हुई। कार्ट फिर से सुनने के लिए 2 दबाएँ।",
        "बुकिंग हो गई। ऑर्डर नंबर {ids}।",
    ),
    "gu": (
        "પહેલાં તમારો ફોન નંબર નોંધાવો અથવા વેબસાઇટ પર કાર્ટ ખોલો.",
        "તમારું કાર્ટ ખાલી છે.",
        "કુલ {total} રૂપિયા. બુક કરવા 1 અથવા પાછા જવા 0 દબાવો.",
        "નવું બુકિંગ થયું નથી. કાર્ટ ફરી સાંભળવા 2 દબાવો.",
        "બુકિંગ થઈ ગયું. ઓર્ડર નંબર {ids}.",
    ),
    "mr": (
        "आधी तुमचा फोन नंबर नोंदवा किंवा वेबसाइटवर कार्ट उघडा.",
        "तुमचे कार्ट रिकामे आहे.",
        "एकूण {total} रुपये. बुक करण्यासाठी 1 किंवा परत जाण्यासाठी 0 दाबा.",
        "नवीन बुकिंग झाले नाही. कार्ट पुन्हा ऐकण्यासाठी 2 दाबा.",
        "बुकिंग झाले. ऑर्डर क्रमांक {ids}.",
    ),
}


class PhoneBasket:
    def __init__(self):
        self.owner = "call-" + uuid4().hex
        self.language = "en"
        self.reset()

    def reset(self):
        self.request = None
        self.marker = None
        self.expires = 0

    def review(self, phone):
        self.reset()
        prompts = PROMPTS[self.language]
        with SessionLocal() as db:
            cart = snapshot(db, self.owner)
            if not cart["lines"]:
                return prompts[1]
            customer = db.query(Customer).filter_by(phone=phone).first()
            if not customer:
                return prompts[0]
            if any(m["quantity"] > m["stock"] for m in cart["lines"]):
                return prompts[3]
            try:
                self.request = Checkout(
                    name=customer.name,
                    phone=phone,
                    version=cart["version"],
                    prices={str(m["id"]): m["paise"] for m in cart["lines"]},
                    confirmed=True,
                )
            except ValidationError:
                return prompts[0]
            self.marker = uuid4().hex
            summary = ". ".join(
                f'{m["name"]}, {m["strength"]}, {m["manufacturer"]}, × {m["quantity"]}'
                for m in cart["lines"]
            )
            return summary + ". " + prompts[2].format(total=f'{cart["total"]/100:.2f}')

    def played(self, marker):
        if marker and marker == self.marker:
            self.expires = time.monotonic() + 120
            self.marker = None

    def confirm(self):
        prompts = PROMPTS[self.language]
        request = self.request if self.expires > time.monotonic() else None
        self.reset()
        if request:
            with SessionLocal() as db:
                try:
                    receipt = checkout(db, self.owner, request, existing_only=True)
                    return prompts[4].format(ids=", ".join(map(str, receipt["orders"])))
                except HTTPException:
                    pass
        return prompts[3]

    def close(self):
        with SessionLocal() as db:
            db.query(Cart).filter_by(owner=self.owner).delete()
            db.commit()
