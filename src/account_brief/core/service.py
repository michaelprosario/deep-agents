from __future__ import annotations

from dataclasses import dataclass, field

from .commands import GenerateBriefCommand, SendChatMessageCommand
from .ports import BriefDraft, BriefGenerator, ChatAgent, ChatReply, ProgressCallback
from .results import AppResult
from .validation import check_brief


@dataclass
class BriefOutput:
    draft: BriefDraft
    warnings: list[str] = field(default_factory=list)


class AccountBriefService:
    """Use case: research an account and return a validated brief."""

    def __init__(self, generator: BriefGenerator) -> None:
        self._generator = generator

    def generate_brief(
        self,
        command: GenerateBriefCommand,
        on_progress: ProgressCallback | None = None,
    ) -> AppResult[BriefOutput]:
        errors = command.validate()
        if errors:
            return AppResult.fail("Invalid command.", validation_errors=errors)

        try:
            draft = self._generator.generate(command, on_progress)
        except Exception as exc:  # generator talks to external systems
            return AppResult.fail(f"Brief generation failed: {exc}")

        problems = check_brief(draft.brief_markdown) + draft.load_errors
        output = BriefOutput(draft=draft, warnings=problems)
        if not draft.brief_markdown.strip():
            return AppResult.fail("The agent produced no brief.", problems, output)
        return AppResult.ok(output, messages=["Brief generated."])


class ChatService:
    """Use case: hold a multi-turn conversation with the research agent."""

    def __init__(self, agent: ChatAgent) -> None:
        self._agent = agent

    def send_message(
        self,
        command: SendChatMessageCommand,
        on_progress: ProgressCallback | None = None,
    ) -> AppResult[ChatReply]:
        errors = command.validate()
        if errors:
            return AppResult.fail("Invalid message.", validation_errors=errors)

        try:
            reply = self._agent.send(command, on_progress)
        except Exception as exc:  # agent talks to external systems
            return AppResult.fail(f"Chat failed: {exc}")

        if not reply.text.strip():
            return AppResult.fail("The agent returned an empty reply.", value=reply)
        return AppResult.ok(reply)

    def new_conversation(self) -> None:
        self._agent.reset()
