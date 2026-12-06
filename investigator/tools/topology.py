from pathlib import Path

from pydantic import BaseModel


class Call(BaseModel):
    target: str
    timeout_s: float | None


class ServiceInfo(BaseModel):
    name: str
    description: str
    calls: list[Call]
    datastores: list[str]


class Topology(BaseModel):
    services: list[ServiceInfo]


def get_topology(path: Path) -> Topology:
    return Topology.model_validate_json(path.read_text())
