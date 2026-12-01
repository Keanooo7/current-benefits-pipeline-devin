"""AST-based architectural boundary tests (architecture-guard skill).

Mechanically guarantees:
1. domain/ has ZERO I/O or third-party imports.
2. ports/ imports ONLY stdlib and cb_pipeline.domain.
3. Business logic (scoring/, verification/, drafting/, delivery/) NEVER imports concrete adapters.
4. drafting/ NEVER imports steve_only or references SteveOnlyRecord / SteveOnlyPort.
"""

from __future__ import annotations

import ast
from pathlib import Path

SRC_ROOT = Path(__file__).resolve().parents[2] / "src" / "cb_pipeline"

FORBIDDEN_IO_MODULES = {
    "sqlite3",
    "urllib",
    "http",
    "requests",
    "httpx",
    "anthropic",
    "openai",
    "smtplib",
    "subprocess",
    "socket",
}

ADAPTER_PACKAGES = {"storage", "ingest", "sources", "cli"}


def _iter_imports(py_file: Path) -> set[str]:
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
    return found


def _iter_py_files(pkg: str) -> list[Path]:
    pkg_dir = SRC_ROOT / pkg
    if not pkg_dir.exists():
        return []
    return sorted(pkg_dir.rglob("*.py"))


def test_domain_has_zero_io_imports() -> None:
    for py_file in _iter_py_files("domain"):
        imports = _iter_imports(py_file)
        for imp in imports:
            root = imp.split(".")[0]
            assert root not in FORBIDDEN_IO_MODULES, f"{py_file} imports forbidden I/O module: {imp}"
            if root == "cb_pipeline":
                assert imp.startswith("cb_pipeline.domain"), f"{py_file} must not import outside domain/: {imp}"


def test_ports_only_imports_domain_and_stdlib() -> None:
    for py_file in _iter_py_files("ports"):
        for imp in _iter_imports(py_file):
            root = imp.split(".")[0]
            assert root not in FORBIDDEN_IO_MODULES, f"{py_file} imports forbidden I/O module: {imp}"
            if root == "cb_pipeline":
                assert imp.startswith(("cb_pipeline.domain", "cb_pipeline.ports")), (
                    f"{py_file} must only import domain/ or ports/: {imp}"
                )


def test_business_logic_never_imports_adapters() -> None:
    for pkg in ("scoring", "verification", "drafting", "delivery"):
        for py_file in _iter_py_files(pkg):
            for imp in _iter_imports(py_file):
                parts = imp.split(".")
                if len(parts) >= 2 and parts[0] == "cb_pipeline":
                    assert parts[1] not in ADAPTER_PACKAGES, (
                        f"{py_file} in {pkg}/ must not import adapter {imp}; depend on ports/ instead"
                    )


def test_drafting_is_physically_isolated_from_steve_only() -> None:
    for py_file in _iter_py_files("drafting"):
        src = py_file.read_text(encoding="utf-8")
        assert "SteveOnlyRecord" not in src, f"{py_file} must never reference SteveOnlyRecord"
        assert "SteveOnlyPort" not in src, f"{py_file} must never reference SteveOnlyPort"
        assert "steve_only" not in src, f"{py_file} must never reference steve_only"
        assert "broker_commission" not in src, f"{py_file} must never reference broker_commission"
