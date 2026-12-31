from typing import Literal
from hashlib import sha256

Language = Literal["auto", "en", "hi", "gu", "mr", "hinglish"]
LANGUAGES = {
    "auto": "Match the language and script of the customer's latest message. Handle code switching. For a new phone call greet briefly in English and Hindi and invite the caller to speak their language.",
    "en": "Reply in English.",
    "hi": "Reply in Hindi using Devanagari script.",
    "gu": "Reply in Gujarati using Gujarati script.",
    "mr": "Reply in Marathi using Devanagari script.",
    "hinglish": "Reply in natural conversational Hinglish, mixing Hindi and English in Latin script.",
}


def speech_language(language):
    return language if language in {"en", "hi", "mr", "gu"} else "multi"


def thread_key(cookie, session_id):
    # Scope the user-entered profile name to a random, HttpOnly device cookie.
    if cookie:
        return "web-" + sha256(f"{cookie}:{session_id}".encode()).hexdigest()
    return "api-" + sha256(session_id.encode()).hexdigest()
