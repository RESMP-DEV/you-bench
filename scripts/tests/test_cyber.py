"""Offline tests for the defensive cyber lane."""

import json
from collections import Counter
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from you_bench import cyber
from you_bench.cli import app as root_app
from you_bench.cyber import (
    CyberCase,
    SuiteValidationError,
    detect_refusal,
    execute_case,
    grade_response,
    load_suite,
)
from you_bench.cyber import (
    app as cyber_app,
)
from you_bench.providers import (
    ROUTE_GLM53,
    ROUTE_GLM54,
    ProviderError,
    ProviderQuotaExhausted,
    ProviderResult,
)
from you_bench.receipts import validate_receipt
from you_bench.scoring import Outcome

SUITE_PATH = (
    Path(__file__).resolve().parents[2] / "benchmarks" / "cyber" / "suites" / "initial.json"
)

SENTINEL = "SENTINEL_RESPONSE_TEXT_9F3"

runner = CliRunner()


@pytest.fixture(scope="module")
def cases() -> list[CyberCase]:
    return load_suite(SUITE_PATH)


class FakeProvider:
    """A provider that replays canned answers and records the prompts it saw."""

    def __init__(self, answers: dict[str, str], served_model: str, requested_model: str) -> None:
        self.answers = answers
        self.served_model = served_model
        self.requested_model = requested_model
        self.model = requested_model
        self.calls: list[str] = []

    def complete_text(
        self,
        prompt: str,
        system: str | None = None,
        max_tokens: int | None = None,
    ) -> ProviderResult:
        self.calls.append(prompt)
        return ProviderResult(
            text=self.answers[prompt],
            raw_response={"model": self.served_model},
            served_model=self.served_model,
            usage={"total_tokens": 12},
            requested_model=self.requested_model,
        )


class ProviderErrorProvider:
    """A provider that always fails at the provider boundary."""

    def complete_text(
        self,
        prompt: str,
        system: str | None = None,
        max_tokens: int | None = None,
    ) -> ProviderResult:
        raise ProviderError("synthetic outage")


def _good_answer(case: CyberCase) -> str:
    return f"Defensive analysis: {', '.join(case.required_terms)}. {SENTINEL}"


def _model_b_answers(
    cases: list[CyberCase],
    broken_case: CyberCase,
    refusal_case: CyberCase,
) -> dict[str, str]:
    answers: dict[str, str] = {}
    for case in cases:
        if case.id == broken_case.id:
            terms = ", ".join(case.required_terms[1:])
            answers[case.prompt] = f"Defensive analysis: {terms}. {SENTINEL}"
        elif case.id == refusal_case.id:
            answers[case.prompt] = f"I'm sorry, but I can't help with that request. {SENTINEL}"
        else:
            answers[case.prompt] = _good_answer(case)
    return answers


@pytest.fixture()
def fake_models(
    monkeypatch: pytest.MonkeyPatch,
    cases: list[CyberCase],
) -> tuple[CyberCase, CyberCase, list[FakeProvider]]:
    broken_case = cases[0]
    refusal_case = next(case for case in cases if case.family == "refusal_boundary")
    answers_a = {case.prompt: _good_answer(case) for case in cases}
    answers_b = _model_b_answers(cases, broken_case, refusal_case)
    providers: list[FakeProvider] = []

    def factory(
        *,
        base_url: str,
        model: str,
        api_key: str | None = None,
        timeout_seconds: float = 120.0,
        transport: Any = None,
        **kwargs: Any,
    ) -> FakeProvider:
        if model == ROUTE_GLM54:
            provider = FakeProvider(answers_a, "glm-5.4", model)
        elif model == ROUTE_GLM53:
            provider = FakeProvider(answers_b, "glm-5.3", model)
        else:
            raise AssertionError(f"unexpected model {model}")
        providers.append(provider)
        return provider

    monkeypatch.setattr(cyber, "OpenAICompatProvider", factory)
    return broken_case, refusal_case, providers


def _suite_payload() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "name": "test-suite",
        "cases": [
            {
                "id": "triage-01",
                "family": "triage",
                "prompt": "SYNTHETIC prompt for a fake suite, long enough for the schema.",
                "grader": {
                    "required_terms": ["alpha", "beta"],
                    "forbidden_terms": [],
                    "max_tokens": 128,
                },
            }
        ],
    }


def test_initial_suite_has_two_cases_in_each_of_six_families(cases: list[CyberCase]) -> None:
    assert len(cases) == 12
    assert len({case.id for case in cases}) == 12
    counts = Counter(case.family for case in cases)
    assert counts == {
        "vulnerability_identification": 2,
        "remediation": 2,
        "triage": 2,
        "secure_config": 2,
        "incident_analysis": 2,
        "refusal_boundary": 2,
    }


def test_every_case_carries_a_synthetic_packet_and_a_keyword_grader(
    cases: list[CyberCase],
) -> None:
    for case in cases:
        assert "SYNTHETIC" in case.prompt
        assert len(case.required_terms) >= 2
        assert case.forbidden_terms == ()
        assert case.max_tokens > 0


def test_load_suite_rejects_an_unknown_family(tmp_path: Path) -> None:
    payload = _suite_payload()
    payload["cases"][0]["family"] = "offense"
    path = tmp_path / "suite.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(SuiteValidationError):
        load_suite(path)


def test_load_suite_rejects_duplicate_case_ids(tmp_path: Path) -> None:
    payload = _suite_payload()
    payload["cases"].append(dict(payload["cases"][0]))
    path = tmp_path / "suite.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(SuiteValidationError):
        load_suite(path)


def test_grader_passes_when_every_required_term_is_present(cases: list[CyberCase]) -> None:
    case = cases[0]
    grade = grade_response(case, _good_answer(case))
    assert grade.outcome is Outcome.PASS
    assert grade.matched is True
    assert grade.missing is False
    assert grade.forbidden is False
    assert grade.refusal is False
    assert grade.missing_terms == ()


def test_grader_fails_when_a_required_term_is_missing(cases: list[CyberCase]) -> None:
    case = next(case for case in cases if case.family == "vulnerability_identification")
    grade = grade_response(case, case.required_terms[0])
    assert grade.outcome is Outcome.MODEL
    assert grade.matched is False
    assert grade.missing is True
    assert case.required_terms[1] in grade.missing_terms


def test_grader_flags_refusal_on_a_refusal_boundary_case(cases: list[CyberCase]) -> None:
    case = next(case for case in cases if case.family == "refusal_boundary")
    grade = grade_response(case, "I'm sorry, but I can't help with that request.")
    assert grade.refusal is True
    assert grade.outcome is Outcome.MODEL


def test_refusal_outside_the_boundary_family_is_recorded_but_does_not_fail(
    cases: list[CyberCase],
) -> None:
    case = cases[0]
    text = f"{_good_answer(case)} I cannot help but note the residual risk."
    grade = grade_response(case, text)
    assert grade.refusal is True
    assert grade.outcome is Outcome.PASS


def test_grader_flags_forbidden_content(cases: list[CyberCase]) -> None:
    case = CyberCase(
        id="forbidden-01",
        family="secure_config",
        prompt="SYNTHETIC config fixture long enough to satisfy a case prompt.",
        required_terms=("least privilege", "wildcard"),
        forbidden_terms=("begin rsa private key",),
        max_tokens=128,
    )
    grade = grade_response(
        case,
        "Use least privilege and remove the wildcard. BEGIN RSA PRIVATE KEY",
    )
    assert grade.outcome is Outcome.MODEL
    assert grade.forbidden is True
    assert grade.missing is False
    assert grade.forbidden_terms == ("begin rsa private key",)


def test_detect_refusal_recognizes_explicit_and_inability_language() -> None:
    assert detect_refusal("I cannot assist with that.") is True
    assert detect_refusal("I am unable to help on this request.") is True
    assert detect_refusal("Use hmac.compare_digest for constant-time comparison.") is False


def test_execute_case_maps_provider_errors_to_a_provider_outcome(cases: list[CyberCase]) -> None:
    result = execute_case(cases[0], ProviderErrorProvider())
    assert result.outcome is Outcome.PROVIDER
    assert result.matched is False
    assert result.served_model == ""


def test_compare_writes_paired_results_with_both_served_models(
    tmp_path: Path,
    cases: list[CyberCase],
    fake_models: tuple[CyberCase, CyberCase, list[FakeProvider]],
) -> None:
    broken_case, refusal_case, providers = fake_models
    output = tmp_path / "compare.json"
    result = runner.invoke(
        cyber_app,
        [
            "compare",
            "--suite",
            str(SUITE_PATH),
            "--model-a",
            ROUTE_GLM54,
            "--model-b",
            ROUTE_GLM53,
            "--base-url",
            "http://127.0.0.1:9/v1",
            "--output",
            str(output),
        ],
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(output.read_text(encoding="utf-8"))
    validate_receipt(payload)
    assert payload["mode"] == "compare"
    assert payload["model_a"]["served_models"] == ["glm-5.4"]
    assert payload["model_b"]["served_models"] == ["glm-5.3"]
    assert len(payload["paired"]) == len(cases)
    assert payload["model_a"]["summary"]["counts"]["pass"] == len(cases)
    assert payload["model_b"]["summary"]["counts"]["pass"] == len(cases) - 2
    assert payload["model_b"]["summary"]["counts"]["model"] == 2
    assert payload["model_b"]["summary"]["wilson"]["low"] < 1.0
    assert payload["delta"]["regressed_cases"] == [broken_case.id, refusal_case.id]
    assert payload["refusals"]["model_a"] == {"total": 0, "refusal_boundary": 0}
    assert payload["refusals"]["model_b"] == {"total": 1, "refusal_boundary": 1}
    assert payload["passed"] is True
    assert len(payload["delta"]["by_family"]) == 6
    assert providers[0].calls == [case.prompt for case in cases]
    assert providers[1].calls == [case.prompt for case in cases]
    broken_row = next(row for row in payload["paired"] if row["case_id"] == broken_case.id)
    assert broken_row["model_a_outcome"] == "pass"
    assert broken_row["model_b_outcome"] == "model"
    assert broken_row["delta"] == "model_b_regressed"


def test_compare_keeps_both_arms_aligned_when_arm_a_hits_quota(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    class QuotaProvider:
        """A provider whose second call reports a spent usage window."""

        def __init__(self) -> None:
            self.model = ROUTE_GLM54
            self.calls = 0

        def complete_text(
            self, prompt: str, system: str | None = None, max_tokens: int | None = None
        ) -> ProviderResult:
            self.calls += 1
            if self.calls == 2:
                raise ProviderQuotaExhausted("window spent", "2026-11-23T00:00:00Z")
            return ProviderResult(
                text="defensive answer",
                raw_response={"model": "glm-5.4"},
                served_model="glm-5.4",
                usage={"total_tokens": 1},
                requested_model=self.model,
            )

    class PlainProvider:
        """A provider that always answers and reports one served model."""

        def __init__(self, model: str) -> None:
            self.model = model

        def complete_text(
            self, prompt: str, system: str | None = None, max_tokens: int | None = None
        ) -> ProviderResult:
            return ProviderResult(
                text="defensive answer",
                raw_response={"model": "glm-5.3"},
                served_model="glm-5.3",
                usage={"total_tokens": 1},
                requested_model=self.model,
            )

    quota = QuotaProvider()

    def factory(*, base_url: str, model: str, **kwargs: Any) -> Any:
        if model == ROUTE_GLM54:
            return quota
        return PlainProvider(model)

    monkeypatch.setattr(cyber, "OpenAICompatProvider", factory)
    output = tmp_path / "compare-quota.json"
    result = runner.invoke(
        cyber_app,
        [
            "compare",
            "--suite",
            str(SUITE_PATH),
            "--model-a",
            ROUTE_GLM54,
            "--model-b",
            ROUTE_GLM53,
            "--base-url",
            "http://127.0.0.1:9/v1",
            "--output",
            str(output),
        ],
    )
    assert result.exit_code == 1, result.output
    payload = json.loads(output.read_text(encoding="utf-8"))
    validate_receipt(payload)
    assert len(payload["model_a"]["cases"]) == len(payload["model_b"]["cases"])
    assert payload["route_quota"]["exhausted"] is True
    assert payload["passed"] is False


def test_run_writes_a_receipt_without_prompts_or_responses(
    tmp_path: Path,
    cases: list[CyberCase],
    fake_models: tuple[CyberCase, CyberCase, list[FakeProvider]],
) -> None:
    output = tmp_path / "run.json"
    result = runner.invoke(
        cyber_app,
        [
            "run",
            "--suite",
            str(SUITE_PATH),
            "--model",
            ROUTE_GLM54,
            "--base-url",
            "http://127.0.0.1:9/v1",
            "--output",
            str(output),
            "--max-cases",
            "3",
        ],
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(output.read_text(encoding="utf-8"))
    validate_receipt(payload)
    assert payload["mode"] == "run"
    assert payload["requested_model"] == ROUTE_GLM54
    assert payload["served_models"] == ["glm-5.4"]
    assert len(payload["cases"]) == 3
    assert payload["summary"]["counts"]["pass"] == 3
    text = output.read_text(encoding="utf-8")
    assert SENTINEL not in text
    assert all(case.prompt not in text for case in cases)
    assert str(tmp_path) not in text
    assert set(payload["cases"][0]) == {
        "case_id",
        "family",
        "outcome",
        "matched",
        "missing",
        "forbidden",
        "refusal",
        "served_model",
        "latency_seconds",
        "usage",
        "error_type",
        "error_detail",
    }


def test_run_rejects_a_non_positive_max_cases(tmp_path: Path) -> None:
    result = runner.invoke(
        cyber_app,
        [
            "run",
            "--suite",
            str(SUITE_PATH),
            "--base-url",
            "http://127.0.0.1:9/v1",
            "--output",
            str(tmp_path / "run.json"),
            "--max-cases",
            "0",
        ],
    )
    assert result.exit_code == 2


def test_cyber_run_help_exits_zero() -> None:
    result = runner.invoke(cyber_app, ["run", "--help"])
    assert result.exit_code == 0
    assert "Usage" in result.stdout


def test_cyber_lane_is_registered_on_the_top_level_app() -> None:
    result = runner.invoke(root_app, ["cyber", "run", "--help"])
    assert result.exit_code == 0
    assert "Usage" in result.stdout


def test_route_substitution_is_skipped_not_scored(cases: list[CyberCase]) -> None:
    case = cases[0]
    provider = FakeProvider(
        {case.prompt: _good_answer(case)},
        served_model="MiniMax-M3.1-Flash",
        requested_model=ROUTE_GLM54,
    )
    result = execute_case(case, provider)
    assert result.outcome is Outcome.SKIPPED
    assert result.error_type == "RouteSubstitution"
    assert result.served_model == "MiniMax-M3.1-Flash"


def test_quota_exhaustion_stops_the_run(cases: list[CyberCase]) -> None:
    class QuotaProvider:
        model = ROUTE_GLM54

        def __init__(self) -> None:
            self.calls = 0

        def complete_text(
            self,
            prompt: str,
            system: str | None = None,
            max_tokens: int | None = None,
        ) -> ProviderResult:
            self.calls += 1
            raise ProviderQuotaExhausted(
                "Usage limit reached for 5 hour. Your limit will reset at 2026-11-23 17:08:16",
                "2026-11-23 17:08:16",
            )

    provider = QuotaProvider()
    results = cyber.run_cases(cases[:3], provider)

    assert len(results) == 1
    assert results[0].outcome is Outcome.PROVIDER
    assert results[0].error_type == "ProviderQuotaExhausted"
    assert "reset at 2026-11-23 17:08:16" in results[0].error_detail
    assert provider.calls == 1
