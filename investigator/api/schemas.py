"""Request and response models of the HTTP API."""

import uuid
from datetime import UTC, datetime, timedelta

from pydantic import AwareDatetime, BaseModel, Field, field_validator

from investigator.db.store import InvestigationRecord
from investigator.events import Status
from investigator.graph.state import RootCauseCategory
from investigator.run import InvestigationResult

# Clock skew we tolerate between the alerting system and us.
_FUTURE_SKEW = timedelta(minutes=1)
# The tools look back at most 3 hours, so an older alert couldn't be investigated anyway.
_MAX_ALERT_AGE = timedelta(hours=3)


class CreateInvestigation(BaseModel):
    alert: str = Field(min_length=1, max_length=1000, examples=["High 5xx rate on gateway"])
    fired_at: AwareDatetime | None = Field(
        default=None, description="When the alert started firing. Defaults to now."
    )

    @field_validator("alert")
    @classmethod
    def _not_blank(cls, alert: str) -> str:
        if not alert.strip():
            raise ValueError("alert must not be blank")
        return alert.strip()

    @field_validator("fired_at")
    @classmethod
    def _recent(cls, fired_at: datetime | None) -> datetime | None:
        if fired_at is None:
            return None
        now = datetime.now(UTC)
        if fired_at > now + _FUTURE_SKEW:
            raise ValueError("fired_at is in the future")
        if fired_at < now - _MAX_ALERT_AGE:
            raise ValueError("fired_at is more than 3 hours ago")
        return fired_at


class InvestigationSummary(BaseModel):
    id: uuid.UUID
    alert: str
    status: Status
    fired_at: datetime
    created_at: datetime
    finished_at: datetime | None
    root_cause_service: str | None
    category: RootCauseCategory | None
    confidence: float | None
    cost_usd: float | None

    @classmethod
    def of(cls, record: InvestigationRecord) -> "InvestigationSummary":
        report = record.result.report if record.result else None
        return cls(
            id=record.id,
            alert=record.alert,
            status=record.status,
            fired_at=record.fired_at,
            created_at=record.created_at,
            finished_at=record.finished_at,
            root_cause_service=report.root_cause_service if report else None,
            category=report.category if report else None,
            confidence=report.confidence if report else None,
            cost_usd=record.result.cost_usd if record.result else None,
        )


class InvestigationDetail(InvestigationSummary):
    started_at: datetime | None
    error: str | None
    result: InvestigationResult | None

    @classmethod
    def of(cls, record: InvestigationRecord) -> "InvestigationDetail":
        return cls(
            **InvestigationSummary.of(record).model_dump(),
            started_at=record.started_at,
            error=record.error,
            result=record.result,
        )
