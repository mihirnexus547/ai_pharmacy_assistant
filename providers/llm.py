"""
LLM provider with multi-model fallback across Google Gemini and Groq.
"""

from langchain_core.runnables import Runnable
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_groq import ChatGroq

from app.config import settings
from services.logger import logger

GEMINI_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-2.5-flash-lite",
    "gemini-3.8-flash",
    "gemini-3.6-flash",
    "gemini-3-flash-preview",
    "gemini-4-hydrogen",
    "gemini-helium",
]

GROQ_MODELS = [
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
]


def _build_gemini_model(model_name: str, api_key: str) -> ChatGoogleGenerativeAI:
    return ChatGoogleGenerativeAI(
        model=model_name,
        api_key=api_key,
        temperature=settings.LLM_TEMPERATURE,
        max_output_tokens=settings.MAX_TOKENS,
        max_retries=0,
        timeout=10,
    )


def _build_groq_model(model_name: str, api_key: str) -> ChatGroq:
    return ChatGroq(
        model=model_name,
        api_key=api_key,
        temperature=settings.LLM_TEMPERATURE,
        max_tokens=settings.MAX_TOKENS,
        max_retries=0,
        timeout=10,
    )


def get_llm(fast=False) -> Runnable:
    """
    Returns the configured LLM chain with automatic fallbacks:
    Try the configured Gemini model first, then the other Gemini models and Groq.
    """
    has_gemini = bool(
        settings.GEMINI_API_KEY and settings.GEMINI_API_KEY != "DUMMY_GEMINI_API_KEY"
    )
    has_groq = bool(
        settings.GROQ_API_KEY and settings.GROQ_API_KEY != "DUMMY_GROQ_API_KEY"
    )

    gemini_order = [settings.GEMINI_MODEL] + [
        m for m in GEMINI_MODELS if m != settings.GEMINI_MODEL
    ]

    candidates: list[Runnable] = []

    if has_gemini or not has_groq:
        gemini_key = settings.GEMINI_API_KEY or "DUMMY_GEMINI_API_KEY"
        candidates.extend(_build_gemini_model(m, gemini_key) for m in gemini_order)

    if has_groq or not has_gemini:
        groq_key = settings.GROQ_API_KEY or "DUMMY_GROQ_API_KEY"
        candidates.extend(_build_groq_model(m, groq_key) for m in GROQ_MODELS)

    if fast and has_groq:
        candidates.sort(key=lambda model: not isinstance(model, ChatGroq))
    primary, *fallbacks = candidates
    if not fallbacks:
        return primary

    logger.info(
        f"Configured LLM fallback chain: primary={type(primary).__name__}, "
        f"total_models={len(candidates)}"
    )
    return primary.with_fallbacks(fallbacks)
