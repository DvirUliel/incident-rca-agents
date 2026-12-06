import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from investigator.tools.deploys import MAX_DIFF_LINES, get_deploy_diff, list_deploys
from investigator.tools.errors import ToolError

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)

RECORDS = [
    {
        "id": "dep_old",
        "service": "orders",
        "version": "3.8.0",
        "author": "noam.r",
        "message": "Add customer order history check",
        "diff_file": "orders-3.8.0.diff",
        "deployed_at": "2026-12-03T08:00:00+00:00",  # 76h before NOW
    },
    {
        "id": "dep_mid",
        "service": "payments",
        "version": "1.3.2",
        "author": "maya.k",
        "message": "Log provider latency",
        "diff_file": "payments-1.3.2.diff",
        "deployed_at": "2026-12-05T09:00:00+00:00",  # 27h before NOW
    },
    {
        "id": "dep_new",
        "service": "payments",
        "version": "1.4.0",
        "author": "maya.k",
        "message": "Require explicit currency",
        "diff_file": "payments-1.4.0.diff",
        "deployed_at": "2026-12-06T11:50:00+00:00",  # 10 minutes before NOW
    },
]


@pytest.fixture
def log_path(tmp_path: Path) -> Path:
    path = tmp_path / "deploys.json"
    path.write_text(json.dumps(RECORDS))
    return path


def test_only_deploys_inside_the_window(log_path: Path) -> None:
    result = list_deploys(log_path, since_hours=24, now=NOW)

    assert [d.id for d in result.deploys] == ["dep_new"]


def test_newest_first(log_path: Path) -> None:
    result = list_deploys(log_path, since_hours=100, now=NOW)

    assert [d.id for d in result.deploys] == ["dep_new", "dep_mid", "dep_old"]


def test_filter_by_service(log_path: Path) -> None:
    result = list_deploys(log_path, since_hours=100, service="orders", now=NOW)

    assert [d.id for d in result.deploys] == ["dep_old"]


def test_limit_keeps_total(log_path: Path) -> None:
    result = list_deploys(log_path, since_hours=100, limit=1, now=NOW)

    assert [d.id for d in result.deploys] == ["dep_new"]
    assert result.total == 3  # the agent learns there's more than it was shown


def test_internal_fields_are_not_exposed(log_path: Path) -> None:
    result = list_deploys(log_path, since_hours=1, now=NOW)

    assert "diff_file" not in result.deploys[0].model_dump()


def test_missing_log_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        list_deploys(tmp_path / "nope.json", now=NOW)


@pytest.fixture
def diffs_dir(tmp_path: Path) -> Path:
    path = tmp_path / "diffs"
    path.mkdir()
    (path / "payments-1.4.0.diff").write_text("-old line\n+new line\n")
    return path


def test_diff_for_known_deploy(log_path: Path, diffs_dir: Path) -> None:
    diff = get_deploy_diff(log_path, diffs_dir, "dep_new")

    assert diff.version == "1.4.0"
    assert diff.diff == "-old line\n+new line"
    assert not diff.truncated


def test_long_diff_is_truncated(log_path: Path, diffs_dir: Path) -> None:
    lines = "\n".join(f"+line {i}" for i in range(MAX_DIFF_LINES + 10))
    (diffs_dir / "payments-1.4.0.diff").write_text(lines)

    diff = get_deploy_diff(log_path, diffs_dir, "dep_new")

    assert diff.truncated
    assert len(diff.diff.splitlines()) == MAX_DIFF_LINES


def test_unknown_deploy_id_is_a_tool_error(log_path: Path, diffs_dir: Path) -> None:
    with pytest.raises(ToolError, match="call list_deploys"):
        get_deploy_diff(log_path, diffs_dir, "dep_made_up")
