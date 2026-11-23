"""Tests for the local quality gate and the check dispatcher."""

import json
import subprocess
import sys
from pathlib import Path

from scripts.check_quality import check

DISPATCHER = Path(__file__).resolve().parents[1] / "you_bench.py"


def _write_clean_repo(root: Path) -> None:
    (root / "sample.py").write_text(
        "def add(a: int, b: int) -> int:\n    return a + b\n", encoding="utf-8"
    )
    (root / "test_sample.py").write_text(
        "def test_add() -> None:\n    assert True\n", encoding="utf-8"
    )


def test_clean_repository_passes_every_command(tmp_path: Path) -> None:
    _write_clean_repo(tmp_path)
    findings, receipt = check(tmp_path)
    assert findings == []
    assert receipt["passed"] is True
    assert len(receipt["checks"]) == 3
    assert [entry["command"] for entry in receipt["checks"]] == [
        "ruff format --check .",
        "ruff check .",
        "pytest",
    ]
    assert all(entry["exit_code"] == 0 for entry in receipt["checks"])
    assert all(entry["elapsed_seconds"] >= 0 for entry in receipt["checks"])
    for entry in receipt["checks"]:
        assert (tmp_path / entry["log"]).is_file()


def test_unformatted_source_is_reported(tmp_path: Path) -> None:
    (tmp_path / "sample.py").write_text("x=1\n", encoding="utf-8")
    findings, receipt = check(tmp_path)
    assert findings
    assert receipt["passed"] is False
    format_check = receipt["checks"][0]
    assert format_check["command"] == "ruff format --check ."
    assert format_check["exit_code"] != 0


def test_receipt_carries_scope_and_non_claims(tmp_path: Path) -> None:
    _write_clean_repo(tmp_path)
    _, receipt = check(tmp_path)
    assert "does not prove" in receipt["scope"]
    assert receipt["non_claims"]
    assert isinstance(receipt["dirty"], bool)
    assert isinstance(receipt["source_revision"], str)


def test_dispatcher_exits_non_zero_on_structure_findings(tmp_path: Path) -> None:
    completed = subprocess.run(
        [sys.executable, str(DISPATCHER), "structure", "--repo-root", str(tmp_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 1
    assert "AGENTS.md is missing" in completed.stdout
    receipt_path = tmp_path / "build" / "reports" / "structure" / "receipt.json"
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert receipt["passed"] is False
    assert receipt["checks"][0]["exit_code"] == 1


def test_dispatcher_exits_zero_on_a_clean_structure(tmp_path: Path) -> None:
    (tmp_path / "AGENTS.md").write_text("# agents\n", encoding="utf-8")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "architecture.md").write_text("# architecture\n", encoding="utf-8")
    (tmp_path / "CLAUDE.md").symlink_to("AGENTS.md")
    completed = subprocess.run(
        [sys.executable, str(DISPATCHER), "structure", "--repo-root", str(tmp_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout
    receipt_path = tmp_path / "build" / "reports" / "structure" / "receipt.json"
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert receipt["passed"] is True
