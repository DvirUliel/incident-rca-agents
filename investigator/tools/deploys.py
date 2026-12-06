import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pydantic import BaseModel

from investigator.tools.errors import ToolError

MAX_DIFF_LINES = 150


class Deploy(BaseModel):
    id: str
    service: str
    version: str
    author: str
    message: str
    deployed_at: datetime


class DeployList(BaseModel):
    deploys: list[Deploy]
    total: int


class DeployDiff(BaseModel):
    id: str
    service: str
    version: str
    message: str
    diff: str
    truncated: bool


class _DeployRecord(Deploy):
    # Where the diff lives is an internal detail of the log, so it's not on Deploy.
    diff_file: str


def list_deploys(
    log_path: Path,
    since_hours: int = 24,
    service: str | None = None,
    limit: int = 20,
    now: datetime | None = None,
) -> DeployList:
    # Pydantic drops fields the model doesn't declare, so internal ones like diff_file
    # never reach the agent.
    records = json.loads(log_path.read_text())
    deploys = [Deploy.model_validate(record) for record in records]

    cutoff = (now or datetime.now(UTC)) - timedelta(hours=since_hours)
    matching = [
        d for d in deploys if d.deployed_at >= cutoff and (service is None or d.service == service)
    ]
    matching.sort(key=lambda d: d.deployed_at, reverse=True)

    return DeployList(deploys=matching[:limit], total=len(matching))


def get_deploy_diff(log_path: Path, diffs_dir: Path, deploy_id: str) -> DeployDiff:
    records = json.loads(log_path.read_text())
    match = next((r for r in records if r["id"] == deploy_id), None)
    if match is None:
        raise ToolError(f"unknown deploy id {deploy_id!r}; call list_deploys to see valid ids")

    record = _DeployRecord.model_validate(match)
    lines = (diffs_dir / record.diff_file).read_text().splitlines()
    return DeployDiff(
        id=record.id,
        service=record.service,
        version=record.version,
        message=record.message,
        diff="\n".join(lines[:MAX_DIFF_LINES]),
        truncated=len(lines) > MAX_DIFF_LINES,
    )
