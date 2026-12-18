"""Pure Python colour-correction decoding, encoding and mode planning.

All renderer differences come from ``config/colorCorrection`` data: this module
contains no renderer names, node types or renderer-specific attribute names.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .cc_parameters import (
    ALGORITHM_PARAMETERS,
    CCDecodeError,
    CCEncodeError,
    CCConfigurationError,
    CCModeError,
    CCValueError,
    CommonParameterValue,
    FLOAT32_TOLERANCE,
    PARAM_CONTRAST,
    PARAM_CONTRAST_PIVOT,
    PARAM_GAMMA,
    PARAM_GAIN,
    ParameterObservation,
    PrecisionClass,
    RANGE_TOLERANCE,
    RawObservation,
    ReadState,
    SwitchReading,
    UNKNOWN_ALGORITHM,
    classify_mapping_precision,
    is_neutral,
    make_issue,
    mapping_unavailable_reason,
    normalize_common_value,
    raw_rgb,
    raw_scalar,
    state_value,
    unwrap_raw,
    values_close,
)


@dataclass(frozen=True)
class SourceAnalysis:
    mode: object = None
    parameters: dict = field(default_factory=dict)
    issues: tuple = ()
    omitted_neutral: tuple = ()
    unavailable_parameters: frozenset = field(default_factory=frozenset)


@dataclass(frozen=True)
class TargetOperation:
    parameter: str
    mapping: object
    raw: object
    is_reset: bool = False


@dataclass(frozen=True)
class TargetPlan:
    mode: object
    operations: tuple = ()
    issues: tuple = ()
    supported_parameters: tuple = ()


@dataclass(frozen=True)
class _ParameterSelection:
    mapping: object
    raw: object
    resets: tuple = ()
    derived: tuple = ()


@dataclass(frozen=True)
class _ModeEvaluation:
    mode: object
    selections: dict
    supported: frozenset
    required: frozenset
    issues: tuple

    @property
    def full(self):
        return self.required <= self.supported


def _period_center(mapping):
    period = mapping.period
    if period is None:
        raise CCConfigurationError(
            f"{mapping.parameter}.{mapping.attribute}: hue_degrees requires period")
    period = float(period)
    if not math.isfinite(period) or period <= 0.0:
        raise CCConfigurationError(
            f"{mapping.parameter}.{mapping.attribute}: period must be finite and > 0")
    center = 0.0 if mapping.center is None else float(mapping.center)
    if not math.isfinite(center):
        raise CCConfigurationError(
            f"{mapping.parameter}.{mapping.attribute}: center must be finite")
    return period, center


def _check_range(raw, mapping, error_cls=CCEncodeError):
    if isinstance(raw, (list, tuple)):
        for component in raw:
            _check_range(component, mapping, error_cls)
        return
    value = float(raw)
    if not math.isfinite(value):
        raise error_cls(
            f"{mapping.attribute}: encoded value is not finite ({value!r})",
            "non_finite",
            attempted=raw,
        )
    if mapping.range is None:
        return
    low, high = mapping.range
    if low is not None:
        low = float(low)
        tolerance = max(abs(low), 1.0) * RANGE_TOLERANCE
        if value < low - tolerance:
            raise error_cls(
                f"{mapping.attribute}: value {raw!r} is below hard minimum {low!r}",
                "out_of_range",
                attempted=raw,
            )
    if high is not None:
        high = float(high)
        tolerance = max(abs(high), 1.0) * RANGE_TOLERANCE
        if value > high + tolerance:
            raise error_cls(
                f"{mapping.attribute}: value {raw!r} is above hard maximum {high!r}",
                "out_of_range",
                attempted=raw,
            )


def encoded_in_range(raw, mapping):
    try:
        _check_range(raw, mapping, CCEncodeError)
    except CCEncodeError:  # noqa: silent-fallback converted to structured CC issue/error
        return False
    return True


def decode_value(raw, mapping, spec=None):
    """Decode a raw Maya attribute value into the common contract."""
    encoding = mapping.encoding
    try:
        if encoding == "identity_rgb":
            result = raw_rgb(raw, mapping.attribute)
        elif encoding == "broadcast_float":
            scalar = raw_scalar(raw, mapping.attribute)
            result = (scalar, scalar, scalar)
        elif encoding == "pow2_stops":
            scalar = raw_scalar(raw, mapping.attribute)
            try:
                gain = math.pow(2.0, scalar)
            except OverflowError as exc:
                raise CCDecodeError(
                    f"{mapping.attribute}: 2**{scalar!r} overflows",
                    "non_finite",
                ) from exc
            if not math.isfinite(gain):
                raise CCDecodeError(
                    f"{mapping.attribute}: 2**{scalar!r} is not finite",
                    "non_finite",
                )
            result = (gain, gain, gain)
        elif encoding == "identity_float":
            result = raw_scalar(raw, mapping.attribute)
        elif encoding == "plus_one_float":
            result = raw_scalar(raw, mapping.attribute) + 1.0
        elif encoding == "scale2_float":
            result = raw_scalar(raw, mapping.attribute) * 2.0
        elif encoding == "hue_degrees":
            scalar = raw_scalar(raw, mapping.attribute)
            period, center = _period_center(mapping)
            result = (scalar - center) * 360.0 / period
        else:
            raise CCConfigurationError(
                f"unsupported CC encoding '{encoding}' for "
                f"{mapping.parameter}.{mapping.attribute}")
    except (CCDecodeError, CCConfigurationError):
        raise
    except CCValueError as exc:
        raise CCDecodeError(str(exc), exc.reason_code) from exc

    if isinstance(result, (tuple, list)):
        if not all(math.isfinite(float(component)) for component in result):
            raise CCDecodeError(
                f"{mapping.attribute}: decoded RGB is not finite",
                "non_finite",
            )
        result = tuple(float(component) for component in result)
    else:
        result = float(result)
        if not math.isfinite(result):
            raise CCDecodeError(
                f"{mapping.attribute}: decoded value is not finite",
                "non_finite",
            )

    if (mapping.parameter == PARAM_GAMMA
            or getattr(spec, "name", None) == PARAM_GAMMA):
        if result <= 0.0:
            raise CCValueError(
                f"{mapping.attribute}: gamma must be greater than 0, got {result!r}",
                "gamma_non_positive",
            )
    return result


def _uniform_rgb(rgb, mapping, encoding):
    first = rgb[0]
    tolerance = max(abs(first), 1.0) * FLOAT32_TOLERANCE
    if any(abs(component - first) > tolerance for component in rgb[1:]):
        raise CCEncodeError(
            f"{mapping.attribute}: {encoding} requires equal RGB components, "
            f"got {rgb!r}",
            "rgb_not_uniform",
            attempted=rgb,
        )
    return first


def wrap_hue_into_range(raw, mapping):
    """Choose the nearest-to-neutral period representative inside the range."""
    if mapping.range is None:
        return float(raw)
    low, high = mapping.range
    low = None if low is None else float(low)
    high = None if high is None else float(high)
    period, neutral = _period_center(mapping)
    raw = float(raw)
    if low is not None and high is not None:
        k_min = int(math.ceil((low - raw) / period - 1e-12))
        k_max = int(math.floor((high - raw) / period + 1e-12))
        if k_min > k_max:
            raise CCEncodeError(
                f"{mapping.attribute}: hue value {raw!r} cannot be represented "
                f"within [{low!r}, {high!r}] with period {period!r}",
                "hue_unreachable",
                attempted=raw,
            )
        candidates = [raw + k * period for k in range(k_min, k_max + 1)]
        return min(candidates, key=lambda candidate: (
            abs(candidate - neutral),
            abs(candidate - raw),
            -candidate,
        ))
    if low is not None:
        return low + ((raw - low) % period)
    return high - ((high - raw) % period)


def encode_value(value, mapping, spec=None):
    """Encode one common value into a raw value for *mapping*."""
    parameter = mapping.parameter
    try:
        normalized = normalize_common_value(parameter, value, spec)
    except CCValueError as exc:
        raise CCEncodeError(str(exc), exc.reason_code,
                            attempted=value) from exc

    encoding = mapping.encoding
    try:
        if encoding == "identity_rgb":
            raw_value = tuple(float(component) for component in normalized)
        elif encoding in ("broadcast_float", "pow2_stops"):
            rgb = normalized if isinstance(normalized, (tuple, list)) \
                else (float(normalized),) * 3
            scalar = _uniform_rgb(rgb, mapping, encoding)
            if encoding == "pow2_stops":
                if scalar <= 0.0:
                    raise CCEncodeError(
                        f"{mapping.attribute}: pow2_stops requires a strictly "
                        f"positive gain, got {scalar!r}",
                        "non_positive_gain",
                        attempted=scalar,
                    )
                raw_value = math.log2(scalar)
            else:
                raw_value = scalar
        elif encoding == "identity_float":
            raw_value = float(normalized)
        elif encoding == "plus_one_float":
            raw_value = float(normalized) - 1.0
        elif encoding == "scale2_float":
            raw_value = float(normalized) / 2.0
        elif encoding == "hue_degrees":
            degrees = float(normalized)
            period, center = _period_center(mapping)
            raw_value = wrap_hue_into_range(
                center + degrees * period / 360.0, mapping)
        else:
            raise CCConfigurationError(
                f"unsupported CC encoding '{encoding}' for "
                f"{mapping.parameter}.{mapping.attribute}")
    except (CCEncodeError, CCConfigurationError):
        raise
    except CCValueError as exc:
        raise CCEncodeError(str(exc), exc.reason_code,
                            attempted=value) from exc

    if isinstance(raw_value, (tuple, list)):
        for component in raw_value:
            if not math.isfinite(float(component)):
                raise CCEncodeError(
                    f"{mapping.attribute}: encoded RGB is not finite",
                    "non_finite",
                    attempted=raw_value,
                )
        _check_range(raw_value, mapping)
        return tuple(float(component) for component in raw_value)
    raw_value = float(raw_value)
    if not math.isfinite(raw_value):
        raise CCEncodeError(
            f"{mapping.attribute}: encoded value is not finite",
            "non_finite",
            attempted=raw_value,
        )
    _check_range(raw_value, mapping)
    return raw_value


def _normalize_switches(switch_readings):
    if switch_readings is None:
        return {}
    if isinstance(switch_readings, dict):
        return dict(switch_readings)
    return {reading.attribute: reading for reading in switch_readings}


def _switch_value(value):
    value = unwrap_raw(value)
    if isinstance(value, (list, tuple)) and len(value) == 1:
        value = value[0]
    return value


def switch_attributes(cc_config):
    """Return the ordered mode-switch attributes referenced by the config."""
    attributes = []
    for mode in cc_config.modes:
        for condition in mode.when:
            if condition.attribute not in attributes:
                attributes.append(condition.attribute)
    return tuple(attributes)


def _source_mappings(mode):
    for mapping in mode.params:
        if getattr(mapping, "target_only", False):
            continue
        if getattr(mapping, "derived", ()):
            continue
        yield mapping


def source_parameter_attributes(mode):
    """Return the source-visible attributes required by one selected mode."""
    attributes = []
    for mapping in _source_mappings(mode):
        if mapping.attribute not in attributes:
            attributes.append(mapping.attribute)
    return tuple(attributes)


def select_source_mode(cc_config, source_node, switch_readings):
    """Select the unique source mode from already-read switch values."""
    readings = _normalize_switches(switch_readings)
    switch_attrs = switch_attributes(cc_config)

    values = {}
    issues = []
    for attr in switch_attrs:
        reading = readings.get(attr)
        if reading is None:
            reading = SwitchReading(
                attr, state="missing",
                detail="switch attribute was not read",
            )
        state = state_value(reading.state)
        if state == "ok":
            values[attr] = _switch_value(reading.value)
            continue
        if state == "driven":
            reason = "switch_driven"
            detail = ("driver cannot be preserved: mode switch is driven"
                      + (f" ({reading.detail})" if reading.detail else ""))
        elif state == "missing":
            reason = "switch_missing"
            detail = reading.detail or "mode switch attribute is missing"
        else:
            reason = "switch_read_failed"
            detail = reading.detail or "failed to read mode switch"
        issues.append(make_issue(
            source_node, attr, reason,
            detail=detail, raw=reading.value, attribute=attr,
        ))

    if issues:
        return None, tuple(issues)

    matches = [mode for mode in cc_config.modes if mode.matches(values)]
    if not matches:
        issues.append(make_issue(
            source_node, "mode", "no_mode_match",
            detail=f"no mode matches switch values {values!r}",
            raw=values,
        ))
        return None, tuple(issues)
    if len(matches) > 1:
        ids = ", ".join(str(mode.id) for mode in matches)
        issues.append(make_issue(
            source_node, "mode", "ambiguous_mode",
            detail=f"ambiguous mode match ({ids}) for switch values {values!r}",
            raw=values,
        ))
        return None, tuple(issues)
    mode = matches[0]
    if mode.unsupported_reason:
        issues.append(make_issue(
            source_node, "mode", "unsupported_mode",
            detail=(f"mode '{mode.id}' is unsupported: "
                    f"{mode.unsupported_reason}"),
            raw=values,
        ))
        return None, tuple(issues)
    return mode, ()


def observe_parameter(mapping, raw_observation, spec=None):
    """Classify one raw attribute observation into a read state."""
    if raw_observation is None:
        raw_observation = RawObservation(
            attribute=mapping.attribute,
            state="missing",
            detail="raw observation was not provided",
        )
    state = state_value(raw_observation.state)
    raw = raw_observation.raw
    if state == "driven":
        return ParameterObservation(
            mapping=mapping, state=ReadState.DRIVEN, raw=raw,
            reason_code="driven",
            detail=(raw_observation.detail
                    or "driver cannot be preserved"),
        )
    if state == "missing":
        return ParameterObservation(
            mapping=mapping, state=ReadState.MISSING, raw=raw,
            reason_code="missing_attribute",
            detail=raw_observation.detail or "declared attribute is missing",
        )
    if state != "ok":
        return ParameterObservation(
            mapping=mapping, state=ReadState.READ_FAILED, raw=raw,
            reason_code=raw_observation.reason_code or "read_failed",
            detail=raw_observation.detail or "failed to read attribute",
        )

    try:
        value = decode_value(raw, mapping, spec)
        value = normalize_common_value(mapping.parameter, value, spec)
    except CCDecodeError as exc:  # noqa: silent-fallback converted to structured CC issue/error
        return ParameterObservation(
            mapping=mapping, state=ReadState.READ_FAILED, raw=raw,
            reason_code=exc.reason_code, detail=str(exc),
        )
    except CCValueError as exc:  # noqa: silent-fallback converted to structured CC issue/error
        return ParameterObservation(
            mapping=mapping, state=ReadState.OK_NON_NEUTRAL, raw=raw,
            value=None, reason_code=exc.reason_code, detail=str(exc),
        )

    neutral = is_neutral(value, spec)
    state_value_enum = (ReadState.OK_NEUTRAL if neutral
                        else ReadState.OK_NON_NEUTRAL)
    return ParameterObservation(
        mapping=mapping, state=state_value_enum, raw=raw, value=value,
    )


def _guard_scalar(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (tuple, list)):
        if len(value) != 3:
            return None
        first = float(value[0])
        if not math.isfinite(first):
            return None
        tolerance = max(abs(first), 1.0) * FLOAT32_TOLERANCE
        if any(abs(float(component) - first) > tolerance
               for component in value[1:]):
            return None
        return first
    try:
        scalar = float(value)
    except (TypeError, ValueError):  # noqa: silent-fallback converted to guard failure
        return None
    return scalar if math.isfinite(scalar) else None


def _effective_parameter_value(name, parameters, specs):
    if name in parameters:
        item = parameters[name]
        value = item.value if isinstance(item, CommonParameterValue) else item
        return value, True
    spec = specs.get(name)
    if spec is None or spec.neutral is None:
        return None, False
    return spec.neutral, True


def _check_accepts(mapping, value, parameters, specs, blocked=()):
    accepts = getattr(mapping, "accepts", None)
    if accepts is None:
        return None
    scalar = _guard_scalar(value)
    if scalar is None:
        return (
            "out_of_scope",
            f"value {value!r} is not a uniform scalar within the supported scope",
        )
    if accepts.values is not None:
        if not any(values_close(scalar, allowed) for allowed in accepts.values):
            return (
                "out_of_scope",
                f"value {scalar!r} is outside supported values "
                f"{list(accepts.values)!r}",
            )
    if accepts.range is not None:
        low, high = accepts.range
        if low is not None:
            tolerance = max(abs(float(low)), 1.0) * FLOAT32_TOLERANCE
            if scalar < float(low) - tolerance:
                return (
                    "out_of_scope",
                    f"value {scalar!r} is below supported minimum {low!r}",
                )
        if high is not None:
            tolerance = max(abs(float(high)), 1.0) * FLOAT32_TOLERANCE
            if scalar > float(high) + tolerance:
                return (
                    "out_of_scope",
                    f"value {scalar!r} is above supported maximum {high!r}",
                )
    for name, allowed_values in accepts.requires:
        if name in blocked:
            return (
                "unsupported_combination",
                f"value {scalar!r} requires '{name}' in "
                f"{list(allowed_values)!r}, but '{name}' is unavailable",
            )
        other, found = _effective_parameter_value(name, parameters, specs)
        if not found:
            return (
                "unsupported_combination",
                f"value {scalar!r} requires '{name}' in "
                f"{list(allowed_values)!r}, but '{name}' is missing",
            )
        other_scalar = _guard_scalar(other)
        if (other_scalar is None
                or not any(values_close(other_scalar, allowed)
                           for allowed in allowed_values)):
            return (
                "unsupported_combination",
                f"value {scalar!r} requires '{name}' in "
                f"{list(allowed_values)!r}, got {other!r}",
            )
    return None


def _raw_observation_map(raw_observations):
    if raw_observations is None:
        return {}
    if isinstance(raw_observations, dict):
        return dict(raw_observations)
    return {item.attribute: item for item in raw_observations}


def _observation_issue(source_node, mapping, observation):
    state = state_value(observation.state)
    parameter = mapping.parameter
    if observation.reason_code:
        reason = observation.reason_code
    elif state == ReadState.DRIVEN.value:
        reason = "driven"
    elif state == ReadState.MISSING.value:
        reason = "missing_attribute"
    else:
        reason = "read_failed"
    detail = observation.detail
    if state == ReadState.DRIVEN.value and "driver" not in detail.lower():
        detail = f"driver cannot be preserved: {detail}"
    return make_issue(
        source_node, parameter, reason,
        detail=detail, raw=observation.raw,
        attribute=mapping.attribute,
    )


def _combine_values(parameter, current, addition, combine, spec):
    if combine == "multiply":
        left = normalize_common_value(parameter, current, spec)
        right = normalize_common_value(parameter, addition, spec)
        if isinstance(left, tuple):
            result = tuple(a * b for a, b in zip(left, right))
        else:
            result = left * right
    elif combine == "add":
        left = normalize_common_value(parameter, current, spec)
        right = normalize_common_value(parameter, addition, spec)
        if isinstance(left, tuple):
            result = tuple(a + b for a, b in zip(left, right))
        else:
            result = left + right
    else:
        raise CCConfigurationError(
            f"cannot combine duplicate mappings for '{parameter}' "
            f"with combine '{combine}'")
    return normalize_common_value(parameter, result, spec)


def _default_combine(parameter):
    if parameter == PARAM_GAIN:
        return "multiply"
    if parameter == PARAM_OFFSET:
        return "add"
    return "single"


def evaluate_source(cc_config, source_node, switch_readings,
                    raw_observations, mode_selection=None):
    """Evaluate a source CC node into common parameters and issues."""
    if mode_selection is None:
        mode, mode_issues = select_source_mode(
            cc_config, source_node, switch_readings)
    else:
        mode, mode_issues = mode_selection
    if mode is None:
        return SourceAnalysis(
            mode=None, parameters={}, issues=tuple(mode_issues),
            omitted_neutral=(),
        )

    observations = _raw_observation_map(raw_observations)
    specs = getattr(cc_config, "parameters", None) or {}
    omitted = []
    issues = []
    result_parameters = {}
    result_meta = {}
    failed_parameters = set()

    def raw_for(mapping):
        observation = observations.get(mapping.attribute)
        if observation is None:
            return RawObservation(
                attribute=mapping.attribute, state="missing",
                detail="declared attribute was not observed",
            )
        return observation

    groups = {}
    for mapping in _source_mappings(mode):
        groups.setdefault(mapping.parameter, []).append(mapping)

    for parameter, mappings in groups.items():
        if parameter in (PARAM_CONTRAST, PARAM_CONTRAST_PIVOT):
            continue
        spec = specs.get(parameter)
        contributions = []
        for mapping in mappings:
            observation = observe_parameter(
                mapping, raw_for(mapping), spec)
            state = observation.state
            if state in (ReadState.MISSING, ReadState.READ_FAILED,
                         ReadState.DRIVEN):
                failed_parameters.add(parameter)
                issues.append(_observation_issue(
                    source_node, mapping, observation))
                continue
            if state == ReadState.OK_NEUTRAL:
                omitted.append(
                    (parameter, mapping.attribute, observation.raw))
                continue
            if observation.reason_code:
                failed_parameters.add(parameter)
                issues.append(make_issue(
                    source_node, parameter, observation.reason_code,
                    detail=observation.detail, raw=observation.raw,
                    attempted=observation.value,
                    attribute=mapping.attribute,
                ))
                continue
            try:
                value = normalize_common_value(
                    parameter, observation.value, spec)
            except CCValueError as exc:  # noqa: silent-fallback converted to structured CC issue/error
                failed_parameters.add(parameter)
                issues.append(make_issue(
                    source_node, parameter, exc.reason_code,
                    detail=str(exc), raw=observation.raw,
                    attempted=observation.value,
                    attribute=mapping.attribute,
                ))
                continue
            unavailable = mapping_unavailable_reason(mapping)
            if unavailable is not None:
                reason, detail = unavailable
                failed_parameters.add(parameter)
                issues.append(make_issue(
                    source_node, parameter, reason, detail=detail,
                    raw=observation.raw, attempted=value,
                    attribute=mapping.attribute,
                ))
                continue
            contributions.append((mapping, observation, value))

        if not contributions:
            continue
        combine = getattr(spec, "combine", None) or _default_combine(parameter)
        if len(contributions) > 1 and combine not in ("multiply", "add"):
            raise CCConfigurationError(
                f"duplicate mappings for parameter '{parameter}' with "
                f"combine '{combine}'")
        merged = contributions[0][2]
        first_mapping, first_observation = (
            contributions[0][0], contributions[0][1])
        try:
            for _mapping, _observation, value in contributions[1:]:
                merged = _combine_values(
                    parameter, merged, value, combine, spec)
        except CCValueError as exc:  # noqa: silent-fallback converted to structured CC issue/error
            failed_parameters.add(parameter)
            issues.append(make_issue(
                source_node, parameter, exc.reason_code,
                detail=f"failed to combine duplicate mappings: {exc}",
                raw=[item[2] for item in contributions],
                attribute=first_mapping.attribute,
            ))
            continue
        if is_neutral(merged, spec):
            omitted.append((parameter, first_mapping.attribute, merged))
            continue
        source_attrs = ", ".join(
            item[0].attribute for item in contributions)
        result_parameters[parameter] = CommonParameterValue(
            name=parameter,
            value=merged,
            algorithm=getattr(first_mapping, "algorithm", None),
            source_attribute=source_attrs,
            source_raw=first_observation.raw,
        )
        result_meta[parameter] = (
            [item[0] for item in contributions],
            first_observation,
            merged,
        )

    # Contrast and its pivot are evaluated as one unit only when contrast is
    # non-neutral; an isolated pivot is ignored.
    contrast_mappings = groups.get(PARAM_CONTRAST, [])
    pivot_mappings = groups.get(PARAM_CONTRAST_PIVOT, [])
    if len(contrast_mappings) > 1:
        raise CCConfigurationError("duplicate contrast mappings")
    if len(pivot_mappings) > 1:
        raise CCConfigurationError("duplicate contrast_pivot mappings")
    if contrast_mappings:
        mapping = contrast_mappings[0]
        contrast_spec = specs.get(PARAM_CONTRAST)
        observation = observe_parameter(
            mapping, raw_for(mapping), contrast_spec)
        state = observation.state
        if state in (ReadState.MISSING, ReadState.READ_FAILED,
                     ReadState.DRIVEN):
            issues.append(_observation_issue(
                source_node, mapping, observation))
            failed_parameters.update((PARAM_CONTRAST, PARAM_CONTRAST_PIVOT))
        elif state == ReadState.OK_NEUTRAL:
            omitted.append(
                (PARAM_CONTRAST, mapping.attribute, observation.raw))
        elif observation.reason_code:
            issues.append(make_issue(
                source_node, PARAM_CONTRAST, observation.reason_code,
                detail=observation.detail, raw=observation.raw,
                attempted=observation.value,
                attribute=mapping.attribute,
            ))
            failed_parameters.update((PARAM_CONTRAST, PARAM_CONTRAST_PIVOT))
        else:
            unavailable = mapping_unavailable_reason(mapping)
            if unavailable is not None:
                reason, detail = unavailable
                issues.append(make_issue(
                    source_node, PARAM_CONTRAST, reason, detail=detail,
                    raw=observation.raw, attempted=observation.value,
                    attribute=mapping.attribute,
                ))
                failed_parameters.update((PARAM_CONTRAST, PARAM_CONTRAST_PIVOT))
            else:
                pivot_value = None
                pivot_raw = None
                pivot_attribute = None
                pivot_mapping = None
                pivot_observation = None
                pivot_ok = True
                if mapping.fixed_pivot is not None:
                    if pivot_mappings:
                        raise CCConfigurationError(
                            "linear contrast declares both fixed_pivot and a "
                            "contrast_pivot mapping")
                    pivot_value = float(mapping.fixed_pivot)
                    pivot_raw = pivot_value
                    pivot_attribute = mapping.attribute
                elif pivot_mappings:
                    pivot_mapping = pivot_mappings[0]
                    pivot_spec = specs.get(PARAM_CONTRAST_PIVOT)
                    pivot_observation = observe_parameter(
                        pivot_mapping, raw_for(pivot_mapping), pivot_spec)
                    pivot_state = pivot_observation.state
                    if pivot_state in (ReadState.MISSING,
                                       ReadState.READ_FAILED,
                                       ReadState.DRIVEN):
                        issue = _observation_issue(
                            source_node, pivot_mapping, pivot_observation)
                        issues.append(make_issue(
                            source_node, PARAM_CONTRAST_PIVOT,
                            issue.reason_code,
                            detail=("required for non-neutral contrast: "
                                    + issue.detail),
                            raw=issue.raw, attribute=pivot_mapping.attribute,
                        ))
                        pivot_ok = False
                    elif pivot_observation.reason_code:
                        issues.append(make_issue(
                            source_node, PARAM_CONTRAST_PIVOT,
                            pivot_observation.reason_code,
                            detail=("required for non-neutral contrast: "
                                    + pivot_observation.detail),
                            raw=pivot_observation.raw,
                            attempted=pivot_observation.value,
                            attribute=pivot_mapping.attribute,
                        ))
                        pivot_ok = False
                    else:
                        unavailable = mapping_unavailable_reason(pivot_mapping)
                        if unavailable is not None:
                            reason, detail = unavailable
                            issues.append(make_issue(
                                source_node, PARAM_CONTRAST_PIVOT, reason,
                                detail=("required for non-neutral contrast: "
                                        + detail),
                                raw=pivot_observation.raw,
                                attempted=pivot_observation.value,
                                attribute=pivot_mapping.attribute,
                            ))
                            pivot_ok = False
                        else:
                            try:
                                pivot_value = normalize_common_value(
                                    PARAM_CONTRAST_PIVOT,
                                    pivot_observation.value, pivot_spec)
                            except CCValueError as exc:  # noqa: silent-fallback converted to structured CC issue/error
                                issues.append(make_issue(
                                    source_node, PARAM_CONTRAST_PIVOT,
                                    exc.reason_code, detail=str(exc),
                                    raw=pivot_observation.raw,
                                    attempted=pivot_observation.value,
                                    attribute=pivot_mapping.attribute,
                                ))
                                pivot_ok = False
                            else:
                                pivot_raw = pivot_observation.raw
                                pivot_attribute = pivot_mapping.attribute
                elif getattr(mapping, "algorithm", None) == "linear":
                    issues.append(make_issue(
                        source_node, PARAM_CONTRAST_PIVOT, "pivot_missing",
                        detail=("linear contrast requires fixed_pivot or a "
                                "contrast_pivot mapping"),
                        raw=None, attribute=mapping.attribute,
                    ))
                    pivot_ok = False

                contrast_value = None
                contrast_ok = pivot_ok
                if contrast_ok:
                    try:
                        contrast_value = normalize_common_value(
                            PARAM_CONTRAST, observation.value, contrast_spec)
                    except CCValueError as exc:  # noqa: silent-fallback converted to structured CC issue/error
                        issues.append(make_issue(
                            source_node, PARAM_CONTRAST, exc.reason_code,
                            detail=str(exc), raw=observation.raw,
                            attempted=observation.value,
                            attribute=mapping.attribute,
                        ))
                        contrast_ok = False
                if contrast_ok:
                    result_parameters[PARAM_CONTRAST] = \
                        CommonParameterValue(
                            name=PARAM_CONTRAST,
                            value=contrast_value,
                            algorithm=getattr(mapping, "algorithm", None),
                            source_attribute=mapping.attribute,
                            source_raw=observation.raw,
                        )
                    result_meta[PARAM_CONTRAST] = (
                        [mapping], observation, contrast_value)
                    if pivot_value is not None:
                        result_parameters[PARAM_CONTRAST_PIVOT] = \
                            CommonParameterValue(
                                name=PARAM_CONTRAST_PIVOT,
                                value=pivot_value,
                                algorithm=None,
                                source_attribute=pivot_attribute or "",
                                source_raw=pivot_raw,
                            )
                        if (pivot_mapping is not None
                                and pivot_observation is not None):
                            result_meta[PARAM_CONTRAST_PIVOT] = (
                                [pivot_mapping], pivot_observation, pivot_value)
                else:
                    failed_parameters.update((PARAM_CONTRAST, PARAM_CONTRAST_PIVOT))

    blocked = set(failed_parameters)
    while True:
        changed = False
        for parameter in list(result_meta):
            if parameter not in result_parameters:
                continue
            mappings_for_param, observation, merged = result_meta[parameter]
            failure = None
            attribute = mappings_for_param[0].attribute
            for mapping in mappings_for_param:
                failure = _check_accepts(
                    mapping, merged, result_parameters, specs, blocked)
                if failure is not None:
                    attribute = mapping.attribute
                    break
            if failure is None:
                continue
            reason, detail = failure
            if parameter == PARAM_CONTRAST:
                affected = (PARAM_CONTRAST, PARAM_CONTRAST_PIVOT)
            elif parameter == PARAM_CONTRAST_PIVOT:
                affected = (PARAM_CONTRAST_PIVOT, PARAM_CONTRAST)
            else:
                affected = (parameter,)
            for name in affected:
                result_parameters.pop(name, None)
                blocked.add(name)
            issues.append(make_issue(
                source_node, parameter, reason, detail=detail,
                raw=observation.raw, attempted=merged,
                attribute=attribute,
            ))
            changed = True
            break
        if not changed:
            break

    return SourceAnalysis(
        mode=mode,
        parameters=result_parameters,
        issues=tuple(issues),
        omitted_neutral=tuple(omitted),
        unavailable_parameters=frozenset(blocked),
    )


def _algorithm_error(common_parameter, mapping):
    source_algorithm = common_parameter.algorithm
    target_algorithm = getattr(mapping, "algorithm", None)
    if (mapping.parameter in ALGORITHM_PARAMETERS
            or target_algorithm is not None or source_algorithm is not None):
        if source_algorithm in (None, UNKNOWN_ALGORITHM):
            return (
                "algorithm_mismatch",
                f"source algorithm {source_algorithm!r} is not usable",
            )
        if target_algorithm in (None, UNKNOWN_ALGORITHM):
            return (
                "unsupported_algorithm",
                f"target algorithm {target_algorithm!r} is not usable",
            )
        if source_algorithm != target_algorithm:
            return (
                "algorithm_mismatch",
                f"source algorithm '{source_algorithm}' does not match "
                f"target algorithm '{target_algorithm}'",
            )
    return None


def _encode_derived(derived, common_parameter, parameters, specs):
    if derived.encoding == "constant":
        try:
            raw = float(derived.value)
        except (TypeError, ValueError) as exc:  # noqa: silent-fallback converted to structured CC issue/error
            raise CCEncodeError(
                f"{derived.attribute}: invalid constant value {derived.value!r}",
                "invalid_value", attempted=derived.value) from exc
        if not math.isfinite(raw):
            raise CCEncodeError(
                f"{derived.attribute}: constant value is not finite",
                "non_finite", attempted=derived.value)
        _check_range(raw, derived)
        return raw
    if derived.encoding != "power":
        raise CCConfigurationError(
            f"unsupported derived encoding '{derived.encoding}' for "
            f"{derived.attribute}")
    other, found = _effective_parameter_value(
        derived.parameter, parameters, specs)
    if not found:
        raise CCEncodeError(
            f"{derived.attribute}: parameter '{derived.parameter}' is missing",
            "not_mapped", attempted=None)
    base = _guard_scalar(other)
    if base is None:
        raise CCEncodeError(
            f"{derived.attribute}: parameter '{derived.parameter}' must be a "
            f"uniform scalar, got {other!r}",
            "rgb_not_uniform", attempted=other)
    exponent = _guard_scalar(common_parameter.value)
    if exponent is None:
        raise CCEncodeError(
            f"{derived.attribute}: exponent must be a finite scalar, got "
            f"{common_parameter.value!r}",
            "invalid_value", attempted=common_parameter.value)
    try:
        raw = math.pow(base, exponent)
    except (ValueError, OverflowError) as exc:  # noqa: silent-fallback converted to structured CC issue/error
        raise CCEncodeError(
            f"{derived.attribute}: cannot compute {base!r} ** {exponent!r}: {exc}",
            "non_finite", attempted=exponent) from exc
    if not math.isfinite(raw):
        raise CCEncodeError(
            f"{derived.attribute}: computed value is not finite",
            "non_finite", attempted=exponent)
    _check_range(raw, derived)
    return float(raw)


def _encode_parameter_candidates(parameter, common_parameter, mappings, spec,
                                 parameters=None, specs=None, blocked=()):
    parameters = parameters if parameters is not None else {}
    specs = specs if specs is not None else {}
    errors = []
    for mapping in mappings:
        algorithm_error = _algorithm_error(common_parameter, mapping)
        if algorithm_error is not None:
            errors.append((algorithm_error[0], algorithm_error[1], None))
            continue
        unavailable = mapping_unavailable_reason(mapping)
        if unavailable is not None:
            errors.append((unavailable[0], unavailable[1], None))
            continue
        guard_failure = _check_accepts(
            mapping, common_parameter.value, parameters, specs, blocked)
        if guard_failure is not None:
            errors.append((
                guard_failure[0], guard_failure[1], common_parameter.value))
            continue
        try:
            raw = encode_value(common_parameter.value, mapping, spec)
        except CCEncodeError as exc:  # noqa: silent-fallback converted to structured CC issue/error
            errors.append((exc.reason_code, str(exc), exc.attempted))
            continue
        derived_values = []
        derived_error = None
        for derived in getattr(mapping, "derived", ()):
            try:
                derived_raw = _encode_derived(
                    derived, common_parameter, parameters, specs)
            except CCEncodeError as exc:  # noqa: silent-fallback converted to structured CC issue/error
                derived_error = (
                    exc.reason_code, f"{derived.attribute}: {exc}",
                    exc.attempted)
                break
            derived_values.append((derived, derived_raw))
        if derived_error is not None:
            errors.append(derived_error)
            continue
        resets = []
        extra_issues = []
        for other in mappings:
            if other is mapping:
                continue
            if classify_mapping_precision(other) != PrecisionClass.EXACT:
                continue
            if spec is None or spec.neutral is None:
                continue
            try:
                neutral_raw = encode_value(spec.neutral, other, spec)
            except CCEncodeError as exc:  # noqa: silent-fallback converted to structured CC issue/error
                extra_issues.append((
                    other.attribute, exc.reason_code, str(exc),
                    exc.attempted,
                ))
                continue
            resets.append((other, neutral_raw))
        return (mapping, raw, resets, extra_issues, errors,
                tuple(derived_values))
    return None, None, [], [], errors, ()


_ACCEPTS_GUARD_REASONS = frozenset({"out_of_scope", "unsupported_combination"})


def _evaluate_mode(cc_config, source_node, common_parameters, mode,
                   target_renderer, unavailable_parameters=()):
    specs = getattr(cc_config, "parameters", None) or {}
    by_parameter = {}
    for mapping in mode.params:
        by_parameter.setdefault(mapping.parameter, []).append(mapping)

    required = {
        name for name in common_parameters
        if name != PARAM_CONTRAST_PIVOT or PARAM_CONTRAST in common_parameters
    }
    blocked = set(unavailable_parameters)
    failed_here = set()
    selections = {}
    supported = set()
    issues = []

    def add_issue(parameter, reason_code, detail, raw, attempted, attribute):
        issues.append(make_issue(
            source_node, parameter, reason_code, detail=detail,
            raw=raw, attempted=attempted,
            target_renderer=target_renderer, attribute=attribute,
        ))

    while True:
        pass_selections = {}
        pass_supported = set()
        pass_extras = []
        pass_failed = False

        for parameter, common in common_parameters.items():
            if parameter in (PARAM_CONTRAST, PARAM_CONTRAST_PIVOT):
                continue
            if parameter in failed_here:
                continue
            spec = specs.get(parameter)
            mappings = by_parameter.get(parameter, [])
            if not mappings:
                failed_here.add(parameter)
                blocked.add(parameter)
                add_issue(parameter, "not_mapped",
                          f"parameter '{parameter}' is not mapped in target "
                          f"mode '{mode.id}'", common.value, None, "")
                pass_failed = True
                continue
            (selected, raw, resets, extra, errors,
             derived_values) = _encode_parameter_candidates(
                parameter, common, mappings, spec,
                common_parameters, specs, blocked)
            if selected is None:
                reason = errors[0][0] if errors else "not_mapped"
                detail = "; ".join(item[1] for item in errors) or \
                    f"no mapping for '{parameter}' in mode '{mode.id}'"
                attempted = next(
                    (item[2] for item in errors if item[2] is not None), None)
                failed_here.add(parameter)
                blocked.add(parameter)
                add_issue(parameter, reason, detail, common.value, attempted,
                          mappings[0].attribute)
                pass_failed = True
                continue
            pass_selections[parameter] = _ParameterSelection(
                mapping=selected, raw=raw, resets=tuple(resets),
                derived=derived_values)
            pass_supported.add(parameter)
            for attribute, _reason, detail, attempted in extra:
                pass_extras.append((parameter, attribute, detail, attempted))

        if (PARAM_CONTRAST in common_parameters
                and PARAM_CONTRAST not in failed_here):
            contrast = common_parameters[PARAM_CONTRAST]
            contrast_spec = specs.get(PARAM_CONTRAST)
            mappings = by_parameter.get(PARAM_CONTRAST, [])
            pivot_common = common_parameters.get(PARAM_CONTRAST_PIVOT)
            if not mappings:
                failed_here.update((PARAM_CONTRAST, PARAM_CONTRAST_PIVOT))
                blocked.update((PARAM_CONTRAST, PARAM_CONTRAST_PIVOT))
                add_issue(PARAM_CONTRAST, "not_mapped",
                          "parameter 'contrast' is not mapped in target mode "
                          f"'{mode.id}'", contrast.value, None, "")
                pass_failed = True
            else:
                errors = []
                pivot_guard_failure = None
                selected_info = None
                for mapping in mappings:
                    algorithm_error = _algorithm_error(contrast, mapping)
                    if algorithm_error is not None:
                        errors.append((algorithm_error[0], algorithm_error[1],
                                       None))
                        continue
                    unavailable = mapping_unavailable_reason(mapping)
                    if unavailable is not None:
                        errors.append((unavailable[0], unavailable[1], None))
                        continue
                    pivot_selection = None
                    fixed_pivot_match = False
                    if mapping.fixed_pivot is not None:
                        if pivot_common is None:
                            errors.append((
                                "pivot_missing",
                                "target contrast uses a fixed pivot but the "
                                "source contrast pivot is missing",
                                None,
                            ))
                            continue
                        if not values_close(pivot_common.value,
                                            mapping.fixed_pivot):
                            errors.append((
                                "pivot_mismatch",
                                f"source pivot {pivot_common.value!r} does not "
                                f"match target fixed pivot "
                                f"{mapping.fixed_pivot!r}",
                                mapping.fixed_pivot,
                            ))
                            continue
                        fixed_pivot_match = True
                    else:
                        pivot_mappings = by_parameter.get(
                            PARAM_CONTRAST_PIVOT, [])
                        if not pivot_mappings:
                            errors.append((
                                "pivot_missing",
                                "target contrast has no fixed pivot and no "
                                "contrast_pivot mapping",
                                None,
                            ))
                            continue
                        if pivot_common is None:
                            errors.append((
                                "pivot_missing",
                                "source contrast pivot is required by the "
                                "target contrast mode",
                                None,
                            ))
                            continue
                        pivot_spec = specs.get(PARAM_CONTRAST_PIVOT)
                        (p_mapping, p_raw, p_resets, p_extra, p_errors,
                         _p_derived) = _encode_parameter_candidates(
                                PARAM_CONTRAST_PIVOT, pivot_common,
                                pivot_mappings, pivot_spec,
                                common_parameters, specs, blocked)
                        if p_mapping is None:
                            if (p_errors
                                    and p_errors[0][0] in _ACCEPTS_GUARD_REASONS):
                                pivot_guard_failure = (
                                    pivot_mappings[0].attribute,
                                    p_errors[0][0], p_errors[0][1],
                                    p_errors[0][2],
                                )
                                continue
                            reason = p_errors[0][0] if p_errors else "not_mapped"
                            detail = "; ".join(item[1] for item in p_errors)
                            attempted = next(
                                (item[2] for item in p_errors
                                 if item[2] is not None), None)
                            errors.append((
                                reason,
                                f"contrast pivot cannot be represented: {detail}",
                                attempted,
                            ))
                            continue
                        pivot_selection = _ParameterSelection(
                            mapping=p_mapping, raw=p_raw,
                            resets=tuple(p_resets))
                    guard_failure = _check_accepts(
                        mapping, contrast.value, common_parameters, specs,
                        blocked)
                    if guard_failure is not None:
                        errors.append((
                            guard_failure[0], guard_failure[1],
                            contrast.value,
                        ))
                        continue
                    try:
                        raw = encode_value(
                            contrast.value, mapping, contrast_spec)
                    except CCEncodeError as exc:  # noqa: silent-fallback converted to structured CC issue/error
                        errors.append(
                            (exc.reason_code, str(exc), exc.attempted))
                        continue
                    selected_info = (mapping, raw, pivot_selection,
                                     fixed_pivot_match)
                    break

                if selected_info is None:
                    failed_here.update((PARAM_CONTRAST, PARAM_CONTRAST_PIVOT))
                    blocked.update((PARAM_CONTRAST, PARAM_CONTRAST_PIVOT))
                    if pivot_guard_failure is not None:
                        attribute, reason, detail, attempted = \
                            pivot_guard_failure
                        pivot_raw_value = (
                            pivot_common.value
                            if pivot_common is not None else None)
                        add_issue(PARAM_CONTRAST_PIVOT, reason, detail,
                                  pivot_raw_value, attempted, attribute)
                    else:
                        reason = errors[0][0] if errors else "not_mapped"
                        detail = "; ".join(item[1] for item in errors) or \
                            "contrast is not representable in the target mode"
                        attempted = next(
                            (item[2] for item in errors
                             if item[2] is not None), None)
                        add_issue(PARAM_CONTRAST, reason, detail,
                                  contrast.value, attempted,
                                  mappings[0].attribute)
                    pass_failed = True
                else:
                    mapping, raw, pivot_selection, fixed_pivot_match = \
                        selected_info
                    pass_selections[PARAM_CONTRAST] = _ParameterSelection(
                        mapping=mapping, raw=raw)
                    pass_supported.add(PARAM_CONTRAST)
                    if pivot_common is not None:
                        pass_supported.add(PARAM_CONTRAST_PIVOT)
                        if pivot_selection is not None:
                            pass_selections[PARAM_CONTRAST_PIVOT] = \
                                pivot_selection

        if pass_failed:
            continue
        selections = pass_selections
        supported = pass_supported
        for parameter, attribute, detail, attempted in pass_extras:
            add_issue(
                parameter, "neutral_encode_failed",
                f"{attribute}: {detail}", None, attempted, attribute)
        break

    return _ModeEvaluation(
        mode=mode,
        selections=selections,
        supported=frozenset(supported),
        required=frozenset(required),
        issues=tuple(issues),
    )


def plan_target_params(cc_config, source_node, parameters, target_renderer="",
                       unavailable_parameters=()):
    """Select the best target mode and build ordered raw write operations."""
    modes = tuple(cc_config.target_mode_configs)
    if not modes:
        raise CCModeError(
            f"CC {source_node}: no target mode configured for "
            f"{cc_config.node_type}")

    specs = getattr(cc_config, "parameters", None) or {}
    common_parameters = {}
    for name, item in (parameters or {}).items():
        if isinstance(item, CommonParameterValue):
            common_parameters[name] = item
            continue
        spec = specs.get(name)
        try:
            normalized = normalize_common_value(name, item, spec)
        except CCValueError:  # noqa: silent-fallback converted to structured CC issue/error
            normalized = item
        common_parameters[name] = CommonParameterValue(
            name=name, value=normalized)

    unavailable = frozenset(unavailable_parameters or ())
    evaluations = [
        _evaluate_mode(cc_config, source_node, common_parameters, mode,
                       target_renderer, unavailable)
        for mode in modes
    ]
    best = evaluations[0]
    for evaluation in evaluations[1:]:
        if evaluation.full != best.full:
            if evaluation.full:
                best = evaluation
        elif len(evaluation.supported) > len(best.supported):
            best = evaluation

    derived_attrs = {
        derived.attribute
        for selection in best.selections.values()
        for derived, _raw in selection.derived
    }
    operations = []
    done = set()
    for mapping in best.mode.params:
        parameter = mapping.parameter
        if parameter in done:
            continue
        selection = best.selections.get(parameter)
        if selection is None:
            if parameter in common_parameters:
                done.add(parameter)
            continue
        for other_mapping, neutral_raw in selection.resets:
            operations.append(TargetOperation(
                parameter=parameter, mapping=other_mapping,
                raw=neutral_raw, is_reset=True))
        consumed = (selection.mapping.attribute in derived_attrs
                    and not selection.mapping.derived)
        if not consumed:
            operations.append(TargetOperation(
                parameter=parameter, mapping=selection.mapping,
                raw=selection.raw, is_reset=False))
            for derived_mapping, derived_raw in selection.derived:
                operations.append(TargetOperation(
                    parameter=parameter, mapping=derived_mapping,
                    raw=derived_raw, is_reset=False))
        done.add(parameter)

    return TargetPlan(
        mode=best.mode,
        operations=tuple(operations),
        issues=tuple(best.issues),
        supported_parameters=tuple(
            name for name in common_parameters if name in best.supported),
    )
