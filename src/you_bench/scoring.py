"""Outcome accounting and uncertainty for you-bench scores.

Scoring consumes saved observations only; it never calls a provider. Provider
and harness failures are reported separately from model failures so an
infrastructure outage can never be scored as a model regression.
"""

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class Outcome(StrEnum):
    """The outcome of one case."""

    PASS = "pass"
    MODEL = "model"
    PROVIDER = "provider"
    HARNESS = "harness"
    SKIPPED = "skipped"


@dataclass(frozen=True)
class CaseResult:
    """One case outcome as recorded by a lane."""

    case_id: str
    outcome: Outcome


def wilson_interval(successes: int, total: int, z: float = 1.96) -> tuple[float, float]:
    """Return the Wilson score interval for a binomial proportion.

    Args:
        successes: Number of successful cases.
        total: Number of cases the successes were drawn from.
        z: The two-sided normal quantile, 1.96 for a 95 percent interval.

    Returns:
        The `(low, high)` bounds of the interval, both within zero and one.

    Raises:
        ValueError: If the counts are inconsistent.
    """
    if total < 0:
        raise ValueError("total must not be negative")
    if successes < 0 or successes > total:
        raise ValueError("successes must be between zero and total")
    if total == 0:
        return (0.0, 0.0)
    proportion = successes / total
    denominator = 1.0 + (z * z) / total
    centre = (proportion + (z * z) / (2.0 * total)) / denominator
    margin = (
        z
        * math.sqrt((proportion * (1.0 - proportion) + (z * z) / (4.0 * total)) / total)
        / denominator
    )
    low = max(0.0, centre - margin)
    high = min(1.0, centre + margin)
    return (low, high)


def _outcome_of(result: object) -> Outcome:
    if isinstance(result, Outcome):
        return result
    if isinstance(result, str):
        return Outcome(result)
    if isinstance(result, Mapping):
        raw = result.get("outcome")
    else:
        raw = getattr(result, "outcome", None)
    if isinstance(raw, Outcome):
        return raw
    if isinstance(raw, str):
        return Outcome(raw)
    raise ValueError(f"result carries no usable outcome: {result!r}")


def summarize(results: Iterable[object]) -> dict[str, Any]:
    """Summarize case outcomes into counts and an overall pass rate.

    The pass rate is computed over model-attributable outcomes only, that is
    `pass / (pass + model)`. Provider failures, harness failures, and skipped
    cases are counted and reported but never enter the denominator, so an
    infrastructure outage is never scored as a model failure.

    Args:
        results: Case results, outcomes, or mappings carrying an outcome.

    Returns:
        The counts, pass rate, and Wilson interval for the run.
    """
    counts: dict[str, int] = {outcome.value: 0 for outcome in Outcome}
    for result in results:
        counts[_outcome_of(result).value] += 1
    passes = counts[Outcome.PASS.value]
    model_failures = counts[Outcome.MODEL.value]
    scored = passes + model_failures
    pass_rate = passes / scored if scored else 0.0
    low, high = wilson_interval(passes, scored)
    return {
        "total": sum(counts.values()),
        "scored": scored,
        "counts": counts,
        "pass_rate": pass_rate,
        "pass_rate_basis": "pass / (pass + model)",
        "wilson": {"low": low, "high": high},
        "model_failures": model_failures,
        "provider_failures": counts[Outcome.PROVIDER.value],
        "harness_failures": counts[Outcome.HARNESS.value],
        "skipped": counts[Outcome.SKIPPED.value],
    }
