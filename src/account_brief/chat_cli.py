from __future__ import annotations

import argparse
import sys

from .core.commands import SendChatMessageCommand
from .core.service import ChatService

HELP = """\
Ask the research agent anything, e.g. "Research Acme Corp (acme.com)". It remembers the conversation.
Commands:
  /help   show this help
  /new    start a fresh conversation (new run folder)
  /quit   leave (also /exit, Ctrl-D)
"""


def run_console(service: ChatService, *, input_fn=input, out=sys.stdout, err=sys.stderr) -> int:
    print("Account research chat. Type /help for commands.", file=out)
    while True:
        try:
            line = input_fn("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            print(file=out)
            return 0
        if not line:
            continue
        if line.startswith("/"):
            command = line.lower()
            if command in ("/quit", "/exit", "/q"):
                return 0
            if command == "/help":
                print(HELP, file=out)
            elif command == "/new":
                service.new_conversation()
                print("Started a new conversation.", file=out)
            else:
                print(f"Unknown command {line!r}. Type /help.", file=out)
            continue

        try:
            print("Working…", file=err, flush=True)
            result = service.send_message(
                SendChatMessageCommand(line), on_progress=lambda step: print(f"  · {step}", file=err, flush=True)
            )
        except KeyboardInterrupt:
            print("\n(interrupted)", file=out)
            continue
        for error in result.validation_errors:
            print(f"error: {error}", file=err)
        if not result.success or result.value is None:
            print("\n".join(result.messages), file=err)
            continue
        print(f"\nagent> {result.value.text}\n", file=out)
        print(f"(files: {result.value.run_dir})\n", file=out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="account-brief-chat", description="Chat with the account research deep agent in the terminal."
    )
    parser.parse_args(argv)

    from .infra.agent import DeepAgentChatAgent
    from .infra.config import Settings

    try:
        settings = Settings.from_env()
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    try:
        import readline  # noqa: F401  (enables line editing and history for input())
    except ImportError:
        pass

    return run_console(ChatService(DeepAgentChatAgent(settings)))


if __name__ == "__main__":
    raise SystemExit(main())
