"""
Conversation service using LangGraph.
"""

import time

from services.agent import agent, web_agent, fast_agent
from services.cart_replies import cart_reply, status_question
from services.cart_selection import select_manufacturer
from services.logger import logger
from app.config import settings
from utils.latency import LLMLatencyCallback
from services.analytics import record
from tools.pharmacy_tools import (
    pharmacy_hours,
    delivery_information,
    refund_policy,
    contact_information,
)
from langchain_core.messages import HumanMessage, AIMessage, AIMessageChunk
import re
import threading

_INVALID_KEY_MSG = (
    "Chat generation is unavailable. You can still browse Medicines and contact staff."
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
        logger.warning(f"[{session_id}] ASSISTANT (Rate limit / quota exhausted)")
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


_locks = [threading.Lock() for _ in range(128)]


def thread_lock(owner):
    return _locks[hash(owner) % len(_locks)]


def classify(text, language):
    query = text.lower().strip(" .!?")
    if language in ("en", "auto"):
        for pattern, tool in [
            (
                r"(?:what are (?:the |your )?(?:pharmacy )?)?(?:opening hours|pharmacy hours|store hours|business hours)",
                pharmacy_hours,
            ),
            (r"(?:what is (?:the |your )?)?(?:refund|return) policy", refund_policy),
            (
                r"(?:what is (?:the |your )?)?delivery (?:information|policy|radius)",
                delivery_information,
            ),
            (
                r"(?:what (?:is|are) (?:the |your )?)?contact (?:details|information)",
                contact_information,
            ),
        ]:
            if re.fullmatch(pattern, query):
                return "policy", tool.invoke({})
    if re.search(
        r"\b(?:talk|speak|connect|transfer|chat)\b.{0,32}\b(?:human|pharmacist|staff)\b",
        query,
    ):
        return (
            "handoff",
            "Use Pharmacist chat to send a private message to staff. Only the message you send there goes into the support queue.",
        )
    if re.search(
        r"\b(?:order|cart|cancel|book|reserve|add|remove|checkout|buy|pay|confirm)\w*\b|કાર્ટ|ऑर्डर|कार्ट|બુક",
        query,
    ):
        return "transaction", None
    if len(query) < 90 and re.search(
        r"\b(?:hello|hi|thanks|price|stock|available|cost)\b", query
    ):
        return "fast", None
    return "agent", None


def sources(messages):
    labels = []
    for msg in reversed(messages):
        if msg.type == "human":
            break
        if msg.type == "tool" and msg.name in (
            "get_drug_knowledge",
            "search_drug_by_indication",
        ):
            for label in re.findall(r"^\[Source: [^\n\]]+\]", msg.text, re.M):
                if label not in labels:
                    labels.append(label)
    return labels[:5]


class ConversationService:
    def chat(self, session_id, message, language="auto"):
        for event in self.events(session_id, message, language, False):
            if "response" in event:
                return event["response"]

    def stream_chat(self, session_id, message, language="auto"):
        for event in self.events(session_id, message, language, True):
            if event.get("reset"):
                continue
            if "delta" in event:
                yield event["delta"]
            elif not event.get("streamed"):
                yield event["response"]

    def events(self, session_id, message, language="auto", stream=True):
        start = time.perf_counter()
        route, direct = classify(message, language)
        browser = session_id.startswith("web-")
        cb = LLMLatencyCallback(session_id)
        config = {
            "configurable": {"thread_id": session_id, "language": language},
            "callbacks": [cb],
            "recursion_limit": 14,
        }
        graph = (fast_agent if route == "fast" else web_agent) if browser else agent
        last_model_id = None
        sent = False
        success = False
        with thread_lock(session_id):
            try:
                answer = None
                if browser and status_question(message):
                    route = "status"
                    answer = cart_reply(session_id, language, message, status=True)
                elif browser:
                    answer = select_manufacturer(
                        web_agent, session_id, language, message
                    )
                    if answer:
                        route = "manufacturer"
                if not answer and direct:
                    answer = direct
                    graph.update_state(
                        config,
                        {
                            "messages": [
                                HumanMessage(content=message),
                                AIMessage(content=answer),
                            ]
                        },
                        as_node="post_model_hook" if browser else "agent",
                    )
                if answer:
                    success = True
                elif not _has_configured_llm_key():
                    answer = "Chat generation is unavailable. You can still browse Medicines or contact staff."
                else:
                    inputs = {"messages": [("user", message)]}
                    if stream:
                        # Stream only model text. Tool arguments, private tool results and
                        # transaction replies stay buffered until the post-model check.
                        protected = route == "transaction"
                        state = None
                        for mode, value in graph.stream(
                            inputs, config=config, stream_mode=["messages", "values"]
                        ):
                            if mode == "values":
                                state = value
                                continue
                            chunk, meta = value
                            if getattr(chunk, "name", None) in (
                                "shopping_cart",
                                "view_cart",
                            ):
                                protected = True
                            if (
                                not isinstance(chunk, AIMessageChunk)
                                or meta.get("langgraph_node") != "agent"
                            ):
                                continue
                            if chunk.tool_calls or chunk.tool_call_chunks or protected:
                                continue
                            delta = _extract_text_content(chunk.content)
                            if delta:
                                if sent and chunk.id and chunk.id != last_model_id:
                                    yield {"reset": True}
                                last_model_id = chunk.id
                                sent = True
                                yield {"delta": delta}
                    else:
                        state = graph.invoke(inputs, config=config)
                    answer = _extract_text_content(state["messages"][-1].content)
                    for label in sources(state["messages"]):
                        if label not in answer:
                            answer += "\n" + label
                    success = bool(answer)
                    answer = answer or "No response received. Please try again."
                yield {"response": answer, "streamed": sent}
            except Exception as exc:
                logger.warning("Assistant request failed (%s)", type(exc).__name__)
                yield {
                    "response": _friendly_llm_error(session_id, exc)
                    or "I couldn’t complete the request. Review your cart before retrying.",
                    "streamed": sent,
                }
            finally:
                record(route, start, success)
                logger.info(
                    "Route %s | model=%.1f ms | tools=%.1f ms",
                    route,
                    cb.llm_total_ms,
                    cb.tool_total_ms,
                )


conversation_service = ConversationService()
