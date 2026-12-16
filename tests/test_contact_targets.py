import json
import os
import socket
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from account_brief.core.commands import ResearchContactsCommand
from account_brief.core.contact_service import ContactResearchService
from account_brief.core.ports import ContactResearchDraft
from account_brief.core.schemas import ContactEvidence, ContactResearch, ContactSource

COMMAND = ResearchContactsCommand("Acme", "Fraud analytics for payments teams", "acme.com")


def draft_with_targets(count=1):
    today = datetime.now(timezone.utc).date().isoformat()
    sources = [{"id": "account", "url": "https://acme.com/", "title": "Acme", "published": None, "observed": today}]
    pages = {"https://acme.com/": "Welcome to Acme, a payments company."}
    targets = []
    for i in range(count):
        name = f"Person {i}"
        quote = f"{name} is Director of Payments at Acme."
        url = f"https://acme.com/people/{i}"
        sources.append({"id": f"p{i}", "url": url, "title": name, "published": today, "observed": today})
        pages[url] = f"{today} {quote}"
        targets.append({
            "name": name, "title": "Director of Payments", "employer": "Acme", "business_unit": None,
            "profile_url": url, "role_type": "Business owner", "purchase_role_hypothesis": "May sponsor the purchase",
            "rationale": "Leads payments", "confidence": "medium",
            "affiliation_evidence": [{"source_id": f"p{i}", "quote": quote}],
            "role_evidence": [{"source_id": f"p{i}", "quote": quote}], "expertise_evidence": [],
        })
    research = ContactResearch.model_validate({
        "account": {"name": "Acme", "domain": "acme.com", "evidence": [
            {"source_id": "account", "quote": "Welcome to Acme, a payments company."}
        ]},
        "role_recommendations": [{
            "role_type": "Business owner", "title_variants": ["Director of Payments"],
            "rationale": "Could own fraud outcomes", "purchase_role_hypothesis": "May sponsor the purchase",
            "evidence": [],
        }],
        "targets": targets, "gaps": [], "sources": sources,
    })
    return ContactResearchDraft(research, pages, search_successes=1)


class FakeProvider:
    def __init__(self, draft):
        self.draft = draft
        self.calls = 0

    def research(self, command, on_progress=None):
        self.calls += 1
        return self.draft


def run(draft):
    return ContactResearchService(FakeProvider(draft)).research(COMMAND)


def test_invalid_input_never_calls_provider():
    provider = FakeProvider(draft_with_targets())
    service = ContactResearchService(provider)
    for command in [
        ResearchContactsCommand("", " "),
        ResearchContactsCommand("Acme", "software"),
        ResearchContactsCommand("Acme", "Fraud analytics for payments teams", "https://acme.com/a"),
    ]:
        assert not service.research(command).success
    assert provider.calls == 0


def test_account_resolution_and_search_failure_are_not_empty_success():
    draft = draft_with_targets()
    draft.search_successes = 0
    assert "search" in run(draft).messages[0]
    draft.search_successes = 1
    draft.research.account = None
    assert "resolve" in run(draft).messages[0]
    draft = draft_with_targets()
    draft.research.account.domain = "wrong.com"
    assert not run(draft).success


def _account_failure(mutate):
    draft = draft_with_targets()
    mutate(draft)
    result = run(draft)
    assert not result.success and result.value is None
    return result.messages[0]


def test_account_verification_failures_name_the_failed_check():
    assert "resolved domain 'wrong.com'" in _account_failure(
        lambda d: setattr(d.research.account, "domain", "wrong.com")
    )
    assert "resolved company name 'Other Co'" in _account_failure(
        lambda d: setattr(d.research.account, "name", "Other Co")
    )
    assert "not found in the fetched page" in _account_failure(
        lambda d: setattr(d.research.account.evidence[0], "quote", "A completely invented quotation")
    )
    def off_domain(draft):
        url = "https://news.example.org/acme"
        draft.pages[url] = draft.pages["https://acme.com/"]
        draft.research.sources.append(ContactSource.model_validate({
            "id": "news", "url": url, "title": "News", "published": None,
            "observed": datetime.now(timezone.utc).date().isoformat(),
        }))
        draft.research.account.evidence[0].source_id = "news"

    assert "no quote containing 'Acme'" in _account_failure(off_domain)


def test_account_domain_match_ignores_www_prefix():
    draft = draft_with_targets()
    draft.research.account.domain = "www.acme.com"
    assert run(draft).success


def test_agent_can_request_service_clarification_without_search():
    draft = draft_with_targets(0)
    draft.search_successes = 0
    draft.research.clarification = "Which teams use your services?"
    result = run(draft)
    assert not result.success and "Which teams" in result.messages[0]


def test_candidate_evidence_freshness_and_quotes_are_checked():
    draft = draft_with_targets(3)
    draft.research.sources[1].published = datetime.now(timezone.utc).date() - timedelta(days=400)
    draft.pages[str(draft.research.sources[1].url)] += f" {draft.research.sources[1].published}"
    draft.research.targets[1].affiliation_evidence[0].quote = "A completely invented quotation"
    result = run(draft)
    assert result.success
    assert [target.name for target in result.value.targets] == ["Person 2"]
    assert sum("Excluded" in gap for gap in result.value.gaps) == 2
    assert any("Only 1" in gap for gap in result.value.gaps)


def test_unsupported_publication_dates_are_treated_as_unknown():
    today = datetime.now(timezone.utc).date()
    draft = draft_with_targets()
    draft.research.sources[0].published = today - timedelta(days=1)
    draft.research.sources[1].published = today + timedelta(days=1)

    result = run(draft)

    assert result.success and result.value.status == "partial"
    assert not result.value.targets
    sources = {source.id: source for source in result.value.sources}
    assert sources["account"].published is None
    assert any("account" in warning for warning in result.value.warnings)
    assert any("p0" in warning for warning in result.value.warnings)


def test_undated_profile_requires_recent_independent_corroboration():
    draft = draft_with_targets()
    draft.research.sources[1].published = None
    assert not run(draft).value.targets
    today = datetime.now(timezone.utc).date().isoformat()
    quote = draft.research.targets[0].affiliation_evidence[0].quote
    url = "https://news.example.org/person"
    draft.pages[url] = f"{today} {quote}"
    draft.research.sources.append(ContactSource.model_validate({
        "id": "news", "url": url, "title": "News", "published": today, "observed": today,
    }))
    draft.research.targets[0].affiliation_evidence.append(ContactEvidence(source_id="news", quote=quote))
    assert len(run(draft).value.targets) == 1


def test_unknown_reference_and_unfetched_source_cannot_validate():
    draft = draft_with_targets()
    draft.research.targets[0].role_evidence[0].source_id = "missing"
    result = run(draft)
    assert result.success and not result.value.targets
    draft = draft_with_targets()
    draft.pages.pop("https://acme.com/people/0")
    assert not run(draft).success


@pytest.mark.parametrize("invalid_id", ["bad id", "account"])
def test_invalid_or_duplicate_source_ids_never_publish(invalid_id):
    draft = draft_with_targets()
    draft.research.sources[1].id = invalid_id
    result = run(draft)
    assert not result.success and result.value is None
    assert "source IDs" in result.messages[0]


def test_ambiguous_names_and_duplicate_records():
    draft = draft_with_targets(2)
    draft.research.targets[1].name = draft.research.targets[0].name
    result = run(draft)
    assert result.success and not result.value.targets
    draft = draft_with_targets()
    draft.research.targets.append(draft.research.targets[0].model_copy(deep=True))
    assert len(run(draft).value.targets) == 1


def test_limit_and_partial_warning():
    draft = draft_with_targets(7)
    draft.warnings.append("A source could not be fetched.")
    result = run(draft)
    assert result.success and result.value.status == "partial"
    assert len(result.value.targets) == 5
    assert any("2 additional" in gap for gap in result.value.gaps)
    assert draft.warnings[0] in result.value.gaps


def test_target_ranking_prefers_role_diversity():
    draft = draft_with_targets(3)
    second_role = draft.research.role_recommendations[0].model_copy(deep=True)
    second_role.role_type = "Technical evaluator"
    draft.research.role_recommendations.append(second_role)
    draft.research.targets[2].role_type = second_role.role_type
    result = run(draft)
    assert [target.name for target in result.value.targets] == ["Person 0", "Person 2", "Person 1"]


def test_unsafe_redirect_and_robots_are_not_bypassed(monkeypatch):
    from account_brief.infra import contact_web

    calls = []

    def request(url, timeout):
        calls.append(url)
        if url == "https://example.com/robots.txt":
            return 200, {}, b"User-agent: *\nDisallow: /blocked"
        if url == "https://example.com/start":
            return 302, {"location": "http://127.0.0.1/private"}, b""
        raise contact_web.PublicWebError("Refusing to fetch a non-public address.")

    monkeypatch.setattr(contact_web, "_request", request)
    with pytest.raises(contact_web.PublicWebError, match="non-public"):
        contact_web.fetch_public_page("https://example.com/start", timeout=1, max_chars=500)
    assert "http://127.0.0.1/private" not in calls
    with pytest.raises(contact_web.PublicWebError, match="robots.txt"):
        contact_web.fetch_public_page("https://example.com/blocked", timeout=1, max_chars=500)
    assert "https://example.com/blocked" not in calls


def test_private_dns_and_linkedin_are_rejected_before_connection(monkeypatch):
    from account_brief.infra import contact_web

    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))
    ])
    with pytest.raises(contact_web.PublicWebError, match="non-public"):
        contact_web._request("https://example.com/", 1)
    with pytest.raises(contact_web.PublicWebError, match="LinkedIn"):
        contact_web._request("https://www.linkedin.com/in/person", 1)


def test_public_connection_pins_address_and_preserves_tls_hostname(monkeypatch):
    from account_brief.infra import contact_web

    calls = {}

    class Sock:
        def settimeout(self, timeout):
            pass

        def close(self):
            pass

    class Response:
        status = 200

        def __init__(self):
            self.done = False

        def read1(self, size):
            self.done = True
            return b"hello"

        def isclosed(self):
            return self.done

        def getheaders(self):
            return [("Content-Type", "text/html")]

    class Connection:
        def __init__(self, host, port, timeout):
            calls["host"] = host

        def request(self, method, path, headers):
            calls["path"] = path

        def getresponse(self):
            return Response()

        def close(self):
            pass

    def connect(address, timeout):
        calls["address"] = address
        return Sock()

    class TLS:
        def wrap_socket(self, sock, server_hostname):
            calls["sni"] = server_hostname
            return sock

    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))
    ])
    monkeypatch.setattr(socket, "create_connection", connect)
    monkeypatch.setattr(contact_web.ssl, "create_default_context", TLS)
    monkeypatch.setattr(contact_web.http.client, "HTTPConnection", Connection)
    assert contact_web._request("https://example.com/a?b=c", 1)[2] == b"hello"
    assert calls == {"address": ("93.184.216.34", 443), "sni": "example.com", "host": "example.com", "path": "/a?b=c"}


def test_cli_writes_private_validated_files(monkeypatch, tmp_path, capsys):
    from account_brief import contact_cli
    from account_brief.infra import contact_agent
    from account_brief.infra.config import Settings

    monkeypatch.setattr(Settings, "from_env", lambda: Settings(google_api_key="test", runs_dir=tmp_path))
    monkeypatch.setattr(contact_agent, "ContactDeepAgentProvider", lambda settings: FakeProvider(draft_with_targets()))
    assert contact_cli.main(["Acme", "--domain", "acme.com", "--services", COMMAND.services]) == 0
    paths = list(tmp_path.glob("contacts-*/contact_targets.json"))
    assert len(paths) == 1
    assert json.loads(paths[0].read_text())["targets"][0]["name"] == "Person 0"
    assert os.stat(paths[0]).st_mode & 0o777 == 0o600
    assert "hypothesis" in paths[0].with_suffix(".md").read_text().lower()
    assert "Report:" in capsys.readouterr().out


def test_adapter_uses_fetched_pages_and_records_search_failure(monkeypatch):
    from google.genai import types

    from account_brief.infra import contact_agent
    from account_brief.infra.config import Settings

    fixture = draft_with_targets()
    response = types.GenerateContentResponse(candidates=[
        types.Candidate(content=types.Content(parts=[types.Part(text="Results")]))
    ])
    client = SimpleNamespace(models=SimpleNamespace(generate_content=lambda **kwargs: response))
    monkeypatch.setattr(contact_agent.genai, "Client", lambda **kwargs: client)
    monkeypatch.setattr(contact_agent, "ChatGoogleGenerativeAI", lambda **kwargs: object())
    monkeypatch.setattr(contact_agent, "fetch_public_page", lambda url, **kwargs: (
        url, "Test", fixture.pages[url]
    ))

    def build(**kwargs):
        search, fetch = kwargs["tools"]

        class FakeAgent:
            def stream(self, *args, **kwargs):
                search("Acme")
                for url in fixture.pages:
                    fetch(url)
                yield {"agent": {"structured_response": fixture.research}}

        return FakeAgent()

    monkeypatch.setattr(contact_agent, "create_deep_agent", build)
    provider = contact_agent.ContactDeepAgentProvider(Settings(google_api_key="test"))
    result = ContactResearchService(provider).research(COMMAND)
    assert result.success and len(result.value.targets) == 1

    def fail(**kwargs):
        raise RuntimeError("offline")

    client.models.generate_content = fail
    assert not ContactResearchService(provider).research(COMMAND).success


def test_provider_native_structured_response_with_agent_tools(monkeypatch):
    from google.genai import types
    from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
    from langchain_core.messages import AIMessage

    from account_brief.infra import contact_agent
    from account_brief.infra.config import Settings

    class ToolModel(GenericFakeChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

    fixture = draft_with_targets()
    def call(name, args, call_id):
        return AIMessage(content="", tool_calls=[{
            "name": name, "args": args, "id": call_id, "type": "tool_call",
        }])

    model = ToolModel(messages=iter([
        call("web_search", {"query": "Acme company"}, "search"),
        call("fetch_page", {"url": "https://acme.com/"}, "account"),
        call("fetch_page", {"url": "https://acme.com/people/0"}, "person"),
        AIMessage(content=json.dumps(fixture.research.model_dump(mode="json"))),
    ]), disable_streaming=True, profile={"structured_output": True})
    monkeypatch.setattr(contact_agent, "ChatGoogleGenerativeAI", lambda **kwargs: model)
    monkeypatch.setattr(contact_agent.genai, "Client", lambda **kwargs: SimpleNamespace(
        models=SimpleNamespace(generate_content=lambda **kwargs: types.GenerateContentResponse(candidates=[
            types.Candidate(content=types.Content(parts=[types.Part(text="Acme")]))
        ]))
    ))
    monkeypatch.setattr(contact_agent, "fetch_public_page", lambda url, **kwargs: (url, "Test", fixture.pages[url]))
    result = ContactResearchService(
        contact_agent.ContactDeepAgentProvider(Settings(google_api_key="test"))
    ).research(COMMAND)
    assert result.success, result.messages
    assert [target.name for target in result.value.targets] == ["Person 0"]


@pytest.mark.parametrize(("failures", "status"), [(1, 504), (2, 504), (1, 503)])
def test_contact_model_timeout_retries_only_model_call(monkeypatch, failures, status):
    from google.genai import types
    from google.genai.errors import ServerError
    from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
    from langchain_core.messages import AIMessage

    from account_brief.infra import contact_agent
    from account_brief.infra.config import Settings

    fixture = draft_with_targets(0)
    calls = []

    class TimeoutModel(GenericFakeChatModel):
        remaining_failures: int
        error_status: int
        model_calls: int = 0
        def bind_tools(self, tools, **kwargs):
            return self

        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            self.model_calls += 1
            if self.model_calls > 1 and self.remaining_failures:
                self.remaining_failures -= 1
                raise ServerError(self.error_status, {"error": {"message": "Provider error"}})
            return super()._generate(messages, stop=stop, run_manager=run_manager, **kwargs)

    model = TimeoutModel(messages=iter([
        AIMessage(content="", tool_calls=[{
            "name": "web_search", "args": {"query": "Acme company"}, "id": "search", "type": "tool_call",
        }]),
        AIMessage(content="", tool_calls=[{
            "name": "fetch_page", "args": {"url": "https://acme.com/"}, "id": "account", "type": "tool_call",
        }]),
        AIMessage(content="", tool_calls=[{
            "name": "ContactResearch", "args": fixture.research.model_dump(mode="json"),
            "id": "result", "type": "tool_call",
        }]),
    ]), disable_streaming=True, remaining_failures=failures, error_status=status)
    model_options = {}
    def make_model(**kwargs):
        model_options.update(kwargs)
        return model

    monkeypatch.setattr(contact_agent, "ChatGoogleGenerativeAI", make_model)
    monkeypatch.setattr(contact_agent.genai, "Client", lambda **kwargs: SimpleNamespace(
        models=SimpleNamespace(generate_content=lambda **kwargs: (
            calls.append("search") or types.GenerateContentResponse(candidates=[
                types.Candidate(content=types.Content(parts=[types.Part(text="Acme")]))
            ])
        ))
    ))
    monkeypatch.setattr(contact_agent, "fetch_public_page", lambda url, **kwargs: (url, "Test", fixture.pages[url]))
    monkeypatch.setattr("langchain.agents.middleware.model_retry.time.sleep", lambda _: None)
    result = ContactResearchService(
        contact_agent.ContactDeepAgentProvider(Settings(google_api_key="test", contact_model_timeout=70))
    ).research(COMMAND)

    assert calls == ["search"]
    assert model_options["timeout"] == 70
    assert model_options["max_retries"] == 1
    if failures == 1 and status == 504:
        assert result.success, result.messages
        assert model.model_calls == 4
    elif status == 503:
        assert not result.success and "503" in result.messages[0]
        assert model.model_calls == 2
    else:
        assert not result.success
        assert "timed out after retrying" in result.messages[0]
        assert "CONTACT_MODEL_TIMEOUT" in result.messages[0]
        assert model.model_calls == 3


def test_contact_model_timeout_configuration(monkeypatch):
    from account_brief.infra.config import Settings

    monkeypatch.setenv("GOOGLE_API_KEY", "test")
    monkeypatch.setenv("CONTACT_MODEL_TIMEOUT", "90")
    assert Settings.from_env().contact_model_timeout == 90
    monkeypatch.setenv("CONTACT_MODEL_TIMEOUT", "nan")
    with pytest.raises(ValueError, match="CONTACT_MODEL_TIMEOUT"):
        Settings.from_env()


@pytest.mark.parametrize("with_text", [True, False])
def test_search_response_with_function_call_is_reported(monkeypatch, with_text, caplog):
    from google.genai import types

    from account_brief.infra import contact_agent
    from account_brief.infra.config import Settings

    fixture = draft_with_targets(0)
    parts = [types.Part(function_call=types.FunctionCall(name="unexpected", args={"secret": "value"}))]
    if with_text:
        parts.insert(0, types.Part(text="Results"))
    response = types.GenerateContentResponse(candidates=[types.Candidate(content=types.Content(parts=parts))])
    monkeypatch.setattr(contact_agent.genai, "Client", lambda **kwargs: SimpleNamespace(
        models=SimpleNamespace(generate_content=lambda **kwargs: response)
    ))
    monkeypatch.setattr(contact_agent, "ChatGoogleGenerativeAI", lambda **kwargs: object())

    outputs = []
    def build(**kwargs):
        search, _ = kwargs["tools"]

        class FakeAgent:
            def stream(self, *args, **kwargs):
                outputs.append(search("private query"))
                yield {"agent": {"structured_response": fixture.research}}

        return FakeAgent()

    monkeypatch.setattr(contact_agent, "create_deep_agent", build)
    draft = contact_agent.ContactDeepAgentProvider(Settings(google_api_key="test")).research(COMMAND)
    assert draft.search_successes == int(with_text)
    assert any("unsupported function call" in warning for warning in draft.warnings)
    assert "private query" not in str(draft.warnings)
    assert "secret" not in str(draft.warnings)
    assert "non-text parts" not in caplog.text
    if not with_text:
        assert outputs == ["ERROR: Search returned no usable text or sources."]
