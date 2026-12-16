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
## Suggested Roles to Reach Out To (hypotheses)
Site reliability leaders: ask about scaling challenges [3].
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


def test_missing_suggested_roles_section_is_flagged():
    brief = GOOD_BRIEF.replace("## Suggested Roles to Reach Out To (hypotheses)", "## Contacts")
    assert "Missing section: Suggested Roles to Reach Out To" in check_brief(brief)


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

    with pytest.raises(ValidationError):
        ResearchFindings.model_validate(
            {"topic": "news", "summary": "s", "findings": [
                {"claim": "c", "evidence": "e", "source_url": "not a URL", "confidence": "high"}
            ]}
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
    assert "Working…" in err.getvalue()


def test_v2_subgraph_progress_is_redacted_and_deduplicated():
    from account_brief.infra.agent import _ProgressTracker

    tracker = _ProgressTracker()
    task_event = {
        "type": "updates",
        "ns": (),
        "data": {"model": {"messages": [{
            "tool_calls": [{
                "name": "task",
                "args": {"subagent_type": "news-researcher", "description": "secret query"},
                "id": "task-1",
            }]
        }]}},
    }
    subgraph_event = {
        "type": "updates",
        "ns": ("task-1",),
        "data": {"model": {"messages": [{
            "tool_calls": [{
                "name": "web_search",
                "args": {"query": "private search query"},
                "id": "search-1",
            }]
        }]}},
    }

    task_lines = tracker.observe(task_event)
    search_lines = tracker.observe(subgraph_event)
    repeated_lines = tracker.observe(subgraph_event)

    assert task_lines == ["News: research started."]
    assert search_lines == ["News: searching public sources."]
    assert repeated_lines == []
    assert "secret query" not in " ".join(task_lines + search_lines)
    assert "private search query" not in " ".join(task_lines + search_lines)


def test_tool_result_messages_do_not_emit_generic_completion():
    from account_brief.infra.agent import _ProgressTracker

    tracker = _ProgressTracker()
    event = {
        "type": "updates",
        "ns": ("tools:search-1",),
        "data": {"model": {"messages": [{
            "tool_call_id": "search-1",
            "name": "web_search",
            "content": "https://example.com",
        }]}},
    }

    assert tracker.observe(event) == []


def test_console_exits_on_eof():
    def eof(_):
        raise EOFError

    assert run_console(ChatService(FakeChatAgent()), input_fn=eof, out=io.StringIO(), err=io.StringIO()) == 0


def test_brief_generation_passes_role_guidance_to_agent(monkeypatch, tmp_path):
    from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
    from langchain_core.messages import AIMessage
    from langchain_core.tools import tool
    from pydantic import Field

    from account_brief.infra import agent as agent_module
    from account_brief.infra.config import Settings

    class ToolCallingModel(GenericFakeChatModel):
        seen_messages: list = Field(default_factory=list)

        def bind_tools(self, tools, **kwargs):
            return self

        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            self.seen_messages.append(messages)
            return super()._generate(messages, stop=stop, run_manager=run_manager, **kwargs)

    @tool
    def unused_tool(query: str) -> str:
        """Return a stub search result."""
        return query

    model = ToolCallingModel(
        messages=iter([
            AIMessage(content="", tool_calls=[{
                "name": "write_file",
                "args": {"file_path": "/brief.md", "content": GOOD_BRIEF},
                "id": "write-1",
                "type": "tool_call",
            }]),
            AIMessage(content="Done."),
        ]),
        disable_streaming=True,
    )
    settings = Settings(google_api_key="test", runs_dir=tmp_path)
    monkeypatch.setattr(agent_module, "_model", lambda name, settings: model)
    monkeypatch.setattr(agent_module, "build_tools", lambda settings: {
        "web_search": unused_tool, "fetch_page": unused_tool, "detect_tech_stack": unused_tool
    })

    command = GenerateBriefCommand("Acme", seller_context="We sell reliability tools")
    result = AccountBriefService(agent_module.DeepAgentBriefGenerator(settings)).generate_brief(command)

    assert result.success
    assert "Suggested Roles to Reach Out To" in result.value.draft.brief_markdown
    system_prompt = next(message.content for message in model.seen_messages[0] if message.type == "system")
    assert "low-pressure conversation starter" in system_prompt
    assert "Do not invent names or assert that a role exists" in system_prompt
    assert "We sell reliability tools" in system_prompt


def test_chat_checkpoints_research_findings_and_remembers_follow_up(monkeypatch, tmp_path):
    from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
    from langchain_core.messages import AIMessage
    from langchain_core.tools import tool
    from pydantic import Field

    from account_brief.infra import agent as agent_module
    from account_brief.infra.config import Settings

    class ToolCallingModel(GenericFakeChatModel):
        seen_messages: list = Field(default_factory=list)

        def bind_tools(self, tools, **kwargs):
            return self

        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            self.seen_messages.append(messages)
            return super()._generate(messages, stop=stop, run_manager=run_manager, **kwargs)

    @tool
    def unused_tool(query: str) -> str:
        """Return a stub search result."""
        return query

    orchestrator = ToolCallingModel(
        messages=iter([
            AIMessage(content="", tool_calls=[{
                "name": "task",
                "args": {"description": "Research Acme news", "subagent_type": "news-researcher"},
                "id": "task-1",
                "type": "tool_call",
            }]),
            AIMessage(content="Acme news was researched."),
            AIMessage(content="The news concerned Acme."),
        ]),
        disable_streaming=True,
    )
    researcher = ToolCallingModel(
        messages=iter([
            AIMessage(content="", tool_calls=[{
                "name": "ResearchFindings",
                "args": {
                    "topic": "news",
                    "summary": "Acme news",
                    "findings": [{
                        "claim": "Acme launched a product",
                        "evidence": "Company announcement",
                        "source_url": "https://example.com/news",
                        "confidence": "high",
                    }],
                    "gaps": [],
                },
                "id": "findings-1",
                "type": "tool_call",
            }]),
        ]),
        disable_streaming=True,
    )
    settings = Settings(
        google_api_key="test", orchestrator_model="orchestrator", researcher_model="researcher", runs_dir=tmp_path
    )
    monkeypatch.setattr(agent_module, "_model", lambda name, settings: orchestrator if name == "orchestrator" else researcher)
    monkeypatch.setattr(agent_module, "build_tools", lambda settings: {
        "web_search": unused_tool, "fetch_page": unused_tool, "detect_tech_stack": unused_tool
    })

    agent = agent_module.DeepAgentChatAgent(settings)
    first = agent.send(SendChatMessageCommand("Research Acme"))
    second = agent.send(SendChatMessageCommand("What was the news about?"))

    assert first.text == "Acme news was researched."
    assert second.text == "The news concerned Acme."
    system_prompt = next(message.content for message in orchestrator.seen_messages[0] if message.type == "system")
    assert "Suggested Roles to Reach Out To (hypotheses)" in system_prompt
    assert "suggested roles (labelled hypotheses)" in system_prompt
    assert any(message.content == "Acme news was researched." for message in orchestrator.seen_messages[-1])
    assert any(message.content == "What was the news about?" for message in orchestrator.seen_messages[-1])
    config = {"configurable": {"thread_id": agent._thread_id}}
    messages = agent._agent.get_state(config).values["messages"]
    assert any(getattr(message, "content", None) == "Research Acme" for message in messages)
    task_result = next(message for message in messages if getattr(message, "tool_call_id", None) == "task-1")
    assert ResearchFindings.model_validate_json(task_result.content).findings[0].source_url.host == "example.com"
