"""Public transport types. The underlying invoice schema is shared with the CLI."""
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from ..extraction import Invoice


class Error(BaseModel):
    code: str
    message: str
    request_id: str


class Reference(BaseModel):
    page: int
    method: str
    excerpt: str


class Reason(BaseModel):
    code: str
    fields: list[str]
    explanation: str


class Scores(BaseModel):
    policy: str
    overall: float
    fields: dict[str, int]
    components: dict[str, float | None]
    weights: dict[str, int]
    checks: dict[str, str]
    page_coverage: float
    not_applicable: list[str]


class Routing(BaseModel):
    decision: Literal["accept", "human_review"]
    blockers: list[str]
    conflicts: list[str]
    thresholds: dict[str, int]
    image_available: bool
    fallback_used: bool
    fallback_status: str | None = None
    initial_score: float | None = None
    initial_decision: str | None = None
    initial_blockers: list[str] | None = None
    target_fields: list[str] | None = None


class Extraction(Invoice):
    schema_version: Literal["1.0"]
    evidence: dict[str, list[Reference]]
    needs_review: bool
    review_reasons: list[Reason]
    scores: Scores
    routing: Routing


class SavedInvoice(BaseModel):
    invoice_id: UUID
    created_at: datetime
    updated_at: datetime
    status: Literal["ready", "needs_review"]
    extraction: Extraction
