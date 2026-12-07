"""The Judge's deterministic layer: re-run every cited query and look for the snippet.

Code, not a model, decides whether evidence is real. A model can be talked into accepting a
plausible quote; a substring check can't.
"""

import json
import re
from collections.abc import Mapping
from typing import Any

import httpx
from pydantic import BaseModel

from investigator.config import Settings
from investigator.graph.state import Evidence, EvidenceCheck, Finding, ToolRecord
from investigator.graph.toolbox import AgentTool, SnippetMatch
from investigator.graph.workers import with_retries
from investigator.tools.errors import ToolError

_NUMBER = re.compile(r"-?\d+(?:\.\d+)?")
_ELLIPSIS = re.compile(r"\.\.\.|…")
_SPACES = re.compile(r"\s+")


async def check_findings(
    findings: list[Finding], tools: Mapping[str, AgentTool], settings: Settings
) -> list[EvidenceCheck]:
    reruns = _Reruns(tools, settings)
    return [
        await _check(evidence, finding, tools, reruns)
        for finding in findings
        for evidence in finding.evidence
    ]


async def _check(
    evidence: Evidence, finding: Finding, tools: Mapping[str, AgentTool], reruns: "_Reruns"
) -> EvidenceCheck:
    def verdict(verified: bool, reason: str) -> EvidenceCheck:
        return EvidenceCheck(
            worker=finding.worker,
            round=finding.round,
            evidence=evidence,
            verified=verified,
            reason=reason,
        )

    tool = tools.get(evidence.tool)
    if tool is None:
        return verdict(False, f"unknown tool {evidence.tool!r}")
    cited = [call for call in finding.calls if _cites(tool, call, evidence.query)]
    if not cited:
        return verdict(False, "the worker never ran this query")

    failure = None
    for call in cited:
        try:
            text = await reruns.text(call)
        except (ToolError, httpx.HTTPError) as exc:
            failure = f"re-run failed: {exc}"
            continue
        if snippet_in(text, evidence.snippet, tool.snippet_match):
            return verdict(True, "snippet found in the re-run result")
    return verdict(False, failure or "snippet not in the re-run result")


def _cites(tool: AgentTool, call: ToolRecord, query: str) -> bool:
    if call.tool != tool.name:
        return False
    if tool.query_arg is None:
        return True
    return _normalize(str(call.args.get(tool.query_arg, ""))) == _normalize(query)


class _Reruns:
    """Runs each distinct tool call once, however many evidence items cite it."""

    def __init__(self, tools: Mapping[str, AgentTool], settings: Settings) -> None:
        self._tools = tools
        self._settings = settings
        self._texts: dict[str, str] = {}

    async def text(self, call: ToolRecord) -> str:
        key = json.dumps([call.tool, call.args], sort_keys=True)
        if key not in self._texts:
            tool = self._tools[call.tool]
            args = tool.args_schema.model_validate(call.args)
            result = await with_retries(lambda: tool.run(args), self._settings)
            self._texts[key] = _searchable(result)
        return self._texts[key]


def snippet_in(text: str, snippet: str, match: SnippetMatch) -> bool:
    if _text_in(text, snippet):
        return True
    return match == "numbers" and _numbers_in(text, snippet)


def _text_in(text: str, snippet: str) -> bool:
    """Every part of the snippet appears verbatim; "..." may stand for omitted text."""
    haystack = _normalize(text)
    parts = [_normalize(part).strip("\"' ") for part in _ELLIPSIS.split(snippet)]
    parts = [part for part in parts if part]
    return bool(parts) and all(part in haystack for part in parts)


def _numbers_in(text: str, snippet: str) -> bool:
    """For metrics: the values the snippet quotes exist in the result, at the snippet's precision.

    Integers alone are weak evidence (a "95" in "p95" is a label, not a value), so at least one
    number must match and every decimal number must match.
    """
    available = [float(n) for n in _NUMBER.findall(text)]

    def present(quoted: str) -> bool:
        decimals = len(quoted.partition(".")[2])
        return any(round(value, decimals) == float(quoted) for value in available)

    quoted = _NUMBER.findall(snippet)
    return any(present(q) for q in quoted) and all(present(q) for q in quoted if "." in q)


def _searchable(result: BaseModel) -> str:
    """The result as the model saw it (compact JSON), plus its plain values, since models quote
    either form. The echoed `query` is dropped: it's what the worker asked, not what the
    system answered."""
    data = result.model_dump(mode="json", exclude={"query"})
    as_seen = json.dumps(data, separators=(",", ":"), ensure_ascii=False)
    return "\n".join([as_seen, *_leaves(data)])


def _leaves(value: Any) -> list[str]:
    if isinstance(value, dict):
        return [leaf for item in value.values() for leaf in _leaves(item)]
    if isinstance(value, list):
        return [leaf for item in value for leaf in _leaves(item)]
    return [] if value is None else [str(value)]


def _normalize(text: str) -> str:
    return _SPACES.sub(" ", text).strip().lower()
