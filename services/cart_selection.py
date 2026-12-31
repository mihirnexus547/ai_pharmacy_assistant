"""Resolve explicit, single-product requests across the manufacturer question."""

import re
import time

from fastapi import HTTPException
from langchain_core.messages import AIMessage, HumanMessage

from sqlalchemy import func

from database.database import SessionLocal
from database.models import Medicine
from services.cart_replies import cart_reply, reply_language
from services.shopping import save_cart, snapshot

_ADD = re.compile(r"\b(?:add|reserve|book)\b|ઉમેર|ડાલો|डालो|जोड़|जोडा|ટોપલીમાં મૂકો", re.I)
_SKIP = re.compile(r"\b(?:no|not|don't|without|remove|instead|and|or|how|why|if|can i)\b|[?,+&]|નથી|નહીં|નહિ|અને|અથવા|नहीं|नका|और|आणि", re.I)
_STRENGTH = re.compile(r"(?<!\w)(\d+(?:\.\d+)?)\s*(mcg|mg|ml|g)\b", re.I)
_QUESTION = {
    "gu": "કઈ કંપનીની દવા પસંદ કરશો?",
    "hi": "किस कंपनी की दवा चाहिए?",
    "mr": "कोणत्या कंपनीचे औषध हवे आहे?",
    "hinglish": "Kaunsi company chahiye?",
    "en": "Which manufacturer would you prefer?",
}


def choices(db, message):
    """Only offer a choice when name, strength and quantity are unambiguous."""
    if not _ADD.search(message) or _SKIP.search(message):
        return None
    text = message.casefold()
    products = db.query(Medicine).filter(Medicine.stock > 0).all()
    names = {m.name.casefold() for m in products if re.search(
        r"(?<!\w)" + re.escape(m.name.casefold()) + r"(?!\w)", text
    )}
    if len(names) != 1:
        return None
    name = names.pop()
    rest = text.replace(name, " ")
    strengths = [n + unit for n, unit in _STRENGTH.findall(rest)]
    numbers = re.findall(r"(?<![\w.])\d+(?!\w|\.\d)", _STRENGTH.sub(" ", rest))
    if len(strengths) > 1 or len(numbers) != 1 or not 1 <= int(numbers[0]) <= 9999:
        return None
    matches = [m for m in products if m.name.casefold() == name and (
        not strengths or m.strength.casefold().replace(" ", "") == strengths[0]
    )]
    if len({m.strength for m in matches}) != 1:
        return None
    makers = sorted({m.manufacturer for m in matches})
    if len(makers) < 2 or any(m.casefold() in text for m in makers):
        return None
    return dict(name=matches[0].name, strength=matches[0].strength,
                quantity=int(numbers[0]), makers=makers, expires=time.time()+600)


def select_manufacturer(graph, owner, language, message):
    """Only a direct reply naming one offered manufacturer can update the cart."""
    config = {"configurable": {"thread_id": owner}}
    lang = reply_language(language, message)
    extra = {}
    with SessionLocal() as db:
        choice = choices(db, message)
        if choice:
            choice["version"] = snapshot(db, owner)["version"]
            choice["language"] = lang
            extra["cart_choice"] = choice
            answer = (f"{choice['name']} {choice['strength']} × {choice['quantity']}. "
                      f"{_QUESTION.get(lang, _QUESTION['en'])} {', '.join(choice['makers'])}")
        else:
            reply = message.strip().rstrip(".!।").casefold()
            if len(reply) > 100 or not db.query(Medicine.id).filter(
                func.lower(Medicine.manufacturer) == reply
            ).first():
                return None
            history = graph.get_state(config).values.get("messages", [])
            if not history or not isinstance(history[-1], AIMessage):
                return None
            pending = history[-1].additional_kwargs.get("cart_choice")
            if not pending or pending["expires"] < time.time():
                return None
            maker = next((m for m in pending["makers"] if
                          m.casefold() == reply), None)
            if not maker:
                return None
            if language == "auto":
                lang = pending["language"]
            variants = db.query(Medicine).filter_by(
                name=pending["name"], strength=pending["strength"], manufacturer=maker
            ).filter(Medicine.stock > 0).all()
            failed = len(variants) != 1 or snapshot(db, owner)["version"] != pending["version"]
            if not failed:
                try:
                    save_cart(db, owner, {variants[0].id: pending["quantity"]})
                except HTTPException:
                    db.rollback()
                    failed = True
            db.rollback()
            answer = cart_reply(owner, lang, message, failed=failed)
    graph.update_state(config, {"messages": [
        HumanMessage(content=message), AIMessage(content=answer, additional_kwargs=extra)
    ]}, as_node="post_model_hook")
    return answer
