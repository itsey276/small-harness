"""Unit and integration tests for the Flask chat interface."""

from __future__ import annotations

import json
import unittest
from types import SimpleNamespace
from typing import Any

from agent import Agent
from agent_config import AgentConfig
from app import create_app


class FakeResponsesAPI:
    """Deterministic stub for client.responses.create."""

    def __init__(self, scripted_responses: list[Any]) -> None:
        self._responses = list(scripted_responses)
        self.calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if not self._responses:
            return SimpleNamespace(
                output=[
                    SimpleNamespace(
                        type="message",
                        role="assistant",
                        content=[SimpleNamespace(text="Fallback reply")],
                    )
                ],
                output_text="Fallback reply",
                usage=SimpleNamespace(total_tokens=120),
            )
        next_item = self._responses.pop(0)
        if isinstance(next_item, Exception):
            raise next_item
        return next_item


def _make_fake_agent_factory(scripted_responses: list[Any]):
    """Build an agent_factory that injects FakeResponsesAPI without needing UF_API_KEY."""
    fake_api = FakeResponsesAPI(scripted_responses)

    def factory(config: AgentConfig, extensions: list[str], verbose: bool) -> Agent:
        cfg = AgentConfig(
            model=config.model,
            base_url=config.base_url,
            api_key="test-key",
            instructions=config.instructions,
            max_steps=config.max_steps,
            context_window=config.context_window,
            auto_compact=config.auto_compact,
            compaction_threshold=config.compaction_threshold,
            compaction_keep_recent=config.compaction_keep_recent,
        )
        agent = Agent(config=cfg, extensions=extensions, verbose=verbose)
        agent.client = SimpleNamespace(responses=fake_api)
        return agent

    return factory, fake_api


def _parse_sse(raw_bytes: bytes) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    text = raw_bytes.decode("utf-8")
    for block in text.split("\n\n"):
        block = block.strip()
        if not block or block.startswith(":"):
            continue
        event_name = "message"
        data_lines: list[str] = []
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].strip())
        if data_lines:
            events.append((event_name, json.loads("\n".join(data_lines))))
    return events


class FlaskChatAppTests(unittest.TestCase):
    def test_index_and_config(self) -> None:
        app = create_app()
        client = app.test_client()

        resp = client.get("/")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn("Minimalist Agent", html)
        self.assertIn("static/app.js", html)
        self.assertIn("static/styles.css", html)

        cfg_resp = client.get("/api/config")
        self.assertEqual(cfg_resp.status_code, 200)
        cfg = cfg_resp.get_json()
        self.assertEqual(cfg["default_model"], "gpt-oss-120b")
        ext_names = {ext["name"] for ext in cfg["extensions"]}
        self.assertIn("tavily_search", ext_names)
        self.assertIn("web_fetch", ext_names)
        self.assertIn("pdf_to_text", ext_names)
        core_names = {tool["name"] for tool in cfg["core_tools"]}
        self.assertIn("list_files", core_names)
        self.assertIn("edit_file", core_names)

    def test_markdown_assets_served(self) -> None:
        app = create_app()
        client = app.test_client()

        resp = client.get("/")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn("static/markdown.js", html)
        self.assertIn("static/app.js", html)
        self.assertLess(html.index("static/markdown.js"), html.index("static/app.js"))

        with client.get("/static/markdown.js") as md_resp:
            self.assertEqual(md_resp.status_code, 200)
            self.assertIn("renderMarkdown", md_resp.get_data(as_text=True))

    def test_session_crud_and_settings_validation(self) -> None:
        app = create_app()
        client = app.test_client()

        create_resp = client.post("/api/sessions", json={"extensions": ["web_fetch"]})
        self.assertEqual(create_resp.status_code, 201)
        session = create_resp.get_json()
        sid = session["id"]
        self.assertEqual(session["config"]["extensions"], ["web_fetch"])
        self.assertIn("fetch_url", session["active_tools"])
        self.assertNotIn("web_search", session["active_tools"])

        patch_resp = client.patch(
            f"/api/sessions/{sid}",
            json={"model": "custom-model", "max_steps": 6, "extensions": []},
        )
        self.assertEqual(patch_resp.status_code, 200)
        updated = patch_resp.get_json()
        self.assertEqual(updated["config"]["model"], "custom-model")
        self.assertEqual(updated["config"]["max_steps"], 6)
        self.assertEqual(updated["config"]["extensions"], [])
        self.assertNotIn("fetch_url", updated["active_tools"])

        bad_patch = client.patch(
            f"/api/sessions/{sid}",
            json={"extensions": ["does_not_exist"]},
        )
        self.assertEqual(bad_patch.status_code, 400)

        list_resp = client.get("/api/sessions")
        self.assertEqual(len(list_resp.get_json()["sessions"]), 1)

        del_resp = client.delete(f"/api/sessions/{sid}")
        self.assertEqual(del_resp.status_code, 200)
        self.assertEqual(client.get(f"/api/sessions/{sid}").status_code, 404)

    def test_chat_with_tool_call_and_stream_events(self) -> None:
        tool_call_resp = SimpleNamespace(
            output=[
                SimpleNamespace(
                    type="function_call",
                    call_id="call_1",
                    name="list_files",
                    arguments='{"path": "."}',
                )
            ],
            output_text="",
            usage=SimpleNamespace(total_tokens=250),
        )
        final_resp = SimpleNamespace(
            output=[
                SimpleNamespace(
                    type="message",
                    role="assistant",
                    content=[SimpleNamespace(text="Found project files including app.py.")],
                )
            ],
            output_text="Found project files including app.py.",
            usage=SimpleNamespace(total_tokens=410),
        )

        factory, fake_api = _make_fake_agent_factory([tool_call_resp, final_resp])
        app = create_app(agent_factory=factory)
        client = app.test_client()

        sid = client.post("/api/sessions", json={}).get_json()["id"]

        stream_resp = client.post(
            f"/api/sessions/{sid}/stream",
            json={"message": "List workspace files"},
        )
        self.assertEqual(stream_resp.status_code, 200)
        self.assertTrue(stream_resp.mimetype.startswith("text/event-stream"))

        events = _parse_sse(stream_resp.get_data())
        event_names = [name for name, _ in events]
        self.assertIn("user_message", event_names)
        self.assertIn("step", event_names)
        self.assertIn("tool_call", event_names)
        self.assertIn("tool_result", event_names)
        self.assertIn("usage", event_names)
        self.assertEqual(event_names[-1], "done")

        tool_call_data = next(data for name, data in events if name == "tool_call")
        self.assertEqual(tool_call_data["name"], "list_files")
        tool_result_data = next(data for name, data in events if name == "tool_result")
        self.assertIn("app.py", tool_result_data["output"])

        done_data = events[-1][1]
        self.assertEqual(done_data["reply"], "Found project files including app.py.")
        self.assertEqual(done_data["stats"]["estimated_tokens"], 410)
        self.assertEqual(len(fake_api.calls), 2)

        detail = client.get(f"/api/sessions/{sid}").get_json()
        self.assertEqual(detail["title"], "List workspace files")
        self.assertEqual(len(detail["messages"]), 2)
        self.assertEqual(detail["messages"][1]["tools"][0]["status"], "done")

    def test_sync_chat_compact_and_reset(self) -> None:
        resp_1 = SimpleNamespace(
            output=[
                SimpleNamespace(
                    type="message",
                    role="assistant",
                    content=[SimpleNamespace(text="First answer.")],
                )
            ],
            output_text="First answer.",
            usage=SimpleNamespace(total_tokens=300),
        )
        resp_2 = SimpleNamespace(
            output=[
                SimpleNamespace(
                    type="message",
                    role="assistant",
                    content=[SimpleNamespace(text="Second answer.")],
                )
            ],
            output_text="Second answer.",
            usage=SimpleNamespace(total_tokens=600),
        )
        summary_resp = SimpleNamespace(
            output=[],
            output_text="Summary of earlier turns.",
            usage=SimpleNamespace(total_tokens=100),
        )

        factory, _ = _make_fake_agent_factory([resp_1, resp_2, summary_resp])
        app = create_app(agent_factory=factory)
        client = app.test_client()

        sid = client.post("/api/sessions", json={}).get_json()["id"]

        r1 = client.post(f"/api/sessions/{sid}/chat", json={"message": "Turn one"})
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r1.get_json()["reply"], "First answer.")

        r2 = client.post(f"/api/sessions/{sid}/chat", json={"message": "Turn two"})
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r2.get_json()["reply"], "Second answer.")

        compact_resp = client.post(f"/api/sessions/{sid}/compact")
        self.assertEqual(compact_resp.status_code, 200)
        compact_data = compact_resp.get_json()
        self.assertTrue(compact_data["compacted"])
        self.assertEqual(compact_data["stats"]["compaction_count"], 1)

        reset_resp = client.post(f"/api/sessions/{sid}/reset")
        self.assertEqual(reset_resp.status_code, 200)
        reset_data = reset_resp.get_json()
        self.assertEqual(reset_data["messages"], [])
        self.assertEqual(reset_data["title"], "New Chat")

    def test_missing_api_key_returns_clean_error(self) -> None:
        cfg = AgentConfig(api_key=None, api_key_env="MISSING_TEST_KEY_999")
        app = create_app(default_config=cfg)
        client = app.test_client()

        sid = client.post("/api/sessions", json={}).get_json()["id"]
        resp = client.post(f"/api/sessions/{sid}/chat", json={"message": "Hello"})
        self.assertEqual(resp.status_code, 500)
        data = resp.get_json()
        self.assertEqual(data["type"], "error")
        self.assertIn("MISSING_TEST_KEY_999", data["error"])


if __name__ == "__main__":
    unittest.main()
