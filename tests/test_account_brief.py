import io

from account_brief.chat_cli import run_console
from account_brief.core.commands import GenerateBriefCommand, SendChatMessageCommand
from account_brief.core.ports import BriefDraft, ChatReply
from account_brief.core.schemas import ResearchFindings
from account_brief.core.service import AccountBriefService, ChatService
from account_brief.core.validation import check_brief
from account_brief.infra.tools import detect_signatures, html_to_text

GOOD_BRIEF = """# Account Brief: Acme
## Snapshot
Acme makes anvils [1].
## Recent News (last 90 days)
Raised funding [2].
## Hiring Signals
Hiring SREs [3].
## Tech Stack
Uses Cloudflare [1].
## Likely Pains (hypotheses)
Scaling [3].
## Suggested Opening Angles (hypotheses)
Reliability [3].
## Gaps
No pricing info found.
## Sources
[1] https://acme.com
[2] https://news.example.com/acme
[3] https://acme.com/careers
"""


class FakeGenerator:
    def __init__(self, brief: str, errors: list[str] | None = None, boom: bool = False):
        self.brief, self.errors, self.boom = brief, errors or [], boom

    def generate(self, command, on_progress=None):
        if self.boom:
            raise RuntimeError("api down")
        return BriefDraft(self.brief, load_errors=self.errors)


def test_good_brief_has_no_problems():
    assert check_brief(GOOD_BRIEF) == []


def test_brief_without_citations_or_sources_is_flagged():
    problems = check_brief("# Brief\n## Snapshot\nAcme is great.\n")
    assert "No [n] citation markers found in the brief." in problems
    assert "Sources section has no numbered URLs." in problems
    assert "Missing section: Hiring Signals" in problems


def test_dangling_citation_is_flagged():
    problems = check_brief(GOOD_BRIEF.replace("Raised funding [2].", "Raised funding [9]."))
    assert any("[9]" in p for p in problems)


def test_findings_require_source_url():
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        ResearchFindings.model_validate(
            {"topic": "news", "summary": "s", "findings": [{"claim": "c", "evidence": "e", "confidence": "high"}]}
        )


def test_service_rejects_blank_company():
    result = AccountBriefService(FakeGenerator(GOOD_BRIEF)).generate_brief(GenerateBriefCommand(" "))
    assert not result.success and result.validation_errors


def test_service_rejects_bad_domain():
    result = AccountBriefService(FakeGenerator(GOOD_BRIEF)).generate_brief(GenerateBriefCommand("Acme", "https://acme.com/x"))
    assert not result.success


def test_service_success_and_warnings():
    ok = AccountBriefService(FakeGenerator(GOOD_BRIEF)).generate_brief(GenerateBriefCommand("Acme", "acme.com"))
    assert ok.success and ok.value.warnings == []

    warned = AccountBriefService(FakeGenerator(GOOD_BRIEF, ["findings/x.json is invalid"])).generate_brief(
        GenerateBriefCommand("Acme")
    )
    assert warned.success and warned.value.warnings == ["findings/x.json is invalid"]


def test_service_reports_generator_failure_and_empty_brief():
    failed = AccountBriefService(FakeGenerator("", boom=True)).generate_brief(GenerateBriefCommand("Acme"))
    assert not failed.success and "api down" in failed.messages[0]
    empty = AccountBriefService(FakeGenerator("")).generate_brief(GenerateBriefCommand("Acme"))
    assert not empty.success


def test_detect_signatures_from_html_and_headers():
    html = '<script src="https://js.stripe.com/v3"></script><script src="/_next/static/a.js"></script>'
    found = {t["technology"]: t for t in detect_signatures(html, {"Server": "cloudflare", "CF-Ray": "abc"})}
    assert {"Stripe", "Next.js", "Cloudflare"} <= found.keys()
    assert "homepage HTML" in found["Stripe"]["seen_in"]
    assert "header" in found["Cloudflare"]["seen_in"]


def test_html_to_text_skips_scripts():
    title, text = html_to_text("<html><head><title>T</title></head><body><script>x()</script><p>Hello</p></body></html>")
    assert title == "T" and text == "Hello"


class FakeChatAgent:
    def __init__(self, text="hello", boom=False):
        self.text, self.boom, self.sent, self.resets = text, boom, [], 0

    def send(self, command, on_progress=None):
        if self.boom:
            raise RuntimeError("api down")
        self.sent.append(command.message)
        return ChatReply(self.text, run_dir="runs/chat-x")

    def reset(self):
        self.resets += 1


def test_chat_rejects_blank_message():
    result = ChatService(FakeChatAgent()).send_message(SendChatMessageCommand("   "))
    assert not result.success
    assert result.validation_errors == ["Message must not be empty."]


def test_chat_reports_agent_failure_and_empty_reply():
    assert "api down" in ChatService(FakeChatAgent(boom=True)).send_message(SendChatMessageCommand("hi")).messages[0]
    assert not ChatService(FakeChatAgent(text=" ")).send_message(SendChatMessageCommand("hi")).success


def test_console_routes_messages_and_commands():
    agent = FakeChatAgent("Acme makes anvils [1].")
    lines = iter(["", "/help", "research Acme", "/new", "/bogus", "/quit"])
    out, err = io.StringIO(), io.StringIO()
    code = run_console(ChatService(agent), input_fn=lambda _: next(lines), out=out, err=err)
    assert code == 0
    assert agent.sent == ["research Acme"] and agent.resets == 1
    assert "agent> Acme makes anvils [1]." in out.getvalue()
    assert "Unknown command" in out.getvalue()


def test_console_exits_on_eof():
    def eof(_):
        raise EOFError

    assert run_console(ChatService(FakeChatAgent()), input_fn=eof, out=io.StringIO(), err=io.StringIO()) == 0
