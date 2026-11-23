"""Shared helpers for the you-bench verification scripts.

The helpers stay free of imports from the installed `you_bench` package so the
scripts run from a clean checkout with nothing but the standard library.
"""

import platform
import subprocess
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

COMMAND_TIMEOUT_SECONDS = 1800.0


@dataclass(frozen=True)
class CommandResult:
    """The observed result of one verification command."""

    command: str
    exit_code: int
    elapsed_seconds: float
    log: str
    stdout: str = ""
    stderr: str = ""


def utc_now_iso() -> str:
    """Return the current UTC time as an ISO 8601 timestamp."""
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def platform_name() -> str:
    """Return a description of the platform the check ran on."""
    return platform.platform()


def relative_path(path: Path, root: Path) -> str:
    """Return `path` relative to `root`, or its file name when it is outside."""
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.name


def run_command(command: Sequence[str], cwd: Path, label: str, log_path: Path) -> CommandResult:
    """Run one command, capture its output into `log_path`, and time it."""
    started = time.monotonic()
    try:
        completed = subprocess.run(
            list(command),
            cwd=cwd,
            capture_output=True,
            text=True,
            check=False,
            timeout=COMMAND_TIMEOUT_SECONDS,
        )
        exit_code = completed.returncode
        stdout = completed.stdout
        stderr = completed.stderr
    except subprocess.TimeoutExpired as error:
        exit_code = 124
        stdout = error.stdout or ""
        stderr = (
            error.stderr or ""
        ) + f"\ncommand timed out after {COMMAND_TIMEOUT_SECONDS} seconds\n"
    elapsed = time.monotonic() - started
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text(
        f"$ {label}\nexit_code: {exit_code}\n\n--- stdout ---\n{stdout}\n--- stderr ---\n{stderr}",
        encoding="utf-8",
    )
    return CommandResult(
        command=label,
        exit_code=exit_code,
        elapsed_seconds=round(elapsed, 3),
        log=relative_path(log_path, cwd),
        stdout=stdout,
        stderr=stderr,
    )


def _git_output(repo_root: Path, *args: str) -> str:
    try:
        completed = subprocess.run(
            ["git", *args],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    if completed.returncode != 0:
        return ""
    return completed.stdout.strip()


def git_state(repo_root: Path) -> tuple[str, bool]:
    """Return the source revision and the dirty flag of the working tree."""
    revision = _git_output(repo_root, "rev-parse", "HEAD")
    if not revision:
        return ("unknown", False)
    status = _git_output(repo_root, "status", "--porcelain")
    return (revision, bool(status))


def git_tracked_files(repo_root: Path) -> list[str] | None:
    """Return the tracked files of the repository, or None when git is unusable."""
    try:
        completed = subprocess.run(
            ["git", "ls-files", "-z"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0:
        return None
    return [entry for entry in completed.stdout.split("\0") if entry]
