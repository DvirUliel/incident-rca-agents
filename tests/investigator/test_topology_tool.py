from investigator.config import Settings
from investigator.tools.topology import get_topology


def test_sandbox_topology_loads() -> None:
    topology = get_topology(Settings().topology_path)

    by_name = {s.name: s for s in topology.services}
    assert set(by_name) == {"gateway", "orders", "payments"}
    assert [c.target for c in by_name["orders"].calls] == ["payments"]
