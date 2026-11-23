#!/usr/bin/env python3
"""Dispatch a named you-bench verification check.

Usage:
    uv run python scripts/you_bench.py structure
    uv run python scripts/you_bench.py quality

The dispatcher writes a machine receipt under `build/reports/<check>/receipt.json`
and exits non-zero when a check reports findings.
"""

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
CHECK_NAMES = ("structure", "quality")


def _prepare_sys_path() -> None:
    """Put the repository root on the import path and drop the scripts directory.

    The scripts directory holds a module named `you_bench.py`; leaving it on
    `sys.path` would shadow the installed `you_bench` package.
    """
    kept: list[str] = []
    for entry in sys.path:
        if entry == "":
            kept.append(entry)
            continue
        try:
            resolved = Path(entry).resolve()
        except OSError:
            kept.append(entry)
            continue
        if resolved == SCRIPTS_DIR:
            continue
        kept.append(str(resolved))
    sys.path[:] = kept
    root = str(REPO_ROOT)
    if root not in kept:
        sys.path.insert(0, root)


_prepare_sys_path()

from scripts.check_quality import check as check_quality
from scripts.check_structure import check as check_structure
from scripts.common import git_state, platform_name, relative_path, utc_now_iso


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="you_bench.py",
        description="Run a named you-bench verification check.",
    )
    parser.add_argument("check", choices=CHECK_NAMES, help="The check to run.")
    parser.add_argument(
        "--repo-root",
        default=str(REPO_ROOT),
        help="Repository root to check.",
    )
    return parser.parse_args(argv)


def _run_structure(repo_root: Path, log_path: Path) -> tuple[list[str], dict[str, Any]]:
    started = time.monotonic()
    findings = check_structure(repo_root)
    elapsed = time.monotonic() - started
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text(
        "\n".join(findings) if findings else "no findings\n",
        encoding="utf-8",
    )
    entry = {
        "command": "python scripts/you_bench.py structure",
        "exit_code": 0 if not findings else 1,
        "elapsed_seconds": round(elapsed, 3),
        "log": relative_path(log_path, repo_root),
    }
    return findings, entry


def _base_receipt(lane: str) -> dict[str, Any]:
    return {
        "recorded_at": utc_now_iso(),
        "platform": platform_name(),
        "source_revision": git_state(REPO_ROOT)[0],
        "dirty": git_state(REPO_ROOT)[1],
        "lane": lane,
        "models": [],
        "suite_digests": {},
        "checks": [],
        "scope": (
            "This run does not prove that any lane, case set, provider route, or model "
            "score is correct."
        ),
        "non_claims": [
            "No lane was executed.",
            "No provider route was exercised.",
            "No model score exists.",
        ],
        "passed": True,
    }


def _write_receipt(repo_root: Path, mode: str, receipt: dict[str, Any]) -> Path:
    path = repo_root / "build" / "reports" / mode / "receipt.json"
    try:
        from you_bench.receipts import write_receipt
    except ImportError:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.unlink(missing_ok=True)
        path.write_text(
            json.dumps(receipt, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        return path
    write_receipt(path, receipt)
    return path


def main(argv: list[str] | None = None) -> int:
    """Run the requested check and return the process exit code."""
    args = _parse_args(sys.argv[1:] if argv is None else argv)
    repo_root = Path(args.repo_root).resolve()
    log_path = repo_root / "build" / "reports" / args.check / "logs" / "structure.log"
    structure_findings, structure_entry = _run_structure(repo_root, log_path)
    if args.check == "structure":
        findings = structure_findings
        receipt = _base_receipt("scaffold")
        receipt["checks"] = [structure_entry]
    else:
        quality_findings, receipt = check_quality(repo_root)
        findings = [*structure_findings, *quality_findings]
        receipt["checks"] = [*receipt["checks"], structure_entry]
    receipt["source_revision"] = git_state(repo_root)[0]
    receipt["dirty"] = git_state(repo_root)[1]
    receipt["passed"] = not findings
    receipt_path = _write_receipt(repo_root, args.check, receipt)
    for finding in findings:
        print(f"FAIL {finding}")
    print(
        f"{args.check}: {len(receipt['checks'])} checks, {len(findings)} findings, "
        f"receipt {relative_path(receipt_path, repo_root)}"
    )
    return 0 if not findings else 1


if __name__ == "__main__":
    raise SystemExit(main())
