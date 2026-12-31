"""
Shared latency measurement utilities and LangChain callback handler.
"""

from contextlib import contextmanager
import time
from typing import Any
from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler

from services.logger import logger


@contextmanager
def measure_latency(label: str, session_id: str | None = None):
    """Context manager that logs elapsed wall time in milliseconds."""
    start = time.perf_counter()
    try:
        yield
    finally:
        ms = (time.perf_counter() - start) * 1000
        prefix = f"[{session_id}] " if session_id else ""
        logger.info(f"{prefix}[Latency] {label} took: {ms:.2f} ms")


class LLMLatencyCallback(BaseCallbackHandler):
    """Tracks per-model LLM latency (including fallbacks) and tool execution latency."""

    def __init__(self, session_id: str):
        self.session_id = session_id
        self._llm_starts: dict[str, tuple[float, str]] = {}
        self._tool_starts: dict[str, tuple[float, str]] = {}
        self.llm_total_ms: float = 0.0
        self.tool_total_ms: float = 0.0

    @staticmethod
    def _extract_model_name(
        serialized: dict[str, Any] | None,
        invocation_params: dict[str, Any] | None,
        metadata: dict[str, Any] | None,
    ) -> str:
        params = invocation_params or {}
        kwargs = (serialized or {}).get("kwargs") or {}
        meta = metadata or {}
        return (
            params.get("model")
            or params.get("model_name")
            or kwargs.get("model")
            or kwargs.get("model_name")
            or meta.get("ls_model_name")
            or "unknown"
        )

    def on_llm_start(
        self,
        serialized: dict[str, Any],
        prompts: list[str],
        *,
        run_id: UUID,
        invocation_params: dict[str, Any] | None = None,
        metadata: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        model = self._extract_model_name(serialized, invocation_params, metadata)
        self._llm_starts[str(run_id)] = (time.perf_counter(), model)

    def on_chat_model_start(
        self,
        serialized: dict[str, Any],
        messages: list[list[Any]],
        *,
        run_id: UUID,
        invocation_params: dict[str, Any] | None = None,
        metadata: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        model = self._extract_model_name(serialized, invocation_params, metadata)
        self._llm_starts[str(run_id)] = (time.perf_counter(), model)

    def on_llm_end(self, response: Any, *, run_id: UUID, **kwargs: Any) -> None:
        start, model = self._llm_starts.pop(str(run_id), (None, "unknown"))
        if start is not None:
            ms = (time.perf_counter() - start) * 1000
            self.llm_total_ms += ms
            logger.info(f"[{self.session_id}] [Latency] LLM OK ({model}): {ms:.2f} ms")

    def on_llm_error(self, error: BaseException, *, run_id: UUID, **kwargs: Any) -> None:
        start, model = self._llm_starts.pop(str(run_id), (None, "unknown"))
        if start is not None:
            ms = (time.perf_counter() - start) * 1000
            self.llm_total_ms += ms
            status = getattr(error, "status_code", None)
            status_part = f", status={status}" if status is not None else ""
            detail = " ".join(str(error).split())[:300]
            logger.warning(
                f"[{self.session_id}] [Latency] LLM FAIL ({model}): {ms:.2f} ms ({type(error).__name__}{status_part}) | {detail}"
            )

    def on_tool_start(
        self,
        serialized: dict[str, Any],
        input_str: str,
        *,
        run_id: UUID,
        **kwargs: Any,
    ) -> None:
        tool_name = (serialized or {}).get("name") or "unknown_tool"
        self._tool_starts[str(run_id)] = (time.perf_counter(), tool_name)

    def on_tool_end(self, output: Any, *, run_id: UUID, **kwargs: Any) -> None:
        start, tool_name = self._tool_starts.pop(str(run_id), (None, "unknown_tool"))
        if start is not None:
            ms = (time.perf_counter() - start) * 1000
            self.tool_total_ms += ms
            logger.info(f"[{self.session_id}] [Latency] Tool ({tool_name}): {ms:.2f} ms")

    def on_tool_error(self, error: BaseException, *, run_id: UUID, **kwargs: Any) -> None:
        start, tool_name = self._tool_starts.pop(str(run_id), (None, "unknown_tool"))
        if start is not None:
            ms = (time.perf_counter() - start) * 1000
            self.tool_total_ms += ms
            logger.warning(
                f"[{self.session_id}] [Latency] Tool FAIL ({tool_name}): {ms:.2f} ms ({type(error).__name__})"
            )
