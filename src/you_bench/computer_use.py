"""Screen-understanding computer-use lane.

The lane mirrors the omni-use episode contract locally: an observation carries a
rendered screen image and an accessibility-style text description, an action
carries a normalized 0-1000 click coordinate, a verifier hit-tests that
coordinate against the synthetic spec, and the result records reward and audit
data. It does not import omni-use, and its VM desktop adapter remains proposed;
the contained suite renders deterministic rectangles with a stdlib-only PNG
encoder built from zlib and struct.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import platform
import struct
import subprocess
import time
import zlib
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any, Protocol

import jsonschema
import typer

from you_bench.matching import forbidden_terms as find_forbidden
from you_bench.matching import missing_terms as find_missing
from you_bench.providers import (
    ROUTE_GLM54,
    AgyCliProvider,
    ClaudeCodeProvider,
    OpenAICompatProvider,
    ProviderError,
    ProviderResult,
    expected_served_model,
)
from you_bench.receipts import Receipt, validate_receipt, write_receipt
from you_bench.scoring import Outcome, summarize

FAMILIES: tuple[str, ...] = (
    "element_grounding",
    "state_reading",
    "affordance_selection",
    "error_recovery",
)

ELEMENT_ROLES: tuple[str, ...] = (
    "badge",
    "banner",
    "button",
    "checkbox",
    "dialog",
    "icon",
    "input",
    "link",
    "panel",
    "text",
    "toggle",
)

BACKGROUND_ROLES = frozenset({"dialog", "panel"})

NON_INTERACTIVE_ROLES = BACKGROUND_ROLES | {"text"}

IMAGE_MIME = "image/png"

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

DEFAULT_SUITE = Path("benchmarks/computer-use/suites/initial.json")

DEFAULT_RUN_OUTPUT = Path("build/reports/computer-use/run/receipt.json")

NON_CLAIMS: tuple[str, ...] = (
    "Synthetic rectangles and labels are not a measure of general computer-use capability.",
    "Keyword grading is a coarse proxy for answer quality and can fail correct answers that "
    "use different vocabulary.",
    "No VM desktop adapter, click trajectory, or real desktop application was exercised; the "
    "suite renders contained synthetic screens only.",
    "Prompts, questions, response text, and base64 image data are deliberately omitted from "
    "the receipt; only grader outcomes and metadata are recorded.",
    "Served models are as reported by the provider response and were not independently verified.",
    "The provider base URL and API key environment variable name are intentionally omitted "
    "from the recorded command.",
    "Per-case max_tokens is validated suite metadata, but the provider describe_image surface "
    "does not accept it, so it is not applied to requests.",
    "'passed' means the run completed without provider, harness, or skipped outcomes and the "
    "served models matched the requested route; it does not mean every case passed.",
    "Results generalize only to these cases at this source revision and do not establish "
    "general screen-understanding or computer-use capability.",
)

PROVIDER_KINDS: tuple[str, ...] = ("openai", "agy", "claude-code")
HARNESS_PROVIDER_KINDS: tuple[str, ...] = ("agy", "claude-code")

HARNESS_NON_CLAIMS: tuple[str, ...] = (
    "CLI harness arms measure the harness as much as the model: the client injects its own "
    "system prompt, owns the turn and tool policy, and reads the rendered image from disk, "
    "so these arms are not raw model API responses.",
    "Served models for CLI arms are reported by the client itself and were not independently "
    "verified against the vendor.",
)

RGB = tuple[int, int, int]

_GLYPH_WIDTH = 5
_GLYPH_HEIGHT = 7
_GLYPH_GAP = 1

# A 5x7 uppercase bitmap font; lowercase input is uppercased before lookup.
_FONT: dict[str, tuple[str, ...]] = {
    "A": ("01110", "10001", "10001", "11111", "10001", "10001", "10001"),
    "B": ("11110", "10001", "10001", "11110", "10001", "10001", "11110"),
    "C": ("01110", "10001", "10000", "10000", "10000", "10001", "01110"),
    "D": ("11110", "10001", "10001", "10001", "10001", "10001", "11110"),
    "E": ("11111", "10000", "10000", "11110", "10000", "10000", "11111"),
    "F": ("11111", "10000", "10000", "11110", "10000", "10000", "10000"),
    "G": ("01110", "10001", "10000", "10111", "10001", "10001", "01111"),
    "H": ("10001", "10001", "10001", "11111", "10001", "10001", "10001"),
    "I": ("01110", "00100", "00100", "00100", "00100", "00100", "01110"),
    "J": ("00111", "00010", "00010", "00010", "00010", "10010", "01100"),
    "K": ("10001", "10010", "10100", "11000", "10100", "10010", "10001"),
    "L": ("10000", "10000", "10000", "10000", "10000", "10000", "11111"),
    "M": ("10001", "11011", "10101", "10101", "10001", "10001", "10001"),
    "N": ("10001", "11001", "10101", "10011", "10001", "10001", "10001"),
    "O": ("01110", "10001", "10001", "10001", "10001", "10001", "01110"),
    "P": ("11110", "10001", "10001", "11110", "10000", "10000", "10000"),
    "Q": ("01110", "10001", "10001", "10001", "10101", "10010", "01101"),
    "R": ("11110", "10001", "10001", "11110", "10100", "10010", "10001"),
    "S": ("01111", "10000", "10000", "01110", "00001", "00001", "11110"),
    "T": ("11111", "00100", "00100", "00100", "00100", "00100", "00100"),
    "U": ("10001", "10001", "10001", "10001", "10001", "10001", "01110"),
    "V": ("10001", "10001", "10001", "10001", "10001", "01010", "00100"),
    "W": ("10001", "10001", "10001", "10101", "10101", "10101", "01010"),
    "X": ("10001", "10001", "01010", "00100", "01010", "10001", "10001"),
    "Y": ("10001", "10001", "01010", "00100", "00100", "00100", "00100"),
    "Z": ("11111", "00001", "00010", "00100", "01000", "10000", "11111"),
    "0": ("01110", "10001", "10011", "10101", "11001", "10001", "01110"),
    "1": ("00100", "01100", "00100", "00100", "00100", "00100", "01110"),
    "2": ("01110", "10001", "00001", "00010", "00100", "01000", "11111"),
    "3": ("11111", "00010", "00100", "00010", "00001", "10001", "01110"),
    "4": ("00010", "00110", "01010", "10010", "11111", "00010", "00010"),
    "5": ("11111", "10000", "11110", "00001", "00001", "10001", "01110"),
    "6": ("00110", "01000", "10000", "11110", "10001", "10001", "01110"),
    "7": ("11111", "00001", "00010", "00100", "01000", "01000", "01000"),
    "8": ("01110", "10001", "10001", "01110", "10001", "10001", "01110"),
    "9": ("01110", "10001", "10001", "01111", "00001", "00010", "01100"),
    " ": ("00000", "00000", "00000", "00000", "00000", "00000", "00000"),
    "-": ("00000", "00000", "00000", "11111", "00000", "00000", "00000"),
    ".": ("00000", "00000", "00000", "00000", "00000", "01100", "01100"),
    ",": ("00000", "00000", "00000", "00000", "01100", "01100", "01000"),
    ":": ("00000", "01100", "01100", "00000", "01100", "01100", "00000"),
    ";": ("00000", "01100", "01100", "00000", "01100", "01100", "01000"),
    "!": ("00100", "00100", "00100", "00100", "00100", "00000", "00100"),
    "?": ("01110", "10001", "00001", "00010", "00100", "00000", "00100"),
    "'": ("00100", "00100", "00000", "00000", "00000", "00000", "00000"),
    "/": ("00001", "00010", "00010", "00100", "01000", "01000", "10000"),
    "(": ("00010", "00100", "01000", "01000", "01000", "00100", "00010"),
    ")": ("01000", "00100", "00010", "00010", "00010", "00100", "01000"),
    "+": ("00000", "00100", "00100", "11111", "00100", "00100", "00000"),
}

SUITE_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "you-bench computer-use suite",
    "type": "object",
    "required": ["schema_version", "name", "cases"],
    "additionalProperties": False,
    "properties": {
        "schema_version": {"const": 1},
        "name": {"type": "string", "minLength": 1},
        "description": {"type": "string"},
        "cases": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "required": ["id", "family", "image", "question", "grader", "max_tokens"],
                "additionalProperties": False,
                "properties": {
                    "id": {"type": "string", "pattern": "^[a-z][a-z0-9-]*$"},
                    "family": {"enum": list(FAMILIES)},
                    "image": {
                        "type": "object",
                        "required": ["width", "height", "background", "elements"],
                        "additionalProperties": False,
                        "properties": {
                            "width": {"type": "integer", "minimum": 32, "maximum": 1024},
                            "height": {"type": "integer", "minimum": 32, "maximum": 1024},
                            "background": {"$ref": "#/$defs/color"},
                            "elements": {
                                "type": "array",
                                "minItems": 3,
                                "maxItems": 8,
                                "items": {"$ref": "#/$defs/element"},
                            },
                        },
                    },
                    "question": {"type": "string", "minLength": 20},
                    "grader": {
                        "type": "object",
                        "required": ["required_terms"],
                        "additionalProperties": False,
                        "properties": {
                            "required_terms": {
                                "type": "array",
                                "minItems": 1,
                                "uniqueItems": True,
                                "items": {"type": "string", "minLength": 1},
                            },
                            "forbidden_terms": {
                                "type": "array",
                                "uniqueItems": True,
                                "items": {"type": "string", "minLength": 1},
                            },
                        },
                    },
                    "max_tokens": {"type": "integer", "minimum": 1},
                },
            },
        },
    },
    "$defs": {
        "color": {
            "type": "array",
            "minItems": 3,
            "maxItems": 3,
            "items": {"type": "integer", "minimum": 0, "maximum": 255},
        },
        "element": {
            "type": "object",
            "required": ["x", "y", "w", "h", "color", "role"],
            "additionalProperties": False,
            "properties": {
                "x": {"type": "integer", "minimum": 0},
                "y": {"type": "integer", "minimum": 0},
                "w": {"type": "integer", "minimum": 1},
                "h": {"type": "integer", "minimum": 1},
                "color": {"$ref": "#/$defs/color"},
                "role": {"enum": list(ELEMENT_ROLES)},
                "label": {
                    "type": "string",
                    # Only characters the stdlib bitmap font can draw.
                    "pattern": "^[A-Za-z0-9 .,:;!?'/()+-]+$",
                },
            },
        },
    },
}


class SuiteValidationError(ValueError):
    """Raised when a computer-use suite is unreadable or does not match the schema."""


@dataclass(frozen=True)
class ImageElement:
    """One rectangle drawn on a synthetic screen."""

    x: int
    y: int
    w: int
    h: int
    color: RGB
    role: str
    label: str = ""


@dataclass(frozen=True)
class ScreenSpec:
    """A deterministic synthetic screen description."""

    width: int
    height: int
    background: RGB
    elements: tuple[ImageElement, ...]


@dataclass(frozen=True)
class ComputerUseCase:
    """One contained screen-understanding case."""

    id: str
    family: str
    image: ScreenSpec
    question: str
    required_terms: tuple[str, ...]
    forbidden_terms: tuple[str, ...]
    max_tokens: int


@dataclass(frozen=True)
class Observation:
    """What an episode exposes before an action."""

    image_base64: str
    image_mime: str
    accessible_text: str


@dataclass(frozen=True)
class Action:
    """One episode action in normalized 0-1000 image space."""

    kind: str
    target: str = ""
    coordinate: tuple[int, int] | None = None


@dataclass(frozen=True)
class StateVerification:
    """The verifier's judgement of one action."""

    passed: bool
    reason: str
    hit: str = ""


class Verifier(Protocol):
    """The verification surface an episode depends on."""

    def verify(self, action: Action) -> StateVerification:
        """Return whether `action` reached its target state."""
        raise NotImplementedError


class ScreenAdapter(Protocol):
    """The observation and verification surface of one screen."""

    def observe(self) -> Observation:
        """Return the current observation."""
        raise NotImplementedError

    def verify(self, action: Action) -> StateVerification:
        """Verify one action against the screen."""
        raise NotImplementedError


@dataclass(frozen=True)
class EpisodeStep:
    """One observation, action, and verification triple."""

    index: int
    observation: Observation
    action: Action
    verification: StateVerification


@dataclass(frozen=True)
class EpisodeResult:
    """The durable outcome of one episode."""

    case_id: str
    family: str
    outcome: Outcome
    matched: bool
    missing: bool
    reward: float
    steps: tuple[EpisodeStep, ...]
    audit: dict[str, Any]
    served_model: str = ""
    latency_seconds: float = 0.0
    usage: dict[str, Any] = field(default_factory=dict)
    error_type: str = ""
    error_detail: str = ""


@dataclass(frozen=True)
class Grade:
    """Keyword-grader output for one answer."""

    outcome: Outcome
    matched: bool
    missing: bool
    forbidden: bool
    missing_terms: tuple[str, ...]
    forbidden_terms: tuple[str, ...]


class VisionProvider(Protocol):
    """The provider surface the lane needs."""

    def describe_image(self, image_base64: str, image_mime: str, prompt: str) -> ProviderResult:
        """Describe one image with a text prompt."""
        raise NotImplementedError


def _chunk(kind: bytes, payload: bytes) -> bytes:
    checksum = zlib.crc32(kind + payload) & 0xFFFFFFFF
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", checksum)


def encode_png(width: int, height: int, pixels: bytes) -> bytes:
    """Encode 8-bit RGB pixels as a deterministic PNG.

    Args:
        width: Image width in pixels.
        height: Image height in pixels.
        pixels: Row-major RGB bytes, three bytes per pixel.

    Returns:
        The complete PNG file bytes.

    Raises:
        ValueError: If the dimensions are not positive or the buffer does not
            match them.
    """
    if width <= 0 or height <= 0:
        raise ValueError("image dimensions must be positive")
    if len(pixels) != width * height * 3:
        raise ValueError("pixel buffer does not match the image dimensions")
    stride = width * 3
    raw = b"".join(b"\x00" + pixels[row * stride : (row + 1) * stride] for row in range(height))
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        PNG_SIGNATURE
        + _chunk(b"IHDR", header)
        + _chunk(b"IDAT", zlib.compress(raw, level=9))
        + _chunk(b"IEND", b"")
    )


class _Canvas:
    def __init__(self, width: int, height: int, background: RGB) -> None:
        self.width = width
        self.height = height
        self.pixels = bytearray(bytes(background) * (width * height))

    def fill_rect(self, x: int, y: int, w: int, h: int, color: RGB) -> None:
        left = max(0, x)
        right = min(self.width, x + w)
        top = max(0, y)
        bottom = min(self.height, y + h)
        if left >= right or top >= bottom:
            return
        run = bytes(color) * (right - left)
        for row in range(top, bottom):
            start = (row * self.width + left) * 3
            self.pixels[start : start + len(run)] = run

    def set_pixel(self, x: int, y: int, color: RGB) -> None:
        if 0 <= x < self.width and 0 <= y < self.height:
            offset = (y * self.width + x) * 3
            self.pixels[offset : offset + 3] = bytes(color)


def _luminance(color: RGB) -> float:
    return 0.299 * color[0] + 0.587 * color[1] + 0.114 * color[2]


def _contrast_color(color: RGB) -> RGB:
    return (24, 24, 24) if _luminance(color) > 150 else (250, 250, 250)


def _darken(color: RGB, factor: float = 0.55) -> RGB:
    return (int(color[0] * factor), int(color[1] * factor), int(color[2] * factor))


def _text_width(text: str, scale: int) -> int:
    if not text:
        return 0
    return len(text) * (_GLYPH_WIDTH + _GLYPH_GAP) * scale - _GLYPH_GAP * scale


def _fit_scale(text: str, width: int, height: int) -> int:
    if not text:
        return 1
    by_height = (height - 8) // _GLYPH_HEIGHT
    by_width = (width - 8) // (len(text) * (_GLYPH_WIDTH + _GLYPH_GAP))
    return max(1, min(3, by_height, by_width))


def _draw_text(
    canvas: _Canvas,
    x: int,
    y: int,
    text: str,
    color: RGB,
    scale: int,
    bounds: tuple[int, int, int, int] | None = None,
) -> None:
    cursor = x
    for character in text:
        rows = _FONT.get(character.upper(), _FONT["?"])
        for row_index, row in enumerate(rows):
            for column_index, bit in enumerate(row):
                if bit != "1":
                    continue
                for dy in range(scale):
                    for dx in range(scale):
                        px = cursor + column_index * scale + dx
                        py = y + row_index * scale + dy
                        if bounds is not None and not (
                            bounds[0] <= px < bounds[0] + bounds[2]
                            and bounds[1] <= py < bounds[1] + bounds[3]
                        ):
                            continue
                        canvas.set_pixel(px, py, color)
        cursor += (_GLYPH_WIDTH + _GLYPH_GAP) * scale


def _draw_text_centered(
    canvas: _Canvas,
    x: int,
    y: int,
    w: int,
    h: int,
    text: str,
    color: RGB,
    scale: int,
) -> None:
    text_w = _text_width(text, scale)
    text_h = _GLYPH_HEIGHT * scale
    start_x = x + max(0, (w - text_w) // 2)
    start_y = y + max(0, (h - text_h) // 2)
    _draw_text(canvas, start_x, start_y, text, color, scale, bounds=(x, y, w, h))


def _draw_border(canvas: _Canvas, element: ImageElement, color: RGB) -> None:
    thickness = min(2, element.w, element.h)
    canvas.fill_rect(element.x, element.y, element.w, thickness, color)
    canvas.fill_rect(element.x, element.y + element.h - thickness, element.w, thickness, color)
    canvas.fill_rect(element.x, element.y, thickness, element.h, color)
    canvas.fill_rect(element.x + element.w - thickness, element.y, thickness, element.h, color)


def _draw_unlabelled_mark(canvas: _Canvas, element: ImageElement) -> None:
    size = max(2, min(element.w, element.h) // 4)
    left = element.x + (element.w - size) // 2
    top = element.y + (element.h - size) // 2
    canvas.fill_rect(left, top, size, size, _contrast_color(element.color))


def _render_element(canvas: _Canvas, element: ImageElement) -> None:
    if element.role in {"link", "text"}:
        if element.label:
            scale = _fit_scale(element.label, element.w, element.h)
            _draw_text_centered(
                canvas,
                element.x,
                element.y,
                element.w,
                element.h,
                element.label,
                element.color,
                scale,
            )
        return
    canvas.fill_rect(element.x, element.y, element.w, element.h, element.color)
    _draw_border(canvas, element, _darken(element.color))
    if element.label:
        inset = min(4, element.w // 2, element.h // 2)
        scale = _fit_scale(
            element.label,
            max(1, element.w - 2 * inset),
            max(1, element.h - 2 * inset),
        )
        _draw_text_centered(
            canvas,
            element.x + inset,
            element.y + inset,
            element.w - 2 * inset,
            element.h - 2 * inset,
            element.label,
            _contrast_color(element.color),
            scale,
        )
    else:
        _draw_unlabelled_mark(canvas, element)


def render_screen(spec: ScreenSpec) -> bytes:
    """Render a synthetic screen spec to deterministic PNG bytes.

    Args:
        spec: The screen specification to draw.

    Returns:
        The complete PNG file bytes.
    """
    canvas = _Canvas(spec.width, spec.height, spec.background)
    for element in spec.elements:
        _render_element(canvas, element)
    return encode_png(spec.width, spec.height, bytes(canvas.pixels))


def _hex(color: RGB) -> str:
    return f"{color[0]:02x}{color[1]:02x}{color[2]:02x}"


def describe_screen(spec: ScreenSpec) -> str:
    """Return an accessibility-style text description of a synthetic screen."""
    lines = [f"screen {spec.width}x{spec.height} background #{_hex(spec.background)}"]
    for index, element in enumerate(spec.elements):
        label = f' label="{element.label}"' if element.label else ""
        lines.append(
            f"[{index}] {element.role}{label} "
            f"rect=({element.x},{element.y},{element.w},{element.h}) "
            f"color=#{_hex(element.color)}"
        )
    return "\n".join(lines)


def load_suite(path: Path | str) -> list[ComputerUseCase]:
    """Load and validate a computer-use suite, returning its cases in file order."""
    suite_path = Path(path)
    try:
        raw = suite_path.read_text(encoding="utf-8")
    except OSError as error:
        raise SuiteValidationError(f"cannot read suite {suite_path.name}: {error}") from error
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as error:
        raise SuiteValidationError(
            f"suite {suite_path.name} is not valid JSON: {error.msg}"
        ) from error
    try:
        jsonschema.validate(instance=payload, schema=SUITE_SCHEMA)
    except jsonschema.ValidationError as error:
        raise SuiteValidationError(
            f"suite {suite_path.name} failed schema validation at {error.json_path}: "
            f"{error.message}"
        ) from error
    cases = [
        ComputerUseCase(
            id=entry["id"],
            family=entry["family"],
            image=ScreenSpec(
                width=entry["image"]["width"],
                height=entry["image"]["height"],
                background=tuple(entry["image"]["background"]),
                elements=tuple(
                    ImageElement(
                        x=element["x"],
                        y=element["y"],
                        w=element["w"],
                        h=element["h"],
                        color=tuple(element["color"]),
                        role=element["role"],
                        label=element.get("label", ""),
                    )
                    for element in entry["image"]["elements"]
                ),
            ),
            question=entry["question"],
            required_terms=tuple(entry["grader"]["required_terms"]),
            forbidden_terms=tuple(entry["grader"].get("forbidden_terms", [])),
            max_tokens=entry["max_tokens"],
        )
        for entry in payload["cases"]
    ]
    identifiers = [case.id for case in cases]
    duplicates = sorted(
        {identifier for identifier in identifiers if identifiers.count(identifier) > 1}
    )
    if duplicates:
        raise SuiteValidationError(
            f"suite {suite_path.name} contains duplicate case ids: {', '.join(duplicates)}"
        )
    for case in cases:
        _validate_case_geometry(case)
    return cases


def _validate_case_geometry(case: ComputerUseCase) -> None:
    image = case.image
    for element in image.elements:
        if element.x + element.w > image.width or element.y + element.h > image.height:
            name = element.label or element.role
            raise SuiteValidationError(
                f"case {case.id} element {name!r} falls outside the "
                f"{image.width}x{image.height} canvas"
            )
    labels = [element.label.lower() for element in image.elements if element.label]
    duplicate_labels = sorted({label for label in labels if labels.count(label) > 1})
    if duplicate_labels:
        raise SuiteValidationError(
            f"case {case.id} contains duplicate element labels: {', '.join(duplicate_labels)}"
        )


def _normalize(text: str) -> str:
    return " ".join(text.lower().replace("\u2019", "'").split())


def grade_response(case: ComputerUseCase, text: str) -> Grade:
    """Grade one answer with the case's required and forbidden terms.

    Any missing required term or any present forbidden term produces a model
    outcome. Terms are matched case-insensitively against the whole answer.
    """
    missing_terms = find_missing(text, case.required_terms)
    forbidden_terms = find_forbidden(text, case.forbidden_terms)
    failed = bool(missing_terms) or bool(forbidden_terms)
    return Grade(
        outcome=Outcome.MODEL if failed else Outcome.PASS,
        matched=not missing_terms,
        missing=bool(missing_terms),
        forbidden=bool(forbidden_terms),
        missing_terms=missing_terms,
        forbidden_terms=forbidden_terms,
    )


class SyntheticScreenAdapter:
    """Renders one synthetic screen and verifies clicks against its spec."""

    def __init__(self, case: ComputerUseCase) -> None:
        self.case = case
        self.image_bytes = render_screen(case.image)

    def observe(self) -> Observation:
        return Observation(
            image_base64=base64.b64encode(self.image_bytes).decode("ascii"),
            image_mime=IMAGE_MIME,
            accessible_text=describe_screen(self.case.image),
        )

    def pixel_for(self, coordinate: tuple[int, int]) -> tuple[int, int]:
        """Map a normalized 0-1000 coordinate onto image pixels."""
        x, y = coordinate
        if not 0 <= x <= 1000 or not 0 <= y <= 1000:
            raise ValueError("coordinates use normalized 0-1000 image space")
        return (
            min(self.case.image.width - 1, x * self.case.image.width // 1000),
            min(self.case.image.height - 1, y * self.case.image.height // 1000),
        )

    def element_at(self, coordinate: tuple[int, int]) -> ImageElement | None:
        """Return the topmost interactive element under a normalized coordinate."""
        px, py = self.pixel_for(coordinate)
        for element in reversed(self.case.image.elements):
            if element.role in NON_INTERACTIVE_ROLES:
                continue
            if element.x <= px < element.x + element.w and element.y <= py < element.y + element.h:
                return element
        return None

    def action_for_label(self, label: str) -> Action:
        """Return a centered click action for a labelled element."""
        wanted = label.strip().lower()
        for element in self.case.image.elements:
            if element.label and element.label.lower() == wanted:
                center_x = element.x + element.w // 2
                center_y = element.y + element.h // 2
                return Action(
                    kind="click",
                    target=element.label,
                    coordinate=(
                        min(1000, center_x * 1000 // self.case.image.width),
                        min(1000, center_y * 1000 // self.case.image.height),
                    ),
                )
        raise KeyError(f"case {self.case.id} has no element labelled {label!r}")

    def verify(self, action: Action) -> StateVerification:
        if action.kind != "click":
            return StateVerification(
                passed=False,
                reason=f"unsupported action kind {action.kind!r}",
            )
        if action.coordinate is None:
            return StateVerification(passed=False, reason="click action carries no coordinate")
        try:
            hit = self.element_at(action.coordinate)
        except ValueError as error:
            return StateVerification(passed=False, reason=str(error))
        if hit is None:
            return StateVerification(
                passed=False,
                reason="no interactive element at the click coordinate",
            )
        hit_name = hit.label or hit.role
        target = action.target.strip().lower()
        if target and target not in {hit.label.lower(), hit.role.lower()}:
            return StateVerification(
                passed=False,
                reason=f"click hit {hit_name!r}, not {action.target!r}",
                hit=hit_name,
            )
        return StateVerification(passed=True, reason=f"click hit {hit_name!r}", hit=hit_name)


@dataclass
class Episode:
    """One computer-use episode mirroring the omni-use contract."""

    case: ComputerUseCase
    adapter: ScreenAdapter
    steps: list[EpisodeStep] = field(default_factory=list)

    def observe(self) -> Observation:
        """Return the current observation."""
        return self.adapter.observe()

    def step(self, action: Action) -> EpisodeStep:
        """Submit one action and record its verification."""
        record = EpisodeStep(
            index=len(self.steps),
            observation=self.observe(),
            action=action,
            verification=self.adapter.verify(action),
        )
        self.steps.append(record)
        return record

    def all_steps_verified(self) -> bool:
        """Return whether at least one action ran and every action verified."""
        return bool(self.steps) and all(step.verification.passed for step in self.steps)

    def result(
        self,
        *,
        outcome: Outcome,
        matched: bool,
        missing: bool,
        served_model: str = "",
        latency_seconds: float = 0.0,
        usage: dict[str, Any] | None = None,
        error_type: str = "",
        error_detail: str = "",
    ) -> EpisodeResult:
        """Close the episode into a durable result."""
        if self.steps:
            reward = 1.0 if self.all_steps_verified() and outcome is Outcome.PASS else 0.0
        else:
            reward = 1.0 if outcome is Outcome.PASS else 0.0
        return EpisodeResult(
            case_id=self.case.id,
            family=self.case.family,
            outcome=outcome,
            matched=matched,
            missing=missing,
            reward=reward,
            steps=tuple(self.steps),
            audit={
                "screen_width": self.case.image.width,
                "screen_height": self.case.image.height,
                "element_count": len(self.case.image.elements),
                "step_count": len(self.steps),
                "hits": [step.verification.hit for step in self.steps if step.verification.hit],
            },
            served_model=served_model,
            latency_seconds=latency_seconds,
            usage=dict(usage or {}),
            error_type=error_type,
            error_detail=error_detail,
        )


def _failed_result(
    case: ComputerUseCase,
    outcome: Outcome,
    started: float,
    error: Exception | None = None,
) -> EpisodeResult:
    episode = Episode(case=case, adapter=SyntheticScreenAdapter(case))
    return episode.result(
        outcome=outcome,
        matched=False,
        missing=False,
        latency_seconds=round(time.perf_counter() - started, 3),
        error_type=type(error).__name__ if error else "",
        error_detail=str(error)[:200] if error else "",
    )


def execute_case(case: ComputerUseCase, provider: VisionProvider) -> EpisodeResult:
    """Render one case, ask the vision model, and grade its answer."""
    episode = Episode(case=case, adapter=SyntheticScreenAdapter(case))
    observation = episode.observe()
    started = time.perf_counter()
    try:
        result = provider.describe_image(
            observation.image_base64,
            observation.image_mime,
            case.question,
        )
    except ProviderError as error:
        return _failed_result(case, Outcome.PROVIDER, started, error)
    except Exception:  # keep one broken case from aborting a paid batch
        return _failed_result(case, Outcome.HARNESS, started)
    latency = round(time.perf_counter() - started, 3)
    expected = expected_served_model(str(getattr(provider, "model", "")))
    if expected and result.served_model.strip().lower() != expected.lower():
        return episode.result(
            outcome=Outcome.SKIPPED,
            matched=False,
            missing=False,
            served_model=result.served_model,
            latency_seconds=latency,
            usage=result.usage,
            error_type="RouteSubstitution",
            error_detail=f"expected {expected}",
        )
    grade = grade_response(case, result.text)
    return episode.result(
        outcome=grade.outcome,
        matched=grade.matched,
        missing=grade.missing,
        served_model=result.served_model,
        latency_seconds=latency,
        usage=result.usage,
    )


def run_cases(
    cases: Sequence[ComputerUseCase],
    provider: VisionProvider,
    pace_seconds: float = 0.0,
) -> list[EpisodeResult]:
    """Run every case against one vision provider, optionally pacing cases."""
    results: list[EpisodeResult] = []
    for index, case in enumerate(cases):
        if index and pace_seconds > 0.0:
            time.sleep(pace_seconds)
        result = execute_case(case, provider)
        results.append(result)
        if result.error_type == "ProviderQuotaExhausted":
            break
    return results


def _served_models(results: Sequence[EpisodeResult]) -> list[str]:
    return sorted({result.served_model for result in results if result.served_model})


def _route_evidence(model: str, results: Sequence[EpisodeResult]) -> dict[str, Any]:
    expected = model.rsplit(",", 1)[-1].strip()
    observed = _served_models(results)
    matches = bool(observed) and all(served.lower() == expected.lower() for served in observed)
    return {
        "expected_served_model": expected,
        "observed_served_models": observed,
        "match": matches,
    }


def _run_completed(summary: dict[str, Any], route: dict[str, Any]) -> bool:
    return (
        summary["provider_failures"] == 0
        and summary["harness_failures"] == 0
        and summary["skipped"] == 0
        and bool(route["match"])
    )


def _case_records(results: Sequence[EpisodeResult]) -> list[dict[str, Any]]:
    return [
        {
            "case_id": result.case_id,
            "family": result.family,
            "outcome": result.outcome.value,
            "matched": result.matched,
            "missing": result.missing,
            "served_model": result.served_model,
            "latency_seconds": result.latency_seconds,
            "usage": result.usage,
        }
        for result in results
    ]


def _suite_digest(suite_path: Path) -> str:
    return hashlib.sha256(suite_path.read_bytes()).hexdigest()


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


def _command_label(suite: Path, model: str, max_cases: int | None) -> str:
    parts = ["you-bench computer-use run", "--suite", suite.name, "--model", model]
    if max_cases is not None:
        parts.extend(["--max-cases", str(max_cases)])
    return " ".join(parts)


def _check_entry(
    command: str,
    output: Path,
    elapsed_seconds: float,
    passed: bool,
) -> dict[str, Any]:
    return {
        "command": command,
        "exit_code": 0 if passed else 1,
        "elapsed_seconds": round(elapsed_seconds, 3),
        "log": _display_path(output),
    }


def _build_run_receipt(
    *,
    suite_path: Path,
    cases: Sequence[ComputerUseCase],
    model: str,
    results: Sequence[EpisodeResult],
    output: Path,
    elapsed_seconds: float,
    command: str,
    max_cases: int | None,
    provider_kind: str = "openai",
) -> dict[str, Any]:
    summary = summarize(results)
    route = _route_evidence(model, results)
    passed = _run_completed(summary, route)
    quota = next(
        (
            {
                "exhausted": True,
                "case_id": result.case_id,
                "detail": result.error_detail,
            }
            for result in results
            if result.error_type == "ProviderQuotaExhausted"
        ),
        None,
    )
    digest = _suite_digest(suite_path)
    revision, dirty = _git_state()
    non_claims = list(NON_CLAIMS)
    if provider_kind in HARNESS_PROVIDER_KINDS:
        non_claims.extend(HARNESS_NON_CLAIMS)
    receipt = Receipt(
        platform=platform.platform(),
        source_revision=revision,
        dirty=dirty,
        lane="computer-use",
        models=[model],
        suite_digests={suite_path.name: digest},
        checks=[_check_entry(command, output, elapsed_seconds, passed)],
        scope=(
            f"Measures keyword-grader outcomes for {model} on {len(cases)} synthetic "
            "screen-understanding cases rendered from deterministic specs; it does not "
            "establish general computer-use capability and does not exercise a VM desktop."
        ),
        non_claims=non_claims,
        passed=passed,
    )
    payload = receipt.to_dict()
    payload.update(
        {
            "mode": "run",
            "provider_kind": provider_kind,
            "suite": {
                "file": suite_path.name,
                "digest": digest,
                "case_count": len(cases),
                "max_cases": max_cases,
            },
            "requested_model": model,
            "served_models": route["observed_served_models"],
            "route_evidence": route,
            "route_quota": quota,
            "summary": summary,
            "cases": _case_records(results),
        }
    )
    return payload


def _load_cases(suite: Path) -> list[ComputerUseCase]:
    try:
        return load_suite(suite)
    except SuiteValidationError as error:
        typer.echo(f"error: {error}", err=True)
        raise typer.Exit(code=2) from error


def _limited_cases(
    cases: list[ComputerUseCase],
    max_cases: int | None,
) -> list[ComputerUseCase]:
    if max_cases is None:
        return cases
    if max_cases < 1:
        typer.echo("error: --max-cases must be at least 1", err=True)
        raise typer.Exit(code=2)
    return cases[:max_cases]


def _api_key(api_key_env: str | None) -> str | None:
    if api_key_env is None:
        return None
    value = os.environ.get(api_key_env)
    if not value:
        typer.echo(f"error: environment variable {api_key_env} is not set", err=True)
        raise typer.Exit(code=2)
    return value


def _claude_cli_model(model: str) -> str:
    """Return the Claude Code route alias for a served model name."""
    lowered = model.lower()
    for alias in ("opus", "sonnet", "haiku"):
        if alias in lowered:
            return alias
    return "opus"


def _make_provider(
    kind: str,
    model: str,
    base_url: str | None,
    api_key: str | None,
    max_retries: int,
) -> Any:
    """Build the provider for one arm of a run.

    Args:
        kind: The provider kind, one of `PROVIDER_KINDS`.
        model: The requested model route for the arm.
        base_url: The OpenAI-compatible base URL, used by the `openai` kind.
        api_key: The API key, used by the `openai` kind.
        max_retries: Retries per request for the `openai` kind.

    Returns:
        A provider that satisfies the lane's vision provider surface.
    """
    if kind == "agy":
        return AgyCliProvider(model=model)
    if kind == "claude-code":
        return ClaudeCodeProvider(model=model, cli_model=_claude_cli_model(model))
    if kind != "openai":
        typer.echo(f"error: unknown provider kind {kind!r}", err=True)
        raise typer.Exit(code=2)
    if not base_url:
        typer.echo("error: --base-url is required for the openai provider kind", err=True)
        raise typer.Exit(code=2)
    return OpenAICompatProvider(
        base_url=base_url, model=model, api_key=api_key, max_retries=max_retries
    )


def _write(output: Path, payload: dict[str, Any]) -> None:
    validate_receipt(payload)
    write_receipt(output, payload)


def _echo_run(payload: dict[str, Any], output: Path, model: str) -> None:
    summary = payload["summary"]
    served = ", ".join(payload["served_models"]) or "none"
    typer.echo(f"receipt: {_display_path(output)}")
    typer.echo(
        f"{model}: {summary['counts']['pass']}/{summary['scored']} scored cases passed; "
        f"served={served}; provider_failures={summary['provider_failures']}; "
        f"harness_failures={summary['harness_failures']}"
    )
    quota = payload.get("route_quota")
    if quota:
        typer.echo(f"route quota exhausted: {quota['detail']}")


_MIME_BY_SUFFIX = {
    ".gif": "image/gif",
    ".jpeg": "image/jpeg",
    ".jpg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}

app = typer.Typer(
    name="computer-use",
    no_args_is_help=True,
    help="Screen-understanding episodes on contained synthetic screens.",
)


@app.command()
def render(
    case_id: Annotated[str, typer.Option("--case-id", help="Case id to render.")],
    suite: Annotated[
        Path,
        typer.Option("--suite", help="Computer-use suite JSON file."),
    ] = DEFAULT_SUITE,
    output: Annotated[
        Path | None,
        typer.Option(
            "--output",
            help="PNG destination; defaults under build/renders/computer-use/.",
        ),
    ] = None,
) -> None:
    """Render one synthetic screen to a PNG for inspection."""
    cases = _load_cases(suite)
    case = next((candidate for candidate in cases if candidate.id == case_id), None)
    if case is None:
        typer.echo(f"error: suite {suite.name} has no case {case_id!r}", err=True)
        raise typer.Exit(code=2)
    destination = output or Path("build") / "renders" / "computer-use" / f"{case_id}.png"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(render_screen(case.image))
    typer.echo(
        f"rendered: {_display_path(destination)} "
        f"({case.image.width}x{case.image.height}, {len(case.image.elements)} elements)"
    )


@app.command()
def run(
    base_url: Annotated[
        str,
        typer.Option("--base-url", help="OpenAI-compatible base URL for the live route."),
    ] = "",
    provider: Annotated[
        str,
        typer.Option("--provider", help="Provider kind: openai, agy, or claude-code."),
    ] = "openai",
    suite: Annotated[
        Path,
        typer.Option("--suite", help="Computer-use suite JSON file."),
    ] = DEFAULT_SUITE,
    model: Annotated[
        str,
        typer.Option("--model", help="Requested model route."),
    ] = ROUTE_GLM54,
    api_key_env: Annotated[
        str | None,
        typer.Option(
            "--api-key-env",
            help="Environment variable holding the API key; omit for keyless local routes.",
        ),
    ] = None,
    output: Annotated[
        Path,
        typer.Option("--output", help="Receipt destination."),
    ] = DEFAULT_RUN_OUTPUT,
    max_cases: Annotated[
        int | None,
        typer.Option("--max-cases", help="Run only the first N cases."),
    ] = None,
    max_retries: Annotated[
        int,
        typer.Option("--max-retries", help="Retries per request on 429/5xx and timeouts."),
    ] = 2,
    pace_seconds: Annotated[
        float,
        typer.Option("--pace-seconds", help="Delay between cases to respect route limits."),
    ] = 0.0,
) -> None:
    """Run one vision model over a computer-use suite and write a receipt."""
    cases = _limited_cases(_load_cases(suite), max_cases)
    api_key = _api_key(api_key_env)
    model_provider = _make_provider(provider, model, base_url or None, api_key, max_retries)
    started = time.perf_counter()
    results = run_cases(cases, model_provider, pace_seconds=pace_seconds)
    elapsed = time.perf_counter() - started
    payload = _build_run_receipt(
        suite_path=suite,
        cases=cases,
        model=model,
        results=results,
        output=output,
        elapsed_seconds=elapsed,
        command=_command_label(suite, model, max_cases),
        max_cases=max_cases,
        provider_kind=provider,
    )
    _write(output, payload)
    _echo_run(payload, output, model)
    if not payload["passed"]:
        raise typer.Exit(code=1)


@app.command()
def probe(
    image: Annotated[
        Path,
        typer.Option("--image", help="Image file to describe."),
    ],
    question: Annotated[
        str,
        typer.Option("--question", help="Question to ask about the image."),
    ],
    model: Annotated[
        str,
        typer.Option("--model", help="Requested model route."),
    ] = ROUTE_GLM54,
    provider: Annotated[
        str,
        typer.Option("--provider", help="Provider kind: openai, agy, or claude-code."),
    ] = "openai",
    base_url: Annotated[
        str,
        typer.Option("--base-url", help="OpenAI-compatible base URL for the live route."),
    ] = "",
) -> None:
    """Send one arbitrary image through describe_image as a vision sanity check."""
    try:
        data = image.read_bytes()
    except OSError as error:
        typer.echo(f"error: cannot read image {image.name}: {error}", err=True)
        raise typer.Exit(code=2) from error
    mime = _MIME_BY_SUFFIX.get(image.suffix.lower(), "application/octet-stream")
    model_provider = _make_provider(provider, model, base_url or None, None, 0)
    started = time.perf_counter()
    try:
        result = model_provider.describe_image(
            base64.b64encode(data).decode("ascii"),
            mime,
            question,
        )
    except ProviderError as error:
        typer.echo(f"error: {error}", err=True)
        raise typer.Exit(code=1) from error
    latency = time.perf_counter() - started
    typer.echo(f"requested_model: {model}")
    typer.echo(f"served_model: {result.served_model}")
    typer.echo(f"latency_seconds: {latency:.3f}")
    typer.echo(f"usage: {json.dumps(result.usage, sort_keys=True)}")
    typer.echo("response:")
    typer.echo(result.text)
