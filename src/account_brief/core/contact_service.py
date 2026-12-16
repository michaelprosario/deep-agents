from __future__ import annotations

import re
from datetime import date, datetime, timezone
from urllib.parse import urlparse

from .commands import ResearchContactsCommand
from .ports import ContactResearchDraft, ContactResearchProvider, ProgressCallback
from .results import AppResult
from .schemas import ContactAccount, ContactEvidence, ContactReport, ContactSource, ContactTarget


def _normalize(value: str) -> str:
    return " ".join(value.casefold().split())


def _contains(text: str, phrase: str) -> bool:
    return bool(phrase.strip()) and _normalize(phrase) in _normalize(text)


def _host_matches(url: str, domain: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    domain = domain.lower().rstrip(".")
    return host == domain or host.endswith("." + domain)


def _company_name_matches(requested: str, resolved: str) -> bool:
    suffixes = {"inc", "incorporated", "corp", "corporation", "ltd", "limited", "llc", "company", "co"}
    def words(value: str) -> list[str]:
        tokens = [part.strip(".,").casefold() for part in value.split()]
        while tokens and tokens[-1] in suffixes:
            tokens.pop()
        return tokens
    return bool(words(requested)) and words(requested) == words(resolved)


def _evidence_valid(evidence: list[ContactEvidence], sources: dict[str, ContactSource], pages: dict[str, str]) -> bool:
    return bool(evidence) and all(
        item.source_id in sources
        and str(sources[item.source_id].url) in pages
        and _contains(pages[str(sources[item.source_id].url)], item.quote)
        for item in evidence
    )


def _bare_domain(value: str) -> str:
    domain = value.strip().lower().rstrip(".")
    return domain.removeprefix("www.")


def _account_error(
    command: ResearchContactsCommand, account: ContactAccount, sources: dict[str, ContactSource], pages: dict[str, str]
) -> str | None:
    if not account.name.strip() or not account.domain.strip():
        return "the research result did not include a company name and domain."
    if ResearchContactsCommand(command.company, command.services, account.domain).validate():
        return "the resolved domain is not a valid hostname."
    if not _company_name_matches(command.company, account.name):
        return f"the resolved company name '{account.name}' does not match '{command.company}'."
    if command.domain and _bare_domain(account.domain) != _bare_domain(command.domain):
        return f"the resolved domain '{account.domain}' does not match the supplied domain '{command.domain}'."
    if not _evidence_valid(account.evidence, sources, pages):
        return "an account evidence quote was not found in the fetched page it cites."
    if not any(
        _host_matches(str(sources[item.source_id].url), _bare_domain(account.domain))
        and _contains(item.quote, account.name)
        for item in account.evidence
    ):
        return f"no quote containing '{account.name}' came from a fetched page on {account.domain}."
    return None


def _current_affiliation(
    target: ContactTarget, sources: dict[str, ContactSource], domain: str, cutoff: date, today: date
) -> bool:
    relevant = [
        (item, sources[item.source_id])
        for item in target.affiliation_evidence
        if item.source_id in sources
        and _contains(item.quote, target.name)
        and _contains(item.quote, target.title)
        and _contains(item.quote, target.employer)
    ]
    for _, profile_source in relevant:
        if str(profile_source.url) != str(target.profile_url):
            continue
        if profile_source.published and cutoff <= profile_source.published <= today:
            return True
        if profile_source.published is None:
            for _, corroboration in relevant:
                if (
                    corroboration.published and cutoff <= corroboration.published <= today
                    and _host_matches(str(profile_source.url), domain) != _host_matches(str(corroboration.url), domain)
                ):
                    return True
    return False


def _validate_report(command: ResearchContactsCommand, draft: ContactResearchDraft) -> AppResult[ContactReport]:
    research = draft.research
    if research.clarification:
        return AppResult.fail(f"Clarification needed: {research.clarification}")
    if draft.search_successes < 1:
        return AppResult.fail("Research failed: no search request returned usable results.")
    if research.account is None:
        return AppResult.fail("Could not uniquely resolve the account; provide a domain or business unit.")

    sources = {source.id: source for source in research.sources}
    if len(sources) != len(research.sources) or any(not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", key) for key in sources):
        return AppResult.fail("Invalid research result: source IDs must be unique and use letters, numbers, - or _ .")
    today = datetime.now(timezone.utc).date()
    warnings = list(draft.warnings)
    for source_id, source in list(sources.items()):
        text = draft.pages.get(str(source.url))
        if not text or source.observed != today:
            return AppResult.fail(f"Invalid research result: source {source.id} was not fetched in this run.")
        if source.published and (source.published > today or source.published.isoformat() not in text):
            warnings.append(
                f"Source {source.id} had an unsupported publication date; it was treated as unknown."
            )
            sources[source_id] = source.model_copy(update={"published": None})

    account = research.account
    account_error = _account_error(command, account, sources, draft.pages)
    if account_error:
        return AppResult.fail(f"Could not verify the account: {account_error}")
    if not research.role_recommendations:
        return AppResult.fail("Invalid research result: no role recommendations were provided.")
    for role in research.role_recommendations:
        if not all((role.role_type.strip(), role.rationale.strip(), role.purchase_role_hypothesis.strip())) or any(
            not title.strip() for title in role.title_variants
        ):
            return AppResult.fail("Invalid research result: a role recommendation is incomplete.")
        if role.evidence and not _evidence_valid(role.evidence, sources, draft.pages):
            return AppResult.fail("Invalid research result: a role recommendation has unsupported evidence.")

    gaps = list(research.gaps)
    eligible: list[ContactTarget] = []
    seen: dict[str, tuple[str, str, str]] = {}
    ambiguous: set[str] = set()
    try:
        cutoff = today.replace(year=today.year - 1)
    except ValueError:
        cutoff = today.replace(year=today.year - 1, day=28)
    for target in research.targets:
        name_key = _normalize(target.name)
        identity = (str(target.profile_url), _normalize(target.title), _normalize(target.employer))
        if name_key in seen and seen[name_key] != identity:
            ambiguous.add(name_key)
        seen[name_key] = identity
    for target in research.targets:
        name_key = _normalize(target.name)
        refs = target.affiliation_evidence + target.role_evidence + target.expertise_evidence
        valid = (
            all((target.name.strip(), target.title.strip(), target.employer.strip(), target.role_type.strip(),
                 target.rationale.strip(), target.purchase_role_hypothesis.strip()))
            and name_key not in ambiguous
            and _normalize(target.employer) == _normalize(account.name)
            and any(_normalize(target.role_type) == _normalize(role.role_type) for role in research.role_recommendations)
            and _evidence_valid(refs, sources, draft.pages)
            and _contains(draft.pages.get(str(target.profile_url), ""), target.name)
            and any(str(source.url) == str(target.profile_url) for source in sources.values())
            and _current_affiliation(target, sources, account.domain, cutoff, today)
            and any(_contains(item.quote, target.title) for item in target.role_evidence)
        )
        if not valid:
            gaps.append("Excluded a candidate: identity, current role or evidence could not be verified.")
        elif not any(_normalize(existing.name) == name_key for existing in eligible):
            eligible.append(target)

    # Preserve the researcher's relevance order while preferring coverage of different roles.
    ranked: list[ContactTarget] = []
    remaining = eligible[:]
    covered: set[str] = set()
    while remaining and len(ranked) < 5:
        index = next((i for i, t in enumerate(remaining) if _normalize(t.role_type) not in covered), 0)
        target = remaining.pop(index)
        ranked.append(target)
        covered.add(_normalize(target.role_type))
    for role in research.role_recommendations:
        if _normalize(role.role_type) not in covered:
            gaps.append(f"No verified target found for {role.role_type}.")
    if len(ranked) < 3:
        gaps.append(f"Only {len(ranked)} verified targets found; review the role recommendations.")
    if remaining:
        gaps.append(f"{len(remaining)} additional eligible candidates omitted by the five-target limit.")
    if warnings:
        gaps.extend(warnings)
    used = {item.source_id for item in account.evidence}
    for role in research.role_recommendations:
        used.update(item.source_id for item in role.evidence)
    for target in ranked:
        used.update(item.source_id for item in (
            target.affiliation_evidence + target.role_evidence + target.expertise_evidence
        ))
    report = ContactReport(
        account=account, role_recommendations=research.role_recommendations, targets=ranked,
        gaps=gaps, sources=[source for source in sources.values() if source.id in used], services=command.services,
        researched_at=datetime.now(timezone.utc), status="partial" if warnings else "complete", warnings=warnings,
    )
    return AppResult.ok(report)


class ContactResearchService:
    def __init__(self, provider: ContactResearchProvider) -> None:
        self._provider = provider

    def research(
        self, command: ResearchContactsCommand, on_progress: ProgressCallback | None = None
    ) -> AppResult[ContactReport]:
        errors = command.validate()
        if errors:
            return AppResult.fail("Invalid command.", validation_errors=errors)
        try:
            draft = self._provider.research(command, on_progress)
        except Exception as exc:
            return AppResult.fail(f"Contact research failed: {exc}")
        return _validate_report(command, draft)
