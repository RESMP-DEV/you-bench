"""Live tool-inventory snapshots and the external toolbelt-bench wrapper.

`snapshot` reads the operator's live `ah brief --json` inventory and keeps only
public-safe fields, dropping absolute entry paths, probe commands, and state
path values. `run-benchmark` executes the external toolbelt-bench project as a
subprocess against a pinned checkout; this module never imports or vendors
toolbelt-bench code.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Protocol

import typer

from you_bench.receipts import Receipt, validate_receipt, write_receipt

SNAPSHOT_RECEIPT_PATH = Path("build") / "reports" / "toolbelt" / "snapshot" / "receipt.json"
SNAPSHOT_INVENTORY_PATH = Path("build") / "reports" / "toolbelt" / "snapshot" / "inventory.json"
BENCHMARK_OUTPUT_PATH = Path("build") / "reports" / "toolbelt" / "benchmark" / "receipt.json"
RUN_RECEIPT_PATH = Path("build") / "reports" / "toolbelt" / "run-benchmark" / "receipt.json"
BENCH_ROOT_ENV = "YOU_BENCH_TOOLBELT_BENCH_ROOT"
BENCH_REVISION_ENV = "TOOLBELT_BENCH_REVISION"
BENCH_DIRTY_ENV = "TOOLBELT_BENCH_DIRTY"
INVENTORY_SCHEMA_VERSION = 1
SNAPSHOT_TIMEOUT_SECONDS = 120.0
GIT_TIMEOUT_SECONDS = 30.0
BENCHMARK_TIMEOUT_SECONDS = 3600.0
STDOUT_TAIL_LINES = 40
STDOUT_TAIL_CHARS = 4000

NON_CLAIMS_SNAPSHOT: tuple[str, ...] = (
    "The inventory records metadata declared by `ah brief --json`; no tool was executed "
    "or probed by this run.",
    "Absolute entry paths, probe commands, and state path values are intentionally omitted "
    "for public-repo safety.",
    "The inventory digest covers only the sanitized fields, so changes confined to omitted "
    "fields do not change it.",
    "A false entry_ok flag does not by itself prove a tool is unusable, and a true flag does "
    "not prove it works.",
    "No model was called, no benchmark was run, and no score is produced.",
)

NON_CLAIMS_BENCHMARK: tuple[str, ...] = (
    "This wrapper does not import, score, or validate toolbelt-bench; the exit status and "
    "stdout tail come from the external process.",
    "The referenced toolbelt-bench receipt is not read or sanitized here; publication "
    "requires separate review.",
    "The provider base URL is intentionally omitted from the recorded command because route "
    "configuration stays outside the repository.",
    "The pinned checkout revision and dirty flag describe toolbelt-bench, not the requested "
    "or served model.",
    "The stdout tail is truncated and stripped of configured paths and the home directory, "
    "but it remains external output and must be reviewed before publication.",
    "No model is called by you-bench itself, and no score is produced by this wrapper.",
)


class ToolbeltError(RuntimeError):
    """Raised when a toolbelt lane command cannot complete."""


class InventoryError(ToolbeltError):
    """Raised when `ah brief --json` output cannot be turned into an inventory."""


@dataclass(frozen=True)
class CommandOutput:
    """Captured exit code and output of one subprocess invocation."""

    exit_code: int
    stdout: str = ""
    stderr: str = ""


class SubprocessRunner(Protocol):
    """The subprocess surface the lane needs; tests inject a fake runner."""

    def __call__(
        self,
        argv: Sequence[str],
        *,
        cwd: Path | None = None,
        env: Mapping[str, str] | None = None,
        timeout: float = 60.0,
    ) -> CommandOutput:
        """Run one command and return its exit code and captured output."""
        ...


def run_subprocess(
    argv: Sequence[str],
    *,
    cwd: Path | None = None,
    env: Mapping[str, str] | None = None,
    timeout: float = 60.0,
) -> CommandOutput:
    """Run one command without a shell and capture its output."""
    completed = subprocess.run(  # noqa: B603, B607
        list(argv),
        cwd=cwd,
        env=None if env is None else dict(env),
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout,
    )
    return CommandOutput(
        exit_code=completed.returncode,
        stdout=completed.stdout,
        stderr=completed.stderr,
    )


def _text(value: Any) -> str:
    if value is None:
        return ""
    return value if isinstance(value, str) else str(value)


def _capability_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [_text(item) for item in value]


def sanitize_tools(payload: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Return public-safe tool records from an `ah brief --json` payload.

    Only name, description, version, capabilities, entry_ok, and a boolean
    has_state_paths survive; entry paths, probe commands, and state path
    values are dropped rather than rewritten.
    """
    tools = payload.get("tools")
    if not isinstance(tools, list):
        raise InventoryError("`ah brief --json` payload has no tools array")
    sanitized: list[dict[str, Any]] = []
    for index, tool in enumerate(tools):
        if not isinstance(tool, Mapping):
            raise InventoryError(f"`ah brief --json` tool at index {index} is not an object")
        name = tool.get("name")
        if not isinstance(name, str) or not name.strip():
            raise InventoryError(f"`ah brief --json` tool at index {index} has no name")
        sanitized.append(
            {
                "name": name,
                "description": _text(tool.get("description")),
                "version": _text(tool.get("version")),
                "capabilities": _capability_list(tool.get("capabilities")),
                "entry_ok": tool.get("entry_ok") is True,
                "has_state_paths": bool(tool.get("state_paths")),
            }
        )
    return sorted(sanitized, key=lambda entry: str(entry["name"]))


def sanitize_inventory(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Return the public-safe inventory derived from an `ah brief --json` payload."""
    return {
        "schema_version": INVENTORY_SCHEMA_VERSION,
        "tools": sanitize_tools(payload),
    }


def parse_inventory(stdout: str) -> dict[str, Any]:
    """Parse `ah brief --json` stdout into a sanitized inventory.

    Raises:
        InventoryError: If the payload is not valid JSON, not an object, or has
            no usable tools array.
    """
    try:
        payload = json.loads(stdout)
    except json.JSONDecodeError as error:
        raise InventoryError(f"`ah brief --json` returned invalid JSON: {error.msg}") from error
    if not isinstance(payload, dict):
        raise InventoryError("`ah brief --json` did not return a JSON object")
    return sanitize_inventory(payload)


def canonical_json(payload: Any) -> str:
    """Serialize a payload as canonical JSON for stable digesting."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def inventory_digest(inventory: Mapping[str, Any]) -> str:
    """Return the sha256 digest of the inventory's canonical JSON."""
    return hashlib.sha256(canonical_json(inventory).encode("utf-8")).hexdigest()


def resolve_bench_root(explicit: Path | str | None, env_value: str | None) -> Path:
    """Resolve the toolbelt-bench checkout from an explicit value or the environment.

    Args:
        explicit: The `--bench-root` value, or None when the option was omitted.
        env_value: The value of `YOU_BENCH_TOOLBELT_BENCH_ROOT`, or None.

    Returns:
        The configured checkout path. The path is not required to exist here;
        existence is checked by the command before it runs anything.

    Raises:
        ValueError: If neither an explicit root nor the environment variable is set.
    """
    candidate = explicit if explicit is not None else env_value
    if candidate is None or not str(candidate).strip():
        raise ValueError(
            f"toolbelt-bench checkout is not configured: pass --bench-root or set {BENCH_ROOT_ENV}"
        )
    return Path(candidate).expanduser()


def checkout_state(root: Path, runner: SubprocessRunner) -> tuple[str, bool]:
    """Return the checkout revision and dirty flag, or `unknown` and dirty."""
    try:
        revision = runner(["git", "rev-parse", "HEAD"], cwd=root, timeout=GIT_TIMEOUT_SECONDS)
        status = runner(["git", "status", "--porcelain"], cwd=root, timeout=GIT_TIMEOUT_SECONDS)
    except (OSError, subprocess.SubprocessError):
        return ("unknown", True)
    if revision.exit_code != 0 or not revision.stdout.strip():
        return ("unknown", True)
    return (revision.stdout.strip(), bool(status.stdout.strip()))


def write_inventory(path: Path | str, inventory: Mapping[str, Any]) -> Path:
    """Write a sanitized inventory as stable, pretty-printed JSON."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.unlink(missing_ok=True)
    target.write_text(
        json.dumps(inventory, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return target


def _git_state() -> tuple[str, bool]:
    try:
        revision = subprocess.run(  # noqa: B603, B607
            ["git", "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
        status = subprocess.run(  # noqa: B603, B607
            ["git", "status", "--porcelain"],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return ("unknown", True)
    if revision.returncode != 0 or not revision.stdout.strip():
        return ("unknown", True)
    return (revision.stdout.strip(), bool(status.stdout.strip()))


def _display_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(Path.cwd().resolve()).as_posix()
    except (OSError, ValueError):
        return path.name


def _sanitize_text(text: str, replacements: Sequence[tuple[str, str]] = ()) -> str:
    pairs = sorted(
        ((needle, label) for needle, label in replacements if needle),
        key=lambda pair: len(pair[0]),
        reverse=True,
    )
    result = text
    for needle, label in pairs:
        result = result.replace(needle, label)
    home = str(Path.home())
    if home:
        result = result.replace(home, "~")
    return result


def _tail(text: str) -> str:
    lines = text.splitlines()[-STDOUT_TAIL_LINES:]
    return "\n".join(lines)[-STDOUT_TAIL_CHARS:]


def _file_digest(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def _remove_stale(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def _check(command: str, exit_code: int, elapsed_seconds: float, log: str) -> dict[str, Any]:
    return {
        "command": command,
        "exit_code": exit_code,
        "elapsed_seconds": round(max(elapsed_seconds, 0.0), 3),
        "log": log,
    }


def _base_receipt(*, lane: str, scope: str, non_claims: Sequence[str]) -> dict[str, Any]:
    revision, dirty = _git_state()
    return Receipt(
        platform=platform.platform(),
        source_revision=revision,
        dirty=dirty,
        lane=lane,
        scope=scope,
        non_claims=list(non_claims),
        passed=False,
    ).to_dict()


def _write_payload(path: Path, payload: Mapping[str, Any]) -> None:
    validate_receipt(payload)
    write_receipt(path, payload)


def _safe_write_payload(path: Path, payload: Mapping[str, Any]) -> None:
    try:
        _write_payload(path, payload)
    except OSError:
        pass


def _run_ah_brief(
    ah_bin: str,
    *,
    runner: SubprocessRunner | None = None,
    timeout: float = SNAPSHOT_TIMEOUT_SECONDS,
) -> CommandOutput:
    run = runner if runner is not None else run_subprocess
    try:
        return run([ah_bin, "brief", "--json"], timeout=timeout)
    except (FileNotFoundError, PermissionError) as error:
        raise ToolbeltError(
            f"cannot run `{ah_bin}`: {error.strerror or type(error).__name__}. "
            "Install the toolbelt or pass --ah-bin with the binary path."
        ) from error
    except subprocess.TimeoutExpired as error:
        raise ToolbeltError(
            f"`{ah_bin} brief --json` timed out after {timeout:.0f} seconds"
        ) from error
    except OSError as error:
        raise ToolbeltError(f"cannot run `{ah_bin}`: {error.strerror or error}") from error


def _snapshot_receipt(
    inventory: Mapping[str, Any],
    output: Path,
    command: str,
    exit_code: int,
    elapsed_seconds: float,
) -> dict[str, Any]:
    tools = inventory["tools"]
    entry_not_ok = sum(1 for tool in tools if not tool["entry_ok"])
    payload = _base_receipt(
        lane="toolbelt",
        scope=(
            "Captures a sanitized snapshot of the live `ah` tool inventory. It does not "
            "execute any tool, call a model, or run toolbelt-bench, and it does not prove "
            "that a listed tool works."
        ),
        non_claims=NON_CLAIMS_SNAPSHOT,
    )
    payload["checks"] = [_check(command, exit_code, elapsed_seconds, _display_path(output))]
    payload.update(
        {
            "mode": "snapshot",
            "inventory_path": _display_path(output),
            "inventory_digest": inventory_digest(inventory),
            "tool_count": len(tools),
            "entry_not_ok_count": entry_not_ok,
        }
    )
    payload["passed"] = True
    return payload


def _snapshot_failure_receipt(
    command: str,
    output: Path,
    elapsed_seconds: float,
    error: str,
    *,
    exit_code: int = 2,
) -> dict[str, Any]:
    payload = _base_receipt(
        lane="toolbelt",
        scope=(
            "The toolbelt inventory snapshot did not complete, so no sanitized inventory "
            "or tool-count evidence was produced."
        ),
        non_claims=[*NON_CLAIMS_SNAPSHOT, "No inventory was produced by this run."],
    )
    payload["checks"] = [_check(command, exit_code, elapsed_seconds, _display_path(output))]
    payload.update(
        {
            "mode": "snapshot",
            "error": _sanitize_text(error),
            "inventory_path": _display_path(output),
        }
    )
    return payload


def _benchmark_command_label(
    manifest: Path,
    suite: Path,
    provider: str,
    model: str,
    output: Path,
) -> str:
    return " ".join(
        [
            "python",
            "-m",
            "toolbelt_bench",
            "run",
            "--manifest",
            manifest.name,
            "--suite",
            suite.name,
            "--provider",
            provider,
            "--model",
            model,
            "--output",
            _display_path(output),
        ]
    )


def _benchmark_receipt(
    *,
    provider: str,
    model: str,
    revision: str,
    dirty: bool,
    manifest_path: Path,
    suite_path: Path,
    suite_digest: str | None,
    output: Path,
    command: str,
    exit_code: int,
    elapsed_seconds: float,
    stdout_tail: str,
) -> dict[str, Any]:
    payload = _base_receipt(
        lane="toolbelt",
        scope=(
            "Runs the external toolbelt-bench project against a pinned checkout and records "
            "the subprocess outcome. It does not score the run, verify the external receipt, "
            "or establish a model comparison."
        ),
        non_claims=NON_CLAIMS_BENCHMARK,
    )
    payload["models"] = [model]
    payload["suite_digests"] = {} if suite_digest is None else {suite_path.name: suite_digest}
    payload["checks"] = [_check(command, exit_code, elapsed_seconds, _display_path(output))]
    payload.update(
        {
            "mode": "run-benchmark",
            "provider": provider,
            "requested_model": model,
            "bench_revision": revision,
            "bench_dirty": dirty,
            "manifest": manifest_path.name,
            "suite": suite_path.name,
            "benchmark_exit_code": exit_code,
            "benchmark_elapsed_seconds": round(elapsed_seconds, 3),
            "benchmark_receipt": _display_path(output),
            "benchmark_receipt_written": output.is_file(),
            "stdout_tail": stdout_tail,
        }
    )
    payload["passed"] = exit_code == 0 and output.is_file()
    return payload


def _benchmark_failure_receipt(
    command: str,
    error: str,
    *,
    elapsed_seconds: float = 0.0,
) -> dict[str, Any]:
    payload = _base_receipt(
        lane="toolbelt",
        scope=(
            "The toolbelt-bench run did not start, so no external result, model comparison, "
            "or benchmark receipt exists."
        ),
        non_claims=[*NON_CLAIMS_BENCHMARK, "No toolbelt-bench process was started."],
    )
    payload["checks"] = [_check(command, 2, elapsed_seconds, "")]
    payload.update({"mode": "run-benchmark", "error": _sanitize_text(error)})
    return payload


def _run_benchmark_process(
    argv: Sequence[str],
    *,
    cwd: Path,
    env: Mapping[str, str],
    runner: SubprocessRunner | None = None,
    timeout: float = BENCHMARK_TIMEOUT_SECONDS,
) -> CommandOutput:
    run = runner if runner is not None else run_subprocess
    try:
        return run(argv, cwd=cwd, env=env, timeout=timeout)
    except subprocess.TimeoutExpired:
        return CommandOutput(
            exit_code=124,
            stdout="",
            stderr=f"toolbelt-bench timed out after {timeout:.0f} seconds",
        )
    except OSError as error:
        raise ToolbeltError(f"cannot start toolbelt-bench: {error.strerror or error}") from error


app = typer.Typer(
    name="toolbelt",
    no_args_is_help=True,
    help="Live tool-inventory snapshots and the external toolbelt-bench wrapper.",
)


@app.command()
def snapshot(
    ah_bin: Annotated[
        str,
        typer.Option("--ah-bin", help="The `ah` executable; resolved on PATH by default."),
    ] = "ah",
    output: Annotated[
        Path,
        typer.Option("--output", help="Sanitized inventory destination."),
    ] = SNAPSHOT_INVENTORY_PATH,
) -> None:
    """Capture a sanitized live tool inventory and write a receipt."""
    _remove_stale(SNAPSHOT_RECEIPT_PATH)
    _remove_stale(output)
    ah_label = Path(ah_bin).name or "ah"
    command = f"{ah_label} brief --json"
    started = time.perf_counter()
    try:
        result = _run_ah_brief(ah_bin)
    except ToolbeltError as error:
        elapsed = time.perf_counter() - started
        _safe_write_payload(
            SNAPSHOT_RECEIPT_PATH,
            _snapshot_failure_receipt(command, output, elapsed, str(error)),
        )
        typer.echo(f"error: {error}", err=True)
        raise typer.Exit(code=2) from error
    elapsed = time.perf_counter() - started
    if result.exit_code != 0:
        message = f"`{ah_bin} brief --json` exited {result.exit_code}; no inventory was written"
        _safe_write_payload(
            SNAPSHOT_RECEIPT_PATH,
            _snapshot_failure_receipt(
                command,
                output,
                elapsed,
                message,
                exit_code=result.exit_code,
            ),
        )
        typer.echo(f"error: {message}", err=True)
        raise typer.Exit(code=2)
    try:
        inventory = parse_inventory(result.stdout)
    except InventoryError as error:
        _safe_write_payload(
            SNAPSHOT_RECEIPT_PATH,
            _snapshot_failure_receipt(command, output, elapsed, str(error)),
        )
        typer.echo(f"error: {error}", err=True)
        raise typer.Exit(code=2) from error
    write_inventory(output, inventory)
    payload = _snapshot_receipt(
        inventory,
        output,
        command,
        result.exit_code,
        elapsed,
    )
    _write_payload(SNAPSHOT_RECEIPT_PATH, payload)
    typer.echo(
        f"inventory: {_display_path(output)} "
        f"({payload['tool_count']} tools, {payload['entry_not_ok_count']} with entry not ok; "
        f"digest {payload['inventory_digest'][:12]})"
    )
    typer.echo(f"receipt: {_display_path(SNAPSHOT_RECEIPT_PATH)}")


@app.command("run-benchmark")
def run_benchmark(
    manifest: Annotated[
        Path,
        typer.Option("--manifest", help="Toolbelt-bench manifest path."),
    ],
    suite: Annotated[
        Path,
        typer.Option("--suite", help="Toolbelt-bench suite path."),
    ],
    provider: Annotated[
        str,
        typer.Option("--provider", help="Provider name passed to toolbelt-bench."),
    ],
    model: Annotated[
        str,
        typer.Option("--model", help="Requested model passed to toolbelt-bench."),
    ],
    base_url: Annotated[
        str,
        typer.Option(
            "--base-url",
            help="Provider base URL passed to toolbelt-bench; never recorded.",
        ),
    ],
    bench_root: Annotated[
        Path | None,
        typer.Option(
            "--bench-root",
            help=f"toolbelt-bench checkout; falls back to {BENCH_ROOT_ENV}.",
        ),
    ] = None,
    output: Annotated[
        Path,
        typer.Option("--output", help="External toolbelt-bench receipt destination."),
    ] = BENCHMARK_OUTPUT_PATH,
) -> None:
    """Run the external toolbelt-bench project with a pinned checkout revision."""
    _remove_stale(RUN_RECEIPT_PATH)
    command = "you-bench toolbelt run-benchmark"
    try:
        root = resolve_bench_root(bench_root, os.environ.get(BENCH_ROOT_ENV))
    except ValueError as error:
        _safe_write_payload(
            RUN_RECEIPT_PATH,
            _benchmark_failure_receipt(command, str(error)),
        )
        typer.echo(f"error: {error}", err=True)
        raise typer.Exit(code=2) from error
    if not root.is_dir():
        label = root.name or "configured root"
        message = (
            f"toolbelt-bench checkout not found at the configured root ({label}); "
            f"pass --bench-root or set {BENCH_ROOT_ENV} to an existing checkout"
        )
        _safe_write_payload(
            RUN_RECEIPT_PATH,
            _benchmark_failure_receipt(command, message),
        )
        typer.echo(f"error: {message}", err=True)
        raise typer.Exit(code=2)
    root = root.resolve()
    manifest_path = Path(manifest).expanduser().resolve()
    suite_path = Path(suite).expanduser().resolve()
    output_path = Path(output).expanduser().resolve()
    try:
        output_path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        message = (
            f"cannot create the benchmark output directory ({output_path.parent.name}): "
            f"{error.strerror or error}"
        )
        _safe_write_payload(
            RUN_RECEIPT_PATH,
            _benchmark_failure_receipt(command, message),
        )
        typer.echo(f"error: {message}", err=True)
        raise typer.Exit(code=2) from error
    try:
        output_path.unlink(missing_ok=True)
    except OSError as error:
        message = (
            f"cannot remove the stale benchmark receipt ({output_path.name}): "
            f"{error.strerror or error}"
        )
        _safe_write_payload(
            RUN_RECEIPT_PATH,
            _benchmark_failure_receipt(command, message),
        )
        typer.echo(f"error: {message}", err=True)
        raise typer.Exit(code=2) from error
    revision, dirty = checkout_state(root, run_subprocess)
    environment = dict(os.environ)
    environment[BENCH_REVISION_ENV] = revision
    environment[BENCH_DIRTY_ENV] = "true" if dirty else "false"
    argv = [
        sys.executable,
        "-m",
        "toolbelt_bench",
        "run",
        "--manifest",
        str(manifest_path),
        "--suite",
        str(suite_path),
        "--provider",
        provider,
        "--model",
        model,
        "--base-url",
        base_url,
        "--output",
        str(output_path),
    ]
    started = time.perf_counter()
    try:
        result = _run_benchmark_process(argv, cwd=root, env=environment)
    except ToolbeltError as error:
        elapsed = time.perf_counter() - started
        _safe_write_payload(
            RUN_RECEIPT_PATH,
            _benchmark_failure_receipt(command, str(error), elapsed_seconds=elapsed),
        )
        typer.echo(f"error: {error}", err=True)
        raise typer.Exit(code=2) from error
    elapsed = time.perf_counter() - started
    replacements = [
        (str(root), "<bench-root>"),
        (str(Path.cwd().resolve()), "<cwd>"),
        (str(manifest_path), manifest_path.name),
        (str(suite_path), suite_path.name),
        (str(output_path), _display_path(output_path)),
    ]
    payload = _benchmark_receipt(
        provider=provider,
        model=model,
        revision=revision,
        dirty=dirty,
        manifest_path=manifest_path,
        suite_path=suite_path,
        suite_digest=_file_digest(suite_path),
        output=output_path,
        command=_benchmark_command_label(
            manifest_path,
            suite_path,
            provider,
            model,
            output_path,
        ),
        exit_code=result.exit_code,
        elapsed_seconds=elapsed,
        stdout_tail=_sanitize_text(_tail(result.stdout), replacements),
    )
    _write_payload(RUN_RECEIPT_PATH, payload)
    typer.echo(
        f"receipt: {_display_path(RUN_RECEIPT_PATH)}; "
        f"toolbelt-bench exit={result.exit_code}; elapsed={elapsed:.1f}s; "
        f"bench receipt={_display_path(output_path)}"
    )
    if result.exit_code != 0:
        raise typer.Exit(code=result.exit_code if result.exit_code > 0 else 1)
    if not payload["benchmark_receipt_written"]:
        typer.echo(
            "error: toolbelt-bench exited 0 but wrote no receipt at the requested output path",
            err=True,
        )
        raise typer.Exit(code=1)
