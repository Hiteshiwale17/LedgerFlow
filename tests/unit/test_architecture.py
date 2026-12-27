"""Architecture guard test: domain/ must remain pure Python."""

from __future__ import annotations

import ast
from pathlib import Path

FORBIDDEN_IMPORTS = {
    "sqlalchemy",
    "fastapi",
    "asyncpg",
    "starlette",
    "pydantic",
    "sklearn",
    "pandas",
    "ledgerflow.adapters",
    "ledgerflow.interfaces",
    "ledgerflow.workers",
    "ledgerflow.application",
}


def _collect_imports(py_file: Path) -> set[str]:
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module)
    return imports


def test_domain_has_no_forbidden_imports() -> None:
    domain_dir = Path(__file__).resolve().parents[2] / "src" / "ledgerflow" / "domain"
    assert domain_dir.is_dir(), f"Expected domain directory at {domain_dir}"
    violations: list[str] = []

    for py_file in sorted(domain_dir.rglob("*.py")):
        for mod in _collect_imports(py_file):
            for forbidden in FORBIDDEN_IMPORTS:
                if mod == forbidden or mod.startswith(f"{forbidden}."):
                    violations.append(f"{py_file.name}: forbidden import '{mod}'")

    assert not violations, "Architecture violations in domain/:\n" + "\n".join(violations)
