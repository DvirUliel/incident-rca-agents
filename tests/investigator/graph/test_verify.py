"""The Judge's deterministic check: evidence must come from a query the worker really ran,
and the snippet must be in the result when that query is run again."""

import httpx
from pydantic import BaseModel

from investigator.graph.state import Evidence, Finding, ToolRecord
from investigator.graph.toolbox import AgentTool
from investigator.graph.verify import check_findings, snippet_in
from tests.investigator.graph.fakes import make_settings

LOG_LINE = '{"msg": "unhandled exception", "exc": "AttributeError: \'NoneType\' has no attribute"}'


class QueryArgs(BaseModel):
    query: str


class Lines(BaseModel):
    query: str
    lines: list[str]


class Series(BaseModel):
    query: str
    labels: dict[str, str]
    max: float
    last: float


def logs_tool(runs: list[str], fail: bool = False) -> AgentTool:
    async def run(args: QueryArgs) -> BaseModel:
        runs.append(args.query)
        if fail:
            raise httpx.ConnectError("loki down")
        return Lines(query=args.query, lines=[LOG_LINE, "request completed status=200"])

    return AgentTool("logs", "fake", QueryArgs, run, query_arg="query")


def metrics_tool() -> AgentTool:
    async def run(args: QueryArgs) -> BaseModel:
        return Series(query=args.query, labels={"service": "payments"}, max=2.734, last=0.2846)

    return AgentTool("metrics", "fake", QueryArgs, run, query_arg="query", snippet_match="numbers")


def finding(*evidence: Evidence, ran: tuple[str, ...] = ("q1",), tool: str = "logs") -> Finding:
    return Finding(
        worker="logs",
        status="ok",
        evidence=list(evidence),
        calls=[ToolRecord(tool=tool, args={"query": q}) for q in ran],
    )


async def check(f: Finding, *tools: AgentTool) -> list[tuple[bool, str]]:
    checks = await check_findings([f], {t.name: t for t in tools}, make_settings())
    return [(c.verified, c.reason) for c in checks]


async def test_snippet_copied_from_the_result_is_verified() -> None:
    evidence = Evidence(tool="logs", query="q1", snippet="AttributeError: 'NoneType'")
    assert await check(finding(evidence), logs_tool([])) == [
        (True, "snippet found in the re-run result")
    ]


async def test_snippet_quoted_as_the_json_the_model_saw_is_verified() -> None:
    # Workers see results as compact JSON, so they often quote structure, not just values.
    evidence = Evidence(tool="logs", query="q1", snippet='"lines":["{\\"msg\\"')
    empty = Evidence(tool="logs", query="q1", snippet='"request completed status=200"]}')
    assert [ok for ok, _ in await check(finding(evidence, empty), logs_tool([]))] == [True, True]


async def test_invented_snippet_is_rejected() -> None:
    evidence = Evidence(tool="logs", query="q1", snippet="KeyError: 'currency'")
    assert await check(finding(evidence), logs_tool([])) == [
        (False, "snippet not in the re-run result")
    ]


async def test_evidence_from_a_query_the_worker_never_ran_is_rejected() -> None:
    evidence = Evidence(tool="logs", query="q2", snippet="request completed")
    assert await check(finding(evidence, ran=("q1",)), logs_tool([])) == [
        (False, "the worker never ran this query")
    ]


async def test_unknown_tool_is_rejected() -> None:
    evidence = Evidence(tool="grep", query="q1", snippet="x")
    [(verified, reason)] = await check(finding(evidence), logs_tool([]))
    assert not verified and "unknown tool" in reason


async def test_failed_rerun_rejects_instead_of_raising() -> None:
    evidence = Evidence(tool="logs", query="q1", snippet="request completed")
    [(verified, reason)] = await check(finding(evidence), logs_tool([], fail=True))
    assert not verified and reason.startswith("re-run failed")


async def test_each_cited_query_is_rerun_once() -> None:
    runs: list[str] = []
    f = finding(
        Evidence(tool="logs", query="q1", snippet="unhandled exception"),
        Evidence(tool="logs", query=" q1 ", snippet="status=200"),
    )
    assert [ok for ok, _ in await check(f, logs_tool(runs))] == [True, True]
    assert runs == ["q1"]


async def test_metric_values_match_at_the_precision_quoted() -> None:
    def metric(snippet: str) -> Evidence:
        return Evidence(tool="metrics", query="q1", snippet=snippet)

    f = finding(
        metric("payments p95 max=2.73s"),
        metric("last 0.28"),
        metric("p95 = 3.5s"),
        tool="metrics",
    )
    assert [ok for ok, _ in await check(f, metrics_tool())] == [True, True, False]


def test_ellipsis_stands_for_omitted_text() -> None:
    assert snippet_in(LOG_LINE, '"unhandled exception" ... AttributeError', "text")
    assert not snippet_in(LOG_LINE, "unhandled ... KeyError", "text")


async def test_numbers_in_the_echoed_query_do_not_count() -> None:
    query = "histogram_quantile(0.95, rate(x[1m]))"
    f = finding(Evidence(tool="metrics", query=query, snippet="0.95"), ran=(query,), tool="metrics")
    assert [ok for ok, _ in await check(f, metrics_tool())] == [False]
