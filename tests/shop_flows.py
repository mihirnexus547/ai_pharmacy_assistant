"""Run as python tests/shop_flows.py. No real credentials, network or deployed DB."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from io import BytesIO
import time
from datetime import datetime, timezone
from unittest.mock import patch, AsyncMock

if __name__ != "__main__":
    raise unittest.SkipTest("Run this isolated integration suite as a script.")

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
temp = tempfile.TemporaryDirectory()
os.chdir(temp.name)
Path("static").symlink_to(root / "static", target_is_directory=True)
os.environ.update(
    DATABASE_URL="sqlite:///isolated.db",
    GEMINI_API_KEY="",
    GROQ_API_KEY="",
    ADMIN_PASSWORD="offline-test",
    ADMIN_USERNAME="review",
    ELEVENLABS_API_KEY="dummy",
    DEEPGRAM_API_KEY="",
    TWILIO_AUTH_TOKEN="",
    TWILIO_ACCOUNT_SID="",
    TWILIO_VERIFY_SERVICE_SID="",
    DEBUG="false",
    RENDER="",
    PRESCRIPTION_UPLOADS="false",
    VAPID_PRIVATE_KEY="",
    VAPID_PUBLIC_KEY="",
    VAPID_SUBJECT="",
)

from fastapi.testclient import TestClient
from PIL import Image
from app.main import app
from app.config import settings
from services import notifications, prescriptions
from services.agent import instructions
from services.languages import thread_key
from database.database import SessionLocal, create_tables
from database.models import Alert, BasketLine, Medicine, Order, Prescription, PushDevice
from tools.cart_tools import shopping_cart
from tools.order_tools import cancel_reservation
from providers.elevenlabs import tts
from providers.deepgram import DeepgramClient
import asyncio

create_tables()
with SessionLocal() as db:
    for i in range(1, 8):
        db.add(
            Medicine(
                name=f"Test{i}",
                generic_name="Sample",
                manufacturer="TestCo",
                price=i + 0.25,
                strength="1 mg",
                stock=0 if i == 3 else 10,
            )
        )
    db.commit()


class ShopTests(unittest.TestCase):
    def setUp(self):
        from app import access

        access._attempts.clear()
        with SessionLocal() as db:
            db.get(Medicine, 3).stock = 0
            db.commit()
        self.client = TestClient(app, headers={"X-Profile": "tester"})
        self.client.get("/assistant")
        from app.access import identity

        self.credentials = {
            "username": "tester" + os.urandom(5).hex(),
            "password": "synthetic password",
        }
        self.assertEqual(
            self.client.post(
                "/api/account/register", json=self.credentials
            ).status_code,
            200,
        )
        self.owner = identity(self.client.cookies["customer_token"])

    def state(self):
        return self.client.get("/api/shop").json()

    def add(self, mid, qty):
        return self.client.put(f"/api/shop/cart/{mid}", json={"quantity": qty})

    def test_cart_checkout_and_rollback(self):
        self.assertEqual(self.add(1, -3).status_code, 422)
        self.assertEqual(self.add(3, 1).status_code, 409)
        self.add(1, 2)
        cart = self.add(2, 4).json()
        self.assertEqual(cart["total"], 1150)
        payload = dict(
            name="Test",
            phone="9123456789",
            prices={"1": 125, "2": 225},
            confirmed=True,
            version=cart["version"],
        )
        url = "/api/shop/checkout"
        self.assertEqual(
            self.client.post(url, json={**payload, "confirmed": False}).status_code, 422
        )
        self.assertEqual(
            self.client.post(
                url, json={**payload, "prices": {"1": 125, "2": 1}}
            ).status_code,
            409,
        )
        with SessionLocal() as db:
            self.assertEqual(db.get(Medicine, 1).stock, 10)
            self.assertEqual(db.query(Order).count(), 0)
            db.get(Medicine, 2).stock = 1
            db.commit()
        self.assertEqual(self.client.post(url, json=payload).status_code, 409)
        with SessionLocal() as db:
            self.assertEqual(db.get(Medicine, 1).stock, 10)
            db.get(Medicine, 2).stock = 10
            db.commit()
        receipt = self.client.post(url, json=payload).json()
        self.assertEqual(len(receipt["orders"]), 2)
        self.assertEqual(self.client.post(url, json=payload).status_code, 409)
        self.assertEqual(self.state()["cart"]["lines"], [])
        with SessionLocal() as db:
            self.assertEqual(db.get(Medicine, 2).stock, 6)
            self.assertEqual(
                db.query(BasketLine).filter_by(reference=receipt["reference"]).count(),
                2,
            )
        self.assertEqual(self.state()["receipt"]["reference"], receipt["reference"])
        other = TestClient(app)
        other.post(
            "/api/account/register",
            json={**self.credentials, "username": "alt" + os.urandom(5).hex()},
        )
        different = other.get("/api/shop", headers={"X-Profile": "tester"}).json()
        self.assertIsNone(different["receipt"])
        for _ in range(2):
            cancel_reservation.invoke({"order_id": receipt["orders"][0]})
        status = self.client.post(
            "/chat",
            json={
                "language": "gu",
                "session_id": "tester",
                "message": "shu order thai gyo",
            },
        ).json()["response"]
        self.assertIn(f"#{receipt['orders'][0]} Cancelled", status)
        self.assertIn(f"#{receipt['orders'][1]} Reserved", status)
        with SessionLocal() as db:
            self.assertEqual(db.get(Medicine, 1).stock, 10)

    def test_agent_cart_and_profile_isolation(self):
        config = {"configurable": {"thread_id": self.owner}}
        shopping_cart.invoke(
            {
                "items": [
                    {"medicine_id": 4, "quantity": 3},
                    {"medicine_id": 5, "quantity": 1},
                ]
            },
            config=config,
        )
        self.assertEqual(len(self.state()["cart"]["lines"]), 2)
        self.assertEqual(
            self.client.get("/api/shop", headers={"X-Profile": "other"}).json()["cart"][
                "lines"
            ],
            self.state()["cart"]["lines"],
        )
        other = TestClient(app, headers={"X-Profile": "tester"})
        other.get("/assistant")
        self.assertEqual(other.get("/api/shop").status_code, 401)
        other.post(
            "/api/account/register",
            json={**self.credentials, "username": "alt" + os.urandom(5).hex()},
        )
        self.assertEqual(other.get("/api/shop").json()["cart"]["lines"], [])

    def test_alerts(self):
        url = "/api/shop/alerts"
        now = int(time.time())
        self.assertEqual(
            self.client.post(url, json=dict(medicine_id=4, kind="restock")).status_code,
            409,
        )
        self.client.post(url, json=dict(medicine_id=3, kind="restock"))
        schedule = dict(
            medicine_id=6,
            kind="refill",
            first=datetime.fromtimestamp(now + 120, timezone.utc).isoformat(),
            interval_days=7,
        )
        for _ in range(2):
            self.assertEqual(self.client.post(url, json=schedule).status_code, 200)
        with SessionLocal() as db:
            notifications.collect_due(db, now)
            self.assertFalse(any(a["unread"] for a in self.state()["alerts"]))
            db.get(Medicine, 3).stock = 4
            db.commit()
            notifications.collect_due(db, now + 125)
            notifications.collect_due(db, now + 150)
        alerts = self.state()["alerts"]
        self.assertEqual(len(alerts), 2)
        self.assertTrue(all(a["fired_at"] == now + 125 for a in alerts))
        self.assertEqual(
            next(a for a in alerts if a["kind"] == "refill")["next_due"],
            now + 120 + 7 * 86400,
        )
        self.client.post("/api/shop/seen")
        self.assertFalse(any(a["unread"] for a in self.state()["alerts"]))
        for a in alerts:
            self.client.delete(url + "/" + str(a["id"]))
        self.assertEqual(self.state()["alerts"], [])

    def test_push_delivery(self):
        with patch.object(settings, "VAPID_PRIVATE_KEY", "dummy"), patch.object(
            settings, "VAPID_PUBLIC_KEY", "public"
        ), patch.object(settings, "VAPID_SUBJECT", "mailto:test@example.org"):
            sub = dict(
                endpoint="https://example.org/invalid",
                keys=dict(auth="A" * 22, p256dh="B" * 87),
            )
            self.assertEqual(
                self.client.put("/api/shop/device", json=sub).status_code, 422
            )
            sub["endpoint"] = "https://fcm.googleapis.com/fcm/send/test"
            self.assertEqual(
                self.client.put("/api/shop/device", json=sub).status_code, 200
            )
            with SessionLocal() as db:
                db.add(
                    Alert(
                        owner=self.owner,
                        medicine_id=7,
                        kind="refill",
                        interval_days=0,
                        next_due=1,
                    )
                )
                db.commit()
            with patch.object(notifications, "deliver") as send:
                notifications.tick()
                notifications.tick()
                send.assert_called_once_with(sub)
            self.client.delete("/api/shop/device")
            self.assertFalse(self.state()["subscribed"])

    def test_prescription_flow(self):
        photo = BytesIO()
        Image.new("RGB", (40, 40)).save(photo, "PNG")
        lines = [dict(medicine="Sample", strength="", quantity="", unclear=True)]
        url = "/api/shop/prescriptions"
        files = {"photo": ("test.png", photo.getvalue(), "image/png")}
        self.assertEqual(
            self.client.post(url, data={"consent": True}, files=files).status_code, 503
        )
        with patch.object(settings, "GEMINI_API_KEY", "offline"), patch.object(
            settings, "PRESCRIPTION_UPLOADS", True
        ), patch.object(prescriptions, "recognize", return_value=lines) as read:
            self.assertEqual(
                self.client.post(url, data={"consent": False}, files=files).status_code,
                400,
            )
            self.assertEqual(
                self.client.post(
                    url, data={"consent": True}, files={"photo": ("bad.png", b"bad")}
                ).status_code,
                422,
            )
            rid = self.client.post(url, data={"consent": True}, files=files).json()[
                "id"
            ]
            read.assert_called_once()
        self.assertEqual(self.state()["reviews"][0]["status"], "pending")
        self.assertFalse(self.state()["cart"]["lines"])
        staff = "/api/admin/prescriptions"
        path = f"{staff}/{rid}"
        self.assertEqual(self.client.get(path + "/photo").status_code, 401)
        self.client.post(
            "/api/admin/login", json=dict(username="review", password="offline-test")
        )
        self.assertEqual(self.client.get(staff).json()[0]["lines"], lines)
        self.assertEqual(
            self.client.get(path + "/photo").headers["content-type"], "image/jpeg"
        )
        self.assertEqual(
            self.client.put(
                path,
                json={
                    "status": "verified",
                    "lines": [
                        dict(
                            medicine="Test1",
                            strength="1 mg",
                            quantity="2",
                            unclear=False,
                        )
                    ],
                },
            ).status_code,
            200,
        )
        self.assertEqual(self.client.get(path + "/photo").status_code, 404)
        self.assertEqual(self.state()["reviews"][0]["status"], "verified")
        with SessionLocal() as db:
            self.assertIsNone(db.get(Prescription, rid).image)
            notifications.collect_due(db, int(time.time()) + 8 * 86400)
        self.assertEqual(self.client.get("/api/shop").status_code, 401)
        self.client.post("/api/account/login", json=self.credentials)
        self.assertFalse(self.state()["reviews"])

    def test_language_routing(self):
        with patch(
            "services.conversation.conversation_service.chat", return_value="નમસ્તે"
        ) as chat:
            data = dict(session_id="tester", message="નમસ્તે", language="gu")
            self.assertEqual(
                self.client.post("/chat", json=data).json()["response"], "નમસ્તે"
            )
            chat.assert_called_with(
                session_id=self.owner, message="નમસ્તે", language="gu"
            )
            with self.client.websocket_connect("/ws") as ws:
                ws.send_json(data)
                self.assertEqual(ws.receive_json()["response"], "નમસ્તે")
            self.assertEqual(
                self.client.post("/chat", json={**data, "language": "bad"}).status_code,
                422,
            )
        self.assertIn(
            "Gujarati",
            instructions({"messages": []}, {"configurable": {"language": "gu"}})[
                0
            ].content,
        )

        async def speech():
            for lang, code in [
                ("auto", "multi"),
                ("gu", "gu"),
                ("hi", "hi"),
                ("mr", "mr"),
                ("hinglish", "multi"),
                ("en", "en"),
            ]:
                with patch(
                    "providers.deepgram.websockets.connect", new_callable=AsyncMock
                ) as connect:
                    dg = DeepgramClient()
                    await dg.connect(language=lang)
                    self.assertIn("language=" + code, connect.call_args.args[0])
                    await dg.close()

        asyncio.run(speech())
        with patch.object(
            tts.client.text_to_speech, "convert", return_value=[b"voice"]
        ) as convert:
            self.assertEqual(tts.text_to_speech("નમસ્તે", language="gu"), b"voice")
            self.assertEqual(convert.call_args.kwargs["model_id"], "eleven_v3")

    def test_chat_agent_to_cart(self):
        from langchain_google_genai import ChatGoogleGenerativeAI
        from langchain_core.messages import AIMessage
        from langchain_core.outputs import ChatGeneration, ChatResult
        from services.agent import web_agent as agent

        def generate(messages, **kwargs):
            self.assertIn("Gujarati", messages[0].content)
            if messages[-1].type == "tool":
                return ChatResult(
                    generations=[ChatGeneration(message=AIMessage(content="Added."))]
                )
            call = dict(
                name="shopping_cart",
                args={"items": [{"medicine_id": 4, "quantity": 1}]},
                id="add",
            )
            return ChatResult(
                generations=[
                    ChatGeneration(message=AIMessage(content="", tool_calls=[call]))
                ]
            )

        with patch.object(ChatGoogleGenerativeAI, "_generate", side_effect=generate):
            result = agent.invoke(
                {"messages": [("user", "Add Test4")]},
                config={
                    "configurable": {"thread_id": self.owner, "language": "gu"},
                    "recursion_limit": 8,
                },
            )
            answer = result["messages"][-1].content
            self.assertIn("Test4", answer)
            self.assertIn("Confirm reservation", answer)
            self.assertIn("કાર્ટ", answer)
        self.assertEqual(self.state()["cart"]["lines"][0]["id"], 4)

    def test_gujarati_cart_claim_requires_saved_items(self):
        from langchain_google_genai import ChatGoogleGenerativeAI
        from langchain_core.messages import AIMessage
        from langchain_core.outputs import ChatGeneration, ChatResult

        claim = "મેં Zydus ના Paracetamol ને તમારા કાર્ટમાં ઉમેરી દીધું છે. ચુકવણી પૂર્ણ કરો."
        result = ChatResult(
            generations=[ChatGeneration(message=AIMessage(content=claim))]
        )
        data = {"language": "gu", "session_id": "tester", "message": "Zydus"}
        with patch.object(settings, "GEMINI_API_KEY", "mock"), patch.object(
            ChatGoogleGenerativeAI, "_generate", return_value=result
        ):
            answer = self.client.post("/chat", json=data).json()["response"]
        self.assertIn("ખાલી", answer)
        self.assertNotIn("ચુકવણી", answer)
        self.assertFalse(self.state()["cart"]["lines"])
        data["message"] = "shu order thai gyo"
        self.assertIn("રસીદ", self.client.post("/chat", json=data).json()["response"])
        self.add(2, 3)
        status = self.client.post("/chat", json=data).json()["response"]
        self.assertIn("Test2", status)
        self.assertIn("× 3", status)
        self.assertIn("Confirm reservation", status)
        self.assertNotIn("ચુકવણી", status)

    def test_empty_model_reply_after_catalog_search(self):
        from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
        from services.cart_replies import verify_web_reply

        with SessionLocal() as db:
            db.get(Medicine, 6).manufacturer = "OtherCo"
            db.commit()
        state = {
            "messages": [
                HumanMessage(content="Which manufacturers?"),
                ToolMessage(
                    name="search_medicine",
                    tool_call_id="search",
                    content=(
                        "Catalog ID: 5, Brand Name: Test5\nCatalog ID: 6, Brand Name: Test6"
                    ),
                ),
                AIMessage(id="blank", content=""),
            ]
        }
        config = {"configurable": {"thread_id": self.owner, "language": "gu"}}
        replacement = verify_web_reply(state, config)["messages"][0]
        self.assertEqual(replacement.id, "blank")
        self.assertIn("કંપની", replacement.content)
        self.assertIn("OtherCo", replacement.content)
        self.assertIn("TestCo", replacement.content)
        self.assertFalse(self.state()["cart"]["lines"])

    def test_manufacturer_followup_without_model(self):
        from tools.medicine_tools import search_medicine

        with SessionLocal() as db:
            for maker in ("TestCo", "MakerB"):
                db.add(
                    Medicine(
                        name="SampleTab",
                        strength="500 mg",
                        stock=12,
                        generic_name="SampleDrug",
                        manufacturer=maker,
                        price=10,
                    )
                )
            db.commit()
        for term in ("SampleTab 500 mg", "SampleTab 500mg MakerB"):
            self.assertIn("MakerB", search_medicine.invoke({"medicine_name": term}))
        self.assertNotIn(
            "MakerB", search_medicine.invoke({"medicine_name": "SampleTab 50 mg"})
        )

        def say(message):
            return self.client.post(
                "/chat",
                json={"session_id": "tester", "message": message, "language": "gu"},
            ).json()["response"]

        ask = "મારે SampleTab 500 mg નું 1 યુનિટ કાર્ટમાં ઉમેરવું છે."
        question = say(ask)
        self.assertIn("કંપની", question)
        self.assertIn("MakerB", question)
        self.assertFalse(self.state()["cart"]["lines"])
        response = say("MakerB")
        self.assertIn("Confirm reservation", response)
        self.assertIn("MakerB", response)
        line = self.state()["cart"]["lines"][0]
        self.assertEqual((line["manufacturer"], line["quantity"]), ("MakerB", 1))
        self.assertIn("MakerB", say("shu order thai gyo"))
        say(ask)
        self.add(2, 1)
        self.assertIn("બદલાયું નથી", say("TestCo"))
        self.assertEqual(len(self.state()["cart"]["lines"]), 2)

    def test_voice_socket(self):
        class Speech:
            def __init__(self):
                self.data = asyncio.Queue()

            async def connect(self, language):
                assert language == "mr"

            async def send_audio(self, audio):
                await self.data.put(
                    {
                        "channel": {"alternatives": [{"transcript": "नमस्कार"}]},
                        "is_final": True,
                        "speech_final": True,
                    }
                )

            async def get_message(self):
                return await self.data.get()

            async def close(self):
                pass

        with patch("app.audio_ws.DeepgramClient", Speech), patch(
            "services.conversation.conversation_service.chat", return_value="नमस्कार"
        ) as chat, patch.object(tts, "text_to_speech", return_value=b"mp3") as synth:
            with self.client.websocket_connect(
                "/ws/audio?session_id=tester&language=mr"
            ) as voice:
                voice.send_bytes(b"audio")
                self.assertEqual(voice.receive_json()["transcript"], "नमस्कार")
                self.assertEqual(voice.receive_bytes(), b"mp3")
                chat.assert_called_once_with(
                    session_id=self.owner, message="नमस्कार", language="mr"
                )
                synth.assert_called_once_with("नमस्कार", language="mr")
        self.assertEqual(self.client.post("/twilio/inbound", data={}).status_code, 503)
        with patch("app.twilio_ws.authorized", return_value=True):
            xml = self.client.post(
                "/twilio/inbound", data={"From": "+919123456789"}
            ).text
        self.assertIn('<Parameter name="caller_phone" value="9123456789"', xml)
        self.assertIn('wss://testserver/ws/twilio"', xml)

    def test_signed_phone_webhook(self):
        from twilio.request_validator import RequestValidator

        form = {"From": "+919876543210", "CallSid": "synthetic"}
        url = "http://testserver/twilio/inbound"
        signature = RequestValidator("local-test").compute_signature(url, form)
        with patch.dict(os.environ, TWILIO_AUTH_TOKEN="local-test"):
            self.assertEqual(self.client.post(url, data=form).status_code, 403)
            self.assertEqual(
                self.client.post(
                    url, data=form, headers={"X-Twilio-Signature": signature}
                ).status_code,
                200,
            )

    def test_admin_and_customer_flows(self):
        import runpy

        for script in [
            "test_admin_all.py",
            "test_admin_customer.py",
            "test_reserve_manufacturer.py",
        ]:
            tests = runpy.run_path(str(root / "tests" / script))
            for name, fn in tests.items():
                if name.startswith("test_") and callable(fn):
                    fn()

    def test_phone_checkout(self):
        from services.phone_cart import PhoneBasket
        from database.models import Customer
        from tools.order_tools import reserve_medicine

        basket = PhoneBasket()
        phone = "9000000001"
        with SessionLocal() as db:
            db.add(Customer(name="Caller", phone=phone))
            db.commit()
        config = {"configurable": {"thread_id": basket.owner}}
        result = reserve_medicine.invoke(
            {"phone": phone, "medicine_name": "Test4", "quantity": 1}, config=config
        )
        self.assertIn("shopping_cart", result)
        shopping_cart.invoke(
            {
                "items": [
                    {"medicine_id": 4, "quantity": 2},
                    {"medicine_id": 5, "quantity": 1},
                ]
            },
            config=config,
        )
        self.assertIn("Test4", basket.review(phone))
        self.assertIn("No new", basket.confirm())
        basket.review(phone)
        basket.played(basket.marker)
        shopping_cart.invoke(
            {"items": [{"medicine_id": 4, "quantity": 1}]}, config=config
        )
        self.assertIn("No new", basket.confirm())
        basket.review(phone)
        basket.played(basket.marker)
        self.assertIn("Reserved.", basket.confirm())
        self.assertIn("No new", basket.confirm())
        with SessionLocal() as db:
            self.assertEqual(db.get(Medicine, 4).stock, 9)
            self.assertEqual(db.get(Medicine, 5).stock, 9)
        basket.close()

    def test_phone_socket(self):
        from database.models import Customer
        from services.phone_cart import PhoneBasket

        basket = PhoneBasket()
        with SessionLocal() as db:
            db.add(Customer(name="Test", phone="9000000002"))
            db.commit()
        shopping_cart.invoke(
            {"items": [{"medicine_id": 6, "quantity": 1}]},
            config={"configurable": {"thread_id": basket.owner}},
        )

        class Deepgram:
            async def connect(self, **kwargs):
                assert kwargs["language"] == "auto"

            async def close(self):
                pass

            async def get_message(self):
                await asyncio.sleep(60)

        with patch("app.twilio_ws.authorized", return_value=True), patch(
            "app.twilio_ws.PhoneBasket", return_value=basket
        ), patch("app.twilio_ws.DeepgramClient", Deepgram), patch(
            "services.conversation.conversation_service.chat", return_value="Welcome"
        ), patch.object(
            tts, "text_to_speech", return_value=b"audio"
        ) as speech:
            with self.client.websocket_connect("/ws/twilio") as ws:
                ws.send_json(
                    {
                        "event": "start",
                        "streamSid": "s",
                        "start": {
                            "callSid": "c",
                            "customParameters": {"caller_phone": "9000000002"},
                        },
                    }
                )
                self.assertEqual(ws.receive_json()["event"], "media")
                ws.send_json({"event": "dtmf", "dtmf": {"digit": "2"}})
                self.assertEqual(ws.receive_json()["event"], "clear")
                self.assertEqual(ws.receive_json()["event"], "media")
                mark = ws.receive_json()
                self.assertEqual(mark["event"], "mark")
                ws.send_json(mark)
                ws.send_json({"event": "dtmf", "dtmf": {"digit": "1"}})
                self.assertEqual(ws.receive_json()["event"], "clear")
                self.assertEqual(ws.receive_json()["event"], "media")
                self.assertIn("Reserved.", speech.call_args.kwargs["text"])
                ws.send_json({"event": "stop"})

    def test_webpush_request(self):
        import base64
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
        from requests import Response

        def encode(value):
            return base64.urlsafe_b64encode(value).decode().rstrip("=")

        key = ec.generate_private_key(ec.SECP256R1())
        public = encode(
            key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
        )
        private = encode(key.private_numbers().private_value.to_bytes(32, "big"))
        response = Response()
        response.status_code = 201
        response._content = b""
        sub = dict(
            endpoint="https://fcm.googleapis.com/fcm/send/example",
            keys=dict(auth=encode(os.urandom(16)), p256dh=public),
        )
        with patch.object(settings, "VAPID_PRIVATE_KEY", private), patch.object(
            settings, "VAPID_SUBJECT", "mailto:test@example.org"
        ), patch("requests.Session.post", return_value=response) as post:
            notifications.deliver(sub)
            self.assertFalse(post.call_args.kwargs["allow_redirects"])
            self.assertEqual(post.call_args.args[0], sub["endpoint"])

    def staff(self):
        staff = TestClient(app)
        self.assertEqual(
            staff.post(
                "/api/admin/login",
                json={"username": "review", "password": "offline-test"},
            ).status_code,
            200,
        )
        return staff

    def test_sessions_and_order_ownership(self):
        other = TestClient(app)
        self.assertEqual(
            other.post("/chat", json={"message": "hello"}).status_code, 401
        )
        self.assertEqual(
            other.post("/api/account/register", json=self.credentials).status_code, 409
        )
        self.assertEqual(
            other.post(
                "/api/account/login",
                json={**self.credentials, "password": "incorrect111"},
            ).status_code,
            401,
        )
        self.assertEqual(
            other.post(
                "/api/account/register",
                json={**self.credentials, "username": "different"},
            ).status_code,
            200,
        )
        self.assertEqual(other.get("/api/admin/data").status_code, 401)
        cart = self.add(1, 1).json()
        oid = self.client.post(
            "/api/shop/checkout",
            json={
                "name": "Test",
                "phone": "9999999999",
                "version": cart["version"],
                "prices": {"1": 125},
                "confirmed": True,
            },
        ).json()["orders"][0]
        self.assertEqual(other.get("/api/account/orders").json(), [])
        path = f"/api/account/orders/{oid}/cancel"
        self.assertEqual(other.post(path).status_code, 404)
        self.assertEqual(
            self.client.post(
                path, headers={"Origin": "https://other.invalid"}
            ).status_code,
            403,
        )
        self.assertEqual(self.client.get("/api/account/orders").json()[0]["id"], oid)
        token = self.client.cookies["customer_token"]
        self.client.post("/api/account/logout")
        self.client.cookies.set("customer_token", token)
        self.assertEqual(self.client.post(path).status_code, 401)
        self.client.cookies.clear()
        self.client.post("/api/account/login", json=self.credentials)
        self.assertEqual(self.client.post(path).status_code, 200)
        self.assertEqual(self.client.post(path).status_code, 409)
        staff = self.staff()
        token = staff.cookies["admin_token"]
        staff.post("/api/admin/logout")
        staff.cookies.set("admin_token", token)
        self.assertEqual(staff.get("/api/admin/analytics").status_code, 401)

    def test_upload_and_section_ranking(self):
        from tools.rag_tools import get_drug_knowledge, search_drug_by_indication
        from services.knowledge import ranked

        path = "/api/admin/knowledge"
        self.assertEqual(self.client.get(path).status_code, 401)
        staff = self.staff()
        data = dict(name="SampleZ", source="Review 12", reviewed=True)
        content = b"# Overview\nFictional test product.\n## Uses\nbluewidget\nSIDE EFFECTS\norangewidget"

        def publish(text, **params):
            return staff.post(
                path, data={**data, **params}, files={"document": ("sample.md", text)}
            )

        self.assertEqual(publish(content, reviewed=False).status_code, 422)
        self.assertEqual(publish(b"\x00x").status_code, 422)
        self.assertEqual(publish(content).status_code, 200)
        self.assertEqual(publish(content).status_code, 409)
        self.assertIn(
            "Review 12", get_drug_knowledge.invoke({"medicine_name": "SampleZ"})
        )
        result = search_drug_by_indication.invoke({"symptom_or_use": "bluewidget"})
        self.assertIn("SampleZ", result)
        self.assertNotIn("orangewidget", result)
        self.assertFalse(ranked("orangewidget"))
        self.assertIn(
            "Bundled factsheet",
            get_drug_knowledge.invoke({"medicine_name": "Dolo 650"}),
        )
        with patch(
            "services.knowledge.embed",
            side_effect=lambda texts: [[1.0] + [0.0] * 3071 for _ in texts],
        ):
            self.assertTrue(publish(content, replace=True).json()["semantic"])
            self.assertEqual(ranked("bluewidget")[0]["medicine"], "SampleZ")
        self.assertEqual(staff.delete(path + "/samplez").status_code, 200)
        self.assertFalse(ranked("bluewidget"))

    def test_staff_inbox(self):
        staff = self.staff()
        other = TestClient(app)
        other.post(
            "/api/account/register",
            json={**self.credentials, "username": "otherstafftest"},
        )
        url = "/api/support"
        tid = self.client.post(url, json={"text": "test question"}).json()["id"]
        self.assertIsNone(other.get(url).json())
        self.assertEqual(other.post(f"{url}/{tid}/close").status_code, 404)
        path = f"/api/admin/support/{tid}"
        self.assertEqual(self.client.post(path + "/accept").status_code, 401)
        self.assertEqual(
            staff.post(path + "/reply", json={"text": "Hello"}).status_code, 409
        )
        self.assertEqual(staff.post(path + "/accept").status_code, 200)
        staff.post(path + "/reply", json={"text": "Hello"})
        self.assertTrue(self.client.get(url).json()["messages"][-1]["staff"])
        self.assertEqual(self.client.get(url).json()["messages"][-1]["text"], "Hello")
        self.assertEqual(self.client.post(f"{url}/{tid}/close").status_code, 200)
        self.assertEqual(staff.get("/api/admin/support").json(), [])

    def test_forecast_and_metrics(self):
        from services.analytics import project
        from database.models import Customer, OrderStatus

        self.assertEqual(project([10, 0, 0, 0], 1)["shortage"], 3)
        self.assertIsNone(project([0] * 4, 0)["forecast"])
        with SessionLocal() as db:
            customer = Customer(name="Review", phone="9876543001")
            db.add(customer)
            db.flush()
            for status in (
                OrderStatus.COLLECTED,
                OrderStatus.CANCELLED,
                OrderStatus.RESERVED,
            ):
                db.add(
                    Order(
                        customer_id=customer.id,
                        medicine_id=7,
                        quantity=20,
                        status=status,
                    )
                )
            db.commit()
        result = self.staff().get("/api/admin/analytics").json()
        item = next(f for f in result["forecasts"] if f["id"] == 7)
        self.assertEqual(item["weekly"], [20, 0, 0, 0])
        self.assertEqual(item["forecast"], 8)
        self.assertEqual(len(result["trend"]), 28)

    def test_stream_memory_and_routing(self):
        import json
        from services.agent import context, web_agent
        from services.conversation import classify
        from langchain_google_genai import ChatGoogleGenerativeAI
        from langchain_core.messages import AIMessageChunk, HumanMessage
        from langchain_core.outputs import ChatGenerationChunk

        self.assertEqual(
            len(context([HumanMessage(content="hello") for _ in range(20)])), 8
        )
        self.assertEqual(classify("stock of product", "en")[0], "fast")
        self.assertEqual(classify("add to my cart", "en")[0], "transaction")

        def ask(q):
            res = self.client.post("/chat/stream", json={"message": q})
            return [json.loads(line) for line in res.text.splitlines()]

        self.assertIn("Sunday", ask("What are your opening hours?")[-1]["response"])

        def generate(*args, **kwargs):
            for word in ("Hello", " there"):
                yield ChatGenerationChunk(
                    message=AIMessageChunk(
                        content=word,
                        response_metadata=(
                            {"finish_reason": "STOP"} if word == " there" else {}
                        ),
                    )
                )

        with patch.object(settings, "GEMINI_API_KEY", "fake"), patch.object(
            ChatGoogleGenerativeAI, "_stream", side_effect=generate
        ):
            events = ask("Hello")
            self.assertEqual(
                [m["delta"] for m in events if "delta" in m], ["Hello", " there"]
            )
            self.assertEqual(events[-1]["response"], "Hello there")
            self.assertFalse(any("delta" in m for m in ask("add to my cart")))
        config = {"configurable": {"thread_id": self.owner}}
        self.assertTrue(web_agent.get_state(config).values["messages"])
        staff = self.staff()
        self.assertEqual(staff.get("/api/admin/data").json()["chats"][self.owner], [])
        self.assertTrue(staff.get("/api/admin/chats/" + self.owner).json())
        self.assertEqual(self.client.delete("/api/account/memory").status_code, 200)
        self.assertFalse(web_agent.get_state(config).values.get("messages"))

    def test_prescription_corrections(self):
        from services.prescriptions import review_hints

        lines = [dict(medicine="Test1", strength="1 mg", quantity="", unclear=True)] * 2
        with SessionLocal() as db:
            result = review_hints(lines, db)
            self.assertIn("Possible duplicate", result[1]["warnings"])
            self.assertTrue(result[0]["variants"])
            rec = Prescription(
                owner=self.owner, created=int(time.time()), image=b"test", lines=lines
            )
            db.add(rec)
            db.commit()
            url = f"/api/admin/prescriptions/{rec.id}"
        self.assertEqual(
            self.staff()
            .put(url, json={"status": "verified", "lines": lines})
            .status_code,
            422,
        )
        self.assertEqual(
            self.staff()
            .put(url, json={"status": "rejected", "note": "Please resubmit"})
            .status_code,
            200,
        )

    def use_verify(self):
        """Exercise the real Verify SDK, replacing only its HTTP transport."""
        import json
        from twilio.http.response import Response

        self.enterContext(
            patch.multiple(
                settings,
                TWILIO_ACCOUNT_SID="AC" + "1" * 32,
                TWILIO_AUTH_TOKEN="test",
                TWILIO_VERIFY_SERVICE_SID="VA" + "3" * 32,
            )
        )
        self.sent = []
        sid = "VE" + "2" * 32

        def transport(method, url, **kwargs):
            data = kwargs["data"]
            status = "pending"
            if url.endswith("/Verifications"):
                self.sent.append(data["To"])
                if data["Channel"] != "sms":
                    raise ValueError("Expected SMS")
            elif url.endswith("/VerificationCheck") and data["VerificationSid"] == sid:
                if data["Code"] == "012345":
                    status = "approved"
            else:
                raise ValueError("Unexpected Verify request")
            return Response(
                201,
                json.dumps(
                    dict(sid=sid, status=status, to=self.sent[-1], channel="sms")
                ),
            )

        return self.enterContext(
            patch(
                "twilio.http.http_client.TwilioHttpClient.request",
                side_effect=transport,
            )
        )

    def test_otp_signup_session_and_checkout(self):
        from database.models import Account, VerifiedMobile

        self.use_verify()
        client = TestClient(app)
        create = "/api/account/register"
        verify = "/api/account/otp/verify"
        credentials = dict(self.credentials, username="mobilecustomer")
        self.assertEqual(
            client.post(create, json=credentials).json(), {"step": "phone"}
        )
        self.assertEqual(
            client.post(create, json=dict(credentials, phone="1234567890")).status_code,
            422,
        )
        pending = client.post(create, json=dict(credentials, phone="+91 98765 01234"))
        self.assertEqual(pending.json()["step"], "otp")
        self.assertIn("HttpOnly", pending.headers["set-cookie"])
        self.assertNotIn("9876501234", pending.text)
        self.assertEqual(self.sent, ["+919876501234"])
        self.assertNotIn("customer_token", client.cookies)
        key = client.cookies["mobile_challenge"]
        with SessionLocal() as db:
            self.assertIsNone(
                db.query(Account).filter_by(username="mobilecustomer").first()
            )
        code = {"code": "012345"}
        self.assertEqual(TestClient(app).post(verify, json=code).status_code, 410)
        self.assertEqual(client.post(verify, json={"code": "111111"}).status_code, 400)
        self.assertEqual(client.get("/api/shop").status_code, 401)
        self.assertEqual(client.post(verify, json=code).status_code, 200)
        self.assertNotIn("mobile_challenge", client.cookies)
        other = TestClient(app)
        other.cookies.set("mobile_challenge", key)
        self.assertEqual(other.post(verify, json=code).status_code, 410)
        self.assertEqual(
            other.post(
                create,
                json=dict(credentials, username="anothercustomer", phone="9876501234"),
            ).status_code,
            409,
        )
        with SessionLocal() as db:
            account = db.query(Account).filter_by(username="mobilecustomer").one()
            self.assertEqual(db.get(VerifiedMobile, account.owner).phone, "9876501234")
        self.assertEqual(
            client.get("/api/shop").json()["verified_mobile"], "+91 ••••••1234"
        )
        with SessionLocal() as db:
            item = Medicine(
                name="OTP Sample",
                generic_name="Sample",
                manufacturer="TestCo",
                price=5.25,
                strength="1 mg",
                stock=1,
            )
            db.add(item)
            db.commit()
        cart = client.put(f"/api/shop/cart/{item.id}", json={"quantity": 1}).json()
        order = dict(
            name="Test",
            prices={str(item.id): 525},
            confirmed=True,
            version=cart["version"],
        )
        url = "/api/shop/checkout"
        self.assertEqual(
            client.post(url, json=dict(order, phone="9123456789")).status_code, 403
        )
        self.assertEqual(client.post(url, json=order).status_code, 200)

    def test_otp_incomplete_setup_keeps_password_access(self):
        with patch.object(settings, "TWILIO_VERIFY_SERVICE_SID", "VA" + "1" * 32):
            c = TestClient(app)
            self.assertFalse(c.get("/api/account").json()["otp_enabled"])
            self.assertEqual(
                c.post("/api/account/login", json=self.credentials).status_code, 200
            )
            self.assertEqual(c.get("/api/shop").status_code, 200)

    def test_otp_existing_account_and_no_downgrade(self):
        self.use_verify()
        login = "/api/account/login"
        verify = "/api/account/otp/verify"
        self.assertEqual(self.client.get("/api/shop").status_code, 401)
        c = TestClient(app)
        self.assertEqual(c.post(login, json=self.credentials).json(), {"step": "phone"})
        payload = dict(self.credentials, phone="9123400001")
        self.assertEqual(
            c.post(login, json=dict(payload, password="wrong password")).status_code,
            401,
        )
        self.assertFalse(self.sent)
        self.assertEqual(c.post(login, json=payload).json()["step"], "otp")
        self.assertEqual(c.post(verify, json={"code": "012345"}).status_code, 200)
        self.assertEqual(self.client.get("/api/shop").status_code, 401)
        self.assertEqual(
            c.get("/api/account").json()["username"], self.credentials["username"]
        )
        rogue = dict(payload, phone="9123400002")
        self.assertEqual(self.client.post(login, json=rogue).json()["step"], "otp")
        self.assertEqual(self.sent, ["+919123400001"] * 2)
        self.assertEqual(self.client.get("/api/shop").status_code, 401)
        self.assertEqual(
            self.client.post(verify, json={"code": "012345"}).status_code, 200
        )
        with patch.object(settings, "TWILIO_VERIFY_SERVICE_SID", ""):
            self.assertEqual(
                TestClient(app).post(login, json=self.credentials).status_code, 503
            )

    def test_otp_resend_and_attempt_limit(self):
        from database.models import MobileChallenge

        sdk = self.use_verify()
        c = TestClient(app)
        phone = "9234500003"
        start = c.post("/api/account/login", json=dict(self.credentials, phone=phone))
        self.assertEqual(start.json()["step"], "otp")
        resend = "/api/account/otp/resend"
        verify = "/api/account/otp/verify"
        self.assertEqual(c.post(resend, json={}).status_code, 429)
        self.assertEqual(c.post(verify, json={"code": "999999"}).status_code, 400)
        with SessionLocal() as db:
            row = db.query(MobileChallenge).filter_by(phone=phone).one()
            expiry = row.expires
            row.resend_at = 0
            db.commit()
        self.assertEqual(c.post(resend, json={}).status_code, 200)
        self.assertEqual(len(self.sent), 2)
        with SessionLocal() as db:
            self.assertEqual(db.get(MobileChallenge, row.digest).expires, expiry)
        for expected in (400, 400, 400, 410):
            self.assertEqual(
                c.post(verify, json={"code": "999999"}).status_code, expected
            )
        count = sdk.call_count
        self.assertEqual(c.post(verify, json={"code": "012345"}).status_code, 410)
        self.assertEqual(sdk.call_count, count)
        self.assertNotIn("customer_token", c.cookies)

    def test_otp_expiration_and_outage(self):
        from database.models import MobileChallenge

        sdk = self.use_verify()
        c = TestClient(app)
        phone = "9234500004"
        payload = dict(self.credentials, phone=phone)
        self.assertEqual(c.post("/api/account/login", json=payload).status_code, 200)
        with SessionLocal() as db:
            db.query(MobileChallenge).filter_by(phone=phone).update({"expires": 0})
            db.commit()
        self.assertEqual(
            c.post("/api/account/otp/verify", json={"code": "012345"}).status_code, 410
        )
        self.assertEqual(sdk.call_count, 1)
        sdk.side_effect = RuntimeError("sensitive provider error")
        error = c.post("/api/account/login", json=dict(payload, phone="9234500005"))
        self.assertEqual(error.status_code, 503)
        self.assertNotIn("sensitive", error.text)
        self.assertNotIn("customer_token", c.cookies)


unittest.main(verbosity=2)
