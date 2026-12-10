"""The Judge's evidence check, run after an investigation to measure it, never to steer it.

Setups without a Judge (D44) produce no checks during the run. Running the same deterministic
check afterwards, while the incident is still injected, lets the study compare every setup on
how much of its evidence the data actually supports.
"""

import httpx

from investigator.config import Settings
from investigator.graph.state import Evidence, EvidenceCheck, RCAReport
from investigator.graph.toolbox import build_toolbox
from investigator.graph.verify import check_findings
from investigator.run import InvestigationResult


async def audit_evidence(result: InvestigationResult, settings: Settings) -> list[EvidenceCheck]:
    if result.evidence_checks:
        return result.evidence_checks  # The Judge already checked everything it saw.
    findings = [f for f in result.findings if f.status == "ok"]
    async with httpx.AsyncClient(timeout=10) as client:
        # Anchored to the run's own start time, so the re-run covers the same window.
        kits = build_toolbox(settings, client, result.started_at, result.fired_at)
        tools = {tool.name: tool for kit in kits.values() for tool in kit}
        return await check_findings(findings, tools, settings)


def unsupported_in_report(report: RCAReport, checks: list[EvidenceCheck]) -> int:
    """Evidence the final report cites that no verified check backs.

    That covers evidence the check rejected and evidence the report altered or made up.
    """
    verified = {_key(c.evidence) for c in checks if c.verified}
    return sum(_key(e) not in verified for e in report.evidence)


def _key(evidence: Evidence) -> tuple[str, str, str]:
    return (evidence.tool, evidence.query.strip(), evidence.snippet.strip())
