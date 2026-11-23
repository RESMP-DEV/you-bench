"""Offline tests for the workload sampling lane."""

import json
from pathlib import Path
from typing import Any

from typer.testing import CliRunner

from you_bench.cli import app as root_app
from you_bench.workload import (
    app as workload_app,
)
from you_bench.workload import (
    audit_path,
    audit_text,
    classify,
    domain_scores,
    load_frame,
    opaque_id,
    sample_records,
    sanitize,
    sha256_digest,
)

runner = CliRunner()

FRAME: dict[str, Any] = {
    "schema_version": 1,
    "domains": [
        {
            "name": "coding",
            "weight": 1.0,
            "description": "Code work.",
            "match_terms": ["pytest", "traceback"],
        },
        {
            "name": "infrastructure",
            "weight": 4.0,
            "description": "Host and service work.",
            "match_terms": ["systemd"],
        },
        {
            "name": "writing",
            "weight": 1.0,
            "description": "Prose work.",
            "match_terms": ["draft"],
        },
    ],
    "holdout": {
        "rotation_window_days": 2,
        "holdout_fraction": 0.5,
        "evaluated_samples_never_published": True,
        "rule": "Evaluation samples are never published.",
    },
}


def _combined_output(result: Any) -> str:
    return str(result.output or "") + str(getattr(result, "stderr", "") or "")


def _write_frame(path: Path, frame: dict[str, Any] | None = None) -> Path:
    path.write_text(json.dumps(FRAME if frame is None else frame), encoding="utf-8")
    return path


def _write_corpus(path: Path, records: list[dict[str, str]]) -> Path:
    lines = [json.dumps(record) for record in records]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _sample_args(
    corpus: Path,
    frame: Path,
    output: Path,
    *,
    count: int = 3,
    seed: int = 17,
    allow_outside_build: bool = False,
) -> list[str]:
    arguments = [
        "sample",
        "--corpus",
        str(corpus),
        "--frame",
        str(frame),
        "--count",
        str(count),
        "--seed",
        str(seed),
        "--output",
        str(output),
    ]
    if allow_outside_build:
        arguments.append("--allow-outside-build")
    return arguments


def test_sanitize_replaces_every_identifier_class_and_is_idempotent() -> None:
    home = str(Path.home())
    uuid = "123e4567-e89b-12d3-a456-426614174000"
    hex_token = "d41d8cd98f00b204e9800998ecf8427e"
    api_key = "sk-abcdefghijklmnopqrstuvwx"
    bearer = "Bearer abcdefghijklmnop"
    basic = "authorization: Basic dXNlcjpwYXNzd29yZA=="
    assignment = "api_key=supersecretvalue"
    text = (
        f"email alice@example.com ip 10.1.2.3 uuid {uuid} "
        f"path /srv/private/app/config.yaml bare {home} "
        f"hex {hex_token} bearer {bearer} key {api_key} {assignment} {basic} "
        "-----BEGIN OPENSSH PRIVATE KEY-----\nsecret-body\n"
        "-----END OPENSSH PRIVATE KEY-----"
    )

    clean = sanitize(text)

    for placeholder in (
        "[REDACTED_EMAIL]",
        "[REDACTED_IPV4]",
        "[REDACTED_UUID]",
        "[REDACTED_PATH]",
        "[REDACTED_HEX]",
        "[REDACTED_BEARER_TOKEN]",
        "[REDACTED_API_KEY]",
        "[REDACTED_BASIC_AUTH]",
        "[REDACTED_PRIVATE_KEY]",
    ):
        assert placeholder in clean
    for leaked in (
        "alice@example.com",
        "10.1.2.3",
        uuid,
        hex_token,
        api_key,
        "abcdefghijklmnop",
        "supersecretvalue",
        "dXNlcjpwYXNzd29yZA==",
        "secret-body",
        "/srv/private",
    ):
        assert leaked not in clean
    assert home not in clean
    assert sanitize(clean) == clean


def test_sanitize_collapses_a_remaining_home_reference() -> None:
    home = str(Path.home())

    clean = sanitize(f"prefix{home}")

    assert home not in clean
    assert clean == "prefix~"


def test_classification_is_deterministic_and_weighted() -> None:
    text = "pytest traceback systemd"

    assert domain_scores(text, FRAME) == {"coding": 2.0, "infrastructure": 4.0}
    assert classify(text, FRAME) == "infrastructure"
    assert classify(text, FRAME) == classify(text, FRAME)
    assert classify("pytest traceback only", FRAME) == "coding"
    assert classify("nothing relevant here", FRAME) == "other"


def test_sample_records_is_reproducible_and_without_replacement() -> None:
    records = [
        {
            "id": f"r{index}",
            "domain": "coding" if index % 2 else "infrastructure",
            "text": "pytest traceback" if index % 2 else "systemd",
        }
        for index in range(8)
    ]

    first = sample_records(records, FRAME, 5, 123)
    second = sample_records(list(reversed(records)), FRAME, 5, 123)

    assert [record["id"] for record in first] == [record["id"] for record in second]
    assert len({record["id"] for record in first}) == 5


def test_sample_records_weights_by_domain_weight() -> None:
    weighted_frame = {
        "schema_version": 1,
        "domains": [
            {
                "name": "coding",
                "weight": 1.0,
                "description": "",
                "match_terms": ["pytest"],
            },
            {
                "name": "infrastructure",
                "weight": 1000.0,
                "description": "",
                "match_terms": ["systemd"],
            },
        ],
        "holdout": FRAME["holdout"],
    }
    records = [
        {"id": "low", "domain": "coding", "text": "pytest"},
        {"id": "high", "domain": "infrastructure", "text": "systemd"},
    ]

    high_draws = sum(
        sample_records(records, weighted_frame, 1, seed)[0]["id"] == "high" for seed in range(100)
    )

    assert high_draws >= 90


def test_committed_frame_loads_and_covers_required_domains() -> None:
    repo_root = Path(__file__).resolve().parents[2]

    frame = load_frame(repo_root / "benchmarks" / "workload" / "frame.json")

    names = {domain["name"] for domain in frame["domains"]}
    assert {
        "coding",
        "infrastructure",
        "research",
        "media",
        "writing",
        "data_analysis",
    } <= names
    assert frame["holdout"]["rotation_window_days"] >= 1
    assert 0 < frame["holdout"]["holdout_fraction"] < 1
    assert frame["holdout"]["evaluated_samples_never_published"] is True


def test_sample_writes_sanitized_reproducible_records(
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    monkeypatch.chdir(tmp_path)
    home = str(Path.home())
    corpus = _write_corpus(
        tmp_path / "corpus.jsonl",
        [
            {
                "id": f"rec-{index}",
                "text": (
                    f"pytest traceback at {home}/proj/file{index}.py email user{index}@example.com"
                ),
                "timestamp": f"2026-11-{index + 1:02d}T12:00:00Z",
            }
            for index in range(5)
        ]
        + [
            {
                "id": "infra-1",
                "text": f"systemd deploy server at {home}/srv/infra.conf email ops@example.com",
                "timestamp": "2026-11-06T12:00:00Z",
            }
        ],
    )
    frame = _write_frame(tmp_path / "frame.json")
    first_output = Path("build/reports/workload/sample-a.jsonl")
    second_output = Path("build/reports/workload/sample-b.jsonl")

    first_result = runner.invoke(
        workload_app,
        _sample_args(corpus, frame, first_output),
    )
    second_result = runner.invoke(
        workload_app,
        _sample_args(corpus, frame, second_output),
    )

    assert first_result.exit_code == 0, _combined_output(first_result)
    assert second_result.exit_code == 0, _combined_output(second_result)
    first = [json.loads(line) for line in first_output.read_text(encoding="utf-8").splitlines()]
    second = [json.loads(line) for line in second_output.read_text(encoding="utf-8").splitlines()]
    assert len(first) == 3
    assert [record["id"] for record in first] == [record["id"] for record in second]
    assert len({record["id"] for record in first}) == 3
    assert audit_path(first_output) == []
    for record in first:
        assert set(record) == {"id", "domain", "timestamp", "digest", "text"}
        assert record["domain"] in {"coding", "infrastructure"}
        assert "[REDACTED_PATH]" in record["text"]
        assert "[REDACTED_EMAIL]" in record["text"]
        assert "@" not in record["text"]
        assert home not in record["text"]
        assert "/proj/" not in record["text"]
        assert record["digest"] == sha256_digest(record["text"])


def test_sample_refuses_an_output_outside_build_without_the_flag(
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    monkeypatch.chdir(tmp_path)
    corpus = _write_corpus(
        tmp_path / "corpus.jsonl",
        [
            {
                "id": "rec-1",
                "text": "pytest traceback",
                "timestamp": "2026-11-01T12:00:00Z",
            }
        ],
    )
    frame = _write_frame(tmp_path / "frame.json")
    refused = tmp_path / "outside" / "sample.jsonl"

    refused_result = runner.invoke(
        workload_app,
        _sample_args(corpus, frame, refused, count=1),
    )

    assert refused_result.exit_code == 2
    assert "--allow-outside-build" in _combined_output(refused_result)
    assert not refused.exists()

    allowed = tmp_path / "outside" / "allowed.jsonl"
    allowed_result = runner.invoke(
        workload_app,
        _sample_args(corpus, frame, allowed, count=1, allow_outside_build=True),
    )

    assert allowed_result.exit_code == 0, _combined_output(allowed_result)
    assert allowed.is_file()


def test_holdout_manifest_contains_digests_and_no_text(
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    monkeypatch.chdir(tmp_path)
    home = str(Path.home())
    corpus = _write_corpus(
        tmp_path / "corpus.jsonl",
        [
            {
                "id": f"rec-{index}",
                "text": (
                    f"pytest traceback secret-marker-{index} "
                    f"at {home}/proj/file{index}.py email user{index}@example.com"
                ),
                "timestamp": f"2026-11-{index + 1:02d}T12:00:00Z",
            }
            for index in range(6)
        ],
    )
    frame = _write_frame(tmp_path / "frame.json")
    output = Path("build/reports/workload/holdout.json")

    result = runner.invoke(
        workload_app,
        [
            "holdout",
            "--corpus",
            str(corpus),
            "--frame",
            str(frame),
            "--output",
            str(output),
        ],
    )

    assert result.exit_code == 0, _combined_output(result)
    manifest_text = output.read_text(encoding="utf-8")
    manifest = json.loads(manifest_text)
    assert manifest["record_count"] == 6
    assert manifest["evaluation_count"] == 3
    assert manifest["published_safe_count"] == 3
    assert len(manifest["evaluation_digests"]) == 3
    assert len(manifest["published_safe_digests"]) == 3
    assert all(len(digest) == 64 for digest in manifest["evaluation_digests"])
    assert all(
        set(entry) == {"digest", "domain", "split", "window"} for entry in manifest["entries"]
    )
    assert audit_path(output) == []
    for leaked in (
        "secret-marker",
        "alice@example.com",
        "user0@example.com",
        home,
        "/proj/",
        "rec-1",
        '"text"',
    ):
        assert leaked not in manifest_text


def test_audit_flags_a_seeded_credential_and_home_path(tmp_path: Path) -> None:
    home = str(Path.home())
    secret = "sk-abcdefghijklmnopqrstuvwx"
    target = tmp_path / "leak.txt"
    target.write_text(
        f"Bearer abcdefghijklmnop\n{secret}\n{home}/notes.txt\n",
        encoding="utf-8",
    )

    result = runner.invoke(workload_app, ["audit", "--target", str(target)])

    assert result.exit_code == 1
    output = _combined_output(result)
    assert "bearer_token" in output
    assert "api_key" in output
    assert "home_path" in output
    assert secret not in output
    assert home not in output

    target.write_text(sanitize(target.read_text(encoding="utf-8")), encoding="utf-8")
    clean_result = runner.invoke(workload_app, ["audit", "--target", str(target)])
    assert clean_result.exit_code == 0, _combined_output(clean_result)
    assert audit_path(target) == []


def test_audit_scans_a_directory(tmp_path: Path) -> None:
    (tmp_path / "leak.txt").write_text(
        "Bearer abcdefghijklmnop\n",
        encoding="utf-8",
    )
    (tmp_path / "clean.txt").write_text("nothing to see\n", encoding="utf-8")

    result = runner.invoke(workload_app, ["audit", "--target", str(tmp_path)])

    assert result.exit_code == 1
    output = _combined_output(result)
    assert "leak.txt" in output
    assert "bearer_token" in output
    assert "clean.txt" not in output


def test_workload_lane_is_registered_on_the_top_level_app() -> None:
    result = runner.invoke(root_app, ["workload", "--help"])

    assert result.exit_code == 0
    assert "sample" in result.stdout
    assert "holdout" in result.stdout
    assert "audit" in result.stdout


def test_opaque_id_hides_a_session_identifier() -> None:
    raw = "rollout-2026-11-22T21-05-37-01a206cb-9ed1-7090-8a60-1f25b328a401:3"
    opaque = opaque_id(raw)

    assert opaque.startswith("rec-")
    assert "01a206cb" not in opaque
    assert opaque == opaque_id(raw)
    assert opaque != opaque_id(raw + "x")


def test_audit_does_not_flag_a_file_mention_as_an_email() -> None:
    findings = audit_text("see @LEAN-CTX.md and @AGENTS.md for the rules")

    assert [finding.kind for finding in findings] == []
