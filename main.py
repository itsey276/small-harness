"""CLI entry point for the minimalist agent harness."""

from __future__ import annotations

import argparse
import sys

from agent import Agent
from agent_config import AgentConfig
from extensions import list_extensions


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the minimalist agent harness (OpenAI Responses API)."
    )
    parser.add_argument(
        "prompt",
        nargs="?",
        help="Single prompt to run. Omit to start an interactive session.",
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
        "-q",
        "--quiet",
        action="store_true",
        help="Suppress tool call logs on stderr.",
    )
    return parser.parse_args()


def resolve_extensions(spec: str) -> list[str]:
    cleaned = spec.strip().lower()
    if not cleaned or cleaned == "none":
        return []
    if cleaned == "all":
        return list_extensions()
    return [name.strip() for name in spec.split(",") if name.strip()]


def main() -> int:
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

    selected_extensions = resolve_extensions(args.extensions)
    agent = Agent(
        config=config,
        extensions=selected_extensions,
        verbose=not args.quiet,
    )

    if args.prompt:
        print(agent.run(args.prompt))
        return 0

    print(
        f"Minimalist Agent ({config.model} @ {config.base_url})\n"
        "Type 'exit' or 'quit' to stop, '/reset' to clear history, '/compact' to compact context."
    )
    while True:
        try:
            user_input = input("\nYou> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not user_input:
            continue
        if user_input.lower() in {"exit", "quit"}:
            break
        if user_input == "/reset":
            agent.reset()
            print("Conversation history cleared.")
            continue
        if user_input == "/compact":
            if agent.compact(force=True, reason="manual /compact"):
                print("Conversation history compacted.")
            else:
                print("Nothing to compact.")
            continue

        reply = agent.run(user_input)
        print(f"\nAgent> {reply}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
