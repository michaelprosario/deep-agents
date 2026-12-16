from __future__ import annotations

from datetime import date, datetime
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


class ContactEvidence(BaseModel):
    source_id: str = Field(description="ID of an actually fetched source.")
    quote: str = Field(min_length=10, description="Exact short quotation from that source supporting the assertion.")


class ContactSource(BaseModel):
    id: str = Field(
        min_length=1, max_length=32, pattern=r"^[A-Za-z0-9_-]+$",
        description="Unique source ID, 1-32 ASCII letters, numbers, underscores, or hyphens.",
    )
    url: HttpUrl
    title: str
    published: date | None = Field(description="Publication date if explicitly shown in the source; otherwise null.")
    observed: date


class ContactAccount(BaseModel):
    name: str
    domain: str
    evidence: list[ContactEvidence] = Field(min_length=1)


class ContactRole(BaseModel):
    role_type: str
    title_variants: list[str] = Field(min_length=1)
    rationale: str
    purchase_role_hypothesis: str
    evidence: list[ContactEvidence] = Field(default_factory=list)


class ContactTarget(BaseModel):
    name: str
    title: str
    employer: str
    business_unit: str | None = None
    profile_url: HttpUrl
    role_type: str
    purchase_role_hypothesis: str
    rationale: str
    confidence: Confidence
    affiliation_evidence: list[ContactEvidence] = Field(min_length=1)
    role_evidence: list[ContactEvidence] = Field(min_length=1)
    expertise_evidence: list[ContactEvidence] = Field(default_factory=list)


class ContactResearch(BaseModel):
    clarification: str | None = Field(
        default=None, description="Specific question for the seller when the account or services are ambiguous."
    )
    account: ContactAccount | None = Field(description="Null when the account cannot be uniquely resolved.")
    role_recommendations: list[ContactRole] = Field(default_factory=list)
    targets: list[ContactTarget] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    sources: list[ContactSource] = Field(default_factory=list)


class ContactReport(ContactResearch):
    services: str
    researched_at: datetime
    status: Literal["complete", "partial"]
    warnings: list[str] = Field(default_factory=list)
