"""Pure Python colour-correction parameter contract and read states.

This module has no Maya or Qt dependencies.  It defines the common parameter
names, canonical value validation, neutral comparison, read-state vocabulary,
precision classification and the structured issue record shared by the CC
mapping and conversion layers.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from enum import Enum

from .cc_algorithms import POWER_CONTRAST_ENCODINGS

PARAM_GAIN = "gain"
PARAM_OFFSET = "offset"
PARAM_GAMMA = "gamma"
PARAM_CONTRAST = "contrast"
PARAM_CONTRAST_PIVOT = "contrast_pivot"
PARAM_SATURATION = "saturation"
PARAM_HUE = "hue"

COMMON_PARAMETERS = (
    PARAM_GAIN,
    PARAM_OFFSET,
    PARAM_GAMMA,
    PARAM_CONTRAST,
    PARAM_CONTRAST_PIVOT,
    PARAM_SATURATION,
    PARAM_HUE,
)
RGB_PARAMETERS = frozenset({PARAM_GAIN, PARAM_OFFSET})
ALGORITHM_PARAMETERS = frozenset({
    PARAM_CONTRAST,
    PARAM_SATURATION,
    PARAM_HUE,
})
UNKNOWN_ALGORITHM = "unknown"
_POWER_CURVE_ENCODINGS = POWER_CONTRAST_ENCODINGS

#: Comparison tolerance for values that round-trip through Maya float32
#: attributes.  ``math.isclose`` applies it relative to the larger magnitude
#: and as an absolute floor around zero.
FLOAT32_TOLERANCE = 1e-6
#: Tiny tolerance used only to avoid rejecting a computed boundary value due to
#: binary floating point representation noise.  It is far smaller than float32
#: quantisation and never silently clips a materially out-of-range value.
RANGE_TOLERANCE = 1e-9


class CCValueError(ValueError):
    """Invalid or unrepresentable colour-correction value."""

    def __init__(self, message, reason_code="invalid_value", attempted=None):
        super().__init__(message)
        self.reason_code = reason_code
        self.attempted = attempted


class CCDecodeError(CCValueError):
    """A raw Maya attribute value cannot be decoded."""


class CCEncodeError(CCValueError):
    """A common parameter value cannot be encoded for a target mapping."""


class CCConfigurationError(ValueError):
    """The loaded colour-correction config violates the runtime contract."""


class CCModeError(RuntimeError):
    """The selected CC mode could not be established safely."""


class ObservationState(str, Enum):
    OK = "ok"
    MISSING = "missing"
    READ_FAILED = "read_failed"
    DRIVEN = "driven"


class ReadState(str, Enum):
    OK_NEUTRAL = "ok_neutral"
    OK_NON_NEUTRAL = "ok_non_neutral"
    MISSING = "missing"
    READ_FAILED = "read_failed"
    DRIVEN = "driven"


class PrecisionClass(str, Enum):
    EXACT = "exact"
    APPROXIMATE = "approximate"
    UNSUPPORTED = "unsupported"


@dataclass(frozen=True)
class SwitchReading:
    attribute: str
    state: object = ObservationState.OK
    value: object = None
    detail: str = ""


@dataclass(frozen=True)
class RawObservation:
    attribute: str
    state: object = ObservationState.OK
    raw: object = None
    reason_code: str = ""
    detail: str = ""


@dataclass(frozen=True)
class ParameterObservation:
    mapping: object
    state: ReadState
    raw: object = None
    value: object = None
    reason_code: str = ""
    detail: str = ""


@dataclass(frozen=True)
class CommonParameterValue:
    name: str
    value: object
    algorithm: object = None
    source_attribute: str = ""
    source_raw: object = None


@dataclass(frozen=True)
class CCIssue:
    source_node: str
    parameter: str
    reason_code: str
    detail: str = ""
    raw: object = None
    attempted: object = None
    target_renderer: str = ""
    attribute: str = ""
    critical: bool = False

    def key(self):
        return (self.source_node, self.target_renderer, self.parameter,
                self.reason_code)

    def with_target(self, target_renderer):
        if self.target_renderer == target_renderer:
            return self
        return replace(self, target_renderer=target_renderer)

    @property
    def message(self):
        location = f"CC {self.source_node}"
        if self.attribute:
            location += f".{self.attribute}"
        target = f" -> {self.target_renderer}" if self.target_renderer else ""
        detail = self.detail or self.reason_code
        return (
            f"{location}{target}: parameter '{self.parameter}' "
            f"reason={self.reason_code}: {detail} "
            f"(raw={self.raw!r}, attempted={self.attempted!r})"
        )

    def __str__(self):
        return self.message


def state_value(state):
    return state.value if isinstance(state, Enum) else state


def unwrap_raw(raw):
    """Unwrap Maya's single-element outer list around vector values."""
    value = raw
    while (isinstance(value, (list, tuple)) and len(value) == 1
           and isinstance(value[0], (list, tuple))):
        value = value[0]
    return value


def _finite_number(value, label, error_cls=CCValueError):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise error_cls(
            f"{label}: expected a finite number, got {value!r}",
            "invalid_type",
        )
    number = float(value)
    if not math.isfinite(number):
        raise error_cls(
            f"{label}: expected a finite number, got {value!r}",
            "non_finite",
        )
    return number


def raw_scalar(raw, label="value"):
    value = unwrap_raw(raw)
    if isinstance(value, (list, tuple)):
        if len(value) == 1:
            value = value[0]
        else:
            raise CCDecodeError(
                f"{label}: expected a scalar value, got {raw!r}",
                "invalid_shape",
            )
    return _finite_number(value, label, CCDecodeError)


def raw_rgb(raw, label="value"):
    value = unwrap_raw(raw)
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise CCDecodeError(
            f"{label}: expected three RGB components, got {raw!r}",
            "invalid_shape",
        )
    return tuple(
        _finite_number(component, f"{label}[{index}]", CCDecodeError)
        for index, component in enumerate(value)
    )


def normalize_common_value(parameter, value, spec=None):
    """Return the canonical common value (RGB tuple or float) or raise."""
    param_type = getattr(spec, "type", None)
    if param_type is None:
        param_type = "rgb" if parameter in RGB_PARAMETERS else "float"

    value = unwrap_raw(value)
    if param_type == "rgb":
        if isinstance(value, (list, tuple)):
            if len(value) != 3:
                raise CCValueError(
                    f"{parameter}: expected three RGB components, got {value!r}",
                    "invalid_shape",
                )
            normalized = tuple(
                _finite_number(component, f"{parameter}[{index}]")
                for index, component in enumerate(value)
            )
        else:
            scalar = _finite_number(value, parameter)
            normalized = (scalar, scalar, scalar)
    else:
        if isinstance(value, (list, tuple)):
            if len(value) != 1:
                raise CCValueError(
                    f"{parameter}: expected a scalar value, got {value!r}",
                    "invalid_shape",
                )
            value = value[0]
        normalized = _finite_number(value, parameter)

    if parameter == PARAM_GAMMA or getattr(spec, "name", None) == PARAM_GAMMA:
        if normalized <= 0.0:
            raise CCValueError(
                f"gamma must be greater than 0, got {normalized!r}",
                "gamma_non_positive",
            )
    return normalized


def values_close(actual, expected, tolerance=FLOAT32_TOLERANCE):
    """Compare scalars/vectors ignoring float32 quantisation noise."""
    actual = unwrap_raw(actual)
    expected = unwrap_raw(expected)
    if isinstance(actual, bool) or isinstance(expected, bool):
        return bool(actual) == bool(expected)
    if isinstance(actual, (int, float)) and isinstance(expected, (int, float)):
        if not (math.isfinite(float(actual)) and math.isfinite(float(expected))):
            return False
        return math.isclose(
            float(actual), float(expected),
            rel_tol=tolerance, abs_tol=tolerance,
        )
    if isinstance(actual, (list, tuple)) and isinstance(expected, (list, tuple)):
        return (len(actual) == len(expected)
                and all(values_close(a, b, tolerance)
                        for a, b in zip(actual, expected)))
    return actual == expected


def is_neutral(value, spec):
    neutral = getattr(spec, "neutral", None)
    if neutral is None:
        return False
    return values_close(value, neutral)


def classify_mapping_precision(mapping):
    """Classify one declared mapping for the first-version write policy."""
    algorithm = getattr(mapping, "algorithm", None)
    encoding = getattr(mapping, "encoding", None)
    if algorithm == "power":
        # The legacy generic power mapping stays approximate/detection-only.
        # Dedicated normalized power-curve encodings are writable when the
        # mapping itself is marked writable.
        if (encoding in _POWER_CURVE_ENCODINGS
                and getattr(mapping, "writable", True)):
            return PrecisionClass.EXACT
        return PrecisionClass.APPROXIMATE
    if (not getattr(mapping, "writable", True)
            or algorithm == UNKNOWN_ALGORITHM):
        return PrecisionClass.UNSUPPORTED
    return PrecisionClass.EXACT


def mapping_unavailable_reason(mapping):
    """Return ``(reason_code, detail)`` when a mapping may not be written."""
    precision = classify_mapping_precision(mapping)
    if precision == PrecisionClass.EXACT:
        return None
    if precision == PrecisionClass.APPROXIMATE:
        return (
            "approximate_rule",
            f"algorithm '{getattr(mapping, 'algorithm', None)}' is approximate "
            "and is not written in this version",
        )
    if getattr(mapping, "algorithm", None) == UNKNOWN_ALGORITHM:
        return (
            "unsupported_algorithm",
            "algorithm 'unknown' is detection/report-only",
        )
    return (
        "not_writable",
        "mapping is declared for detection/reporting only (writable=false)",
    )


def make_issue(source_node, parameter, reason_code, *, detail="", raw=None,
               attempted=None, target_renderer="", attribute="",
               critical=False):
    return CCIssue(
        source_node=source_node,
        parameter=parameter,
        reason_code=reason_code,
        detail=detail,
        raw=raw,
        attempted=attempted,
        target_renderer=target_renderer,
        attribute=attribute,
        critical=critical,
    )
