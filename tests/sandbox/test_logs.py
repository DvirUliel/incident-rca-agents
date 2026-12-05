import json
import logging

from sandbox_common.logs import JsonFormatter, request_id_var


def _record(msg: str, **extra: object) -> logging.LogRecord:
    record = logging.LogRecord("test", logging.ERROR, __file__, 1, msg, None, None)
    for key, value in extra.items():
        setattr(record, key, value)
    return record


def test_formats_as_json_with_service_version_and_extras() -> None:
    formatter = JsonFormatter("orders", lambda: "3.8.0")
    line = json.loads(formatter.format(_record("slow query", duration_ms=1500)))

    assert line["service"] == "orders"
    assert line["version"] == "3.8.0"
    assert line["level"] == "error"
    assert line["msg"] == "slow query"
    assert line["duration_ms"] == 1500


def test_includes_request_id_from_context() -> None:
    formatter = JsonFormatter("gateway", lambda: "2.3.1")
    token = request_id_var.set("abc123")
    try:
        line = json.loads(formatter.format(_record("request completed")))
    finally:
        request_id_var.reset(token)
    assert line["request_id"] == "abc123"


def test_includes_traceback() -> None:
    formatter = JsonFormatter("payments", lambda: "1.4.0")
    payload: dict[str, str] = {}
    try:
        payload["currency"]
    except KeyError:
        import sys

        record = _record("unhandled exception")
        record.exc_info = sys.exc_info()
    line = json.loads(formatter.format(record))
    assert "KeyError: 'currency'" in line["exc"]


def test_uvicorn_access_log_is_disabled() -> None:
    from sandbox_common.logs import setup_logging

    setup_logging("payments", lambda: "1.3.2")
    assert logging.getLogger("uvicorn.access").disabled
