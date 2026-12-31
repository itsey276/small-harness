"""Flask web chat interface for the minimalist agent harness."""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import queue
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from flask import Flask, Response, jsonify, render_template, request, stream_with_context

from agent import Agent
from agent_config import AgentConfig
from extensions import (
    TAVILY_API_KEY_ENV,
    get_extension,
    list_extensions,
    load_extensions,
)
from tools import create_default_registry

AgentFactory = Callable[[AgentConfig, list[str], bool], Agent]


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _make_title(text: str, max_len: int = 56) -> str:
    cleaned = " ".join(text.split())
    if not cleaned:
        return "New Chat"
    if len(cleaned) <= max_len:
        return cleaned
    return cleaned[: max_len - 1].rstrip() + "…"


def _resolve_extension_spec(spec: str) -> list[str]:
    cleaned = spec.strip().lower()
    if not cleaned or cleaned == "none":
        return []
    if cleaned == "all":
        return list_extensions()
    return [name.strip() for name in spec.split(",") if name.strip()]


def _validate_extensions(names: Any) -> list[str]:
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        raise ValueError("'extensions' must be a list of extension names.")
    available = set(list_extensions())
    deduped: list[str] = []
    for raw in names:
        name = raw.strip()
        if not name:
            continue
        if name not in available:
            valid = ", ".join(sorted(available)) or "(none)"
            raise ValueError(f"Unknown extension '{name}'. Available: {valid}")
        if name not in deduped:
            deduped.append(name)
    return deduped


def _default_agent_factory(
    config: AgentConfig,
    extensions: list[str],
    verbose: bool,
) -> Agent:
    return Agent(config=config, extensions=extensions, verbose=verbose)


@dataclass
class ChatSession:
    """In-memory state for a single web chat conversation."""

    id: str
    title: str
    config: AgentConfig
    extensions: list[str]
    verbose: bool = False
    agent_factory: AgentFactory = _default_agent_factory
    agent: Agent | None = None
    messages: list[dict[str, Any]] = field(default_factory=list)
    created_at: str = field(default_factory=_utc_now)
    updated_at: str = field(default_factory=_utc_now)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def ensure_agent(self) -> Agent:
        """Lazily initialize the underlying Agent instance."""
        if self.agent is None:
            self.agent = self.agent_factory(
                self.config,
                list(self.extensions),
                self.verbose,
            )
        return self.agent

    def active_tools(self) -> list[str]:
        if self.agent is not None:
            return [schema["name"] for schema in self.agent.tools.schemas()]
        registry = create_default_registry()
        load_extensions(registry, self.extensions)
        return [schema["name"] for schema in registry.schemas()]

    def context_stats(self) -> dict[str, Any]:
        if self.agent is not None:
            return self.agent.get_context_stats()
        return {
            "estimated_tokens": 0,
            "context_window": self.config.context_window,
            "compaction_threshold": self.config.compaction_threshold,
            "auto_compact": self.config.auto_compact,
            "compaction_count": 0,
            "history_items": 0,
        }

    def apply_settings(self, payload: dict[str, Any]) -> None:
        """Validate and apply partial configuration updates to this session."""
        if "title" in payload:
            title = str(payload["title"]).strip()
            if title:
                self.title = title[:100]

        if "model" in payload:
            model = str(payload["model"]).strip()
            if not model:
                raise ValueError("'model' must not be empty.")
            self.config.model = model

        if "max_steps" in payload:
            try:
                max_steps = int(payload["max_steps"])
            except (TypeError, ValueError) as exc:
                raise ValueError("'max_steps' must be an integer.") from exc
            if max_steps < 1 or max_steps > 100:
                raise ValueError("'max_steps' must be between 1 and 100.")
            self.config.max_steps = max_steps

        if "context_window" in payload:
            try:
                context_window = int(payload["context_window"])
            except (TypeError, ValueError) as exc:
                raise ValueError("'context_window' must be an integer.") from exc
            if context_window < 1024:
                raise ValueError("'context_window' must be at least 1024.")
            self.config.context_window = context_window

        if "compaction_threshold" in payload:
            try:
                threshold = float(payload["compaction_threshold"])
            except (TypeError, ValueError) as exc:
                raise ValueError("'compaction_threshold' must be a number.") from exc
            if threshold <= 0 or threshold > 1.0:
                raise ValueError("'compaction_threshold' must be in (0, 1].")
            self.config.compaction_threshold = threshold

        if "auto_compact" in payload:
            self.config.auto_compact = bool(payload["auto_compact"])

        if "instructions" in payload:
            instructions = str(payload["instructions"]).strip()
            if instructions:
                self.config.instructions = instructions

        extensions_changed = False
        if "extensions" in payload:
            self.extensions = _validate_extensions(payload["extensions"])
            extensions_changed = True

        if self.agent is not None and extensions_changed:
            registry = create_default_registry()
            load_extensions(registry, self.extensions)
            self.agent.tools = registry

        self.updated_at = _utc_now()

    def reset(self) -> None:
        if self.agent is not None:
            self.agent.reset()
        self.messages.clear()
        self.title = "New Chat"
        self.updated_at = _utc_now()

    def to_summary(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "model": self.config.model,
            "extensions": list(self.extensions),
            "message_count": len(self.messages),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "busy": self.lock.locked(),
            "stats": self.context_stats(),
        }

    def to_detail(self) -> dict[str, Any]:
        return {
            **self.to_summary(),
            "config": {
                "model": self.config.model,
                "base_url": self.config.base_url,
                "max_steps": self.config.max_steps,
                "context_window": self.config.context_window,
                "compaction_threshold": self.config.compaction_threshold,
                "auto_compact": self.config.auto_compact,
                "instructions": self.config.instructions,
                "extensions": list(self.extensions),
            },
            "active_tools": self.active_tools(),
            "messages": list(self.messages),
        }


class SessionManager:
    """Thread-safe in-memory registry of active chat sessions."""

    def __init__(
        self,
        default_config: AgentConfig,
        default_extensions: list[str],
        verbose: bool = False,
        agent_factory: AgentFactory = _default_agent_factory,
    ) -> None:
        self.default_config = default_config
        self.default_extensions = list(default_extensions)
        self.verbose = verbose
        self.agent_factory = agent_factory
        self._sessions: dict[str, ChatSession] = {}
        self._lock = threading.Lock()

    def create(self, overrides: dict[str, Any] | None = None) -> ChatSession:
        config = dataclasses.replace(self.default_config)
        session = ChatSession(
            id=uuid.uuid4().hex[:12],
            title="New Chat",
            config=config,
            extensions=list(self.default_extensions),
            verbose=self.verbose,
            agent_factory=self.agent_factory,
        )
        if overrides:
            session.apply_settings(overrides)
        with self._lock:
            self._sessions[session.id] = session
        return session

    def get(self, session_id: str) -> ChatSession | None:
        with self._lock:
            return self._sessions.get(session_id)

    def list_all(self) -> list[ChatSession]:
        with self._lock:
            sessions = list(self._sessions.values())
        sessions.sort(key=lambda s: s.updated_at, reverse=True)
        return sessions

    def delete(self, session_id: str) -> bool:
        with self._lock:
            return self._sessions.pop(session_id, None) is not None


def _execute_turn(
    session: ChatSession,
    prompt: str,
    emit: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Run one user turn (or slash command) while the caller holds session.lock."""

    def _send(event: dict[str, Any]) -> None:
        if emit is not None:
            emit(event)

    cleaned = prompt.strip()

    if cleaned == "/reset":
        session.reset()
        payload = {
            "type": "command",
            "command": "/reset",
            "message": "Conversation history cleared.",
            "session": session.to_summary(),
            "stats": session.context_stats(),
        }
        _send(payload)
        return payload

    if cleaned == "/compact":
        compaction_events: list[dict[str, Any]] = []

        def _capture_compact(event: dict[str, Any]) -> None:
            compaction_events.append(event)
            _send(event)

        if session.agent is None or not session.agent.history:
            compacted = False
        else:
            try:
                compacted = session.agent.compact(
                    force=True,
                    reason="manual /compact",
                    on_event=_capture_compact,
                )
            except Exception as exc:
                error_msg = f"{type(exc).__name__}: {exc}"
                payload = {
                    "type": "error",
                    "error": error_msg,
                    "session": session.to_summary(),
                    "stats": session.context_stats(),
                }
                _send(payload)
                return payload

        notice = (
            "Conversation history compacted."
            if compacted
            else "Nothing to compact yet."
        )
        if compacted:
            session.messages.append(
                {
                    "id": uuid.uuid4().hex[:10],
                    "role": "system",
                    "content": notice,
                    "compaction": compaction_events[-1] if compaction_events else None,
                    "timestamp": _utc_now(),
                }
            )
            session.updated_at = _utc_now()
        payload = {
            "type": "command",
            "command": "/compact",
            "compacted": compacted,
            "message": notice,
            "compactions": compaction_events,
            "session": session.to_summary(),
            "stats": session.context_stats(),
        }
        _send(payload)
        return payload

    is_first_user_msg = not any(m.get("role") == "user" for m in session.messages)
    user_entry = {
        "id": uuid.uuid4().hex[:10],
        "role": "user",
        "content": prompt,
        "timestamp": _utc_now(),
    }
    session.messages.append(user_entry)
    if is_first_user_msg:
        session.title = _make_title(prompt)
    session.updated_at = _utc_now()
    _send({"type": "user_message", "message": user_entry, "title": session.title})

    tool_trace: list[dict[str, Any]] = []
    tool_by_call_id: dict[str, dict[str, Any]] = {}
    compactions: list[dict[str, Any]] = []

    def _on_agent_event(event: dict[str, Any]) -> None:
        etype = event.get("type")
        if etype == "tool_call":
            entry = {
                "step": event.get("step"),
                "call_id": event.get("call_id"),
                "name": event.get("name"),
                "arguments": event.get("arguments"),
                "output": None,
                "status": "running",
            }
            tool_trace.append(entry)
            if entry["call_id"]:
                tool_by_call_id[str(entry["call_id"])] = entry
        elif etype == "tool_result":
            call_id = str(event.get("call_id") or "")
            entry = tool_by_call_id.get(call_id)
            if entry is not None:
                entry["output"] = event.get("output")
                entry["status"] = "done"
        elif etype == "compaction":
            compactions.append(event)
        _send(event)

    try:
        agent = session.ensure_agent()
        reply = agent.run(prompt, on_event=_on_agent_event)
    except Exception as exc:
        error_msg = f"{type(exc).__name__}: {exc}"
        error_entry = {
            "id": uuid.uuid4().hex[:10],
            "role": "error",
            "content": error_msg,
            "tools": tool_trace,
            "compactions": compactions,
            "timestamp": _utc_now(),
        }
        session.messages.append(error_entry)
        session.updated_at = _utc_now()
        payload = {
            "type": "error",
            "error": error_msg,
            "message": error_entry,
            "session": session.to_summary(),
            "stats": session.context_stats(),
        }
        _send(payload)
        return payload

    assistant_entry = {
        "id": uuid.uuid4().hex[:10],
        "role": "assistant",
        "content": reply,
        "tools": tool_trace,
        "compactions": compactions,
        "timestamp": _utc_now(),
    }
    session.messages.append(assistant_entry)
    session.updated_at = _utc_now()

    payload = {
        "type": "done",
        "reply": reply,
        "message": assistant_entry,
        "tools": tool_trace,
        "compactions": compactions,
        "session": session.to_summary(),
        "stats": session.context_stats(),
    }
    _send(payload)
    return payload


def create_app(
    default_config: AgentConfig | None = None,
    default_extensions: list[str] | None = None,
    verbose: bool = False,
    agent_factory: AgentFactory = _default_agent_factory,
) -> Flask:
    """Create and configure the Flask chat application."""
    flask_app = Flask(__name__)
    config = dataclasses.replace(default_config) if default_config else AgentConfig()
    extensions = (
        list_extensions()
        if default_extensions is None
        else _validate_extensions(default_extensions)
    )

    manager = SessionManager(
        default_config=config,
        default_extensions=extensions,
        verbose=verbose,
        agent_factory=agent_factory,
    )
    flask_app.extensions["session_manager"] = manager

    @flask_app.get("/")
    def index() -> str:
        return render_template("index.html")

    @flask_app.get("/api/config")
    def api_config() -> Response:
        core_tools = [
            {"name": s["name"], "description": s["description"]}
            for s in create_default_registry().schemas()
        ]
        available_extensions = []
        for name in list_extensions():
            ext = get_extension(name)
            available_extensions.append(
                {
                    "name": ext.name,
                    "description": ext.description,
                    "tools": [t.name for t in ext.tools],
                    "default_enabled": ext.name in extensions,
                }
            )
        api_key_set = bool(config.api_key or os.environ.get(config.api_key_env))
        tavily_key_set = bool(os.environ.get(TAVILY_API_KEY_ENV))
        return jsonify(
            {
                "default_model": config.model,
                "base_url": config.base_url,
                "default_max_steps": config.max_steps,
                "default_context_window": config.context_window,
                "default_compaction_threshold": config.compaction_threshold,
                "default_auto_compact": config.auto_compact,
                "default_instructions": config.instructions,
                "default_extensions": list(extensions),
                "api_key_env": config.api_key_env,
                "api_key_configured": api_key_set,
                "tavily_api_key_env": TAVILY_API_KEY_ENV,
                "tavily_api_key_configured": tavily_key_set,
                "core_tools": core_tools,
                "extensions": available_extensions,
            }
        )

    @flask_app.get("/api/sessions")
    def api_list_sessions() -> Response:
        sessions = [s.to_summary() for s in manager.list_all()]
        return jsonify({"sessions": sessions})

    @flask_app.post("/api/sessions")
    def api_create_session() -> tuple[Response, int]:
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify({"error": "Request body must be a JSON object."}), 400
        try:
            session = manager.create(overrides=body)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        return jsonify(session.to_detail()), 201

    @flask_app.get("/api/sessions/<session_id>")
    def api_get_session(session_id: str) -> tuple[Response, int]:
        session = manager.get(session_id)
        if session is None:
            return jsonify({"error": "Session not found."}), 404
        return jsonify(session.to_detail()), 200

    @flask_app.patch("/api/sessions/<session_id>")
    def api_update_session(session_id: str) -> tuple[Response, int]:
        session = manager.get(session_id)
        if session is None:
            return jsonify({"error": "Session not found."}), 404
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify({"error": "Request body must be a JSON object."}), 400
        if not session.lock.acquire(blocking=False):
            return jsonify({"error": "Session is currently running a turn."}), 409
        try:
            session.apply_settings(body)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        finally:
            session.lock.release()
        return jsonify(session.to_detail()), 200

    @flask_app.delete("/api/sessions/<session_id>")
    def api_delete_session(session_id: str) -> tuple[Response, int]:
        session = manager.get(session_id)
        if session is None:
            return jsonify({"error": "Session not found."}), 404
        if session.lock.locked():
            return jsonify({"error": "Cannot delete a session while it is running."}), 409
        manager.delete(session_id)
        return jsonify({"deleted": session_id}), 200

    @flask_app.post("/api/sessions/<session_id>/reset")
    def api_reset_session(session_id: str) -> tuple[Response, int]:
        session = manager.get(session_id)
        if session is None:
            return jsonify({"error": "Session not found."}), 404
        if not session.lock.acquire(blocking=False):
            return jsonify({"error": "Session is currently running a turn."}), 409
        try:
            session.reset()
        finally:
            session.lock.release()
        return jsonify(session.to_detail()), 200

    @flask_app.post("/api/sessions/<session_id>/compact")
    def api_compact_session(session_id: str) -> tuple[Response, int]:
        session = manager.get(session_id)
        if session is None:
            return jsonify({"error": "Session not found."}), 404
        if not session.lock.acquire(blocking=False):
            return jsonify({"error": "Session is currently running a turn."}), 409
        try:
            result = _execute_turn(session, "/compact")
        except Exception as exc:
            return jsonify({"error": f"{type(exc).__name__}: {exc}"}), 500
        finally:
            session.lock.release()
        return jsonify(result), 200

    @flask_app.post("/api/sessions/<session_id>/chat")
    def api_chat(session_id: str) -> tuple[Response, int]:
        session = manager.get(session_id)
        if session is None:
            return jsonify({"error": "Session not found."}), 404
        body = request.get_json(silent=True) or {}
        message = body.get("message") if isinstance(body, dict) else None
        if not isinstance(message, str) or not message.strip():
            return jsonify({"error": "'message' must be a non-empty string."}), 400
        if not session.lock.acquire(blocking=False):
            return jsonify({"error": "Session is currently running a turn."}), 409
        try:
            result = _execute_turn(session, message)
        finally:
            session.lock.release()
        status = 500 if result.get("type") == "error" else 200
        return jsonify(result), status

    @flask_app.post("/api/sessions/<session_id>/stream")
    def api_chat_stream(session_id: str) -> Response | tuple[Response, int]:
        session = manager.get(session_id)
        if session is None:
            return jsonify({"error": "Session not found."}), 404
        body = request.get_json(silent=True) or {}
        message = body.get("message") if isinstance(body, dict) else None
        if not isinstance(message, str) or not message.strip():
            return jsonify({"error": "'message' must be a non-empty string."}), 400
        if not session.lock.acquire(blocking=False):
            return jsonify({"error": "Session is currently running a turn."}), 409

        event_queue: queue.Queue[dict[str, Any] | None] = queue.Queue()

        def _worker() -> None:
            try:
                _execute_turn(session, message, emit=event_queue.put)
            except Exception as exc:
                event_queue.put(
                    {
                        "type": "error",
                        "error": f"{type(exc).__name__}: {exc}",
                        "session": session.to_summary(),
                        "stats": session.context_stats(),
                    }
                )
            finally:
                session.lock.release()
                event_queue.put(None)

        thread = threading.Thread(target=_worker, daemon=True)
        thread.start()

        def _generate():
            while True:
                try:
                    event = event_queue.get(timeout=15.0)
                except queue.Empty:
                    yield ": keepalive\n\n"
                    continue
                if event is None:
                    break
                payload = json.dumps(event, default=str, ensure_ascii=False)
                yield f"event: {event.get('type', 'message')}\ndata: {payload}\n\n"

        return Response(
            stream_with_context(_generate()),
            mimetype="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    return flask_app


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the Flask web chat interface for the minimalist agent harness."
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Host interface to bind (default: 127.0.0.1).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=5000,
        help="Port to listen on (default: 5000).",
    )
    parser.add_argument(
        "--model",
        default=None,
        help="Override the default model from agent_config.py.",
    )
    parser.add_argument(
        "--max-steps",
        type=int,
        default=None,
        help="Override the maximum number of tool-calling steps per turn.",
    )
    parser.add_argument(
        "--context-window",
        type=int,
        default=None,
        help="Override the context window size (in tokens) used for automatic compaction.",
    )
    parser.add_argument(
        "--compact-threshold",
        type=float,
        default=None,
        help="Fraction of context window (e.g. 0.8) at which automatic compaction triggers.",
    )
    parser.add_argument(
        "--no-auto-compact",
        action="store_true",
        help="Disable automatic context compaction.",
    )
    parser.add_argument(
        "--extensions",
        default="all",
        help=(
            "Comma-separated extension names to load from extensions.py, "
            "'all' (default), or 'none'."
        ),
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Print agent tool calls and compaction logs to stderr.",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable Flask debug mode.",
    )
    return parser.parse_args()


app = create_app()


def main() -> None:
    args = parse_args()
    config = AgentConfig()
    if args.model is not None:
        config.model = args.model
    if args.max_steps is not None:
        config.max_steps = args.max_steps
    if args.context_window is not None:
        config.context_window = args.context_window
    if args.compact_threshold is not None:
        config.compaction_threshold = args.compact_threshold
    if args.no_auto_compact:
        config.auto_compact = False

    selected_extensions = _resolve_extension_spec(args.extensions)
    web_app = create_app(
        default_config=config,
        default_extensions=selected_extensions,
        verbose=args.verbose,
    )
    print(
        f"Minimalist Agent Web UI ({config.model} @ {config.base_url})\n"
        f"Listening on http://{args.host}:{args.port}"
    )
    web_app.run(host=args.host, port=args.port, debug=args.debug, threaded=True)


if __name__ == "__main__":
    main()
