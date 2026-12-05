# Libraries

Add an entry **before** a library is added to the project.

## Template

### <name>
- **What it is:**
- **Why we use it here:**
- **Alternatives and why not:**
- **Core concepts / APIs we use:**
- **Docs:**

---

## Tooling (Phase 0)

### uv
- **What it is:** A Python package and project manager written in Rust. Handles Python versions, virtual environments, dependency resolution and running commands.
- **Why we use it here:** One tool instead of pyenv + venv + pip + pip-tools/poetry. Very fast installs. `uv.lock` pins exact versions so installs are reproducible on any machine and in CI.
- **Alternatives and why not:** pip + venv (no lockfile, manual env management), Poetry (slower, its own config format, doesn't manage Python versions). uv is becoming the industry default.
- **Core concepts / APIs we use:**
  - `pyproject.toml`: the standard file that declares the project and its dependencies
  - `uv.lock`: exact resolved versions (commit it)
  - `uv add <pkg>` / `uv add --dev <pkg>`: add runtime vs dev-only dependencies
  - `uv sync`: create `.venv` and install exactly what the lockfile says
  - `uv run <cmd>`: run a command inside the project venv without activating it
  - `.python-version`: which Python uv uses (it downloads it if missing)
- **Docs:** https://docs.astral.sh/uv/

### ruff
- **What it is:** A linter and formatter, also from Astral and written in Rust.
- **Why we use it here:** Catches real bugs (unused variables, mutable default args, bad imports) and formats code consistently, in milliseconds. One tool replaces flake8 + isort + black + pyupgrade.
- **Alternatives and why not:** black + flake8 + isort: three tools, three configs, slower.
- **Core concepts / APIs we use:** `ruff check` (lint, `--fix` to auto-fix), `ruff format`. Rule sets chosen in `pyproject.toml` under `[tool.ruff.lint] select` (E/F = basic errors, I = import sorting, B = bugbear bug patterns, UP = modern syntax, ASYNC = async pitfalls, SIM = simplifications).
- **Docs:** https://docs.astral.sh/ruff/

### mypy
- **What it is:** A static type checker for Python.
- **Why we use it here:** Our design passes typed Pydantic models between agents, tools and the API. mypy checks that every layer uses them correctly *before* running, which matters because a real LLM run is slow and costs money, so we want type bugs caught early.
- **Alternatives and why not:** pyright (also great, faster, but mypy is still the most common in job descriptions and has a Pydantic plugin).
- **Core concepts / APIs we use:** `strict = true` (requires type hints everywhere, no implicit `Any`), the `pydantic.mypy` plugin, which understands Pydantic models.
- **Docs:** https://mypy.readthedocs.io/

### pytest + pytest-asyncio
- **What it is:** pytest is Python's standard test runner. pytest-asyncio lets tests be `async def`.
- **Why we use it here:** Our API, tools and graph are async, so tests need to await them.
- **Alternatives and why not:** unittest (more boilerplate, class-based).
- **Core concepts / APIs we use:** plain `assert`, fixtures (reusable setup injected by argument name), `monkeypatch` (temporarily set env vars), `asyncio_mode = "auto"` (any `async def test_*` just works).
- **Docs:** https://docs.pytest.org/ · https://pytest-asyncio.readthedocs.io/

## Runtime (Phase 0)

### pydantic
- **What it is:** Data validation with Python type hints. You define a class with typed fields; Pydantic validates and converts input data into it.
- **Why we use it here:** It's the backbone of the project. Agent outputs (`Finding`, `Verdict`, `RCAReport`), tool results and API schemas are all Pydantic models. LangChain's structured output and FastAPI both use Pydantic directly.
- **Alternatives and why not:** dataclasses (no validation), attrs + cattrs (less ecosystem support).
- **Core concepts / APIs we use:** `BaseModel`, `Field(...)` for constraints and defaults, `SecretStr` (hides keys in logs/reprs), `model_validate`, `model_dump`.
- **Docs:** https://docs.pydantic.dev/

### pydantic-settings
- **What it is:** A Pydantic extension that loads settings from environment variables and `.env` files into a typed model.
- **Why we use it here:** All config (model names, URLs, limits, API key) lives in one validated `Settings` class. A missing or invalid value fails at startup with a clear error, not in the middle of an investigation. It also follows the 12-factor rule that config comes from the environment.
- **Alternatives and why not:** `os.getenv` everywhere (untyped, scattered, silent `None`s), python-dotenv alone (loads the file but no validation).
- **Core concepts / APIs we use:** `BaseSettings`, `SettingsConfigDict(env_file=".env")`, env var name = field name (case-insensitive), cached `get_settings()` so it's loaded once.
- **Docs:** https://docs.pydantic.dev/latest/concepts/pydantic_settings/
