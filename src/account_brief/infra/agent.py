from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from deepagents import create_deep_agent
from deepagents.backends import FilesystemBackend
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import ValidationError

from ..core.commands import GenerateBriefCommand, SendChatMessageCommand
from ..core.ports import BriefDraft, ChatReply, ProgressCallback
from ..core.schemas import ResearchFindings
from . import prompts
from .config import Settings
from .tools import build_tools


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "account"


def _model(name: str, settings: Settings) -> ChatGoogleGenerativeAI:
    return ChatGoogleGenerativeAI(model=name, google_api_key=settings.google_api_key, temperature=0.2)


def _build_subagents(settings: Settings, today: str) -> tuple[dict, list[dict]]:
    tools = build_tools(settings)
    researcher_model = _model(settings.researcher_model, settings)
    subagents = [
        {
            "name": "news-researcher",
            "description": "Finds news about the company from the last 90 days. Returns structured ResearchFindings.",
            "system_prompt": prompts.NEWS_PROMPT.format(today=today),
            "tools": [tools["web_search"], tools["fetch_page"]],
            "model": researcher_model,
            "response_format": ResearchFindings,
        },
        {
            "name": "hiring-researcher",
            "description": "Finds open roles and hiring themes. Returns structured ResearchFindings.",
            "system_prompt": prompts.HIRING_PROMPT.format(today=today),
            "tools": [tools["web_search"], tools["fetch_page"]],
            "model": researcher_model,
            "response_format": ResearchFindings,
        },
        {
            "name": "tech-stack-researcher",
            "description": "Identifies technologies the company uses. Returns structured ResearchFindings.",
            "system_prompt": prompts.TECH_PROMPT.format(today=today),
            "tools": [tools["detect_tech_stack"], tools["web_search"], tools["fetch_page"]],
            "model": researcher_model,
            "response_format": ResearchFindings,
        },
    ]
    return tools, subagents


def build_agent(settings: Settings, command: GenerateBriefCommand, run_dir: Path, *, chat: bool = False, checkpointer=None):
    today = datetime.now(timezone.utc).date().isoformat()
    tools, subagents = _build_subagents(settings, today)

    if chat:
        system_prompt = prompts.CHAT_PREAMBLE + prompts.ORCHESTRATOR_PROMPT.format(
            today=today, seller_instruction=prompts.CHAT_SELLER_INSTRUCTION
        )
    else:
        seller = (
            prompts.SELLER_WITH_CONTEXT.format(seller_context=command.seller_context)
            if command.seller_context
            else prompts.SELLER_WITHOUT_CONTEXT
        )
        system_prompt = prompts.ORCHESTRATOR_PROMPT.format(today=today, seller_instruction=seller)
    return create_deep_agent(
        model=_model(settings.orchestrator_model, settings),
        tools=[tools["web_search"], tools["fetch_page"]],
        system_prompt=system_prompt,
        subagents=subagents,
        backend=FilesystemBackend(root_dir=run_dir, virtual_mode=True),
        checkpointer=checkpointer,
    )


def _describe_step(update: dict) -> list[str]:
    lines: list[str] = []
    for node_state in update.values():
        if not isinstance(node_state, dict):
            continue
        messages = node_state.get("messages")
        if not isinstance(messages, list):
            continue
        for message in messages:
            for call in getattr(message, "tool_calls", None) or []:
                args = call.get("args", {})
                detail = args.get("subagent_type") or args.get("file_path") or args.get("query") or ""
                lines.append(f"{call['name']} {detail}".strip())
    return lines


def _message_text(content) -> str:
    """Gemini returns either a string or a list of content blocks."""
    if isinstance(content, str):
        return content
    parts = []
    for block in content or []:
        if isinstance(block, str):
            parts.append(block)
        elif isinstance(block, dict) and block.get("type") == "text":
            parts.append(block.get("text", ""))
    return "".join(parts)


class DeepAgentBriefGenerator:
    """Infrastructure adapter: runs the Gemini-backed deep agent and reads its output files."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def generate(
        self,
        command: GenerateBriefCommand,
        on_progress: ProgressCallback | None = None,
    ) -> BriefDraft:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        run_dir = (self._settings.runs_dir / f"{_slug(command.company)}-{stamp}").resolve()
        (run_dir / "findings").mkdir(parents=True, exist_ok=True)

        agent = build_agent(self._settings, command, run_dir)
        domain = f" (domain: {command.domain})" if command.domain else ""
        request = f"Research the account '{command.company}'{domain} and write /brief.md."
        config = {"recursion_limit": self._settings.recursion_limit}

        for update in agent.stream(
            {"messages": [{"role": "user", "content": request}]},
            config=config,
            stream_mode="updates",
        ):
            if on_progress:
                for line in _describe_step(update):
                    on_progress(line)

        return self._read_outputs(run_dir)

    @staticmethod
    def _read_outputs(run_dir: Path) -> BriefDraft:
        brief_path = run_dir / "brief.md"
        brief = brief_path.read_text(encoding="utf-8") if brief_path.exists() else ""
        findings: dict[str, ResearchFindings] = {}
        errors: list[str] = []
        for path in sorted((run_dir / "findings").glob("*.json")):
            try:
                findings[path.stem] = ResearchFindings.model_validate(json.loads(path.read_text(encoding="utf-8")))
            except (json.JSONDecodeError, ValidationError) as exc:
                errors.append(f"findings/{path.name} is invalid: {str(exc).splitlines()[0]}")
        if not findings:
            errors.append("No findings/*.json files were written.")
        return BriefDraft(brief_markdown=brief, findings=findings, run_dir=str(run_dir), load_errors=errors)


class DeepAgentChatAgent:
    """Infrastructure adapter: a persistent-memory deep agent for multi-turn console chat."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._agent = None
        self._run_dir = ""
        self._thread_id = ""

    def reset(self) -> None:
        self._agent = None

    def _start(self) -> None:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        run_dir = (self._settings.runs_dir / f"chat-{stamp}").resolve()
        run_dir.mkdir(parents=True, exist_ok=True)
        self._run_dir = str(run_dir)
        self._thread_id = f"chat-{stamp}"
        self._agent = build_agent(
            self._settings, GenerateBriefCommand(company="chat"), run_dir, chat=True, checkpointer=InMemorySaver()
        )

    def send(
        self,
        command: SendChatMessageCommand,
        on_progress: ProgressCallback | None = None,
    ) -> ChatReply:
        if self._agent is None:
            self._start()
        config = {
            "recursion_limit": self._settings.recursion_limit,
            "configurable": {"thread_id": self._thread_id},
        }
        for update in self._agent.stream(
            {"messages": [{"role": "user", "content": command.message}]},
            config=config,
            stream_mode="updates",
        ):
            if on_progress:
                for line in _describe_step(update):
                    on_progress(line)

        messages = self._agent.get_state(config).values.get("messages", [])
        text = _message_text(messages[-1].content) if messages else ""
        return ChatReply(text=text.strip(), run_dir=self._run_dir)
