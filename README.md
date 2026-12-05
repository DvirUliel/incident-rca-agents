# incident-rca-agents

A multi-agent incident root-cause investigator built with LangGraph, FastAPI and Claude.

When an alert fires, a Planner sends parallel investigations to Logs, Metrics and Deploy agents. A Judge verifies their evidence, and a Reporter writes the root-cause analysis. Accuracy is measured against injected failures with known root causes.

Work in progress. See [PLAN.md](PLAN.md).

## Setup

```bash
uv sync --all-packages
cp .env.example .env   # add your ANTHROPIC_API_KEY
docker compose up -d --build --wait
uv run pytest
```

## Sandbox

Three FastAPI microservices (`gateway → orders → payments`, Postgres) with live traffic, Prometheus metrics and JSON logs shipped to Loki by Grafana Alloy.

```bash
uv run chaos list                         # fault scenarios
uv run chaos inject bad-deploy-payments   # break something
uv run chaos reset                        # fix it
```

Grafana: http://localhost:3000
