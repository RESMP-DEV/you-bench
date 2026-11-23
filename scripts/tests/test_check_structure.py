"""Tests for the repository structure checks."""

import subprocess
from pathlib import Path

from scripts.check_structure import check

REPO_ROOT = Path(__file__).resolve().parents[2]
ABSOLUTE_PREFIX = "/" + "Users" + "/"


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True)


def _init_repo(root: Path) -> None:
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "worker@example.invalid")
    _git(root, "config", "user.name", "Worker")


def _commit_all(root: Path) -> None:
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "fixture")


def _write_minimal_repo(root: Path) -> None:
    (root / "AGENTS.md").write_text("# agents\n", encoding="utf-8")
    (root / "docs").mkdir()
    (root / "docs" / "architecture.md").write_text("# architecture\n", encoding="utf-8")
    (root / "CLAUDE.md").symlink_to("AGENTS.md")


def test_real_repository_satisfies_the_structure_contract() -> None:
    findings = check(REPO_ROOT)
    assert findings == []


def test_missing_required_files_are_reported(tmp_path: Path) -> None:
    findings = check(tmp_path)
    assert any("AGENTS.md is missing" in finding for finding in findings)
    assert any("docs/architecture.md is missing" in finding for finding in findings)


def test_relative_symlink_to_agents_is_accepted(tmp_path: Path) -> None:
    _write_minimal_repo(tmp_path)
    findings = check(tmp_path)
    assert not any("CLAUDE.md" in finding for finding in findings)


def test_absolute_symlink_target_is_reported(tmp_path: Path) -> None:
    _write_minimal_repo(tmp_path)
    (tmp_path / "CLAUDE.md").unlink()
    (tmp_path / "CLAUDE.md").symlink_to(tmp_path / "AGENTS.md")
    findings = check(tmp_path)
    assert any("absolute target" in finding for finding in findings)


def test_symlink_to_another_file_is_reported(tmp_path: Path) -> None:
    _write_minimal_repo(tmp_path)
    (tmp_path / "CLAUDE.md").unlink()
    (tmp_path / "OTHER.md").write_text("# other\n", encoding="utf-8")
    (tmp_path / "CLAUDE.md").symlink_to("OTHER.md")
    findings = check(tmp_path)
    assert any("must be exactly AGENTS.md" in finding for finding in findings)


def test_workflow_directory_is_reported(tmp_path: Path) -> None:
    _write_minimal_repo(tmp_path)
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    (tmp_path / ".github" / "workflows" / "ci.yml").write_text("on: push\n", encoding="utf-8")
    findings = check(tmp_path)
    assert any(".github/workflows" in finding for finding in findings)


def test_absolute_home_path_in_tracked_file_is_reported(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    _write_minimal_repo(tmp_path)
    (tmp_path / "docs" / "notes.md").write_text(
        f"artifact at {ABSOLUTE_PREFIX}someone/file.txt\n",
        encoding="utf-8",
    )
    _commit_all(tmp_path)
    findings = check(tmp_path)
    assert any(
        "docs/notes.md" in finding and "absolute home path" in finding for finding in findings
    )


def test_absolute_home_path_in_untracked_file_is_not_reported(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    _write_minimal_repo(tmp_path)
    (tmp_path / "docs" / "notes.md").write_text(
        f"artifact at {ABSOLUTE_PREFIX}someone/file.txt\n",
        encoding="utf-8",
    )
    findings = check(tmp_path)
    assert not any("notes.md" in finding for finding in findings)
