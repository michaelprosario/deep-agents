from __future__ import annotations

import re

REQUIRED_SECTIONS = (
    "Snapshot",
    "Recent News",
    "Hiring Signals",
    "Tech Stack",
    "Likely Pains",
    "Suggested Opening Angles",
    "Suggested Roles to Reach Out To",
    "Sources",
)

_CITATION = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")


def _headings(markdown: str) -> list[str]:
    return [m.group(1).strip().lower() for m in re.finditer(r"^#{1,6}\s+(.+)$", markdown, re.M)]


_SOURCES_HEADING = re.compile(r"^#{1,6}\s+Sources\b.*$", re.M | re.I)


def _split_sources(markdown: str) -> tuple[str, str]:
    """Return (body, sources_section); sources is empty if there is no Sources heading."""
    matches = list(_SOURCES_HEADING.finditer(markdown))
    if not matches:
        return markdown, ""
    last = matches[-1]
    return markdown[: last.start()], markdown[last.end() :]


def check_brief(markdown: str) -> list[str]:
    """Post-run citation/structure check. Returns human-readable problems (empty = ok)."""
    problems: list[str] = []
    if not markdown.strip():
        return ["Brief is empty."]

    headings = _headings(markdown)
    for section in REQUIRED_SECTIONS:
        if not any(section.lower() in h for h in headings):
            problems.append(f"Missing section: {section}")

    body, sources = _split_sources(markdown)
    cited = {int(n) for group in _CITATION.findall(body) for n in re.findall(r"\d+", group)}
    if not cited:
        problems.append("No [n] citation markers found in the brief.")

    defined = {int(n) for n in re.findall(r"^\s*(?:[-*]\s*)?\[?(\d+)[\].)]:?\s+.*https?://", sources, re.M)}
    if not defined:
        problems.append("Sources section has no numbered URLs.")
    else:
        dangling = sorted(cited - defined)
        if dangling:
            problems.append(f"Citations without a matching source: {dangling}")

    if not any("gap" in h for h in headings):
        problems.append("Missing 'Gaps' list (say what could not be found).")
    return problems
