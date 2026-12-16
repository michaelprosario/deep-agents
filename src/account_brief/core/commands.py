from __future__ import annotations

from dataclasses import dataclass
import re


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


@dataclass(frozen=True)
class ResearchContactsCommand:
    company: str
    services: str
    domain: str | None = None
    geography: str | None = None
    business_unit: str | None = None
    initiative: str | None = None
    account_context: str | None = None

    def validate(self) -> list[str]:
        errors: list[str] = []
        if not self.company.strip():
            errors.append("Company name is required.")
        if not self.services.strip():
            errors.append("Describe the services offered and whom they help.")
        elif len(self.services.split()) < 3:
            errors.append("Please describe what the services do and whom they help in more detail.")
        if self.domain and not re.fullmatch(
            r"(?=.{1,253}$)(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+"
            r"[A-Za-z](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", self.domain
        ):
            errors.append("Domain must be a bare hostname such as 'acme.com'.")
        return errors
