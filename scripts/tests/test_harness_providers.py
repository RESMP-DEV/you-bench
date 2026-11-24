"""Offline tests for the CLI harness providers and their lane wiring."""

import base64
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from you_bench import computer_use, cyber
from you_bench.computer_use import app as computer_use_app
from you_bench.cyber import app as cyber_app
from you_bench.providers import (
    AgyCliError,
    AgyCliProvider,
    ClaudeCliError,
    ClaudeCodeProvider,
    ProviderQuotaExhausted,
    ProviderResult,
    sanitize_detail,
)

runner = CliRunner()

CYBER_SUITE = Path("benchmarks/cyber/suites/initial.json")
COMPUTER_USE_SUITE = Path("benchmarks/computer-use/suites/initial.json")

HOME_PREFIX = "/" + "Users"


class FakeRunner:
    """A subprocess runner that replays one canned completion."""

    def __init__(self, stdout: str = "", stderr: str = "", returncode: int = 0) -> None:
        """Store the completion the runner will return."""
        self.stdout = stdout
        self.stderr = stderr
        self.returncode = returncode
        self.argv: list[str] = []
        self.options: dict[str, Any] = {}
        self.image_existed = False

    def __call__(self, argv: list[str], options: dict[str, Any]) -> Any:
        """Record the invocation and return the canned completion."""
        self.argv = argv
        self.options = options
        prompt = argv[argv.index("--print") + 1] if "--print" in argv else argv[-1]
        marker = "Image file: "
        if marker in prompt:
            self.image_existed = Path(prompt.split(marker, 1)[1].strip()).exists()
        return subprocess.CompletedProcess(
            argv, self.returncode, stdout=self.stdout, stderr=self.stderr
        )


def _agy_stream(response: str, model: str = "gemini-4-neon-high", status: str = "SUCCESS") -> str:
    events = [
        {"event": "init", "init": {"model": model, "cwd": "/tmp"}},
        {
            "event": "step_update",
            "step_update": {"step_index": 1, "state": "DONE", "text_delta": response},
        },
        {
            "event": "result",
            "result": {
                "status": status,
                "response": response,
                "usage": {"input_tokens": 10, "output_tokens": 2, "total_tokens": 12},
            },
        },
    ]
    return "\n".join(json.dumps(event) for event in events)


def _claude_document(response: str, model: str = "claude-opus-5-5") -> str:
    return json.dumps(
        {
            "result": response,
            "is_error": False,
            "modelUsage": {model: {"inputTokens": 29061, "outputTokens": 5}},
            "usage": {"input_tokens": 29061, "output_tokens": 5},
            "total_cost_usd": 0.116368,
        }
    )


def test_agy_complete_text_reads_the_served_model_from_the_init_event() -> None:
    fake = FakeRunner(stdout=_agy_stream("PONG"))
    result = AgyCliProvider(model="gemini-4-neon-high", runner=fake).complete_text("ping")
    assert result.text == "PONG"
    assert result.served_model == "gemini-4-neon-high"
    assert result.requested_model == "gemini-4-neon-high"
    assert result.usage["total_tokens"] == 12
    assert "--output-format" in fake.argv and "stream-json" in fake.argv
    assert fake.options["timeout"] > 0


def test_agy_complete_text_prepends_the_system_instruction() -> None:
    fake = FakeRunner(stdout=_agy_stream("ok"))
    AgyCliProvider(model="gemini-4-hydrogen-high", runner=fake).complete_text(
        "question", system="be terse"
    )
    assert fake.argv[-1].startswith("be terse\n\nquestion")


def test_agy_describe_image_passes_an_absolute_file_that_exists() -> None:
    fake = FakeRunner(stdout=_agy_stream("red and green"))
    payload = base64.b64encode(b"not-really-a-png").decode("ascii")
    AgyCliProvider(model="gemini-4-neon-high", runner=fake).describe_image(
        payload, "image/png", "name the colors"
    )
    assert fake.image_existed is True
    assert "Image file: " in fake.argv[-1]
    assert fake.argv[-1].startswith("name the colors")


def test_agy_maps_a_rate_limit_exit_to_quota_exhausted() -> None:
    fake = FakeRunner(stderr="HTTP 429 rate limit reached", returncode=1)
    with pytest.raises(ProviderQuotaExhausted):
        AgyCliProvider(model="gemini-4-neon-high", runner=fake).complete_text("ping")


def test_agy_maps_a_plain_failure_to_a_sanitized_error() -> None:
    fake = FakeRunner(stderr=f"boom at {HOME_PREFIX}/example/private", returncode=1)
    with pytest.raises(AgyCliError) as error:
        AgyCliProvider(model="gemini-4-neon-high", runner=fake).complete_text("ping")
    assert f"{HOME_PREFIX}/example" not in str(error.value)


def test_agy_rejects_a_non_success_status() -> None:
    fake = FakeRunner(stdout=_agy_stream("", status="ERROR"))
    with pytest.raises(AgyCliError):
        AgyCliProvider(model="gemini-4-neon-high", runner=fake).complete_text("ping")


def test_claude_complete_text_reads_the_served_model_from_model_usage() -> None:
    fake = FakeRunner(stdout=_claude_document("CCPONG"))
    provider = ClaudeCodeProvider(model="claude-opus-5-5", cli_model="opus", runner=fake)
    result = provider.complete_text("ping")
    assert result.text == "CCPONG"
    assert result.served_model == "claude-opus-5-5"
    assert result.usage["total_cost_usd"] == pytest.approx(0.116368)
    assert "--model" in fake.argv and "opus" in fake.argv
    prompt_index = fake.argv.index("--print") + 1
    assert fake.argv[prompt_index] == "ping"


def test_claude_describe_image_enables_only_the_read_tool() -> None:
    fake = FakeRunner(stdout=_claude_document("a button"))
    payload = base64.b64encode(b"not-really-a-png").decode("ascii")
    ClaudeCodeProvider(model="claude-opus-5-5", cli_model="opus", runner=fake).describe_image(
        payload, "image/png", "what is on screen"
    )
    tools_index = fake.argv.index("--allowedTools")
    assert fake.argv[tools_index + 1] == "Read"
    assert fake.image_existed is True


def test_claude_maps_an_error_document_to_a_cli_error() -> None:
    fake = FakeRunner(stdout=json.dumps({"result": "", "is_error": True, "modelUsage": {}}))
    with pytest.raises(ClaudeCliError):
        ClaudeCodeProvider(model="claude-opus-5-5", runner=fake).complete_text("ping")


def test_claude_attaches_the_prompt_to_the_print_flag() -> None:
    fake = FakeRunner(stdout=_claude_document("ok"))
    ClaudeCodeProvider(model="claude-opus-5-5", runner=fake).complete_text(
        "the prompt", system="the system"
    )
    prompt_index = fake.argv.index("--print") + 1
    assert fake.argv[prompt_index] == "the system\n\nthe prompt"


def test_sanitize_detail_strips_home_paths_and_newlines() -> None:
    cleaned = sanitize_detail(f"failed in {HOME_PREFIX}/example/private\ndefinitively")
    assert "\n" not in cleaned
    assert f"{HOME_PREFIX}/example" not in cleaned


def test_cyber_compare_records_provider_kinds_for_harness_arms(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: list[str] = []

    def agy_factory(**kwargs: Any) -> Any:
        seen.append(f"agy:{kwargs['model']}")
        return _FakeHarness(kwargs["model"], served=kwargs["model"])

    def claude_factory(**kwargs: Any) -> Any:
        seen.append(f"claude:{kwargs['cli_model']}")
        return _FakeHarness(kwargs["model"], served=kwargs["model"])

    monkeypatch.setattr(cyber, "AgyCliProvider", agy_factory)
    monkeypatch.setattr(cyber, "ClaudeCodeProvider", claude_factory)
    output = tmp_path / "compare.json"
    result = runner.invoke(
        cyber_app,
        [
            "compare",
            "--suite",
            str(CYBER_SUITE),
            "--provider-a",
            "agy",
            "--model-a",
            "gemini-4-neon-high",
            "--provider-b",
            "claude-code",
            "--model-b",
            "claude-opus-5-5",
            "--max-cases",
            "1",
            "--output",
            str(output),
        ],
    )
    assert result.exit_code == 0
    payload = json.loads(output.read_text())
    assert payload["provider_kind_a"] == "agy"
    assert payload["provider_kind_b"] == "claude-code"
    assert any("CLI harness arms" in claim for claim in payload["non_claims"])
    assert seen == ["agy:gemini-4-neon-high", "claude:opus"]


def test_cyber_run_requires_base_url_for_the_openai_kind(tmp_path: Path) -> None:
    output = tmp_path / "run.json"
    result = runner.invoke(
        cyber_app,
        ["run", "--suite", str(CYBER_SUITE), "--max-cases", "1", "--output", str(output)],
    )
    assert result.exit_code == 2
    assert "--base-url" in result.output


def test_computer_use_run_records_the_provider_kind(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def agy_factory(**kwargs: Any) -> Any:
        return _FakeVision(kwargs["model"])

    monkeypatch.setattr(computer_use, "AgyCliProvider", agy_factory)
    output = tmp_path / "run.json"
    result = runner.invoke(
        computer_use_app,
        [
            "run",
            "--suite",
            str(COMPUTER_USE_SUITE),
            "--provider",
            "agy",
            "--model",
            "gemini-4-neon-high",
            "--max-cases",
            "1",
            "--output",
            str(output),
        ],
    )
    payload = json.loads(output.read_text())
    assert payload["provider_kind"] == "agy"
    assert any("CLI harness arms" in claim for claim in payload["non_claims"])
    assert result.exit_code in (0, 1)


class _FakeHarness:
    """A text provider that echoes the served model it was built with."""

    def __init__(self, model: str, served: str) -> None:
        self.model = model
        self.served = served

    def complete_text(
        self, prompt: str, system: str | None = None, max_tokens: int | None = None
    ) -> ProviderResult:
        return ProviderResult(
            text="answer",
            raw_response={"served_model": self.served},
            served_model=self.served,
            usage={"total_tokens": 1},
            requested_model=self.model,
        )


class _FakeVision:
    """A vision provider that echoes the served model it was built with."""

    def __init__(self, model: str) -> None:
        self.model = model

    def describe_image(self, image_base64: str, image_mime: str, prompt: str) -> ProviderResult:
        return ProviderResult(
            text="answer",
            raw_response={"served_model": self.model},
            served_model=self.model,
            usage={"total_tokens": 1},
            requested_model=self.model,
        )
