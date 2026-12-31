"""Core agentic loop using the OpenAI Responses API."""

from __future__ import annotations

import json
import sys
from typing import Any, Callable

from openai import APIStatusError

from agent_config import AgentConfig
from extensions import load_extensions
from tools import ToolRegistry, create_default_registry

COMPACTION_MARKER = "[Automatic context compaction — summary of earlier conversation]"
COMPACTION_INSTRUCTIONS = (
    "You are compacting an agent conversation whose context window is nearly full. "
    "Produce a concise, structured summary of the conversation so far that preserves:\n"
    "- The user's original goal(s), requirements, and constraints\n"
    "- Key facts, findings, and decisions established\n"
    "- Files read, created, or modified, commands run, and important tool outputs\n"
    "- Any unfinished work, open questions, or next steps\n"
    "Be thorough on important details (paths, identifiers, values, errors), omit filler, "
    "and keep the summary concise and shorter than the original transcript."
)

_CONTEXT_ERROR_MARKERS = (
    "context_length_exceeded",
    "maximum context length",
    "context length",
    "context window",
    "too many tokens",
    "token limit",
    "prompt is too long",
    "input is too long",
    "exceeds the context",
    "string_above_max_length",
)


def _item_attr(item: Any, key: str, default: Any = None) -> Any:
    """Read a field from either a dict item or an SDK Pydantic model."""
    if isinstance(item, dict):
        return item.get(key, default)
    return getattr(item, key, default)


def _emit_event(
    on_event: Callable[[dict[str, Any]], None] | None,
    event: dict[str, Any],
) -> None:
    """Invoke an optional event callback without letting UI hooks break the agent loop."""
    if on_event is not None:
        on_event(event)


def _is_user_message(item: Any) -> bool:
    return _item_attr(item, "role") == "user" and _item_attr(item, "type") in (
        None,
        "message",
    )


def _is_compaction_summary(item: Any) -> bool:
    if not _is_user_message(item):
        return False
    content = _item_attr(item, "content")
    return isinstance(content, str) and content.startswith(COMPACTION_MARKER)


def _estimate_tokens(obj: Any) -> int:
    """Estimate token count using a lightweight ~4 chars/token heuristic."""
    if obj is None:
        return 0
    if isinstance(obj, str):
        return (len(obj) + 3) // 4 if obj else 0
    if hasattr(obj, "model_dump"):
        payload = obj.model_dump(exclude_none=True)
    else:
        payload = obj
    serialized = json.dumps(payload, default=str, ensure_ascii=False)
    return (len(serialized) + 3) // 4 + 4


def _group_history_units(history: list[Any]) -> list[list[Any]]:
    """Group history items into atomic units without splitting tool call/output pairs."""
    units: list[list[Any]] = []
    current: list[Any] = []

    for item in history:
        if _is_user_message(item):
            if current:
                units.append(current)
                current = []
            units.append([item])
            continue

        item_type = _item_attr(item, "type")
        if item_type == "function_call_output":
            current.append(item)
            continue

        if current:
            last_type = _item_attr(current[-1], "type")
            has_assistant_message = any(
                _item_attr(x, "type") == "message" and _item_attr(x, "role") == "assistant"
                for x in current
            )
            if last_type == "function_call_output" or (
                has_assistant_message and item_type in ("reasoning", "message")
            ):
                units.append(current)
                current = []

        current.append(item)

    if current:
        units.append(current)
    return units


def _extract_message_text(item: Any) -> str:
    """Extract readable text from a message item."""
    content = _item_attr(item, "content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for part in content:
            text = _item_attr(part, "text")
            if isinstance(text, str) and text:
                parts.append(text)
        return "\n".join(parts)
    return ""


def _truncate_text(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    if max_chars <= 40:
        return text[:max_chars]
    head = int(max_chars * 0.65)
    tail = max_chars - head - 30
    return f"{text[:head]}\n... [truncated] ...\n{text[-tail:]}"


def _format_items_for_summary(items: list[Any], max_chars: int) -> str:
    """Format history items into a bounded plain-text transcript for summarization."""
    per_item_limit = max(500, min(4_000, max_chars // 4))
    lines: list[str] = []

    for item in items:
        item_type = _item_attr(item, "type")
        role = _item_attr(item, "role")

        if item_type == "reasoning":
            continue
        if role == "user" and item_type in (None, "message"):
            text = _extract_message_text(item).strip()
            if text:
                lines.append(f"User: {_truncate_text(text, per_item_limit)}")
        elif item_type == "message" or role == "assistant":
            text = _extract_message_text(item).strip()
            if text:
                lines.append(f"Assistant: {_truncate_text(text, per_item_limit)}")
        elif item_type == "function_call":
            name = _item_attr(item, "name", "unknown")
            arguments = str(_item_attr(item, "arguments", ""))
            lines.append(
                f"Tool call {name}({_truncate_text(arguments, per_item_limit // 2)})"
            )
        elif item_type == "function_call_output":
            output = str(_item_attr(item, "output", ""))
            lines.append(f"Tool output: {_truncate_text(output, per_item_limit)}")

    transcript = "\n\n".join(lines).strip()
    if len(transcript) > max_chars:
        head = int(max_chars * 0.35)
        tail = max_chars - head - 45
        transcript = (
            f"{transcript[:head]}\n\n"
            "... [earlier middle truncated for compaction] ...\n\n"
            f"{transcript[-tail:]}"
        )
    return transcript


def _is_context_length_error(exc: APIStatusError) -> bool:
    """Return True if an API error indicates the model context window is full."""
    if exc.status_code not in (400, 413, 422):
        return False

    parts = [str(exc)]
    body = getattr(exc, "body", None)
    if isinstance(body, dict):
        error = body.get("error")
        if isinstance(error, dict):
            parts.append(str(error.get("code", "")))
            parts.append(str(error.get("message", "")))
            parts.append(str(error.get("param", "")))
        else:
            parts.append(str(body))

    combined = " ".join(parts).lower()
    if any(marker in combined for marker in _CONTEXT_ERROR_MARKERS):
        return True
    return "input tokens" in combined and "exceed" in combined


class Agent:
    """Minimalist tool-using agent backed by the OpenAI Responses API."""

    def __init__(
        self,
        config: AgentConfig | None = None,
        tools: ToolRegistry | None = None,
        extensions: list[str] | None = None,
        verbose: bool = True,
    ) -> None:
        self.config = config or AgentConfig()
        self.tools = tools if tools is not None else create_default_registry()
        if extensions is not None:
            load_extensions(self.tools, extensions)
        self.verbose = verbose
        self.client = self.config.create_client()
        self.history: list[Any] = []
        self._last_usage_tokens: int | None = None
        self._last_usage_history_len: int = 0
        self.compaction_count: int = 0

    def reset(self) -> None:
        """Clear accumulated conversation history."""
        self.history.clear()
        self._last_usage_tokens = None
        self._last_usage_history_len = 0

    def estimate_context_tokens(
        self,
        tool_schemas: list[dict[str, Any]] | None = None,
    ) -> int:
        """Estimate total tokens in the next request (instructions, tools, and history)."""
        if (
            self._last_usage_tokens is not None
            and self._last_usage_history_len <= len(self.history)
        ):
            delta = sum(
                _estimate_tokens(item)
                for item in self.history[self._last_usage_history_len :]
            )
            return self._last_usage_tokens + delta

        schemas = self.tools.schemas() if tool_schemas is None else tool_schemas
        return (
            _estimate_tokens(self.config.instructions)
            + (_estimate_tokens(schemas) if schemas else 0)
            + sum(_estimate_tokens(item) for item in self.history)
        )

    def get_context_stats(
        self,
        tool_schemas: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Return current token and compaction metrics for this agent."""
        return {
            "estimated_tokens": self.estimate_context_tokens(tool_schemas),
            "context_window": self.config.context_window,
            "compaction_threshold": self.config.compaction_threshold,
            "auto_compact": self.config.auto_compact,
            "compaction_count": self.compaction_count,
            "history_items": len(self.history),
        }

    def _record_usage(self, response: Any) -> None:
        usage = getattr(response, "usage", None)
        if usage is None:
            return
        total_tokens = getattr(usage, "total_tokens", None)
        if not isinstance(total_tokens, int) or total_tokens <= 0:
            input_tokens = getattr(usage, "input_tokens", 0) or 0
            output_tokens = getattr(usage, "output_tokens", 0) or 0
            total_tokens = input_tokens + output_tokens
        if isinstance(total_tokens, int) and total_tokens > 0:
            self._last_usage_tokens = total_tokens
            self._last_usage_history_len = len(self.history)

    def _summarize_transcript(self, transcript: str, fallback_max_chars: int) -> str:
        """Ask the model to summarize compacted history, with a safe fallback."""
        prompt = (
            "Summarize the following earlier conversation transcript for context "
            "compaction:\n\n"
            f"{transcript}"
        )
        try:
            response = self.client.responses.create(
                model=self.config.model,
                instructions=COMPACTION_INSTRUCTIONS,
                input=[{"role": "user", "content": prompt}],
            )
            summary = (response.output_text or "").strip()
            if summary:
                return summary
        except Exception as exc:
            if self.verbose:
                print(
                    f"[compaction] summary call failed ({type(exc).__name__}: {exc}); "
                    "using truncated fallback summary.",
                    file=sys.stderr,
                )
        return _truncate_text(transcript, fallback_max_chars)

    def compact(
        self,
        force: bool = False,
        keep_recent: int | None = None,
        reason: str = "manual",
        tool_schemas: list[dict[str, Any]] | None = None,
        on_event: Callable[[dict[str, Any]], None] | None = None,
    ) -> bool:
        """Compact older conversation history into a concise summary item."""
        if not self.history:
            return False

        if (
            not force
            and len(self.history) == 1
            and _is_compaction_summary(self.history[0])
        ):
            return False

        units = _group_history_units(self.history)
        if not units:
            return False

        requested_keep = (
            self.config.compaction_keep_recent if keep_recent is None else keep_recent
        )
        keep = max(0, min(requested_keep, len(units) - 1))

        schemas = self.tools.schemas() if tool_schemas is None else tool_schemas
        overhead_tokens = _estimate_tokens(self.config.instructions) + (
            _estimate_tokens(schemas) if schemas else 0
        )
        target_tokens = max(
            256,
            int(self.config.context_window * self.config.compaction_threshold * 0.5),
        )
        while keep > 0:
            kept_candidate = [item for unit in units[-keep:] for item in unit]
            kept_tokens = overhead_tokens + sum(
                _estimate_tokens(item) for item in kept_candidate
            )
            if kept_tokens <= target_tokens:
                break
            keep -= 1

        split_idx = len(units) - keep
        to_compact_items = [item for unit in units[:split_idx] for item in unit]
        kept_items = [item for unit in units[split_idx:] for item in unit]

        if not to_compact_items:
            return False

        before_items = len(self.history)
        before_tokens = self.estimate_context_tokens(schemas)

        max_summary_input_chars = max(
            2_000,
            int(self.config.context_window * 0.5) * 4,
        )
        fallback_max_chars = max(
            1_000,
            min(6_000, int(self.config.context_window * 0.15) * 4),
        )
        transcript = _format_items_for_summary(
            to_compact_items,
            max_chars=max_summary_input_chars,
        )
        if not transcript:
            transcript = "(earlier conversation contained no text content)"

        if self.verbose:
            print(
                f"[compaction] compacting {len(to_compact_items)} of {before_items} "
                f"history items ({reason})...",
                file=sys.stderr,
            )

        summary_text = self._summarize_transcript(
            transcript,
            fallback_max_chars=fallback_max_chars,
        )
        continuation_note = (
            "[End of summary. Continue from the recent conversation items below.]"
            if kept_items
            else "[End of summary. Continue assisting the user based on this context.]"
        )
        summary_item = {
            "role": "user",
            "content": (
                f"{COMPACTION_MARKER}\n\n"
                f"{summary_text}\n\n"
                f"{continuation_note}"
            ),
        }

        self.history = [summary_item, *kept_items]
        self._last_usage_tokens = None
        self._last_usage_history_len = 0
        self.compaction_count += 1

        after_tokens = self.estimate_context_tokens(schemas)
        if self.verbose:
            print(
                f"[compaction] compacted {before_items} -> {len(self.history)} items "
                f"(~{before_tokens:,} -> ~{after_tokens:,} tokens).",
                file=sys.stderr,
            )

        _emit_event(
            on_event,
            {
                "type": "compaction",
                "reason": reason,
                "before_items": before_items,
                "after_items": len(self.history),
                "before_tokens": before_tokens,
                "after_tokens": after_tokens,
                "compaction_count": self.compaction_count,
            },
        )

        return True

    def _maybe_compact(
        self,
        tool_schemas: list[dict[str, Any]],
        on_event: Callable[[dict[str, Any]], None] | None = None,
    ) -> bool:
        """Trigger automatic compaction when estimated context approaches the limit."""
        if (
            not self.config.auto_compact
            or self.config.context_window <= 0
            or self.config.compaction_threshold <= 0
        ):
            return False

        if len(self.history) == 1 and _is_compaction_summary(self.history[0]):
            return False

        trigger_tokens = int(
            self.config.context_window * self.config.compaction_threshold
        )
        estimated_tokens = self.estimate_context_tokens(tool_schemas)
        if estimated_tokens < trigger_tokens:
            return False

        return self.compact(
            force=True,
            reason=(
                f"estimated ~{estimated_tokens:,}/{self.config.context_window:,} tokens "
                f"(threshold {trigger_tokens:,})"
            ),
            tool_schemas=tool_schemas,
            on_event=on_event,
        )

    def _create_response(
        self,
        request_kwargs: dict[str, Any],
        tool_schemas: list[dict[str, Any]],
        on_event: Callable[[dict[str, Any]], None] | None = None,
    ) -> Any:
        """Send a Responses API request, compacting and retrying if context overflows."""
        for attempt in range(3):
            try:
                return self.client.responses.create(**request_kwargs)
            except APIStatusError as exc:
                if (
                    not self.config.auto_compact
                    or not _is_context_length_error(exc)
                    or attempt >= 2
                ):
                    raise

                keep_recent = None if attempt == 0 else 0
                reason = (
                    "context length exceeded"
                    if attempt == 0
                    else "context length exceeded (full compaction)"
                )
                compacted = self.compact(
                    force=True,
                    keep_recent=keep_recent,
                    reason=reason,
                    tool_schemas=tool_schemas,
                    on_event=on_event,
                )
                if not compacted:
                    raise
                request_kwargs["input"] = self.history

        raise RuntimeError("Unreachable retry loop exit in _create_response.")

    def run(
        self,
        user_input: str,
        on_event: Callable[[dict[str, Any]], None] | None = None,
    ) -> str:
        """Run the agentic loop for a user prompt until a final response is produced."""
        user_item = {"role": "user", "content": user_input}
        self.history.append(user_item)
        tool_schemas = self.tools.schemas()

        for step in range(1, self.config.max_steps + 1):
            _emit_event(
                on_event,
                {
                    "type": "step",
                    "step": step,
                    "max_steps": self.config.max_steps,
                },
            )
            self._maybe_compact(tool_schemas, on_event=on_event)

            request_kwargs: dict[str, Any] = {
                "model": self.config.model,
                "instructions": self.config.instructions,
                "input": self.history,
            }
            if tool_schemas:
                request_kwargs["tools"] = tool_schemas
            if self.config.temperature is not None:
                request_kwargs["temperature"] = self.config.temperature

            try:
                response = self._create_response(
                    request_kwargs,
                    tool_schemas,
                    on_event=on_event,
                )
            except Exception:
                if self.history and self.history[-1] is user_item:
                    self.history.pop()
                raise

            self.history.extend(response.output)
            self._record_usage(response)
            _emit_event(
                on_event,
                {
                    "type": "usage",
                    "step": step,
                    **self.get_context_stats(tool_schemas),
                },
            )

            tool_calls = [
                item for item in response.output if item.type == "function_call"
            ]
            if not tool_calls:
                return response.output_text

            for call in tool_calls:
                if self.verbose:
                    print(
                        f"[step {step}] calling {call.name}({call.arguments})",
                        file=sys.stderr,
                    )
                _emit_event(
                    on_event,
                    {
                        "type": "tool_call",
                        "step": step,
                        "call_id": call.call_id,
                        "name": call.name,
                        "arguments": call.arguments,
                    },
                )
                result = self.tools.execute(call.name, call.arguments)
                if self.verbose:
                    preview = result if len(result) <= 200 else result[:200] + "..."
                    print(f"[step {step}] result: {preview}", file=sys.stderr)
                _emit_event(
                    on_event,
                    {
                        "type": "tool_result",
                        "step": step,
                        "call_id": call.call_id,
                        "name": call.name,
                        "output": result,
                    },
                )
                self.history.append(
                    {
                        "type": "function_call_output",
                        "call_id": call.call_id,
                        "output": result,
                    }
                )

        return (
            f"Stopped after reaching max_steps ({self.config.max_steps}) "
            "without a final answer."
        )
