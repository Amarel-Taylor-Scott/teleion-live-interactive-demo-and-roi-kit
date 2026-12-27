"""Mechanical conformance gates: AST zero-magic-literals, domain-agnostic naming, analog framing, zero em dash, and grid lifecycle."""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path
from typing import List, Tuple

import pytest

from src.grid_runtime import GridLifecycleError, load_default_grid

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
CONFIG_DIR = REPO_ROOT / "config"
TESTS_DIR = REPO_ROOT / "tests"

ALLOWED_NUMERIC_IDENTITIES = {0, 1, -1, 0.0, 1.0}

FORBIDDEN_VERTICAL_TOKENS = (
    "real_estate",
    "realestate",
    "healthcare",
    "fintech",
    "ecommerce",
    "mortgage",
    "hospitality",
    "parcel",
    "retail",
    "banking",
    "medical",
    "pharma",
    "telecom",
    "aviation",
    "automotive",
    "insurance",
    "logistics",
    "grocery",
    "clinic",
    "hotel",
)

FORBIDDEN_CODE_BRAND_TOKENS = ("teleion",)


def _iter_repo_text_files() -> List[Path]:
    extensions = {".py", ".json", ".md", ".html", ".js", ".mjs", ".toml", ".css", ".txt"}
    found: List[Path] = []
    for path in sorted(REPO_ROOT.rglob("*")):
        if not path.is_file():
            continue
        rel_parts = path.relative_to(REPO_ROOT).parts
        if any(part.startswith(".") or part == "__pycache__" for part in rel_parts):
            continue
        if path.suffix.lower() in extensions:
            found.append(path)
    return found


def _collect_magic_numeric_violations(py_file: Path) -> List[str]:
    source = py_file.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(py_file))
    parent_map = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parent_map[child] = parent

    violations: List[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant):
            continue
        if isinstance(node.value, bool):
            continue
        if not isinstance(node.value, (int, float)):
            continue
        parent = parent_map.get(node)
        effective_value = node.value
        if isinstance(parent, ast.UnaryOp) and isinstance(parent.op, ast.USub):
            effective_value = -node.value
        if effective_value not in ALLOWED_NUMERIC_IDENTITIES:
            violations.append(
                f"{py_file.relative_to(REPO_ROOT)}:{node.lineno}: disallowed numeric literal {effective_value!r}"
            )
    return violations


def test_zero_hardcoded_values_ast_gate() -> None:
    """ZeroHardcodedValuesAstGate: enforce zero non-identity numeric literals across src/*.py."""
    all_violations: List[str] = []
    py_files = sorted(SRC_DIR.glob("*.py"))
    assert py_files, "Expected operational Python modules under src/."
    for py_file in py_files:
        all_violations.extend(_collect_magic_numeric_violations(py_file))
    assert not all_violations, "ZeroHardcodedValuesAstGate violations:\n" + "\n".join(all_violations)


def test_domain_agnostic_naming_gate() -> None:
    """DomainAgnosticNamingGate: verify universal computational primitives across config/, src/, and tests/."""
    violations: List[str] = []

    for folder in (CONFIG_DIR, SRC_DIR, TESTS_DIR):
        for path in sorted(folder.rglob("*")):
            if path.is_dir() or "__pycache__" in path.parts:
                continue
            rel = str(path.relative_to(REPO_ROOT)).lower()
            for token in FORBIDDEN_VERTICAL_TOKENS + FORBIDDEN_CODE_BRAND_TOKENS:
                if token in rel:
                    violations.append(f"Filename violation ({token}): {rel}")

    for json_path in sorted(CONFIG_DIR.glob("*.json")):
        spec = json.loads(json_path.read_text(encoding="utf-8"))
        schema_tokens = [
            str(spec.get("schema_id", "")),
            str(spec.get("grid_id", "")),
            *[str(ax.get("name", "")) for ax in spec.get("axes", [])],
            *[str(k) for k in spec.get("regimes", {}).keys()],
        ]
        for item in schema_tokens:
            lower = item.lower()
            for token in FORBIDDEN_VERTICAL_TOKENS + FORBIDDEN_CODE_BRAND_TOKENS:
                if token in lower:
                    violations.append(f"Grid schema violation ({token}): {json_path.name}:{item}")

    for py_file in sorted(SRC_DIR.glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                lower = node.name.lower()
                for token in FORBIDDEN_VERTICAL_TOKENS + FORBIDDEN_CODE_BRAND_TOKENS:
                    if token in lower:
                        violations.append(
                            f"Symbol violation ({token}): {py_file.name}:{node.lineno} {node.name}"
                        )

    assert not violations, "DomainAgnosticNamingGate violations:\n" + "\n".join(violations)


def test_analog_language_and_banned_terms_gate() -> None:
    """Enforce continuous 0 to 100 framing and zero prohibited Rule 05/08 terms across the entire repo."""
    banned_patterns: Tuple[str, ...] = (
        "".join(["rule", "book"]),
        "".join(["rule", " ", "pack"]),
        "".join(["contradiction", " ", "shield"]),
        "".join(["policy", " ", "shield"]),
        "".join(["approved", " ", "item"]),
        "".join(["approved", " ", "rule"]),
        "".join(["bee", "hiiv"]),
        "".join(["oper", "-36a975"]),
        "".join(["revoked", " ", "key"]),
        "".join(["revoked", "_", "key"]),
        "".join(["pass", "/", "fail"]),
        "".join(["pass", "-", "fail"]),
        "".join(["binary", " ", "pass"]),
        "".join(["prices,", " ", "rules", " ", "and", " ", "steps"]),
        "".join(["every", " ", "answer,", " ", "decision", " ", "and", " ", "document"]),
        "".join(["pick", " ", "your", " ", "trade"]),
        "".join(["the", " ", "more", " ", "you", " ", "use", " ", "it"]),
    )
    compiled = [re.compile(re.escape(pat), re.IGNORECASE) for pat in banned_patterns]

    violations: List[str] = []
    for path in _iter_repo_text_files():
        text = path.read_text(encoding="utf-8")
        for pat, rx in zip(banned_patterns, compiled):
            if rx.search(text):
                violations.append(f"{path.relative_to(REPO_ROOT)}: matched prohibited term '{pat}'")

    assert not violations, "AnalogLanguageAndBannedTermGate violations:\n" + "\n".join(violations)


def test_zero_em_dash_gate() -> None:
    """Enforce zero U+2014 em dash characters anywhere in repository files."""
    em_dash = chr(0x2014)
    violations: List[str] = []
    for path in _iter_repo_text_files():
        text = path.read_text(encoding="utf-8")
        if em_dash in text:
            count = text.count(em_dash)
            violations.append(f"{path.relative_to(REPO_ROOT)}: found {count} U+2014 character(s)")
    assert not violations, "ZeroEmDashGate violations:\n" + "\n".join(violations)


def test_grid_lifecycle_bounds_and_boundary_expansion() -> None:
    """Verify NodeGrid ParameterBounds clamping, fail-closed GridLedger promotion, and boundary auto-expansion."""
    grid = load_default_grid()
    cell = grid.resolve_cell()
    assert grid.ledger.current_state(cell.cell_id) == "applicable"

    with pytest.raises(GridLifecycleError):
        grid.ledger.transition(cell.cell_id, "promoted")

    clamped = grid.bounds.clamp_value("agent_count_default", 999)
    assert clamped == int(grid.axes["agent_count_default"].high)

    expanded = grid.expand_boundary("agent_count_max", float(grid.axes["agent_count_max"].high))
    assert expanded.generation == grid.generation + 1
    assert expanded.axes["agent_count_max"].high > grid.axes["agent_count_max"].high
