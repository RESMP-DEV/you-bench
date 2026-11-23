"""Offline tests for the toolbelt lane."""

import json
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from you_bench import toolbelt
from you_bench.cli import app as root_app
from you_bench.receipts import read_receipt, validate_receipt
from you_bench.toolbelt import (
    CommandOutput,
    InventoryError,
    inventory_digest,
    parse_inventory,
    resolve_bench_root,
)
from you_bench.toolbelt import app as toolbelt_app

ABS_ENTRY_ALPHA = "/svc/toolbelt/bin/alpha"
ABS_ENTRY_BETA = "/svc/toolbelt/bin/beta"
ABS_STATE_ALPHA = "/svc/toolbelt/state/alpha"

FAKE_AH_PAYLOAD: dict[str, Any] = {
    "schema_version": 1,
    "tools": [
        {
            "name": "alpha",
            "description": "Search and read tool",
            "version": "1.2.3",
            "capabilities": ["search", "read"],
            "entry": ABS_ENTRY_ALPHA,
            "entry_ok": True,
            "probe": ["--version"],
            "state_paths": [ABS_STATE_ALPHA],
        },
        {
            "name": "beta",
            "description": "Write tool",
            "version": "2.0.0",
            "capabilities": ["write"],
            "entry": ABS_ENTRY_BETA,
            "entry_ok": False,
            "probe": [ABS_ENTRY_BETA, "--help"],
            "state_paths": [],
        },
    ],
}

runner = CliRunner()


@pytest.fixture(autouse=True)
def _stub_git_state(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(toolbelt, "_git_state", lambda: ("test-revision", False))


@dataclass(frozen=True)
class RecordedCall:
    argv: list[str]
    cwd: Path | None
    env: dict[str, str] | None
    timeout: float


class FakeRunner:
    def __init__(self, handler: Callable[[RecordedCall], CommandOutput]) -> None:
        self._handler = handler
        self.calls: list[RecordedCall] = []

    def __call__(
        self,
        argv: Sequence[str],
        *,
        cwd: Path | None = None,
        env: Mapping[str, str] | None = None,
        timeout: float = 60.0,
    ) -> CommandOutput:
        call = RecordedCall(
            argv=[str(part) for part in argv],
            cwd=cwd,
            env=None if env is None else dict(env),
            timeout=timeout,
        )
        self.calls.append(call)
        return self._handler(call)


def _combined_output(result: Any) -> str:
    return str(result.output or "") + str(getattr(result, "stderr", "") or "")


def _snapshot_fake(payload: str, exit_code: int = 0) -> FakeRunner:
    return FakeRunner(lambda _call: CommandOutput(exit_code, payload, ""))


def _benchmark_handler(
    *,
    revision: str = "deadbeefcafe",
    dirty: bool = True,
    exit_code: int = 0,
    write_receipt: bool = True,
) -> Callable[[RecordedCall], CommandOutput]:
    def handler(call: RecordedCall) -> CommandOutput:
        if call.argv[:2] == ["git", "rev-parse"]:
            return CommandOutput(0, f"{revision}\n", "")
        if call.argv[:2] == ["git", "status"]:
            return CommandOutput(0, " M bench.py\n" if dirty else "", "")
        if write_receipt:
            output_index = call.argv.index("--output")
            Path(call.argv[output_index + 1]).write_text('{"passed": true}\n', encoding="utf-8")
        return CommandOutput(exit_code, "benchmark complete\n", "")

    return handler


def _benchmark_args(
    *,
    bench_root: Path | None = None,
    output: str = "bench-receipt.json",
) -> list[str]:
    arguments = [
        "run-benchmark",
        "--manifest",
        "manifest.json",
        "--suite",
        "suite.json",
        "--provider",
        "test-provider",
        "--model",
        "glm-5.4",
        "--base-url",
        "http://127.0.0.1:9/v1",
        "--output",
        output,
    ]
    if bench_root is not None:
        arguments.extend(["--bench-root", str(bench_root)])
    return arguments


def _write_inputs(root: Path) -> None:
    (root / "manifest.json").write_text("{}\n", encoding="utf-8")
    (root / "suite.json").write_text("{}\n", encoding="utf-8")


def test_sanitize_inventory_keeps_public_fields_and_drops_absolute_paths() -> None:
    inventory = parse_inventory(json.dumps(FAKE_AH_PAYLOAD))
    tools = {tool["name"]: tool for tool in inventory["tools"]}

    assert tools["alpha"] == {
        "name": "alpha",
        "description": "Search and read tool",
        "version": "1.2.3",
        "capabilities": ["search", "read"],
        "entry_ok": True,
        "has_state_paths": True,
    }
    assert tools["beta"]["entry_ok"] is False
    assert tools["beta"]["has_state_paths"] is False

    text = json.dumps(inventory)
    for leaked in (ABS_ENTRY_ALPHA, ABS_ENTRY_BETA, ABS_STATE_ALPHA, "--version"):
        assert leaked not in text


def test_inventory_digest_ignores_tool_order_and_omitted_fields() -> None:
    inventory = parse_inventory(json.dumps(FAKE_AH_PAYLOAD))
    reordered = {
        "schema_version": 1,
        "tools": list(reversed(FAKE_AH_PAYLOAD["tools"])),
    }

    digest = inventory_digest(inventory)
    assert digest == inventory_digest(parse_inventory(json.dumps(reordered)))
    assert len(digest) == 64


@pytest.mark.parametrize(
    "payload",
    [
        "",
        "not json",
        "[]",
        '{"tools": {}}',
        '{"tools": [42]}',
        '{"tools": [{"description": "missing name"}]}',
    ],
)
def test_parse_inventory_rejects_malformed_payloads(payload: str) -> None:
    with pytest.raises(InventoryError):
        parse_inventory(payload)


def test_snapshot_writes_sanitized_inventory_and_receipt(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    fake = _snapshot_fake(json.dumps(FAKE_AH_PAYLOAD))
    monkeypatch.setattr(toolbelt, "run_subprocess", fake)

    result = runner.invoke(toolbelt_app, ["snapshot", "--output", "inventory.json"])

    assert result.exit_code == 0, result.output
    inventory_path = tmp_path / "inventory.json"
    receipt_path = tmp_path / toolbelt.SNAPSHOT_RECEIPT_PATH
    assert inventory_path.is_file()
    assert receipt_path.is_file()

    inventory = json.loads(inventory_path.read_text(encoding="utf-8"))
    receipt = read_receipt(receipt_path)
    validate_receipt(receipt)
    assert receipt["lane"] == "toolbelt"
    assert receipt["mode"] == "snapshot"
    assert receipt["tool_count"] == 2
    assert receipt["entry_not_ok_count"] == 1
    assert receipt["inventory_digest"] == inventory_digest(inventory)
    assert receipt["inventory_path"] == "inventory.json"
    assert receipt["source_revision"] == "test-revision"
    assert receipt["passed"] is True
    assert [(call.argv, call.cwd) for call in fake.calls] == [(["ah", "brief", "--json"], None)]


def test_snapshot_receipt_contains_no_absolute_entry_paths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        toolbelt,
        "run_subprocess",
        _snapshot_fake(json.dumps(FAKE_AH_PAYLOAD)),
    )

    result = runner.invoke(toolbelt_app, ["snapshot", "--output", "inventory.json"])

    assert result.exit_code == 0, result.output
    receipt_text = (tmp_path / toolbelt.SNAPSHOT_RECEIPT_PATH).read_text(encoding="utf-8")
    inventory_text = (tmp_path / "inventory.json").read_text(encoding="utf-8")
    for leaked in (ABS_ENTRY_ALPHA, ABS_ENTRY_BETA, ABS_STATE_ALPHA, "/svc/toolbelt"):
        assert leaked not in receipt_text
        assert leaked not in inventory_text
    assert str(tmp_path) not in receipt_text
    assert str(tmp_path) not in inventory_text


def test_snapshot_missing_ah_binary_exits_two(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)

    def missing(_call: RecordedCall) -> CommandOutput:
        raise FileNotFoundError(2, "No such file or directory", "ah")

    monkeypatch.setattr(toolbelt, "run_subprocess", FakeRunner(missing))

    result = runner.invoke(toolbelt_app, ["snapshot", "--output", "inventory.json"])

    assert result.exit_code == 2
    assert "cannot run" in _combined_output(result)
    assert not (tmp_path / "inventory.json").exists()
    receipt = read_receipt(tmp_path / toolbelt.SNAPSHOT_RECEIPT_PATH)
    validate_receipt(receipt)
    assert receipt["passed"] is False
    assert receipt["checks"][0]["exit_code"] == 2


def test_snapshot_unparseable_payload_exits_two(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(toolbelt, "run_subprocess", _snapshot_fake("not json"))

    result = runner.invoke(toolbelt_app, ["snapshot", "--output", "inventory.json"])

    assert result.exit_code == 2
    assert "invalid JSON" in _combined_output(result)
    assert not (tmp_path / "inventory.json").exists()
    receipt = read_receipt(tmp_path / toolbelt.SNAPSHOT_RECEIPT_PATH)
    validate_receipt(receipt)
    assert receipt["passed"] is False


def test_snapshot_nonzero_ah_exit_exits_two(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(toolbelt, "run_subprocess", _snapshot_fake("", exit_code=3))

    result = runner.invoke(toolbelt_app, ["snapshot", "--output", "inventory.json"])

    assert result.exit_code == 2
    assert "exited 3" in _combined_output(result)
    receipt = read_receipt(tmp_path / toolbelt.SNAPSHOT_RECEIPT_PATH)
    validate_receipt(receipt)
    assert receipt["passed"] is False
    assert receipt["checks"][0]["exit_code"] == 3


def test_run_benchmark_passes_pinned_revision_environment(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    _write_inputs(tmp_path)
    bench_root = tmp_path / "bench"
    bench_root.mkdir()
    fake = FakeRunner(_benchmark_handler())
    monkeypatch.setattr(toolbelt, "run_subprocess", fake)

    result = runner.invoke(toolbelt_app, _benchmark_args(bench_root=bench_root))

    assert result.exit_code == 0, result.output
    benchmark_calls = [call for call in fake.calls if "toolbelt_bench" in call.argv]
    assert len(benchmark_calls) == 1
    call = benchmark_calls[0]
    assert call.argv[:4] == [sys.executable, "-m", "toolbelt_bench", "run"]
    assert call.cwd == bench_root.resolve()
    assert call.env is not None
    assert call.env["TOOLBELT_BENCH_REVISION"] == "deadbeefcafe"
    assert call.env["TOOLBELT_BENCH_DIRTY"] == "true"
    assert call.argv[call.argv.index("--manifest") + 1] == str(
        (tmp_path / "manifest.json").resolve()
    )
    assert call.argv[call.argv.index("--suite") + 1] == str((tmp_path / "suite.json").resolve())
    assert call.argv[call.argv.index("--provider") + 1] == "test-provider"
    assert call.argv[call.argv.index("--model") + 1] == "glm-5.4"
    assert call.argv[call.argv.index("--base-url") + 1] == "http://127.0.0.1:9/v1"
    assert call.argv[call.argv.index("--output") + 1] == str(
        (tmp_path / "bench-receipt.json").resolve()
    )

    receipt_path = tmp_path / toolbelt.RUN_RECEIPT_PATH
    receipt = read_receipt(receipt_path)
    validate_receipt(receipt)
    assert receipt["lane"] == "toolbelt"
    assert receipt["mode"] == "run-benchmark"
    assert receipt["models"] == ["glm-5.4"]
    assert receipt["requested_model"] == "glm-5.4"
    assert receipt["bench_revision"] == "deadbeefcafe"
    assert receipt["bench_dirty"] is True
    assert receipt["benchmark_exit_code"] == 0
    assert receipt["benchmark_receipt"] == "bench-receipt.json"
    assert receipt["benchmark_receipt_written"] is True
    assert receipt["stdout_tail"] == "benchmark complete"
    assert receipt["passed"] is True

    receipt_text = receipt_path.read_text(encoding="utf-8")
    assert "http://127.0.0.1:9/v1" not in receipt_text
    assert str(tmp_path) not in receipt_text
    assert str(bench_root) not in receipt_text


def test_run_benchmark_records_a_nonzero_exit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    _write_inputs(tmp_path)
    bench_root = tmp_path / "bench"
    bench_root.mkdir()
    monkeypatch.setattr(
        toolbelt,
        "run_subprocess",
        FakeRunner(_benchmark_handler(exit_code=7)),
    )

    result = runner.invoke(toolbelt_app, _benchmark_args(bench_root=bench_root))

    assert result.exit_code == 7
    receipt = read_receipt(tmp_path / toolbelt.RUN_RECEIPT_PATH)
    validate_receipt(receipt)
    assert receipt["benchmark_exit_code"] == 7
    assert receipt["passed"] is False


def test_run_benchmark_requires_an_external_receipt_to_pass(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    _write_inputs(tmp_path)
    bench_root = tmp_path / "bench"
    bench_root.mkdir()
    monkeypatch.setattr(
        toolbelt,
        "run_subprocess",
        FakeRunner(_benchmark_handler(write_receipt=False)),
    )

    result = runner.invoke(toolbelt_app, _benchmark_args(bench_root=bench_root))

    assert result.exit_code == 1
    assert "wrote no receipt" in _combined_output(result)
    receipt = read_receipt(tmp_path / toolbelt.RUN_RECEIPT_PATH)
    validate_receipt(receipt)
    assert receipt["benchmark_receipt_written"] is False
    assert receipt["passed"] is False


def test_run_benchmark_requires_a_configured_root(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv(toolbelt.BENCH_ROOT_ENV, raising=False)

    result = runner.invoke(toolbelt_app, _benchmark_args())

    assert result.exit_code == 2
    output = _combined_output(result)
    assert "--bench-root" in output
    assert toolbelt.BENCH_ROOT_ENV in output
    receipt = read_receipt(tmp_path / toolbelt.RUN_RECEIPT_PATH)
    validate_receipt(receipt)
    assert receipt["passed"] is False


def test_run_benchmark_rejects_a_missing_checkout(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    missing = tmp_path / "absent-bench"

    result = runner.invoke(toolbelt_app, _benchmark_args(bench_root=missing))

    assert result.exit_code == 2
    output = _combined_output(result)
    assert "not found" in output
    assert str(missing) not in output
    receipt = read_receipt(tmp_path / toolbelt.RUN_RECEIPT_PATH)
    validate_receipt(receipt)
    assert receipt["passed"] is False


def test_resolve_bench_root_prefers_explicit_then_environment() -> None:
    assert resolve_bench_root("explicit-root", "/env-root") == Path("explicit-root")
    assert resolve_bench_root(None, "/env-root") == Path("/env-root")

    with pytest.raises(ValueError, match="--bench-root"):
        resolve_bench_root(None, None)
    with pytest.raises(ValueError, match=toolbelt.BENCH_ROOT_ENV):
        resolve_bench_root(None, "")


def test_toolbelt_lane_is_registered_on_the_top_level_app() -> None:
    result = runner.invoke(root_app, ["toolbelt", "--help"])

    assert result.exit_code == 0
    assert "snapshot" in result.stdout
    assert "run-benchmark" in result.stdout
