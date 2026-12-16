from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class GenerateBriefCommand:
    company: str
    domain: str | None = None
    seller_context: str | None = None

    def validate(self) -> list[str]:
        errors: list[str] = []
        if not self.company or not self.company.strip():
            errors.append("Company name is required.")
        if self.domain and ("/" in self.domain or " " in self.domain or "." not in self.domain):
            errors.append("Domain must be a bare hostname such as 'acme.com'.")
        return errors


@dataclass(frozen=True)
class SendChatMessageCommand:
    message: str

    def validate(self) -> list[str]:
        return [] if self.message and self.message.strip() else ["Message must not be empty."]
