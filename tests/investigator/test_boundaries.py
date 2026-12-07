"""The agents may only see what an on-call engineer sees. The answers live in evals/ and the
sandbox's chaos code, so nothing in investigator/ may import them."""

import ast
from pathlib import Path

import investigator

FORBIDDEN = ("evals", "sandbox_chaos", "sandbox_common")


def imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text())
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


def test_investigator_never_imports_ground_truth_or_fault_injection() -> None:
    root = Path(investigator.__file__).parent
    offenders = {
        f"{path.relative_to(root)}: {module}"
        for path in root.rglob("*.py")
        for module in imported_modules(path)
        if module.split(".")[0] in FORBIDDEN
    }
    assert offenders == set()
