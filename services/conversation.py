"""
Conversation service using LangGraph.
"""

import time

from services.agent import agent, web_agent
from services.cart_replies import cart_reply, status_question
from services.cart_selection import select_manufacturer
from services.logger import logger
from app.config import settings
from utils.latency import LLMLatencyCallback

_MISSING_KEY_MSG = (
    "Hello! I am currently unable to answer your query because no LLM API key is configured. "
    "Please configure a valid `GEMINI_API_KEY` or `GROQ_API_KEY` in the environment variables to activate me."
)

_INVALID_KEY_MSG = (
    "Hello! I am currently unable to answer your query because the configured LLM API key is invalid. "
    "Please check and update your `GEMINI_API_KEY` or `GROQ_API_KEY` in the environment variables."
)

_RATE_LIMIT_MSG = (
    "I'm currently experiencing high traffic and temporary rate limits. "
    "Please wait a few seconds and try again."
)


def _has_configured_llm_key() -> bool:
    has_gemini = bool(
        settings.GEMINI_API_KEY and settings.GEMINI_API_KEY != "DUMMY_GEMINI_API_KEY"
    )
    has_groq = bool(
        settings.GROQ_API_KEY and settings.GROQ_API_KEY != "DUMMY_GROQ_API_KEY"
    )
    return has_gemini or has_groq


def _is_invalid_api_key_error(err: Exception) -> bool:
    err_str = str(err)
    return (
        "API key not valid" in err_str
        or "API_KEY_INVALID" in err_str
        or "Invalid API Key" in err_str
    )


def _is_rate_limit_error(err: Exception) -> bool:
    err_name = type(err).__name__
    err_str = str(err)
    return (
        "RateLimitError" in err_name
        or "RESOURCE_EXHAUSTED" in err_str
        or "rate_limit_exceeded" in err_str
        or "429" in err_str
    )


def _friendly_llm_error(session_id: str, err: Exception) -> str | None:
    if _is_invalid_api_key_error(err):
        logger.error(f"[{session_id}] ASSISTANT (Invalid API Key): {_INVALID_KEY_MSG}")
        return _INVALID_KEY_MSG
    if _is_rate_limit_error(err):
        logger.warning(f"[{session_id}] ASSISTANT (Rate limit / quota exhausted): {err}")
        return _RATE_LIMIT_MSG
    return None


def _extract_text_content(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                text = item.get("text", "")
                if text:
                    parts.append(text)
            elif isinstance(item, str) and item:
                parts.append(item)
        return "".join(parts)
    return str(content) if content else ""


class ConversationService:
    """
    Handles conversations with the AI Pharmacy Assistant.
    """

    def chat(
        self,
        session_id: str,
        message: str,
        language: str = "auto",
    ) -> str:

        browser = session_id.startswith("web-")
        if browser and status_question(message):
            return cart_reply(session_id, language, message, status=True)
        if browser:
            selection = select_manufacturer(web_agent, session_id, language, message)
            if selection:
                return selection
        if not _has_configured_llm_key():
            logger.warning(
                f"[{session_id}] ASSISTANT (API Key missing/dummy): {_MISSING_KEY_MSG}"
            )
            return _MISSING_KEY_MSG

        cb = LLMLatencyCallback(session_id)
        agent_start = time.perf_counter()
        try:

            response = (web_agent if browser else agent).invoke(
                {
                    "messages": [
                        {
                            "role": "user",
                            "content": message,
                        }
                    ]
                },
                config={
                    "configurable": {
                        "thread_id": session_id,
                        "language": language,
                    },
                    "callbacks": [cb],
                },
            )

            assistant_response = _extract_text_content(response["messages"][-1].content)

            return assistant_response

        except Exception as e:
            friendly = _friendly_llm_error(session_id, e)
            if friendly:
                return friendly
            import traceback

            traceback.print_exc()
            raise
        finally:
            total_ms = (time.perf_counter() - agent_start) * 1000
            overhead_ms = max(0.0, total_ms - cb.llm_total_ms - cb.tool_total_ms)
            logger.info(
                f"[{session_id}] [Latency] Agent Breakdown | total={total_ms:.2f} ms | "
                f"llm={cb.llm_total_ms:.2f} ms | tools={cb.tool_total_ms:.2f} ms | overhead={overhead_ms:.2f} ms"
            )

    def stream_chat(
        self,
        session_id: str,
        message: str,
        language: str = "auto",
    ):
        """
        Stream assistant response text.
        """

        if not _has_configured_llm_key():
            logger.warning(
                f"[{session_id}] ASSISTANT (API Key missing/dummy): {_MISSING_KEY_MSG}"
            )
            yield _MISSING_KEY_MSG
            return

        cb = LLMLatencyCallback(session_id)
        agent_start = time.perf_counter()
        try:

            stream = agent.stream(
                {
                    "messages": [
                        {
                            "role": "user",
                            "content": message,
                        }
                    ]
                },
                config={
                    "configurable": {
                        "thread_id": session_id,
                        "language": language,
                    },
                    "callbacks": [cb],
                },
                stream_mode="messages",
            )

            for chunk, metadata in stream:

                if not chunk.content:
                    continue

                text = _extract_text_content(chunk.content)
                if text:
                    yield text

        except Exception as e:
            friendly = _friendly_llm_error(session_id, e)
            if friendly:
                yield friendly
                return
            logger.exception("Streaming failed.")
        finally:
            total_ms = (time.perf_counter() - agent_start) * 1000
            overhead_ms = max(0.0, total_ms - cb.llm_total_ms - cb.tool_total_ms)
            logger.info(
                f"[{session_id}] [Latency] Agent Stream Breakdown | total={total_ms:.2f} ms | "
                f"llm={cb.llm_total_ms:.2f} ms | tools={cb.tool_total_ms:.2f} ms | overhead={overhead_ms:.2f} ms"
            )


conversation_service = ConversationService()
