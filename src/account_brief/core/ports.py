from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Protocol

from .commands import GenerateBriefCommand, ResearchContactsCommand, SendChatMessageCommand
from .schemas import ContactResearch, ResearchFindings

ProgressCallback = Callable[[str], None]


@dataclass
class BriefDraft:
    """What a generator produced: the markdown brief and per-topic findings."""

    brief_markdown: str
    findings: dict[str, ResearchFindings] = field(default_factory=dict)
    run_dir: str = ""
    load_errors: list[str] = field(default_factory=list)


class BriefGenerator(Protocol):
    """Port implemented by the infrastructure layer (e.g. the Gemini deep agent)."""

    def generate(
        self,
        command: GenerateBriefCommand,
        on_progress: ProgressCallback | None = None,
    ) -> BriefDraft: ...


@dataclass
class ChatReply:
    """The agent's answer to one chat message and where its files for this session live."""

    text: str
    run_dir: str = ""


class ChatAgent(Protocol):
    """Port for a conversational agent that remembers earlier turns until `reset` is called."""

    def send(
        self,
        command: SendChatMessageCommand,
        on_progress: ProgressCallback | None = None,
    ) -> ChatReply: ...

    def reset(self) -> None: ...


@dataclass
class ContactResearchDraft:
    research: ContactResearch
    pages: dict[str, str]
    search_successes: int
    warnings: list[str] = field(default_factory=list)


class ContactResearchProvider(Protocol):
    def research(
        self, command: ResearchContactsCommand, on_progress: ProgressCallback | None = None
    ) -> ContactResearchDraft: ...
