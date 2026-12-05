# Phase 1: The sandbox

## What we built
A small but realistic microservice system for the agents to investigate:

```
loadgen ──► gateway :8081 ──► orders :8082 ──► payments :8083
                                 │
                              Postgres (orders DB)

services ── stdout JSON ──► Alloy ──► Loki :3100 ──┐
services ◄── scrape /metrics ── Prometheus :9090 ──┴──► Grafana :3000 (for you)
                                                   └──► agent tools (Phase 2)
```

Plus a chaos CLI that injects 3 faults through real mechanisms, and a deploy log the Deploy agent will read.

## How to run
```bash
uv sync --all-packages          # install every workspace package locally
docker compose up -d --build --wait
uv run chaos list               # scenarios
uv run chaos inject db-pool-exhaustion
uv run chaos status
uv run chaos reset              # always reset when done
```
Open Grafana at http://localhost:3000 → Explore:
- Loki: `{service="orders", level=~"error|warning"}`
- Prometheus: `sum by (service, status)(rate(http_requests_total{status=~"5.."}[1m]))`

## Read the code in this order
1. `docker-compose.yml`: the whole system on one page. Note `depends_on` + healthchecks and the Alloy ordering.
2. `sandbox/common/sandbox_common/app.py`: `create_app()` and the `_observe` middleware (request ID, metrics, request logs, skipping `/admin`)
3. `sandbox/common/sandbox_common/logs.py`: JSON formatter + `ContextVar`
4. `sandbox/common/sandbox_common/downstream.py`: how one service calls another (forwarding the ID, timeouts, metrics)
5. `sandbox/common/sandbox_common/metrics.py`: Counter vs Histogram vs Gauge
6. `sandbox/services/payments/payments_service/main.py`: the simplest service, plus the 1.4.0 bug
7. `sandbox/services/orders/orders_service/`: `config.py` (settings), `migrations.py` + `migrations/001_create_orders.sql` (schema), `db.py` (pool + acquire timeout), `main.py` (endpoints, typed models, slow query)
8. `sandbox/services/gateway/gateway_service/main.py`: pure routing + timeouts
9. `sandbox/common/sandbox_common/chaos.py` and `sandbox/chaos/sandbox_chaos/`: fault injection
10. `infra/alloy/config.alloy`, `infra/prometheus/prometheus.yml`: how telemetry is collected
11. `sandbox/services/orders/Dockerfile`: two-layer build for caching
12. `tests/sandbox/test_gateway.py` (HTTP fakes) and `test_orders.py` (real Postgres): how each service is tested
13. `docs/learning/decisions.md` D11–D23

## Key concepts

**Middleware.** Code that wraps every request. Ours runs before the handler (creates the request ID, starts a timer) and after it (records metrics, writes one log line). Writing this once in `sandbox_common` means all three services behave the same way.

**ContextVar.**
```python
request_id_var.set("abc")  # in middleware
...
request_id_var.get()  # anywhere during that same request -> "abc"
```
Each concurrent request has its own value, even though they all run on one event loop.

**Counter / Histogram / Gauge.**
- Counter only goes up → use `rate(x[1m])` for "per second".
- Histogram counts observations into buckets → `histogram_quantile(0.95, ...)` gives p95 latency.
- Gauge goes up and down → read it directly (`db_pool_connections_in_use`).

**Pull vs push.** Prometheus *pulls* metrics (it calls `/metrics`). Logs are *pushed* by the collector. Pull lets Prometheus know when a target is down (`up == 0`), which is a signal in itself.

**Connection pool exhaustion.** The pool has 5 connections. Each order holds one during the history query. If that query takes 1.5s and ~5 orders/second arrive, about 7.5 connections are needed at once, but only 5 exist. The rest wait in a queue, and after 2s they give up (`db pool exhausted` → 503). Meanwhile, waiting requests push gateway latency past its 5s timeout (504). So the **symptom** (gateway 504/503) is far from the **cause** (slow query in orders).

**Timeout budgets.** orders → payments times out at 2s; gateway → orders at 5s. The inner timeout must be shorter than the outer one, otherwise the outer service gives up first and the error message points at the wrong service.

**Docker layer caching.** The Dockerfile copies `pyproject.toml`/`uv.lock` and installs dependencies *before* copying code. Changing code only rebuilds the last layer (seconds), not the dependency install (much longer).

**Healthchecks + `depends_on: service_healthy`.** gateway waits for orders, orders waits for postgres and payments. That's the start order, and it's why the "running vs ready" difference from Phase 0 matters.

## What each scenario looks like (verified)
| Scenario | Loudest symptom | Root-cause evidence |
|---|---|---|
| bad-deploy-payments | 502s at gateway + orders | payments 500 + `AttributeError: 'NoneType' object has no attribute 'upper'` traceback, `build_info{version="1.4.0"}`, deploy record 1.4.0 with diff |
| db-pool-exhaustion | gateway 504/503 | orders `db_pool_connections_in_use = 5/5`, acquire timeouts, `slow query customer_order_history ~1500ms` |
| slow-payment-provider | 504s at gateway + orders | orders "downstream call timed out target=payments", payments `slow response from payment provider ~2500ms`, provider p95 ≈ 3s |

## Interview questions

1. **How do you correlate one request across services without distributed tracing?**
   The gateway creates a request ID and every service forwards it in the `X-Request-ID` header. A ContextVar adds it to every log line, so a single LogQL query with that ID returns the request's full path.

2. **Why do services log to stdout instead of sending logs to Loki directly?**
   It decouples the app from the logging backend (12-factor). The collector handles shipping, retries and labels. If Loki is down, the app is unaffected. It's the same model as Kubernetes.

3. **Why isn't `request_id` a Loki label or a Prometheus label?**
   Cardinality. Every unique label value creates a new stream/series. Millions of IDs would blow up the index and memory. Labels hold low-variety dimensions; high-variety data stays in the log line.

4. **How did you make the fault scenarios realistic?**
   Faults change behaviour, and the failure comes from real mechanisms: a real exception, real pool exhaustion, real timeouts. So the evidence looks like real incidents, and in one scenario the loudest symptom isn't the cause.

5. **How do you stop the agents from cheating?**
   Fault injection goes through `/admin` endpoints that are excluded from logs and metrics, and uvicorn's access log is off. There's a unit test for it, and I verified it on the live stack by searching all logs for injection terms (zero hits). That live check actually caught a leak the unit tests missed.

6. **Why is the load generator open-loop?**
   A closed loop slows down when the system slows down, which hides overload problems. Open-loop arrivals keep the pressure constant, like real users.

7. **Why are the timeouts 2s inside and 5s outside?**
   Timeout budgets have to shrink as you go deeper. Otherwise the outer caller gives up first and the error blames the wrong service.

8. **Why a uv workspace?**
   Each service declares and installs only its own dependencies, but one lockfile keeps shared library versions consistent across services.

## Hardening pass (industry-standard upgrades)
| Before | After | Decision |
|---|---|---|
| `os.environ.get(...)` in each service | typed `*Settings` class per service | D19 |
| `CREATE TABLE IF NOT EXISTS` at startup | versioned SQL migrations + advisory lock | D20 |
| endpoints took/returned `dict[str, Any]` | Pydantic request/response models, edge validation | D21 |
| gateway called `response.json()` on anything | raw passthrough proxy, safe for non-JSON errors | D21 |
| only payments was tested | gateway (HTTP fakes) + orders (real Postgres integration) | D23 |

Run only the fast tests with `uv run pytest -m "not integration"`.

## Known limitations
- Faults are flag-driven; a "deploy" doesn't really roll out new code.
- One Postgres server is shared by the sandbox and the investigator (separate databases).
- No traces yet (planned later), so the agents rely on request IDs in the logs.
- Only 3 scenarios so far. More, including red herrings, come in Phase 3.
