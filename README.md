# incident-rca-agents

A multi-agent incident root-cause investigator built with LangGraph, FastAPI and Claude.

When an alert fires, a Planner sends parallel investigations to Logs, Metrics and Deploy agents. A Judge verifies their evidence, and a Reporter writes the root-cause analysis. Accuracy is measured against injected failures with known root causes.

Work in progress. See [PLAN.md](PLAN.md).

## Setup

```bash
uv sync
cp .env.example .env   # add your ANTHROPIC_API_KEY
docker compose up -d
uv run pytest
```
