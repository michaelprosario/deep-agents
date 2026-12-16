from __future__ import annotations

import argparse
import sys

from .core.commands import GenerateBriefCommand
from .core.service import AccountBriefService


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="account-brief", description="Generate a researched account brief.")
    parser.add_argument("company", help="Company name, e.g. 'Acme Corp'")
    parser.add_argument("--domain", help="Company domain, e.g. acme.com (avoids researching the wrong company)")
    parser.add_argument("--seller-context", help="What you sell; ties pains and angles to your product")
    args = parser.parse_args(argv)

    command = GenerateBriefCommand(args.company, args.domain, args.seller_context)

    from .infra.agent import DeepAgentBriefGenerator
    from .infra.config import Settings

    try:
        settings = Settings.from_env()
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    service = AccountBriefService(DeepAgentBriefGenerator(settings))
    print("Working…", file=sys.stderr, flush=True)
    result = service.generate_brief(command, on_progress=lambda line: print(f"  · {line}", file=sys.stderr))

    for error in result.validation_errors:
        print(f"error: {error}", file=sys.stderr)
    if not result.success or result.value is None:
        print("\n".join(result.messages), file=sys.stderr)
        return 1

    output = result.value
    for warning in output.warnings:
        print(f"warning: {warning}", file=sys.stderr)
    print(f"\nBrief:    {output.draft.run_dir}/brief.md")
    print(f"Findings: {output.draft.run_dir}/findings/*.json")
    return 0 if not output.warnings else 3


if __name__ == "__main__":
    raise SystemExit(main())
