"""Ground browser chat and voice confirmations in the current profile's saved data."""

import json
import re

from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableConfig

from database.database import SessionLocal
from database.models import Medicine
from services.shopping import last_receipt, snapshot

# Keep checkout actions out of free-form replies, including after a failed tool call.
_CLAIM = re.compile(
    r"payment|checkout|pay online|(?:have |has |successfully |^|been )added|is in your cart|cart (?:has been |is )?(?:updated|empty)|"
    r"(?:order|reservation).{0,35}(?:placed|confirmed|reserved|complete)|"
    r"reserved for you|order (?:id|number)|booked|कार्ट में.{0,30}(?:दिया|दी है|डाला)|कार्टमध्ये.{0,24}(?:केले|आहे)|भुगतान|पेमेंट|"
    r"પેમેન્ટ|ચુકવણી|ઉમેરી દીધ|કાર્ટમાં.{0,40}(?:છે[.।]|ઉમેરાઈ)|કાર્ટ ખાલી|ઓર્ડર.{0,35}(?:પુષ્ટિ|કન્ફર્મ|થઈ ગયો)|"
    r"ऑर्डर.{0,30}(?:हो गया|झाली|कन्फर्म)|cart mein.{0,30}diya|kar diya",
    re.I,
)
_STATUS = re.compile(
    r"(?:order|reservation|booking|ઓર્ડર|બુકિંગ|ऑर्डर|बुकिंग).{0,35}"
    r"(?:status|placed|confirmed|done|went through|go through|thai|thay|thyu|gyo|gayo|hua|gaya|"
    r"થ[ઈય]|ગય|પુષ્ટિ|સ્થિતિ|कन्फर्म|हुआ|गया|झाल|स्थिती|स्थिति)|"
    r"(?:did|was|is|has).{0,20}(?:place|confirm|reserve|book).{0,15}(?:order|reservation)|"
    r"where is my order|my last order|મારો છેલ્લો ઓર્ડર",
    re.I,
)

# Cart, empty, pending, failed change, previous checkout, no checkout.
_COPY = {
    "en": ("Your cart", "Your cart is empty. Choose a product in Medicines.", "These items aren’t reserved yet. Open Cart and select Confirm reservation.", "I couldn’t update the cart. Check the product and available quantity.", "Latest reservation on this profile", "No reservation receipt was found for this profile."),
    "gu": ("તમારું કાર્ટ", "તમારું કાર્ટ ખાલી છે. Medicines માંથી દવા પસંદ કરો.", "આ દવાઓ હજી બુક થઈ નથી. Cart ખોલીને Confirm reservation દબાવો.", "કાર્ટ બદલાયું નથી. દવા અને ઉપલબ્ધ જથ્થો તપાસો.", "આ પ્રોફાઇલનું છેલ્લું બુકિંગ", "આ પ્રોફાઇલ પર બુકિંગની કોઈ રસીદ મળી નથી."),
    "hi": ("आपका कार्ट", "आपका कार्ट खाली है। Medicines से दवा चुनें।", "इन दवाओं की बुकिंग अभी नहीं हुई है। Cart खोलकर Confirm reservation दबाएँ।", "कार्ट नहीं बदला। दवा और उपलब्ध मात्रा जाँचें।", "इस प्रोफ़ाइल की पिछली बुकिंग", "इस प्रोफ़ाइल पर बुकिंग की रसीद नहीं मिली।"),
    "mr": ("तुमची कार्ट", "तुमची कार्ट रिकामी आहे. Medicines मधून औषध निवडा.", "ही औषधे अजून आरक्षित केलेली नाहीत. Cart उघडून Confirm reservation दाबा.", "कार्ट बदलली नाही. औषध आणि उपलब्ध प्रमाण तपासा.", "या प्रोफाइलवरील शेवटचे आरक्षण", "या प्रोफाइलवर आरक्षणाची पावती सापडली नाही."),
    "hinglish": ("Aapka cart", "Cart khaali hai. Medicines se dawa chunein.", "Abhi booking baaki hai. Cart kholkar Confirm reservation dabayein.", "Cart update nahin hua. Dawa aur stock check karein.", "Is profile ki pichhli booking", "Is profile par booking ki receipt nahi mili."),
}


def status_question(message):
    return bool(_STATUS.search(message))


def reply_language(language, message):
    if language == "auto":
        if re.search(r"[\u0a80-\u0aff]|\b(?:shu|gyo|thayu|thai)\b", message, re.I):
            language = "gu"
        elif re.search(r"[\u0900-\u097f]", message):
            language = "mr" if re.search("झाल|आहे|माझ|करा", message) else "hi"
    return language


def empty_reply(language, search):
    """Recover a usable response when a provider returns only reasoning or no text."""
    prompts = {
        "gu": ("કઈ કંપનીની દવા પસંદ કરશો?", "જવાબ મળ્યો નથી. કૃપા કરીને ફરી પ્રયાસ કરો."),
        "hi": ("किस कंपनी की दवा चाहिए?", "जवाब नहीं मिला। कृपया फिर कोशिश करें।"),
        "mr": ("कोणत्या कंपनीचे औषध हवे आहे?", "उत्तर मिळाले नाही. कृपया पुन्हा प्रयत्न करा."),
        "hinglish": ("Kaunsi company chahiye?", "Jawab nahi mila. Dobara try karein."),
    }
    question, retry = prompts.get(language, ("Which manufacturer would you prefer?", "I couldn’t get a reply. Please try again."))
    if not search:
        return retry
    ids = re.findall(r"^Catalog ID: (\d+),", search.text, re.M)
    with SessionLocal() as db:
        products = db.query(Medicine).filter(Medicine.id.in_([int(i) for i in ids]), Medicine.stock > 0).all()
        makers = sorted({m.manufacturer for m in products})
        if len(makers) > 1:
            return f"{question} {', '.join(makers)}"
    return retry


def cart_reply(owner, language, message, *, failed=False, status=False):
    language = reply_language(language, message)
    title, empty, pending, error, previous, missing = _COPY.get(language, _COPY["en"])
    with SessionLocal() as db:
        cart = snapshot(db, owner)
        receipt = last_receipt(db, owner) if status else None
    parts = [error] if failed else []
    if cart["lines"]:
        labels = [
            f"{m['name']} {m['strength']} ({m['manufacturer']}) × {m['quantity']}"
            for m in cart["lines"][:5]
        ]
        if len(cart["lines"]) > 5:
            labels.append("…")
        parts.extend([f"{title} — {', '.join(labels)}. ₹{cart['total']/100:.2f}.", pending])
    elif not receipt:
        parts.append(empty)
    if receipt:
        orders = ", ".join(f"#{o['id']} {o['status']}" for o in receipt["orders"])
        parts.append(f"{previous} — {orders}.")
    elif status and not cart["lines"]:
        parts.append(missing)
    return " ".join(parts)


def verify_web_reply(state, config: RunnableConfig):
    """Replace the final model message before it enters chat history or speech."""
    messages = state["messages"]
    final = messages[-1]
    if not isinstance(final, AIMessage) or final.tool_calls:
        return {}
    tools = {}
    user_text = ""
    for msg in reversed(messages[:-1]):
        if msg.type == "human":
            user_text = msg.text
            break
        if msg.type == "tool":
            tools.setdefault(msg.name, msg)
    write = tools.get("shopping_cart")
    read = "view_cart" in tools
    options = config["configurable"]
    lang = reply_language(options.get("language", "auto"), user_text)
    if not write and not read:
        if not final.text.strip():
            answer = empty_reply(lang, tools.get("search_medicine"))
            return {"messages": [AIMessage(id=final.id, content=answer)]}
        if not _CLAIM.search(final.text):
            return {}
    failed = False
    if write:
        try:
            result = json.loads(write.content)
            failed = "version" not in result or "error" in result
        except (TypeError, ValueError):
            failed = True
    answer = cart_reply(
        options["thread_id"], lang, user_text,
        failed=failed, status=read and not write,
    )
    return {"messages": [AIMessage(id=final.id, content=answer)]}
