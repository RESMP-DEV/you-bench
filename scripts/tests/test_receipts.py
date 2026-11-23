"""Tests for the durable receipt writer."""

import json
from pathlib import Path

import pytest

from you_bench.receipts import (
    Receipt,
    ReceiptValidationError,
    read_receipt,
    validate_receipt,
    write_receipt,
)


def _receipt() -> Receipt:
    return Receipt(
        recorded_at="2026-11-22T12:00:00Z",
        platform="test",
        source_revision="abc123",
        dirty=False,
        lane="scaffold",
        models=["zai,glm-5.4"],
        suite_digests={"cases": "digest"},
        checks=[
            {
                "command": "pytest",
                "exit_code": 0,
                "elapsed_seconds": 1.5,
                "log": "build/reports/quality/logs/pytest.log",
            }
        ],
        scope="This run does not prove that any lane, case set, or model score works.",
        non_claims=["No lane was executed.", "No model score exists."],
        passed=True,
    )


def test_write_receipt_replaces_a_stale_file(tmp_path: Path) -> None:
    target = tmp_path / "receipt.json"
    target.write_text("stale receipt from an interrupted run", encoding="utf-8")
    write_receipt(target, _receipt())
    payload = json.loads(target.read_text(encoding="utf-8"))
    assert payload["lane"] == "scaffold"
    assert "stale" not in target.read_text(encoding="utf-8")


def test_write_receipt_uses_sorted_keys_and_two_space_indent(tmp_path: Path) -> None:
    target = tmp_path / "receipt.json"
    write_receipt(target, _receipt())
    text = target.read_text(encoding="utf-8")
    assert text.startswith('{\n  "checks": [')
    payload = json.loads(text)
    assert list(payload) == sorted(payload)


def test_write_receipt_creates_missing_parent_directories(tmp_path: Path) -> None:
    target = tmp_path / "build" / "reports" / "quality" / "receipt.json"
    write_receipt(target, _receipt())
    assert target.is_file()


def test_read_receipt_round_trips_the_written_fields(tmp_path: Path) -> None:
    target = tmp_path / "receipt.json"
    write_receipt(target, _receipt())
    payload = read_receipt(target)
    assert payload["source_revision"] == "abc123"
    assert payload["dirty"] is False
    assert payload["models"] == ["zai,glm-5.4"]
    assert payload["checks"][0]["command"] == "pytest"
    assert payload["non_claims"] == ["No lane was executed.", "No model score exists."]


def test_read_receipt_rejects_a_non_object_payload(tmp_path: Path) -> None:
    target = tmp_path / "receipt.json"
    target.write_text("[1, 2, 3]", encoding="utf-8")
    with pytest.raises(ReceiptValidationError):
        read_receipt(target)


def test_validate_receipt_accepts_a_complete_receipt() -> None:
    validate_receipt(_receipt().to_dict())


def test_validate_receipt_rejects_a_missing_scope() -> None:
    payload = _receipt().to_dict()
    del payload["scope"]
    with pytest.raises(ReceiptValidationError):
        validate_receipt(payload)
