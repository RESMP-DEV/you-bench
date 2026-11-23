"""Durable run receipts.

A receipt is the durable record of a run: when it happened, on what source
revision, which models were involved, which commands ran with their exit codes
and elapsed time, and what the run does not prove. Receipts are written to
machine state under `build/reports/<mode>/receipt.json`; only sanitized,
human-reviewed evidence is tracked under `evidence/`.
"""

import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import jsonschema

RECEIPT_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "you-bench run receipt",
    "type": "object",
    "required": [
        "checks",
        "dirty",
        "lane",
        "models",
        "non_claims",
        "passed",
        "platform",
        "recorded_at",
        "scope",
        "source_revision",
        "suite_digests",
    ],
    "properties": {
        "recorded_at": {"type": "string", "minLength": 1},
        "platform": {"type": "string"},
        "source_revision": {"type": "string"},
        "dirty": {"type": "boolean"},
        "lane": {"type": "string"},
        "models": {"type": "array", "items": {"type": "string"}},
        "suite_digests": {"type": "object", "additionalProperties": {"type": "string"}},
        "checks": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["command", "exit_code", "elapsed_seconds", "log"],
                "properties": {
                    "command": {"type": "string"},
                    "exit_code": {"type": "integer"},
                    "elapsed_seconds": {"type": "number", "minimum": 0},
                    "log": {"type": "string"},
                },
            },
        },
        "scope": {"type": "string", "minLength": 1},
        "non_claims": {"type": "array", "items": {"type": "string"}},
        "passed": {"type": "boolean"},
    },
}


class ReceiptValidationError(ValueError):
    """Raised when a receipt payload does not satisfy the receipt schema."""


def utc_now_iso() -> str:
    """Return the current UTC time as an ISO 8601 timestamp."""
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass(frozen=True)
class Receipt:
    """The durable record of one verification or measurement run."""

    recorded_at: str = field(default_factory=utc_now_iso)
    platform: str = ""
    source_revision: str = ""
    dirty: bool = True
    lane: str = "scaffold"
    models: list[str] = field(default_factory=list)
    suite_digests: dict[str, str] = field(default_factory=dict)
    checks: list[dict[str, Any]] = field(default_factory=list)
    scope: str = ""
    non_claims: list[str] = field(default_factory=list)
    passed: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Return the receipt as a plain JSON-serializable dictionary."""
        return asdict(self)


def write_receipt(path: Path | str, receipt: Receipt | Mapping[str, Any]) -> Path:
    """Write a receipt to `path`, replacing any stale file at that path.

    The stale file is unlinked before writing so an interrupted run can never
    leave a previous receipt in place and be mistaken for the current one.

    Args:
        path: Destination path of the receipt file.
        receipt: The receipt to serialize.

    Returns:
        The path the receipt was written to.
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.unlink(missing_ok=True)
    payload = receipt.to_dict() if isinstance(receipt, Receipt) else dict(receipt)
    target.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return target


def read_receipt(path: Path | str) -> dict[str, Any]:
    """Read a receipt from `path` and return it as a dictionary."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ReceiptValidationError(f"receipt at {Path(path).name} is not a JSON object")
    return payload


def validate_receipt(payload: Mapping[str, Any]) -> None:
    """Validate a receipt payload against the receipt schema.

    Args:
        payload: The receipt fields to validate.

    Raises:
        ReceiptValidationError: If the payload does not satisfy the schema.
    """
    try:
        jsonschema.validate(instance=dict(payload), schema=RECEIPT_SCHEMA)
    except jsonschema.ValidationError as error:
        raise ReceiptValidationError(
            f"receipt failed schema validation: {error.message}"
        ) from error
