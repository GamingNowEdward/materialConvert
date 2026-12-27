"""Pure colour-correction algorithm and encoding semantics.

This module contains no Maya, Qt, renderer or node/attribute names.  It is
shared by the pure mapping layer and the encoding registry.
"""

from __future__ import annotations

import math

#: Natural-log based contrast curve constant used by the power contrast
#: representation.  The raw contrast parameter is clamped to [-1, 1] and the
#: resulting power is ``ln(1 - C) / F_LOG_HALF`` where ``C = raw * 0.5 + 0.5``.
F_LOG_HALF = -0.30102999566

UNIFORM_RGB_ENCODINGS = frozenset({"uniform_rgb", "uniform_rgb_float"})
POWER_CONTRAST_ENCODINGS = frozenset({
    "power_contrast_rgb",
    "power_contrast_float",
})
HSV_COMPONENT_ENCODINGS = frozenset({
    "hsv_hue_turns",
    "hsv_saturation",
})
#: Encoding metadata for vector attributes that carry independent common
#: parameters in separate components.  Each entry maps the encoding to
#: ``(component_index, neutral_vector)``.
VECTOR_COMPONENT_ENCODINGS = {
    "hsv_hue_turns": (0, (0.0, 1.0, 1.0)),
    "hsv_saturation": (1, (0.0, 1.0, 1.0)),
}
#: Derived encodings that link additional native attributes to one common
#: parameter.  These may be validated on source decoding and emitted on target
#: encoding.
LINKED_DERIVED_ENCODINGS = frozenset({"shift_rgb", "parameter_copy"})


class ContrastCurveError(ValueError):
    """A contrast value is outside the representable power-curve range."""


def power_contrast_to_scale(raw_contrast):
    """Convert a raw signed contrast value to the normalized curve scale.

    The neutral raw value 0 is an explicit identity branch.  The normalized
    scale is the reciprocal power exponent, with neutral value 1.0.
    """
    try:
        raw = float(raw_contrast)
    except (TypeError, ValueError) as exc:
        raise ContrastCurveError("contrast must be a finite number") from exc
    if not math.isfinite(raw):
        raise ContrastCurveError("contrast must be a finite number")
    if raw == 0.0:
        return 1.0
    clamped = min(max(raw, -1.0), 1.0)
    c = min(clamped * 0.5 + 0.5, 0.999)
    if c <= 0.0:
        raise ContrastCurveError("contrast power must be positive")
    log_one_minus_c = math.log(1.0 - c)
    power = log_one_minus_c / F_LOG_HALF
    if not math.isfinite(power) or power <= 0.0:
        raise ContrastCurveError("contrast power must be positive")
    return 1.0 / power


def scale_to_power_contrast(scale):
    """Convert a normalized curve scale (neutral 1.0) to raw contrast."""
    try:
        value = float(scale)
    except (TypeError, ValueError) as exc:
        raise ContrastCurveError("contrast must be a finite number") from exc
    if not math.isfinite(value) or value <= 0.0:
        raise ContrastCurveError("contrast must be positive")
    power = 1.0 / value
    try:
        c = 1.0 - math.exp(power * F_LOG_HALF)
    except OverflowError as exc:
        raise ContrastCurveError("contrast exponent overflow") from exc
    raw = 2.0 * c - 1.0
    if not math.isfinite(raw) or raw <= -1.0:
        raise ContrastCurveError("contrast produced a non-positive power")
    return raw


def hsv_vector_components(raw_rgb, error_cls, label):
    """Return an HSV vector as a 3-tuple, validating finite components."""
    if not isinstance(raw_rgb, (list, tuple)) or len(raw_rgb) != 3:
        raise error_cls(
            f"{label}: expected three vector components, got {raw_rgb!r}",
            "invalid_shape",
        )
    values = []
    for index, component in enumerate(raw_rgb):
        if isinstance(component, bool) or not isinstance(component, (int, float)):
            raise error_cls(
                f"{label}[{index}]: expected a finite number, got {component!r}",
                "invalid_type",
            )
        value = float(component)
        if not math.isfinite(value):
            raise error_cls(
                f"{label}[{index}]: expected a finite number, got {component!r}",
                "non_finite",
            )
        values.append(value)
    return tuple(values)


def require_hsv_value_neutral(raw_rgb, error_cls, label, tolerance):
    """Require the HSV value multiplier component to remain neutral 1.0."""
    value = raw_rgb[2]
    if abs(value - 1.0) > tolerance:
        raise error_cls(
            f"{label}: HSV value component {value!r} is not mapped "
            "(expected neutral 1.0)",
            "out_of_scope",
        )
    return raw_rgb
