"""Tool registry and built-in tools for the minimalist agent harness."""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

MAX_OUTPUT_CHARS = 20_000


@dataclass
class Tool:
    """A single callable tool exposed to the model via the Responses API."""

    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[..., Any]

    def to_schema(self) -> dict[str, Any]:
        """Return the tool definition in OpenAI Responses API format."""
        return {
            "type": "function",
            "name": self.name,
            "description": self.description,
            "parameters": self.parameters,
        }


class ToolRegistry:
    """Registry that stores tools, emits API schemas, and dispatches calls."""

    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def add(self, tool: Tool) -> None:
        self._tools[tool.name] = tool

    def register(
        self,
        name: str,
        description: str,
        parameters: dict[str, Any],
    ) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        """Decorator to register a Python function as an agent tool."""

        def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
            self.add(
                Tool(
                    name=name,
                    description=description,
                    parameters=parameters,
                    handler=func,
                )
            )
            return func

        return decorator

    def schemas(self) -> list[dict[str, Any]]:
        """Return Responses API tool schemas for all registered tools."""
        return [tool.to_schema() for tool in self._tools.values()]

    def execute(self, name: str, arguments: str | dict[str, Any]) -> str:
        """Execute a registered tool by name and return a string result."""
        tool = self._tools.get(name)
        if tool is None:
            return f"Error: unknown tool '{name}'."

        if isinstance(arguments, str):
            try:
                parsed_args = json.loads(arguments) if arguments.strip() else {}
            except json.JSONDecodeError as exc:
                return f"Error: invalid JSON arguments for '{name}': {exc}"
        else:
            parsed_args = arguments

        if not isinstance(parsed_args, dict):
            return f"Error: arguments for '{name}' must be a JSON object."

        try:
            result = tool.handler(**parsed_args)
        except Exception as exc:
            return f"Error executing '{name}': {type(exc).__name__}: {exc}"

        if isinstance(result, str):
            output = result
        else:
            output = json.dumps(result, default=str)

        if len(output) > MAX_OUTPUT_CHARS:
            output = output[:MAX_OUTPUT_CHARS] + "\n... [output truncated]"
        return output


def create_default_registry() -> ToolRegistry:
    """Create a registry pre-populated with basic file and shell tools."""
    registry = ToolRegistry()

    @registry.register(
        name="list_files",
        description="List files and directories at the given path.",
        parameters={
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Directory path to list (defaults to '.').",
                }
            },
            "required": [],
            "additionalProperties": False,
        },
    )
    def list_files(path: str = ".") -> str:
        target = Path(path)
        if not target.exists():
            return f"Error: path '{path}' does not exist."
        if not target.is_dir():
            return f"Error: path '{path}' is not a directory."
        entries = sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name))
        lines = [f"{entry.name}/" if entry.is_dir() else entry.name for entry in entries]
        return "\n".join(lines) if lines else "(empty directory)"

    @registry.register(
        name="read_file",
        description="Read the UTF-8 text contents of a file.",
        parameters={
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path to the file to read.",
                }
            },
            "required": ["path"],
            "additionalProperties": False,
        },
    )
    def read_file(path: str) -> str:
        target = Path(path)
        if not target.exists():
            return f"Error: file '{path}' does not exist."
        if not target.is_file():
            return f"Error: '{path}' is not a file."
        return target.read_text(encoding="utf-8")

    @registry.register(
        name="write_file",
        description="Write UTF-8 text content to a file, creating parent directories if needed.",
        parameters={
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path to the file to write.",
                },
                "content": {
                    "type": "string",
                    "description": "Full text content to write to the file.",
                },
            },
            "required": ["path", "content"],
            "additionalProperties": False,
        },
    )
    def write_file(path: str, content: str) -> str:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return f"Wrote {len(content)} characters to '{path}'."

    @registry.register(
        name="edit_file",
        description=(
            "Edit a file by replacing an exact text match without rewriting the whole file. "
            "By default, old_text must match exactly once; set replace_all to true to replace every occurrence."
        ),
        parameters={
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path to the file to edit.",
                },
                "old_text": {
                    "type": "string",
                    "description": "Exact existing text to replace.",
                },
                "new_text": {
                    "type": "string",
                    "description": "Replacement text (empty string to delete old_text).",
                },
                "replace_all": {
                    "type": "boolean",
                    "description": "Replace all occurrences instead of requiring a single unique match (default false).",
                },
            },
            "required": ["path", "old_text", "new_text"],
            "additionalProperties": False,
        },
    )
    def edit_file(
        path: str,
        old_text: str,
        new_text: str,
        replace_all: bool = False,
    ) -> str:
        target = Path(path)
        if not target.exists():
            return f"Error: file '{path}' does not exist."
        if not target.is_file():
            return f"Error: '{path}' is not a file."
        if not old_text:
            return "Error: 'old_text' must not be empty."

        content = target.read_text(encoding="utf-8")
        count = content.count(old_text)
        if count == 0:
            return f"Error: 'old_text' was not found in '{path}'."
        if count > 1 and not replace_all:
            return (
                f"Error: 'old_text' matched {count} times in '{path}'. "
                "Provide more surrounding context to make it unique, or set replace_all=true."
            )

        updated = (
            content.replace(old_text, new_text)
            if replace_all
            else content.replace(old_text, new_text, 1)
        )
        target.write_text(updated, encoding="utf-8")
        replaced = count if replace_all else 1
        return f"Replaced {replaced} occurrence(s) in '{path}'."

    @registry.register(
        name="run_shell",
        description="Run a shell command and return its exit code, stdout, and stderr.",
        parameters={
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "description": "Shell command to execute.",
                },
                "timeout": {
                    "type": "integer",
                    "description": "Timeout in seconds (default 30).",
                },
            },
            "required": ["command"],
            "additionalProperties": False,
        },
    )
    def run_shell(command: str, timeout: int = 30) -> str:
        completed = subprocess.run(
            command,
            shell=True,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        parts = [f"exit_code: {completed.returncode}"]
        if completed.stdout:
            parts.append(f"stdout:\n{completed.stdout.rstrip()}")
        if completed.stderr:
            parts.append(f"stderr:\n{completed.stderr.rstrip()}")
        return "\n".join(parts)

    return registry
