"""Local quality gate for you-bench.

The gate runs the same commands a contributor runs locally: format check,
lint, and the test suite. Every command is timed and its exit code is
recorded, so the gate can write a receipt instead of a bare pass or fail.
"""

import sys
from pathlib import Path
from typing import Any

from scripts.common import git_state, platform_name, run_command, utc_now_iso

REPORT_ROOT = Path("build") / "reports" / "quality"


def commands() -> list[tuple[str, str, list[str]]]:
    """Return the quality commands as `(name, display, argv)` triples."""
    return [
        (
            "ruff-format",
            "ruff format --check .",
            [sys.executable, "-m", "ruff", "format", "--check", "."],
        ),
        (
            "ruff-check",
            "ruff check .",
            [sys.executable, "-m", "ruff", "check", "."],
        ),
        (
            "pytest",
            "pytest",
            [sys.executable, "-m", "pytest"],
        ),
    ]


def check(repo_root: Path | str) -> tuple[list[str], dict[str, Any]]:
    """Run the quality commands and return the findings and a receipt.

    Args:
        repo_root: The repository root to check.

    Returns:
        The findings, and a receipt dictionary that matches the receipt
        schema written by `you_bench.receipts`.
    """
    root = Path(repo_root)
    log_dir = root / REPORT_ROOT / "logs"
    findings: list[str] = []
    checks: list[dict[str, Any]] = []
    for name, display, argv in commands():
        result = run_command(argv, cwd=root, label=display, log_path=log_dir / f"{name}.log")
        checks.append(
            {
                "command": result.command,
                "exit_code": result.exit_code,
                "elapsed_seconds": result.elapsed_seconds,
                "log": result.log,
            }
        )
        if result.exit_code != 0:
            findings.append(f"{display} exited {result.exit_code}; see {result.log}")
    revision, dirty = git_state(root)
    receipt: dict[str, Any] = {
        "recorded_at": utc_now_iso(),
        "platform": platform_name(),
        "source_revision": revision,
        "dirty": dirty,
        "lane": "scaffold",
        "models": [],
        "suite_digests": {},
        "checks": checks,
        "scope": (
            "This run does not prove that any lane, case set, provider route, or model "
            "score is correct."
        ),
        "non_claims": [
            "No lane was executed.",
            "No provider route was exercised.",
            "No model score exists.",
        ],
        "passed": not findings,
    }
    return findings, receipt
