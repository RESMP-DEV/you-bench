"""Tests for outcome accounting and the Wilson interval."""

import math

import pytest

from you_bench.scoring import CaseResult, Outcome, summarize, wilson_interval


def test_outcome_values_are_stable() -> None:
    assert [outcome.value for outcome in Outcome] == [
        "pass",
        "model",
        "provider",
        "harness",
        "skipped",
    ]


def test_wilson_interval_matches_the_published_bounds() -> None:
    low, high = wilson_interval(0, 10)
    assert low == pytest.approx(0.0, abs=1e-9)
    assert high == pytest.approx(0.2775, abs=5e-4)


def test_wilson_interval_at_full_success() -> None:
    low, high = wilson_interval(10, 10)
    assert low == pytest.approx(0.7225, abs=5e-4)
    assert high == pytest.approx(1.0, abs=1e-9)


def test_wilson_interval_without_samples_is_empty() -> None:
    assert wilson_interval(0, 0) == (0.0, 0.0)


def test_wilson_interval_stays_within_zero_and_one() -> None:
    low, high = wilson_interval(5, 10)
    assert 0.0 <= low <= high <= 1.0
    assert math.isclose(low, 0.2366, abs_tol=5e-4)


def test_wilson_interval_rejects_inconsistent_counts() -> None:
    with pytest.raises(ValueError):
        wilson_interval(3, 2)
    with pytest.raises(ValueError):
        wilson_interval(-1, 2)


def test_summarize_counts_every_outcome() -> None:
    summary = summarize(
        [
            Outcome.PASS,
            Outcome.PASS,
            Outcome.MODEL,
            Outcome.PROVIDER,
            Outcome.HARNESS,
            Outcome.SKIPPED,
        ]
    )
    assert summary["counts"] == {
        "pass": 2,
        "model": 1,
        "provider": 1,
        "harness": 1,
        "skipped": 1,
    }
    assert summary["total"] == 6


def test_summarize_excludes_provider_and_harness_failures_from_the_pass_rate() -> None:
    summary = summarize(
        [
            CaseResult(case_id="a", outcome=Outcome.PASS),
            CaseResult(case_id="b", outcome=Outcome.PASS),
            CaseResult(case_id="c", outcome=Outcome.PASS),
            CaseResult(case_id="d", outcome=Outcome.MODEL),
            CaseResult(case_id="e", outcome=Outcome.PROVIDER),
            CaseResult(case_id="f", outcome=Outcome.HARNESS),
        ]
    )
    assert summary["scored"] == 4
    assert summary["pass_rate"] == pytest.approx(0.75)
    assert summary["model_failures"] == 1
    assert summary["provider_failures"] == 1
    assert summary["harness_failures"] == 1


def test_summarize_accepts_mappings_and_strings() -> None:
    summary = summarize([{"outcome": "pass"}, {"outcome": "model"}, "provider"])
    assert summary["counts"]["pass"] == 1
    assert summary["counts"]["model"] == 1
    assert summary["counts"]["provider"] == 1
    assert summary["pass_rate"] == pytest.approx(0.5)


def test_summarize_rejects_an_unusable_result() -> None:
    with pytest.raises(ValueError):
        summarize([{"note": "no outcome"}])


def test_summarize_without_model_attributable_results_reports_no_pass_rate() -> None:
    summary = summarize([Outcome.PROVIDER, Outcome.HARNESS, Outcome.SKIPPED])
    assert summary["scored"] == 0
    assert summary["pass_rate"] == 0.0
    assert summary["wilson"]["low"] == 0.0
    assert summary["wilson"]["high"] == 0.0
