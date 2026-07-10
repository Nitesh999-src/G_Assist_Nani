"""Command-line entry point.

Usage:
    python -m gnani_bot scrape   # Phase 1: build the knowledge base
    python -m gnani_bot chat     # Phases 2+3: interactive Gnani Assist
"""

import argparse
import logging
import sys

from .config import ConfigError, Settings
from .prompts import KnowledgeBaseMissingError
from .scraper import ScrapeError, scrape_all

BANNER = """\
Gnani Assist — ask me anything about Gnani.ai
Commands: /reset (clear history), /exit (quit)
"""


def _run_scrape() -> int:
    try:
        path = scrape_all()
    except ScrapeError as exc:
        logging.getLogger(__name__).error("Scrape failed: %s", exc)
        return 1
    print(f"Knowledge base ready: {path}")
    return 0


def _run_chat() -> int:
    from .chatbot import ChatbotError, GnaniChatbot  # defer: needs API key

    try:
        settings = Settings.from_env()
        bot = GnaniChatbot(settings)
    except (ConfigError, KnowledgeBaseMissingError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(BANNER)
    with bot:
        while True:
            try:
                user_input = input("you> ").strip()
            except (EOFError, KeyboardInterrupt):
                print("\nbye!")
                return 0

            match user_input.lower():
                case "":
                    continue
                case "/exit" | "/quit":
                    print("bye!")
                    return 0
                case "/reset":
                    bot.reset()
                    print("(history cleared)")
                    continue

            try:
                reply = bot.ask(user_input)
            except ChatbotError as exc:
                print(f"error: {exc}", file=sys.stderr)
                continue

            print(f"\ngnani> {reply.text}\n")
            print(
                f"       [{reply.latency_seconds:.2f}s | prompt {reply.prompt_tokens} "
                f"tok, {reply.cached_tokens} cached | reply {reply.completion_tokens} tok]\n"
            )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="gnani_bot",
        description="Gnani.ai knowledge chatbot (scrape once, chat forever).",
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="enable debug logging"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("scrape", help="Phase 1: capture gnani.ai into data/")
    subparsers.add_parser("chat", help="Phases 2+3: chat with Gnani Assist")

    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    match args.command:
        case "scrape":
            return _run_scrape()
        case "chat":
            return _run_chat()
        case _:  # pragma: no cover - argparse enforces choices
            parser.error(f"unknown command {args.command!r}")
            return 2


if __name__ == "__main__":
    raise SystemExit(main())
