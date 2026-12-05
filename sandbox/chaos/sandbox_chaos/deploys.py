"""The deploy history the Deploy agent will read, like a CI/CD system's release log.

`seed.json` holds normal past deploys with times relative to now. `deploys.json` is the
live log (gitignored): reset rebuilds it from the seed, and deploy scenarios append to it.
"""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from sandbox_chaos.scenarios import Deploy

DEPLOYS_DIR = Path(__file__).resolve().parents[2] / "deploys"
SEED_FILE = DEPLOYS_DIR / "seed.json"
LOG_FILE = DEPLOYS_DIR / "deploys.json"
DIFFS_DIR = DEPLOYS_DIR / "diffs"


def reset_log() -> None:
    now = datetime.now(UTC)
    seed = json.loads(SEED_FILE.read_text())
    records = []
    for entry in seed:
        hours_ago = entry.pop("hours_ago")
        entry["deployed_at"] = (now - timedelta(hours=hours_ago)).isoformat(timespec="seconds")
        records.append(entry)
    records.sort(key=lambda r: r["deployed_at"])
    LOG_FILE.write_text(json.dumps(records, indent=2) + "\n")


def record_deploy(deploy: Deploy) -> dict[str, str]:
    if not LOG_FILE.exists():
        reset_log()
    records = json.loads(LOG_FILE.read_text())
    record = {
        "id": f"dep_{uuid4().hex[:8]}",
        "service": deploy.service,
        "version": deploy.version,
        "author": deploy.author,
        "message": deploy.message,
        "diff_file": deploy.diff_file,
        "deployed_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    records.append(record)
    LOG_FILE.write_text(json.dumps(records, indent=2) + "\n")
    return record
