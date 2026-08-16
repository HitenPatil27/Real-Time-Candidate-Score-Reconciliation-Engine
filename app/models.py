from pydantic import BaseModel, Field, field_validator
from typing import List, Optional
from datetime import datetime


class ScoreEvent(BaseModel):
    """Incoming candidate score event from any scoring source."""
    candidate_id: str = Field(..., min_length=1, description="Unique candidate identifier")
    source: str = Field(..., min_length=1, description="Scoring source name")
    score: float = Field(..., ge=0.0, le=100.0, description="Score between 0 and 100")
    timestamp: str = Field(..., description="ISO 8601 timestamp")

    @field_validator("timestamp")
    @classmethod
    def validate_timestamp(cls, v: str) -> str:
        """Ensure timestamp is valid ISO 8601."""
        try:
            datetime.fromisoformat(v.replace("Z", "+00:00"))
        except (ValueError, TypeError):
            raise ValueError(f"Invalid ISO 8601 timestamp: {v}")
        return v


class EvidenceEntry(BaseModel):
    """A single piece of scoring evidence used in reconciliation."""
    source: str
    score: float
    timestamp: str
    reason: str


class ReconciliationRules(BaseModel):
    """Configurable business rules for score reconciliation."""
    priority: List[str] = Field(
        default=["interview_scoring", "resume_scoring", "skill_alignment"],
        description="Source priority order for score selection"
    )
    fallback_threshold: float = Field(
        default=70.0,
        ge=0.0,
        le=100.0,
        description="Minimum score to be considered without fallback"
    )


class CandidateState(BaseModel):
    """Current reconciled state for a candidate."""
    candidate_id: str
    final_score: float
    last_updated: str
    evidence: List[EvidenceEntry]
    reconciliation_rules: ReconciliationRules
    version: int = 1


class AuditEntry(BaseModel):
    """Immutable decision trace log entry."""
    id: int
    candidate_id: str
    input_scores: List[dict]
    rule_applied: str
    final_score: float
    reasoning: str
    decided_at: str
    version: int


class ReplayRequest(BaseModel):
    """Request body for the /replay endpoint."""
    events: List[ScoreEvent] = Field(..., min_length=1, description="List of events to replay")


class EventResponse(BaseModel):
    """Response after successful event ingestion."""
    status: str
    candidate_id: str
    event_hash: str
    final_score: float


class ReplayResponse(BaseModel):
    """Response after replaying events."""
    status: str
    candidates_updated: int
    states: List[CandidateState]
