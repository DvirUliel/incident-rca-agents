# Phase 0: Project setup

## What we built
The base of the project: dependency management, code-quality tools, typed config, the first tests, and a Docker Compose file with Postgres. No product features yet, but every later phase relies on this.

## How to run
```bash
uv sync                      # create .venv and install from uv.lock
cp .env.example .env         # add ANTHROPIC_API_KEY later (Phase 2)
docker compose up -d --wait  # Postgres on localhost:55432
uv run pytest                # tests
uv run ruff check . && uv run ruff format .
uv run mypy investigator tests
```

## Read the code in this order
1. `pyproject.toml`: project metadata, dependencies, and the ruff/mypy/pytest config
2. `.python-version`: tells uv to use Python 3.12
3. `investigator/config.py`: the `Settings` class
4. `tests/test_config.py`: how config is tested (env vars, validation, secrets)
5. `.env.example`: every setting we support
6. `docker-compose.yml`: Postgres with a volume and a healthcheck
7. `docs/learning/decisions.md` D8–D10

## Key concepts

**pyproject.toml vs uv.lock.** `pyproject.toml` says what we need (`pydantic>=2.14`). `uv.lock` records the exact versions that were resolved, including dependencies of dependencies. Commit both, so CI and other machines install exactly the same versions.

**Runtime vs dev dependencies.** `uv add pydantic` is needed when the app runs. `uv add --dev pytest` is only for development and is never installed in the production image.

**pydantic-settings precedence.** Values passed in code win over environment variables, which win over the `.env` file, which wins over defaults. That's why `export WORKER_MODEL=...` overrides `.env` without editing it.

**Fail fast.** `Field(default=2, ge=0, le=5)` means "an int between 0 and 5". If someone sets 50, `Settings()` raises a `ValidationError` at startup:
```python
judge_max_iterations: int = Field(default=2, ge=0, le=5)
```

**SecretStr.** Prints as `SecretStr('**********')`. You have to call `.get_secret_value()` on purpose to read it.

**`@lru_cache` on `get_settings()`.** The first call builds `Settings`; later calls return the same object. Config is read once, and it's easy to inject in FastAPI later with `Depends(get_settings)`.

**Docker healthcheck + `--wait`.** "Container started" doesn't mean "Postgres is ready to accept connections". The healthcheck runs `pg_isready`, and `docker compose up --wait` blocks until it passes. Later, services use `depends_on: condition: service_healthy` the same way.

**Named volume (`pgdata`).** Database files survive `docker compose down`. To wipe them: `docker compose down -v`.

## Interview questions

1. **Why uv and not pip/poetry?**
   One tool for Python versions, venvs, resolving and locking. It's much faster, and the lockfile makes installs reproducible across dev, CI and Docker.

2. **Why strict mypy in a Python project?**
   Data moves across many layers as Pydantic models. Strict typing catches contract mismatches before runtime, which is important when each real run calls a paid LLM API.

3. **How do you manage configuration and secrets?**
   One pydantic-settings class reads env vars and `.env`, validates types and ranges at startup, and stores the API key as `SecretStr`. `.env` is gitignored, and `.env.example` documents every variable.

4. **What happens if someone sets an invalid config value?**
   The app fails at startup with a `ValidationError` naming the field, instead of misbehaving at runtime. There's a test for it (`test_invalid_value_fails_fast`).

5. **Why does your compose file have a healthcheck?**
   Starting a container doesn't mean the service is ready. The healthcheck lets compose (and dependent services) wait until Postgres actually accepts connections.

6. **Why are the model names in config and not in code?**
   We can switch models per role (e.g. upgrade workers from Haiku to Sonnet) through an env var, and compare them in evals without code changes.

## Known limitations
- No CI yet (Phase 6).
- Postgres credentials are simple dev values in compose. A real deployment would use secrets management.
