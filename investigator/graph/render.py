"""Findings as the Judge and the Reporter read them: plain text with each evidence check."""

import json
from datetime import datetime

from investigator.graph.state import Evidence, EvidenceCheck, Finding, Hypothesis

_CheckKey = tuple[str, int, str]


def findings_text(
    findings: list[Finding], checks: list[EvidenceCheck], verified_only: bool = False
) -> str:
    by_key = {_key(c.worker, c.round, c.evidence): c for c in checks}
    blocks = []
    for finding in findings:
        header = f"[{finding.worker}, round {finding.round}]"
        if finding.status == "failed":
            blocks.append(f"{header} FAILED: {finding.error}")
            continue
        lines = [f"{header} confidence {finding.confidence:.2f}", f"Claim: {finding.claim}"]
        for evidence in finding.evidence:
            check = by_key.get(_key(finding.worker, finding.round, evidence))
            if verified_only and not (check and check.verified):
                continue
            lines.append(
                f"- {_status(check)} {evidence.tool} `{evidence.query}`: {evidence.snippet}"
            )
        if len(lines) == 2:
            lines.append("- no verified evidence")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def timing_text(fired_at: datetime, started_at: datetime) -> str:
    # Spelled out because models are unreliable at timestamp arithmetic.
    minutes = round((started_at - fired_at).total_seconds() / 60, 1)
    return (
        f"Alert fired at: {fired_at.isoformat(timespec='seconds')}\n"
        f"Investigation started at: {started_at.isoformat(timespec='seconds')} "
        f"({minutes:g} minutes after the alert fired)"
    )


def hypotheses_text(hypotheses: list[Hypothesis]) -> str:
    return json.dumps([h.model_dump() for h in hypotheses], indent=1)


def _status(check: EvidenceCheck | None) -> str:
    if check is None:
        return "UNCHECKED"
    return "VERIFIED" if check.verified else f"REJECTED ({check.reason})"


def _key(worker: str, round_: int, evidence: Evidence) -> _CheckKey:
    return (worker, round_, evidence.model_dump_json())
