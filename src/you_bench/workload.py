"""Probabilistic sampling of sanitized day-to-day work with holdout rotation.

Raw transcripts are private and never leave the machine. This lane reads a
private JSONL corpus, sanitizes every record, classifies it against the
sampling frame, and writes only sanitized sample text under ignored `build/`
state. The holdout command emits a manifest of digests and aggregates, never
text, so evaluated samples stay inside the build directory.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any

import typer

BUILD_ROOT = Path("build")
FRAME_PATH = Path("benchmarks") / "workload" / "frame.json"
SAMPLE_OUTPUT_PATH = BUILD_ROOT / "reports" / "workload" / "sample.jsonl"
HOLDOUT_OUTPUT_PATH = BUILD_ROOT / "reports" / "workload" / "holdout" / "manifest.json"
HOLDOUT_SCHEMA_VERSION = 1
OTHER_DOMAIN = "other"
DEFAULT_OTHER_WEIGHT = 1.0
SECONDS_PER_DAY = 86400

REDACTED_EMAIL = "[REDACTED_EMAIL]"
REDACTED_IPV4 = "[REDACTED_IPV4]"
REDACTED_UUID = "[REDACTED_UUID]"
REDACTED_PATH = "[REDACTED_PATH]"
REDACTED_HEX = "[REDACTED_HEX]"

DIGEST_KEYS = frozenset({"digest", "sha256", "sha256_digest", "suite_digests"})


def _is_digest_key(key: str) -> bool:
    """Return whether a JSON key holds digests rather than free text."""
    lowered = key.lower()
    return lowered in DIGEST_KEYS or lowered.endswith("digest") or lowered.endswith("digests")


REDACTED_BEARER = "[REDACTED_BEARER_TOKEN]"
REDACTED_BASIC_AUTH = "[REDACTED_BASIC_AUTH]"
REDACTED_API_KEY = "[REDACTED_API_KEY]"
REDACTED_PRIVATE_KEY = "[REDACTED_PRIVATE_KEY]"

HOME_DIRECTORY = str(Path.home())

_PRIVATE_KEY_BEGIN = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")
_PRIVATE_KEY_BLOCK = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?-----END [A-Z0-9 ]*PRIVATE KEY-----",
    re.DOTALL,
)
_PRIVATE_KEY_OPEN = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*\Z",
    re.DOTALL,
)
_BEARER = re.compile(r"(?i)\bBearer\s*:?\s+[A-Za-z0-9._~+/=-]{8,}")
_BASIC_AUTH = re.compile(r"(?i)\b(?:proxy-)?authorization\s*:\s*basic\s+[A-Za-z0-9+/=]{8,}")
_SECRET_ASSIGNMENT = re.compile(
    r"(?i)\b[A-Za-z0-9_]*(?:API[_-]?KEY|SECRET|TOKEN|PASSWORD|PASSWD|ACCESS[_-]?KEY)"
    r"[A-Za-z0-9_]*\b\s*[:=]\s*[\"']?[A-Za-z0-9_\-./+=]{4,}[\"']?"
)
_API_KEY = re.compile(
    r"(?:"
    r"\bAKIA[0-9A-Z]{8,}\b"
    r"|\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{8,}\b"
    r"|\bsk-[A-Za-z0-9_-]{8,}\b"
    r"|\bxox[baprs]-[A-Za-z0-9-]{8,}\b"
    r"|\bAIza[0-9A-Za-z_-]{10,}\b"
    r"|\bhf_[A-Za-z0-9]{8,}\b"
    r"|\bglpat-[A-Za-z0-9_-]{8,}\b"
    r")"
)
_EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")
_UUID = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)
_IPV4 = re.compile(
    r"(?<![\d.])"
    r"(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}"
    r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)"
    r"(?![\d.])"
)
_ABSOLUTE_PATH = re.compile(
    r"(?<![\w:/.])/(?:[A-Za-z0-9._-]+/)*[A-Za-z0-9._-]+"
    r"|\bfile:/{1,3}(?:[A-Za-z0-9._-]+/)*[A-Za-z0-9._-]+"
)
# A 40 character lowercase hex run is a git commit id and a 64 character
# lowercase hex run is a sha256 digest. Receipts publish both on purpose, so
# they are not treated as secrets. Other runs of 32 or more hex characters are
# still flagged.
_HEX_TOKEN = re.compile(r"\b(?![0-9a-f]{40}\b)(?![0-9a-f]{64}\b)[0-9a-fA-F]{32,}\b")
_QUOTED_HEX = re.compile(r'"[0-9a-fA-F]{32,}"')
_HOME_REFERENCE = (
    re.compile(re.escape(HOME_DIRECTORY) + r"(?=$|[^A-Za-z0-9._-])")
    if HOME_DIRECTORY not in ("", "/")
    else None
)

SKIPPED_AUDIT_DIRECTORIES = frozenset(
    {
        ".git",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".sindexer",
        ".uv-cache",
        ".venv",
        "build",
        "runtime",
        "__pycache__",
        "node_modules",
    }
)


class WorkloadError(RuntimeError):
    """Raised when a workload lane command cannot complete."""


class FrameError(WorkloadError):
    """Raised when the sampling frame is missing or malformed."""


class CorpusError(WorkloadError):
    """Raised when the private JSONL corpus is missing or malformed."""


@dataclass(frozen=True)
class DomainSpec:
    """One weighted sampling-frame domain."""

    name: str
    weight: float
    description: str
    match_terms: tuple[str, ...]


@dataclass(frozen=True)
class SanitizedRecord:
    """One corpus record after sanitization and classification."""

    id: str
    domain: str
    timestamp: str
    digest: str
    text: str

    def to_dict(self) -> dict[str, str]:
        """Return the published sample shape for this record."""
        return {
            "id": self.id,
            "domain": self.domain,
            "timestamp": self.timestamp,
            "digest": self.digest,
            "text": self.text,
        }


@dataclass(frozen=True)
class Finding:
    """One unsanitized identifier found by the audit."""

    path: str
    line: int
    kind: str


def sha256_digest(text: str) -> str:
    """Return the sha256 hex digest of a UTF-8 string."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def opaque_id(record_id: str) -> str:
    """Return a stable, non-reversible reference for a private record id.

    A corpus id often embeds a session identifier, so the published sample
    carries a digest-derived reference instead of the original string.
    """
    return f"rec-{sha256_digest(record_id)[:16]}"


def _collapse_home(text: str) -> str:
    if _HOME_REFERENCE is None:
        return text
    return _HOME_REFERENCE.sub("~", text)


def sanitize(text: str) -> str:
    """Replace identifiers and credentials with typed placeholders.

    The replacement order matters: block credentials first, then headers and
    assignments, then standalone identifiers, then paths and long hex tokens.
    Placeholders contain no characters that any pattern matches, so applying
    `sanitize` twice returns the same string.

    Args:
        text: Raw record text that must not leave the machine.

    Returns:
        Text with emails, IPv4 addresses, UUIDs, absolute paths, long hex
        tokens, bearer and basic credentials, API keys, private keys, and home
        directory references replaced.
    """
    if not isinstance(text, str):
        raise TypeError("sanitize expects a string")

    result = _PRIVATE_KEY_BLOCK.sub(REDACTED_PRIVATE_KEY, text)
    result = _PRIVATE_KEY_OPEN.sub(REDACTED_PRIVATE_KEY, result)
    result = _BEARER.sub(REDACTED_BEARER, result)
    result = _BASIC_AUTH.sub(REDACTED_BASIC_AUTH, result)
    result = _EMAIL.sub(REDACTED_EMAIL, result)
    result = _UUID.sub(REDACTED_UUID, result)
    result = _IPV4.sub(REDACTED_IPV4, result)
    result = _SECRET_ASSIGNMENT.sub(REDACTED_API_KEY, result)
    result = _API_KEY.sub(REDACTED_API_KEY, result)
    result = _ABSOLUTE_PATH.sub(REDACTED_PATH, result)
    result = _HEX_TOKEN.sub(REDACTED_HEX, result)
    return _collapse_home(result)


def _domain_specs(frame: Mapping[str, Any]) -> tuple[DomainSpec, ...]:
    if not isinstance(frame, Mapping):
        raise FrameError("sampling frame must be a JSON object")
    domains = frame.get("domains")
    if not isinstance(domains, list) or not domains:
        raise FrameError("sampling frame must have a non-empty domains array")

    specs: list[DomainSpec] = []
    names: set[str] = set()
    for index, item in enumerate(domains):
        if not isinstance(item, Mapping):
            raise FrameError(f"sampling frame domain at index {index} is not an object")
        name = item.get("name")
        if not isinstance(name, str) or not name.strip():
            raise FrameError(f"sampling frame domain at index {index} has no name")
        name = name.strip()
        if name in names:
            raise FrameError(f"sampling frame domain name {name!r} is duplicated")
        names.add(name)

        weight = item.get("weight")
        if isinstance(weight, bool) or not isinstance(weight, (int, float)):
            raise FrameError(f"sampling frame domain {name!r} has no numeric weight")
        weight_value = float(weight)
        if not math.isfinite(weight_value) or weight_value <= 0:
            raise FrameError(f"sampling frame domain {name!r} weight must be positive and finite")

        terms = item.get("match_terms")
        if not isinstance(terms, list) or not terms:
            raise FrameError(f"sampling frame domain {name!r} has no match_terms")
        normalized_terms: list[str] = []
        for term in terms:
            if not isinstance(term, str) or not term.strip():
                raise FrameError(f"sampling frame domain {name!r} has an empty match term")
            normalized = term.strip().lower()
            if normalized not in normalized_terms:
                normalized_terms.append(normalized)

        description = item.get("description")
        specs.append(
            DomainSpec(
                name=name,
                weight=weight_value,
                description=description if isinstance(description, str) else "",
                match_terms=tuple(normalized_terms),
            )
        )
    return tuple(specs)


def validate_frame(frame: Mapping[str, Any]) -> dict[str, Any]:
    """Validate a sampling frame and return its normalized form.

    Raises:
        FrameError: If domains, weights, match terms, or the holdout policy are
            missing or invalid.
    """
    specs = _domain_specs(frame)
    holdout = frame.get("holdout")
    if not isinstance(holdout, Mapping):
        raise FrameError("sampling frame must have a holdout policy object")

    rotation = holdout.get("rotation_window_days")
    if isinstance(rotation, bool) or not isinstance(rotation, int) or rotation < 1:
        raise FrameError("holdout rotation_window_days must be a positive integer")

    fraction = holdout.get("holdout_fraction")
    if isinstance(fraction, bool) or not isinstance(fraction, (int, float)):
        raise FrameError("holdout holdout_fraction must be numeric")
    fraction_value = float(fraction)
    if not 0 < fraction_value < 1:
        raise FrameError("holdout holdout_fraction must be between 0 and 1")

    if holdout.get("evaluated_samples_never_published") is not True:
        raise FrameError("holdout policy must set evaluated_samples_never_published to true")
    rule = holdout.get("rule")
    if not isinstance(rule, str) or not rule.strip():
        raise FrameError("holdout policy must state a publication rule")

    return {
        "schema_version": frame.get("schema_version", 1),
        "domains": [
            {
                "name": spec.name,
                "weight": spec.weight,
                "description": spec.description,
                "match_terms": list(spec.match_terms),
            }
            for spec in specs
        ],
        "holdout": {
            "rotation_window_days": rotation,
            "holdout_fraction": fraction_value,
            "evaluated_samples_never_published": True,
            "rule": rule.strip(),
        },
    }


def load_frame(path: Path | str) -> dict[str, Any]:
    """Read and validate a sampling frame from JSON."""
    target = Path(path)
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except OSError as error:
        raise FrameError(
            f"cannot read sampling frame ({target.name}): {error.strerror or error}"
        ) from error
    except json.JSONDecodeError as error:
        raise FrameError(f"sampling frame is not valid JSON: {error.msg}") from error
    if not isinstance(payload, dict):
        raise FrameError("sampling frame must be a JSON object")
    return validate_frame(payload)


@lru_cache(maxsize=2048)
def _term_pattern(term: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![a-z0-9_]){re.escape(term)}(?![a-z0-9_])")


def domain_scores(text: str, frame: Mapping[str, Any]) -> dict[str, float]:
    """Return weighted keyword-overlap scores for each matching domain."""
    lowered = text.lower()
    scores: dict[str, float] = {}
    for spec in _domain_specs(frame):
        hits = sum(1 for term in spec.match_terms if _term_pattern(term).search(lowered))
        if hits:
            scores[spec.name] = hits * spec.weight
    return scores


def classify(text: str, frame: Mapping[str, Any]) -> str:
    """Return the highest weighted domain for `text`, or `other` when none match."""
    scores = domain_scores(text, frame)
    if not scores:
        return OTHER_DOMAIN
    return sorted(scores.items(), key=lambda item: (-item[1], item[0]))[0][0]


def _parse_timestamp(value: str) -> datetime:
    normalized = value.strip()
    if not normalized:
        raise CorpusError("corpus record has an empty timestamp")
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as error:
        raise CorpusError("corpus record timestamp is not ISO 8601") from error
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def load_corpus(path: Path | str) -> list[dict[str, str]]:
    """Read a private JSONL corpus, keeping only id, text, and timestamp.

    Raises:
        CorpusError: If the file cannot be read, a line is malformed, or record
            ids are duplicated. Error messages name the line number, never the
            line content.
    """
    target = Path(path)
    try:
        lines = target.read_text(encoding="utf-8").splitlines()
    except OSError as error:
        raise CorpusError(
            f"cannot read corpus ({target.name}): {error.strerror or error}"
        ) from error

    records: list[dict[str, str]] = []
    seen_ids: set[str] = set()
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError as error:
            raise CorpusError(f"corpus line {number} is not valid JSON: {error.msg}") from error
        if not isinstance(payload, Mapping):
            raise CorpusError(f"corpus line {number} is not a JSON object")
        record_id = payload.get("id")
        text = payload.get("text")
        timestamp = payload.get("timestamp")
        if not isinstance(record_id, str) or not record_id.strip():
            raise CorpusError(f"corpus line {number} has no id")
        if record_id.strip() in seen_ids:
            raise CorpusError(f"corpus line {number} repeats an id")
        if not isinstance(text, str):
            raise CorpusError(f"corpus line {number} has no text")
        if not isinstance(timestamp, str):
            raise CorpusError(f"corpus line {number} has no timestamp")
        _parse_timestamp(timestamp)
        seen_ids.add(record_id.strip())
        records.append(
            {
                "id": record_id.strip(),
                "text": text,
                "timestamp": timestamp.strip(),
            }
        )
    return records


def prepare_record(record: Mapping[str, Any], frame: Mapping[str, Any]) -> SanitizedRecord:
    """Sanitize and classify one corpus record."""
    record_id = record.get("id")
    text = record.get("text")
    timestamp = record.get("timestamp")
    if not isinstance(record_id, str) or not record_id.strip():
        raise CorpusError("corpus record has no id")
    if not isinstance(text, str):
        raise CorpusError("corpus record has no text")
    if not isinstance(timestamp, str) or not timestamp.strip():
        raise CorpusError("corpus record has no timestamp")
    _parse_timestamp(timestamp)
    clean_text = sanitize(text)
    return SanitizedRecord(
        id=opaque_id(record_id.strip()),
        domain=classify(clean_text, frame),
        timestamp=timestamp.strip(),
        digest=sha256_digest(clean_text),
        text=clean_text,
    )


def prepare_records(
    records: Sequence[Mapping[str, Any]],
    frame: Mapping[str, Any],
) -> list[SanitizedRecord]:
    """Sanitize and classify every corpus record in order."""
    return [prepare_record(record, frame) for record in records]


def _record_domain(record: Mapping[str, Any], frame: Mapping[str, Any]) -> str:
    domain = record.get("domain")
    if isinstance(domain, str) and domain.strip():
        return domain.strip()
    text = record.get("text")
    if not isinstance(text, str):
        raise WorkloadError("record has no domain and no text to classify")
    return classify(text, frame)


def sample_records(
    records: Sequence[Mapping[str, Any]],
    frame: Mapping[str, Any],
    count: int,
    seed: int,
) -> list[dict[str, Any]]:
    """Draw `count` records without replacement, weighted by domain weight.

    Weighted keys use the exponential-key method: each record receives
    `random() ** (1 / weight)` and the largest keys win. A fixed seed, frame,
    and record set therefore produce the same draw regardless of record order.
    Domains absent from the frame, including `other`, use weight 1.

    Raises:
        WorkloadError: If `count` is outside `0..len(records)` or a record
            cannot be classified.
    """
    items = list(records)
    if isinstance(count, bool) or not isinstance(count, int):
        raise WorkloadError("sample count must be an integer")
    if count < 0 or count > len(items):
        raise WorkloadError(f"sample count must be between 0 and {len(items)}")
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise WorkloadError("sample seed must be an integer")

    weights = {spec.name: spec.weight for spec in _domain_specs(frame)}
    ordered = sorted(items, key=lambda item: str(item.get("id", "")))
    rng = random.Random(seed)
    keyed: list[tuple[float, str, int, Mapping[str, Any]]] = []
    for order, record in enumerate(ordered):
        domain = _record_domain(record, frame)
        weight = weights.get(domain, DEFAULT_OTHER_WEIGHT)
        key = rng.random() ** (1.0 / weight)
        keyed.append((key, str(record.get("id", "")), order, record))
    keyed.sort(key=lambda item: (-item[0], item[1], item[2]))
    return [dict(record) for _, _, _, record in keyed[:count]]


def _canonical_json(payload: Any) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _format_timestamp(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_holdout_manifest(
    records: Sequence[SanitizedRecord],
    frame: Mapping[str, Any],
) -> dict[str, Any]:
    """Build a digest-only manifest split by time windows.

    The newest `holdout_fraction` of the corpus time span is the evaluation
    holdout; older records are published-safe aggregates. Windows of
    `rotation_window_days` are anchored at the earliest record. Per-record
    entries contain only a digest, domain, split, and window index, so no id,
    timestamp, or text can be published from the manifest.
    """
    validated = validate_frame(frame)
    policy = validated["holdout"]
    window_days = int(policy["rotation_window_days"])
    fraction = float(policy["holdout_fraction"])
    ordered = sorted(records, key=lambda record: (_parse_timestamp(record.timestamp), record.id))
    ids = [record.id for record in ordered]
    if len(set(ids)) != len(ids):
        raise WorkloadError("holdout records must have unique ids")

    evaluation: list[SanitizedRecord]
    published_safe: list[SanitizedRecord]
    earliest: datetime | None = None
    if not ordered:
        evaluation = []
        published_safe = []
    else:
        earliest = _parse_timestamp(ordered[0].timestamp)
        latest = _parse_timestamp(ordered[-1].timestamp)
        if earliest == latest:
            if len(ordered) == 1:
                evaluation = list(ordered)
                published_safe = []
            else:
                eval_count = max(
                    1,
                    min(len(ordered) - 1, math.ceil(len(ordered) * fraction)),
                )
                evaluation = ordered[-eval_count:]
                published_safe = ordered[:-eval_count]
        else:
            cutoff = latest - (latest - earliest) * fraction
            evaluation = [
                record for record in ordered if _parse_timestamp(record.timestamp) >= cutoff
            ]
            published_safe = [
                record for record in ordered if _parse_timestamp(record.timestamp) < cutoff
            ]
            if not published_safe and len(evaluation) > 1:
                published_safe = [evaluation.pop(0)]
            if not evaluation and published_safe:
                evaluation = [published_safe.pop()]

    split_by_id = {record.id: "evaluation" for record in evaluation}
    split_by_id.update({record.id: "published_safe" for record in published_safe})
    window_seconds = window_days * SECONDS_PER_DAY
    overall_domains: Counter[str] = Counter()
    window_counts: dict[int, dict[str, Any]] = {}
    entries: list[dict[str, Any]] = []
    for record in ordered:
        record_time = _parse_timestamp(record.timestamp)
        index = 0
        if earliest is not None:
            elapsed_seconds = (record_time - earliest).total_seconds()
            index = max(0, int(elapsed_seconds // window_seconds))
        split = split_by_id.get(record.id, "published_safe")
        overall_domains[record.domain] += 1
        entries.append(
            {
                "digest": record.digest,
                "domain": record.domain,
                "split": split,
                "window": index,
            }
        )
        window = window_counts.setdefault(
            index,
            {
                "evaluation_count": 0,
                "published_safe_count": 0,
                "domains": Counter(),
                "digests": [],
            },
        )
        window[f"{split}_count"] += 1
        window["domains"][record.domain] += 1
        window["digests"].append(record.digest)

    windows: list[dict[str, Any]] = []
    if earliest is not None:
        for index in sorted(window_counts):
            raw_window = window_counts[index]
            start = earliest + timedelta(seconds=index * window_seconds)
            end = start + timedelta(days=window_days)
            windows.append(
                {
                    "index": index,
                    "start": _format_timestamp(start),
                    "end": _format_timestamp(end),
                    "evaluation_count": raw_window["evaluation_count"],
                    "published_safe_count": raw_window["published_safe_count"],
                    "domains": dict(sorted(raw_window["domains"].items())),
                    "digests": list(raw_window["digests"]),
                }
            )

    return {
        "schema_version": HOLDOUT_SCHEMA_VERSION,
        "frame_digest": sha256_digest(_canonical_json(validated)),
        "rotation_window_days": window_days,
        "holdout_fraction": fraction,
        "evaluated_samples_never_published": True,
        "publication_rule": policy["rule"],
        "record_count": len(ordered),
        "evaluation_count": len(evaluation),
        "published_safe_count": len(published_safe),
        "domains": dict(sorted(overall_domains.items())),
        "windows": windows,
        "entries": entries,
        "evaluation_digests": [record.digest for record in evaluation],
        "published_safe_digests": [record.digest for record in published_safe],
    }


def _detectors() -> tuple[tuple[str, re.Pattern[str]], ...]:
    detectors: list[tuple[str, re.Pattern[str]]] = [
        ("private_key", _PRIVATE_KEY_BEGIN),
        ("bearer_token", _BEARER),
        ("basic_auth", _BASIC_AUTH),
        ("credential_assignment", _SECRET_ASSIGNMENT),
        ("api_key", _API_KEY),
        ("email", _EMAIL),
        ("uuid", _UUID),
        ("ipv4", _IPV4),
        ("hex_token", _HEX_TOKEN),
    ]
    if _HOME_REFERENCE is not None:
        detectors.append(("home_path", _HOME_REFERENCE))
    detectors.append(("absolute_path", _ABSOLUTE_PATH))
    return tuple(detectors)


_DETECTORS = _detectors()


def audit_text(text: str, path: str = "<text>") -> list[Finding]:
    """Return one finding per unsanitized span in `text`.

    Matched text is never returned, so reporting a finding cannot reprint the
    credential or identifier that caused it.
    """
    findings: list[Finding] = []
    for number, line in enumerate(text.splitlines(), start=1):
        hex_source = _QUOTED_HEX.sub(
            lambda match: " " * (match.end() - match.start()),
            line,
        )
        claimed: list[tuple[int, int]] = []
        for kind, pattern in _DETECTORS:
            source = hex_source if kind == "hex_token" else line
            for match in pattern.finditer(source):
                if match.start() == match.end():
                    continue
                if any(start < match.end() and match.start() < end for start, end in claimed):
                    continue
                claimed.append((match.start(), match.end()))
                findings.append(Finding(path=path, line=number, kind=kind))
    return findings


def audit_path(target: Path | str) -> list[Finding]:
    """Scan a file or directory for unsanitized identifiers and credentials.

    Raises:
        WorkloadError: If the target does not exist.
    """
    root = Path(target)
    if root.is_file():
        files = [root]
    elif root.is_dir():
        files = [
            path
            for path in sorted(root.rglob("*"))
            if path.is_file()
            and not path.is_symlink()
            and not any(part in SKIPPED_AUDIT_DIRECTORIES for part in path.relative_to(root).parts)
        ]
    else:
        raise WorkloadError(f"audit target does not exist: {root.name}")

    findings: list[Finding] = []
    for path in files:
        display = path.name if root.is_file() else path.relative_to(root).as_posix()
        findings.extend(audit_file(path, display))
    return findings


def audit_file(path: Path, display: str) -> list[Finding]:
    """Scan one file, decoding JSON payloads before scanning their text.

    Raw JSON lines carry escape sequences that can look like identifiers, so
    a JSON or JSONL file is decoded and its string values are scanned instead
    of its serialized form.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    if path.suffix.lower() in {".json", ".jsonl"}:
        decoded = _decoded_strings(text)
        if decoded is not None:
            return audit_text("\n".join(decoded), display)
    return audit_text(text, display)


def _decoded_strings(text: str) -> list[str] | None:
    """Return every string value inside a JSON or JSONL payload."""
    values: list[str] = []
    stripped = text.strip()
    if not stripped:
        return []
    try:
        payload = json.loads(stripped)
    except json.JSONDecodeError:
        payload = None
    if payload is None:
        for line in stripped.splitlines():
            if not line.strip():
                continue
            try:
                payload = json.loads(line)
            except json.JSONDecodeError:
                return None
            values.extend(_string_values(payload))
        return values
    return _string_values(payload)


def _string_values(payload: Any) -> list[str]:
    if isinstance(payload, str):
        return [payload]
    if isinstance(payload, dict):
        values: list[str] = []
        for key, item in payload.items():
            values.append(str(key))
            if _is_digest_key(str(key)):
                continue
            values.extend(_string_values(item))
        return values
    if isinstance(payload, list):
        values = []
        for item in payload:
            values.extend(_string_values(item))
        return values
    return []


def ensure_output_allowed(output: Path | str, allow_outside_build: bool) -> Path:
    """Resolve an output path and refuse to leave `build/` unless allowed.

    Raises:
        WorkloadError: If the resolved path is outside the current working
            directory's `build/` tree and `allow_outside_build` is false.
    """
    target = Path(output).expanduser()
    resolved = target.resolve()
    build_root = (Path.cwd() / BUILD_ROOT).resolve()
    if not allow_outside_build and not resolved.is_relative_to(build_root):
        raise WorkloadError(
            f"refusing to write {target.name} outside build/; "
            "pass --allow-outside-build only when you intend to keep build state elsewhere"
        )
    return resolved


def _display_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(Path.cwd().resolve()).as_posix()
    except (OSError, ValueError):
        return path.name


def _assert_sanitized(records: Sequence[SanitizedRecord]) -> None:
    for index, record in enumerate(records):
        findings = audit_text(record.text)
        if findings:
            kinds = ", ".join(sorted({finding.kind for finding in findings}))
            raise WorkloadError(
                f"sanitizer left {len(findings)} identifier(s) ({kinds}) "
                f"in sanitized record {index}; refusing to write"
            )


def _write_jsonl(path: Path, records: Sequence[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    lines = [json.dumps(record, sort_keys=True, ensure_ascii=False) for record in records]
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


app = typer.Typer(
    name="workload",
    no_args_is_help=True,
    help="Sample sanitized day-to-day work and rotate evaluation holdouts.",
)


@app.command()
def sample(
    corpus: Annotated[
        Path,
        typer.Option("--corpus", help="Private JSONL corpus; raw text is never copied."),
    ],
    count: Annotated[
        int,
        typer.Option("--count", min=1, help="Number of records to draw without replacement."),
    ],
    frame: Annotated[
        Path,
        typer.Option("--frame", help="Sampling frame JSON."),
    ] = FRAME_PATH,
    seed: Annotated[
        int,
        typer.Option("--seed", help="Integer seed; the same seed reproduces the draw."),
    ] = 0,
    output: Annotated[
        Path,
        typer.Option("--output", help="Sanitized sample destination under build/."),
    ] = SAMPLE_OUTPUT_PATH,
    allow_outside_build: Annotated[
        bool,
        typer.Option(
            "--allow-outside-build",
            help="Permit an output path outside build/.",
        ),
    ] = False,
) -> None:
    """Write a sanitized, classified, weighted sample of a private corpus."""
    try:
        target = ensure_output_allowed(output, allow_outside_build)
        loaded_frame = load_frame(frame)
        raw_records = load_corpus(corpus)
        prepared = prepare_records(raw_records, loaded_frame)
        if count > len(prepared):
            raise WorkloadError(f"sample count {count} exceeds the {len(prepared)} records")
        selected = sample_records(
            [record.to_dict() for record in prepared],
            loaded_frame,
            count,
            seed,
        )
        sanitized_records = [
            SanitizedRecord(
                id=str(record["id"]),
                domain=str(record["domain"]),
                timestamp=str(record["timestamp"]),
                digest=str(record["digest"]),
                text=str(record["text"]),
            )
            for record in selected
        ]
        _assert_sanitized(sanitized_records)
        _write_jsonl(target, selected)
    except (WorkloadError, OSError) as error:
        typer.echo(f"error: {error}", err=True)
        raise typer.Exit(code=2) from error
    typer.echo(
        f"sample: {_display_path(target)} ({len(selected)} of {len(prepared)} records; seed {seed})"
    )


@app.command()
def holdout(
    corpus: Annotated[
        Path,
        typer.Option("--corpus", help="Private JSONL corpus; raw text is never copied."),
    ],
    frame: Annotated[
        Path,
        typer.Option("--frame", help="Sampling frame JSON with the holdout policy."),
    ] = FRAME_PATH,
    output: Annotated[
        Path,
        typer.Option("--output", help="Digest-only manifest destination under build/."),
    ] = HOLDOUT_OUTPUT_PATH,
    allow_outside_build: Annotated[
        bool,
        typer.Option(
            "--allow-outside-build",
            help="Permit an output path outside build/.",
        ),
    ] = False,
) -> None:
    """Split a corpus by time windows and write a digest-only manifest."""
    try:
        target = ensure_output_allowed(output, allow_outside_build)
        loaded_frame = load_frame(frame)
        prepared = prepare_records(load_corpus(corpus), loaded_frame)
        manifest = build_holdout_manifest(prepared, loaded_frame)
        _write_json(target, manifest)
    except (WorkloadError, OSError) as error:
        typer.echo(f"error: {error}", err=True)
        raise typer.Exit(code=2) from error
    typer.echo(
        f"holdout: {_display_path(target)} "
        f"({manifest['evaluation_count']} evaluation, "
        f"{manifest['published_safe_count']} published-safe, "
        f"{len(manifest['windows'])} window(s))"
    )


@app.command()
def audit(
    target: Annotated[
        Path,
        typer.Option("--target", help="File or directory to scan for unsanitized data."),
    ],
) -> None:
    """Report unsanitized identifiers, credentials, and home paths."""
    try:
        findings = audit_path(target)
    except WorkloadError as error:
        typer.echo(f"error: {error}", err=True)
        raise typer.Exit(code=2) from error
    for finding in findings:
        typer.echo(f"{finding.path}:{finding.line}: {finding.kind}")
    if findings:
        typer.echo(f"audit: {len(findings)} finding(s)", err=True)
        raise typer.Exit(code=1)
    typer.echo("audit: no findings")
