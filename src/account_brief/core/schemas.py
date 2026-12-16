from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, HttpUrl, field_serializer

Confidence = Literal["high", "medium", "low"]


class Finding(BaseModel):
    """A single sourced fact. `source_url` is mandatory: no source, no claim."""

    claim: str = Field(description="One factual statement about the account.")
    evidence: str = Field(description="Short quote or paraphrase from the source supporting the claim.")
    source_url: HttpUrl = Field(description="URL where the evidence was seen.")
    date: str | None = Field(default=None, description="Publication/observation date (YYYY-MM-DD) if known.")
    confidence: Confidence = Field(description="How strongly the evidence supports the claim.")

    @field_serializer("source_url")
    def serialize_source_url(self, url: HttpUrl) -> str:
        return str(url)


class ResearchFindings(BaseModel):
    """Structured output returned by every researcher subagent."""

    topic: str = Field(description="Research area, e.g. 'news', 'hiring' or 'tech_stack'.")
    summary: str = Field(description="2-4 sentence summary of what was found.")
    findings: list[Finding] = Field(default_factory=list)
    gaps: list[str] = Field(
        default_factory=list,
        description="Things that were looked for but could not be found.",
    )
