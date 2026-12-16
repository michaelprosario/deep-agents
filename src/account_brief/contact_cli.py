from __future__ import annotations

import argparse
import os
import re
import sys
import tempfile
from pathlib import Path

from .core.commands import ResearchContactsCommand
from .core.contact_service import ContactResearchService
from .core.schemas import ContactEvidence, ContactReport


def _citations(evidence: list[ContactEvidence]) -> str:
    return " ".join(f"[{item.source_id}]" for item in evidence)


def render_report(report: ContactReport) -> str:
    assert report.account is not None
    lines = [
        f"# Contact Targets: {report.account.name} ({report.account.domain})",
        f"Researched: {report.researched_at.isoformat()} | Status: {report.status}",
        f"Services: {report.services}",
        f"Account evidence: {_citations(report.account.evidence)}",
        "",
        "Buying influence is a hypothesis; verify before outreach.",
        "",
        "## Role Recommendations",
    ]
    for role in report.role_recommendations:
        lines.extend([
            f"### {role.role_type}",
            f"Titles: {', '.join(role.title_variants)}",
            f"Rationale hypothesis: {role.rationale} {_citations(role.evidence)}",
            f"Purchase role hypothesis: {role.purchase_role_hypothesis}",
            "",
        ])
    lines.append("## Targets")
    if not report.targets:
        lines.append("No verified targets found.")
    for index, target in enumerate(report.targets, 1):
        lines.extend([
            f"### {index}. {target.name}",
            f"{target.title}, {target.employer} {_citations(target.affiliation_evidence)}",
            f"Profile: {target.profile_url}",
            f"Role: {target.role_type}; confidence: {target.confidence} {_citations(target.role_evidence)}",
            f"Purchase role hypothesis: {target.purchase_role_hypothesis}",
            f"Rationale: {target.rationale} {_citations(target.role_evidence + target.expertise_evidence)}",
            "",
        ])
    lines.extend(["", "## Gaps and Warnings"])
    lines.extend(f"- {gap}" for gap in report.gaps)
    if not report.gaps:
        lines.append("- None reported.")
    lines.extend(["", "## Sources"])
    for source in report.sources:
        published = source.published.isoformat() if source.published else "unknown"
        lines.append(f"[{source.id}] {source.title}: {source.url} (published: {published}; observed: {source.observed})")
    return "\n".join(lines) + "\n"


def _write_report(report: ContactReport, runs_dir: Path) -> Path:
    runs_dir.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "-", report.account.name.lower()).strip("-") or "account"
    run_dir = Path(tempfile.mkdtemp(prefix=f"contacts-{slug}-", dir=runs_dir))
    for name, content in (
        ("contact_targets.json", report.model_dump_json(indent=2) + "\n"),
        ("contact_targets.md", render_report(report)),
    ):
        fd = os.open(run_dir / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            file.write(content)
    return run_dir


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="contact-targets", description="Research potential account contacts.")
    parser.add_argument("company", help="Target company name")
    parser.add_argument("--services", required=True, help="Services offered and whom they help")
    parser.add_argument("--domain", help="Company domain, e.g. acme.com")
    parser.add_argument("--geography", help="Target geography")
    parser.add_argument("--business-unit", help="Target business unit")
    parser.add_argument("--initiative", help="Target initiative")
    parser.add_argument("--account-context", type=Path, help="Path to an existing account brief or findings (untrusted leads)")
    args = parser.parse_args(argv)
    context = None
    if args.account_context:
        try:
            if args.account_context.stat().st_size > 100_000:
                raise ValueError("Account context exceeds 100 KB.")
            context = args.account_context.read_text(encoding="utf-8")
        except (OSError, UnicodeError, ValueError) as exc:
            print(f"error: Cannot read account context: {exc}", file=sys.stderr)
            return 2
    command = ResearchContactsCommand(
        company=args.company, services=args.services, domain=args.domain, geography=args.geography,
        business_unit=args.business_unit, initiative=args.initiative, account_context=context,
    )
    errors = command.validate()
    if errors:
        for error in errors:
            print(f"error: {error}", file=sys.stderr)
        return 2

    from .infra.config import Settings
    from .infra.contact_agent import ContactDeepAgentProvider

    try:
        settings = Settings.from_env()
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    result = ContactResearchService(ContactDeepAgentProvider(settings)).research(
        command, on_progress=lambda line: print(f"  · {line}", file=sys.stderr)
    )
    if not result.success or result.value is None:
        for message in result.messages + result.validation_errors:
            print(f"error: {message}", file=sys.stderr)
        return 1
    report = result.value
    try:
        run_dir = _write_report(report, settings.runs_dir)
    except OSError as exc:
        print(f"error: Could not write contact report: {exc}", file=sys.stderr)
        return 1
    for warning in report.warnings:
        print(f"warning: {warning}", file=sys.stderr)
    print(f"Report: {run_dir / 'contact_targets.md'}")
    print(f"Data:   {run_dir / 'contact_targets.json'}")
    return 3 if report.status == "partial" else 0


if __name__ == "__main__":
    raise SystemExit(main())
