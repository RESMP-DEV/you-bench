"""Offline tests for the computer-use lane."""

import base64
import json
import struct
import zlib
from collections import Counter
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from you_bench import computer_use
from you_bench.cli import app as root_app
from you_bench.computer_use import (
    Action,
    ComputerUseCase,
    Episode,
    SuiteValidationError,
    SyntheticScreenAdapter,
    encode_png,
    execute_case,
    grade_response,
    load_suite,
    render_screen,
)
from you_bench.computer_use import (
    app as computer_use_app,
)
from you_bench.providers import ROUTE_GLM54, ProviderError, ProviderResult
from you_bench.receipts import validate_receipt
from you_bench.scoring import Outcome

SUITE_PATH = (
    Path(__file__).resolve().parents[2] / "benchmarks" / "computer-use" / "suites" / "initial.json"
)

SENTINEL = "SENTINEL_VISION_ANSWER_4D7"

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

runner = CliRunner()


@pytest.fixture(scope="module")
def cases() -> list[ComputerUseCase]:
    return load_suite(SUITE_PATH)


def _png_chunks(data: bytes) -> list[tuple[bytes, bytes]]:
    assert data[:8] == PNG_SIGNATURE
    chunks: list[tuple[bytes, bytes]] = []
    offset = 8
    while offset < len(data):
        (length,) = struct.unpack(">I", data[offset : offset + 4])
        kind = data[offset + 4 : offset + 8]
        payload = data[offset + 8 : offset + 8 + length]
        (checksum,) = struct.unpack(">I", data[offset + 8 + length : offset + 12 + length])
        assert zlib.crc32(kind + payload) & 0xFFFFFFFF == checksum
        chunks.append((kind, payload))
        offset += 12 + length
        if kind == b"IEND":
            break
    assert chunks[-1][0] == b"IEND"
    return chunks


class FakeVisionProvider:
    """A provider that replays canned answers and records the images it saw."""

    def __init__(self, answers: dict[str, str], served_model: str, requested_model: str) -> None:
        self.answers = answers
        self.served_model = served_model
        self.requested_model = requested_model
        self.model = requested_model
        self.calls: list[dict[str, str]] = []

    def describe_image(self, image_base64: str, image_mime: str, prompt: str) -> ProviderResult:
        self.calls.append(
            {"image_base64": image_base64, "image_mime": image_mime, "prompt": prompt}
        )
        return ProviderResult(
            text=self.answers[prompt],
            raw_response={"model": self.served_model},
            served_model=self.served_model,
            usage={"total_tokens": 24},
            requested_model=self.requested_model,
        )


class ProviderErrorVision:
    """A provider that always fails at the provider boundary."""

    def describe_image(self, image_base64: str, image_mime: str, prompt: str) -> ProviderResult:
        raise ProviderError("synthetic outage")


@pytest.fixture()
def fake_vision(
    monkeypatch: pytest.MonkeyPatch,
    cases: list[ComputerUseCase],
) -> list[FakeVisionProvider]:
    answers = {case.question: f"{', '.join(case.required_terms)}. {SENTINEL}" for case in cases}
    providers: list[FakeVisionProvider] = []

    def factory(
        *,
        base_url: str,
        model: str,
        api_key: str | None = None,
        **kwargs: Any,
    ) -> FakeVisionProvider:
        provider = FakeVisionProvider(answers, "glm-5.4", model)
        providers.append(provider)
        return provider

    monkeypatch.setattr(computer_use, "OpenAICompatProvider", factory)
    return providers


def _suite_payload() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "name": "test-suite",
        "cases": [
            {
                "id": "grounding-01",
                "family": "element_grounding",
                "image": {
                    "width": 64,
                    "height": 64,
                    "background": [255, 255, 255],
                    "elements": [
                        {
                            "x": 4,
                            "y": 4,
                            "w": 24,
                            "h": 16,
                            "color": [10, 10, 10],
                            "role": "button",
                            "label": "Go",
                        },
                        {
                            "x": 32,
                            "y": 4,
                            "w": 24,
                            "h": 16,
                            "color": [10, 10, 10],
                            "role": "button",
                            "label": "Stop",
                        },
                        {
                            "x": 4,
                            "y": 32,
                            "w": 56,
                            "h": 20,
                            "color": [200, 200, 200],
                            "role": "input",
                            "label": "Name",
                        },
                    ],
                },
                "question": "Which button says Go? Answer with the exact label.",
                "grader": {"required_terms": ["go"], "forbidden_terms": ["stop"]},
                "max_tokens": 16,
            }
        ],
    }


def test_initial_suite_has_two_cases_in_each_of_four_families(
    cases: list[ComputerUseCase],
) -> None:
    assert len(cases) == 8
    assert len({case.id for case in cases}) == 8
    counts = Counter(case.family for case in cases)
    assert counts == {
        "element_grounding": 2,
        "state_reading": 2,
        "affordance_selection": 2,
        "error_recovery": 2,
    }


def test_every_case_has_a_renderable_spec_and_a_grader(cases: list[ComputerUseCase]) -> None:
    for case in cases:
        assert 3 <= len(case.image.elements) <= 8
        assert case.question
        assert case.required_terms
        assert case.max_tokens > 0
        labels = [element.label.lower() for element in case.image.elements if element.label]
        assert len(labels) == len(set(labels))
        for element in case.image.elements:
            assert element.x + element.w <= case.image.width
            assert element.y + element.h <= case.image.height


def test_renderer_produces_a_valid_png_with_expected_dimensions(
    cases: list[ComputerUseCase],
) -> None:
    case = cases[0]
    chunks = _png_chunks(render_screen(case.image))
    assert chunks[0][0] == b"IHDR"
    width, height, bit_depth, color_type, compression, filter_type, interlace = struct.unpack(
        ">IIBBBBB", chunks[0][1]
    )
    assert (width, height) == (case.image.width, case.image.height)
    assert (bit_depth, color_type) == (8, 2)
    assert (compression, filter_type, interlace) == (0, 0, 0)
    raw = zlib.decompress(b"".join(payload for kind, payload in chunks if kind == b"IDAT"))
    stride = case.image.width * 3
    assert len(raw) == case.image.height * (stride + 1)
    assert all(raw[row * (stride + 1)] == 0 for row in range(case.image.height))


def test_renderer_is_deterministic_for_the_same_spec(cases: list[ComputerUseCase]) -> None:
    assert render_screen(cases[0].image) == render_screen(cases[0].image)


def test_encode_png_rejects_a_mismatched_pixel_buffer() -> None:
    with pytest.raises(ValueError):
        encode_png(4, 4, b"\x00\x00\x00")


def test_adapter_observation_round_trips(cases: list[ComputerUseCase]) -> None:
    case = cases[0]
    adapter = SyntheticScreenAdapter(case)
    observation = adapter.observe()
    assert observation.image_mime == "image/png"
    assert base64.b64decode(observation.image_base64) == render_screen(case.image)
    assert f"screen {case.image.width}x{case.image.height}" in observation.accessible_text
    for element in case.image.elements:
        if element.label:
            assert element.label in observation.accessible_text
    button = next(element for element in case.image.elements if element.role == "button")
    action = adapter.action_for_label(button.label)
    assert action.kind == "click"
    assert action.target == button.label
    assert action.coordinate is not None
    assert all(0 <= value <= 1000 for value in action.coordinate)
    verification = adapter.verify(action)
    assert verification.passed is True
    assert verification.hit == button.label


def test_adapter_rejects_misses_wrong_targets_and_bad_coordinates(
    cases: list[ComputerUseCase],
) -> None:
    case = cases[0]
    adapter = SyntheticScreenAdapter(case)
    buttons = [element for element in case.image.elements if element.role == "button"]
    assert adapter.verify(Action(kind="click", coordinate=(990, 990))).passed is False
    wrong = adapter.action_for_label(buttons[1].label)
    wrong_target = Action(kind="click", target=buttons[0].label, coordinate=wrong.coordinate)
    assert adapter.verify(wrong_target).passed is False
    assert adapter.verify(Action(kind="click", coordinate=(1001, 500))).passed is False
    assert adapter.verify(Action(kind="key", target=buttons[0].label)).passed is False
    assert adapter.verify(Action(kind="click")).passed is False


def test_episode_records_observation_action_and_verification(
    cases: list[ComputerUseCase],
) -> None:
    case = cases[0]
    adapter = SyntheticScreenAdapter(case)
    episode = Episode(case=case, adapter=adapter)
    observation = episode.observe()
    assert observation.image_mime == "image/png"
    button = next(element for element in case.image.elements if element.role == "button")
    step = episode.step(adapter.action_for_label(button.label))
    assert step.index == 0
    assert step.verification.passed is True
    result = episode.result(outcome=Outcome.PASS, matched=True, missing=False)
    assert result.reward == 1.0
    assert result.audit["step_count"] == 1
    assert result.audit["element_count"] == len(case.image.elements)
    assert len(result.steps) == 1


def test_episode_reward_is_zero_when_a_click_verification_fails(
    cases: list[ComputerUseCase],
) -> None:
    case = cases[0]
    episode = Episode(case=case, adapter=SyntheticScreenAdapter(case))
    episode.step(Action(kind="click", coordinate=(990, 990)))
    result = episode.result(outcome=Outcome.PASS, matched=True, missing=False)
    assert result.reward == 0.0


def test_grader_passes_when_required_terms_are_present(cases: list[ComputerUseCase]) -> None:
    case = cases[0]
    grade = grade_response(case, f"Click the Save button. {SENTINEL}")
    assert grade.outcome is Outcome.PASS
    assert grade.matched is True
    assert grade.missing is False
    assert grade.forbidden is False


def test_grader_fails_when_a_required_term_is_missing(cases: list[ComputerUseCase]) -> None:
    case = next(case for case in cases if case.id == "state-reading-02")
    grade = grade_response(case, "Email")
    assert grade.outcome is Outcome.MODEL
    assert grade.missing is True
    assert "password" in grade.missing_terms


def test_grader_flags_forbidden_terms(cases: list[ComputerUseCase]) -> None:
    case = next(case for case in cases if case.id == "affordance-selection-01")
    grade = grade_response(case, "Click Delete and Keep the file.")
    assert grade.outcome is Outcome.MODEL
    assert grade.forbidden is True
    assert grade.forbidden_terms == ("delete",)


def test_execute_case_maps_provider_errors_to_a_provider_outcome(
    cases: list[ComputerUseCase],
) -> None:
    result = execute_case(cases[0], ProviderErrorVision())
    assert result.outcome is Outcome.PROVIDER
    assert result.served_model == ""
    assert result.reward == 0.0


def test_run_writes_a_receipt_without_prompts_or_image_data(
    tmp_path: Path,
    cases: list[ComputerUseCase],
    fake_vision: list[FakeVisionProvider],
) -> None:
    output = tmp_path / "run.json"
    result = runner.invoke(
        computer_use_app,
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
    assert payload["lane"] == "computer-use"
    assert payload["requested_model"] == ROUTE_GLM54
    assert payload["served_models"] == ["glm-5.4"]
    assert len(payload["cases"]) == 3
    assert payload["summary"]["counts"]["pass"] == 3
    assert set(payload["cases"][0]) == {
        "case_id",
        "family",
        "outcome",
        "matched",
        "missing",
        "served_model",
        "latency_seconds",
        "usage",
    }
    text = output.read_text(encoding="utf-8")
    assert SENTINEL not in text
    assert "iVBORw0KGgo" not in text
    assert "data:image" not in text
    assert all(case.question not in text for case in cases)
    assert str(tmp_path) not in text
    assert fake_vision[0].calls[0]["image_mime"] == "image/png"
    image_bytes = base64.b64decode(fake_vision[0].calls[0]["image_base64"])
    assert image_bytes[:8] == PNG_SIGNATURE


def test_run_exits_nonzero_when_every_case_hits_a_provider_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def factory(**kwargs: Any) -> ProviderErrorVision:
        return ProviderErrorVision()

    monkeypatch.setattr(computer_use, "OpenAICompatProvider", factory)
    output = tmp_path / "run.json"
    result = runner.invoke(
        computer_use_app,
        [
            "run",
            "--suite",
            str(SUITE_PATH),
            "--base-url",
            "http://127.0.0.1:9/v1",
            "--output",
            str(output),
            "--max-cases",
            "2",
        ],
    )
    assert result.exit_code == 1
    payload = json.loads(output.read_text(encoding="utf-8"))
    validate_receipt(payload)
    assert payload["passed"] is False
    assert payload["summary"]["provider_failures"] == 2
    assert payload["cases"][0]["outcome"] == "provider"
    assert payload["cases"][0]["served_model"] == ""


def test_probe_uses_describe_image_through_the_provider(
    tmp_path: Path,
    cases: list[ComputerUseCase],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    image_path = tmp_path / "screen.png"
    image_path.write_bytes(render_screen(cases[0].image))
    question = "Describe the visible controls."
    provider = FakeVisionProvider({question: SENTINEL}, "glm-5.4", ROUTE_GLM54)

    def factory(**kwargs: Any) -> FakeVisionProvider:
        return provider

    monkeypatch.setattr(computer_use, "OpenAICompatProvider", factory)
    result = runner.invoke(
        computer_use_app,
        [
            "probe",
            "--image",
            str(image_path),
            "--question",
            question,
            "--base-url",
            "http://127.0.0.1:9/v1",
        ],
    )
    assert result.exit_code == 0, result.output
    assert provider.calls == [
        {
            "image_base64": base64.b64encode(image_path.read_bytes()).decode("ascii"),
            "image_mime": "image/png",
            "prompt": question,
        }
    ]
    assert SENTINEL in result.output
    assert "served_model: glm-5.4" in result.output


def test_render_writes_a_png_for_one_case(tmp_path: Path) -> None:
    output = tmp_path / "element-grounding-01.png"
    result = runner.invoke(
        computer_use_app,
        [
            "render",
            "--suite",
            str(SUITE_PATH),
            "--case-id",
            "element-grounding-01",
            "--output",
            str(output),
        ],
    )
    assert result.exit_code == 0, result.output
    width, height = struct.unpack(">II", _png_chunks(output.read_bytes())[0][1][:8])
    assert (width, height) == (360, 240)


def test_render_rejects_an_unknown_case_id(tmp_path: Path) -> None:
    result = runner.invoke(
        computer_use_app,
        [
            "render",
            "--suite",
            str(SUITE_PATH),
            "--case-id",
            "missing-case",
            "--output",
            str(tmp_path / "missing.png"),
        ],
    )
    assert result.exit_code == 2


def test_run_rejects_a_non_positive_max_cases(tmp_path: Path) -> None:
    result = runner.invoke(
        computer_use_app,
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


def test_load_suite_rejects_an_unknown_family(tmp_path: Path) -> None:
    payload = _suite_payload()
    payload["cases"][0]["family"] = "desktop_drag"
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


def test_load_suite_rejects_elements_outside_the_canvas(tmp_path: Path) -> None:
    payload = _suite_payload()
    payload["cases"][0]["image"]["elements"][0]["x"] = 60
    path = tmp_path / "suite.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(SuiteValidationError):
        load_suite(path)


def test_load_suite_rejects_duplicate_element_labels(tmp_path: Path) -> None:
    payload = _suite_payload()
    payload["cases"][0]["image"]["elements"][1]["label"] = "Go"
    path = tmp_path / "suite.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(SuiteValidationError):
        load_suite(path)


def test_computer_use_run_help_exits_zero() -> None:
    result = runner.invoke(computer_use_app, ["run", "--help"])
    assert result.exit_code == 0
    assert "Usage" in result.stdout


def test_computer_use_lane_is_registered_on_the_top_level_app() -> None:
    result = runner.invoke(root_app, ["computer-use", "run", "--help"])
    assert result.exit_code == 0
    assert "Usage" in result.stdout


def test_route_substitution_is_skipped_not_scored(cases: list[ComputerUseCase]) -> None:
    case = cases[0]
    provider = FakeVisionProvider(
        {case.question: "keep"},
        served_model="MiniMax-M3.1-Flash",
        requested_model=ROUTE_GLM54,
    )
    result = execute_case(case, provider)
    assert result.outcome is Outcome.SKIPPED
    assert result.error_type == "RouteSubstitution"
    assert result.served_model == "MiniMax-M3.1-Flash"
