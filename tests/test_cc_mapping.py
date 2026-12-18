"""P4 tests for pure decoding, encoding, source evaluation and target planning."""

import math
from dataclasses import replace
from types import SimpleNamespace

import pytest

from material_convert.core.config.loader import (
    CCAccepts, CCCondition, CCMode, CCParamMapping, CCParameterSpec,
    ConfigLoader,
)
from material_convert.core.conversion import cc_mapping
from material_convert.core.conversion import cc_parameters as params
from material_convert.core.conversion.cc_parameters import (
    CCModeError, CommonParameterValue, RawObservation, SwitchReading,
)

LOADER = ConfigLoader()


def _spec(loader, name):
    return loader.get_cc_parameters()[name]


def _mapping(loader, node_type, parameter, attribute=None):
    config = LOADER.get_cc_config_by_node_type(node_type)
    for mode in config.modes:
        for mapping in mode.params:
            if mapping.parameter == parameter and (
                    attribute is None or mapping.attribute == attribute):
                return mapping
    raise AssertionError((node_type, parameter, attribute))


def _raw_obs(values, **overrides):
    observations = {}
    for attr, value in values.items():
        observations[attr] = RawObservation(attr, state="ok", raw=value)
    observations.update(overrides)
    return observations


def _switches(**values):
    return {
        attr: SwitchReading(attr, state="ok", value=value)
        for attr, value in values.items()
    }


def _accepts(value_range=None, values=None, requires=None):
    req = tuple(
        (name, tuple(allowed))
        for name, allowed in (requires or {}).items()
    )
    return CCAccepts(
        range=None if value_range is None else tuple(value_range),
        values=None if values is None else tuple(values),
        requires=req,
    )


def _with_accepts(config, parameter, accepts, attribute=None, mode_id=None):
    modes = []
    for mode in config.modes:
        if mode_id is not None and mode.id != mode_id:
            modes.append(mode)
            continue
        params = tuple(
            replace(mapping, accepts=accepts)
            if mapping.parameter == parameter
            and (attribute is None or mapping.attribute == attribute)
            else mapping
            for mapping in mode.params
        )
        modes.append(replace(mode, params=params))
    return replace(config, modes=tuple(modes))


def _move_parameter_before(config, mode_id, moving, before):
    modes = []
    for mode in config.modes:
        if mode.id != mode_id:
            modes.append(mode)
            continue
        moving_params = [m for m in mode.params if m.parameter == moving]
        remaining = [m for m in mode.params if m.parameter != moving]
        index = next(i for i, m in enumerate(remaining)
                     if m.parameter == before)
        params = remaining[:index] + moving_params + remaining[index:]
        modes.append(replace(mode, params=tuple(params)))
    return replace(config, modes=tuple(modes))


def _two_mode_config(config, first_id, first_updates,
                     second_id, second_updates, target_modes):
    base = config.get_mode(config.target_modes[0])

    def customize(mode_id, updates):
        params = list(base.params)
        for parameter, attribute, accepts in updates:
            params = [
                replace(mapping, accepts=accepts)
                if mapping.parameter == parameter
                and (attribute is None or mapping.attribute == attribute)
                else mapping
                for mapping in params
            ]
        return replace(base, id=mode_id, params=tuple(params))

    modes = (customize(first_id, first_updates),
             customize(second_id, second_updates))
    return replace(config, modes=modes, target_modes=tuple(target_modes))


def _arnold_source_values(**overrides):
    values = {
        "multiply": (1.0, 1.0, 1.0), "exposure": 0.0,
        "add": (0.0, 0.0, 0.0), "gamma": 1.0,
        "contrastPivot": 0.5, "contrast": 2.0,
        "saturation": 1.0, "hueShift": 0.0,
    }
    values.update(overrides)
    return values


def _evaluate_arnold(config, **values):
    return cc_mapping.evaluate_source(
        config, "cc1", {}, _raw_obs(_arnold_source_values(**values)))


def _mode_config(loader, node_type, mode_ids):
    config = LOADER.get_cc_config_by_node_type(node_type)
    modes = tuple(config.get_mode(mode_id) for mode_id in mode_ids)
    return SimpleNamespace(
        node_type=config.node_type, renderer=config.renderer,
        plugin=config.plugin, default_target=config.default_target,
        input=config.input, output=config.output,
        target_modes=tuple(mode_ids), modes=modes,
        parameters=config.parameters,
        get_mode=config.get_mode,
        target_mode_configs=tuple(
            config.get_mode(mode_id) for mode_id in config.target_modes
            if mode_id in mode_ids),
    )


# --------------------------------------------------------------------------- #
# Decoding / encoding / hue math
# --------------------------------------------------------------------------- #

def test_identity_rgb_decode_encode_and_errors():
    mapping = _mapping(LOADER, "aiColorCorrect", "offset")
    spec = _spec(LOADER, "offset")
    assert cc_mapping.decode_value([(0.1, 0.2, 0.3)], mapping, spec) == (
        0.1, 0.2, 0.3)
    assert cc_mapping.encode_value((0.1, 0.2, 0.3), mapping, spec) == (
        0.1, 0.2, 0.3)
    assert cc_mapping.encode_value(0.5, mapping, spec) == (0.5, 0.5, 0.5)
    with pytest.raises(params.CCDecodeError) as info:
        cc_mapping.decode_value((0.1, 0.2), mapping, spec)
    assert info.value.reason_code == "invalid_shape"
    with pytest.raises(params.CCDecodeError) as info:
        cc_mapping.decode_value((float("nan"), 0.2, 0.3), mapping, spec)
    assert info.value.reason_code == "non_finite"


def test_broadcast_float_decode_encode_rejects_unequal_rgb():
    mapping = _mapping(LOADER, "RedshiftColorCorrection", "gain", "level")
    spec = _spec(LOADER, "gain")
    for raw in (0.0, 0.1, 1.0, 1.25, 2.0, 5.0, -0.5):
        decoded = cc_mapping.decode_value(raw, mapping, spec)
        assert decoded == (raw, raw, raw)
        assert cc_mapping.encode_value(decoded, mapping, spec) == pytest.approx(raw)
    with pytest.raises(params.CCEncodeError) as info:
        cc_mapping.encode_value((1.0, 2.0, 1.0), mapping, spec)
    assert info.value.reason_code == "rgb_not_uniform"
    with pytest.raises(params.CCDecodeError) as info:
        cc_mapping.decode_value(float("inf"), mapping, spec)
    assert info.value.reason_code == "non_finite"


def test_identity_float_plus_one_and_scale_two():
    gamma = _mapping(LOADER, "aiColorCorrect", "gamma")
    gamma_spec = _spec(LOADER, "gamma")
    assert cc_mapping.decode_value(2.2, gamma, gamma_spec) == pytest.approx(2.2)
    assert cc_mapping.encode_value(2.2, gamma, gamma_spec) == pytest.approx(2.2)
    with pytest.raises(params.CCValueError) as info:
        cc_mapping.encode_value(0.0, gamma, gamma_spec)
    assert info.value.reason_code == "gamma_non_positive"
    with pytest.raises(params.CCValueError) as info:
        cc_mapping.decode_value(-1.0, gamma, gamma_spec)
    assert info.value.reason_code == "gamma_non_positive"

    vray_sat = _mapping(LOADER, "VRayColorCorrection", "saturation")
    sat_spec = _spec(LOADER, "saturation")
    for raw, expected in [(-1.0, 0.0), (-0.5, 0.5), (0.0, 1.0),
                          (0.5, 1.5), (1.0, 2.0)]:
        assert cc_mapping.decode_value(raw, vray_sat, sat_spec) == pytest.approx(expected)
        assert cc_mapping.encode_value(expected, vray_sat, sat_spec) == pytest.approx(raw)
    with pytest.raises(params.CCEncodeError) as info:
        cc_mapping.encode_value(3.0, vray_sat, sat_spec)
    assert info.value.reason_code == "out_of_range"

    redshift_contrast = _mapping(
        LOADER, "RedshiftColorCorrection", "contrast")
    contrast_spec = _spec(LOADER, "contrast")
    assert cc_mapping.decode_value(0.5, redshift_contrast, contrast_spec) == pytest.approx(1.0)
    assert cc_mapping.decode_value(0.0, redshift_contrast, contrast_spec) == pytest.approx(0.0)
    assert cc_mapping.encode_value(1.0, redshift_contrast, contrast_spec) == pytest.approx(0.5)
    with pytest.raises(params.CCEncodeError) as info:
        cc_mapping.encode_value(2.5, redshift_contrast, contrast_spec)
    assert info.value.reason_code == "out_of_range"


def test_pow2_stops_decode_encode_zero_negative_hdr_and_errors():
    mapping = _mapping(LOADER, "aiColorCorrect", "gain", "exposure")
    spec = _spec(LOADER, "gain")
    for stops, gain in [(-3.0, 0.125), (-1.0, 0.5), (0.0, 1.0),
                        (1.0, 2.0), (2.0, 4.0), (3.0, 8.0)]:
        assert cc_mapping.decode_value(stops, mapping, spec) == pytest.approx((gain,) * 3)
        assert cc_mapping.encode_value((gain, gain, gain), mapping, spec) == pytest.approx(stops)
    for gain in (0.1, 0.5, 1.25, 5.0):
        raw = cc_mapping.encode_value((gain,) * 3, mapping, spec)
        assert cc_mapping.decode_value(raw, mapping, spec) == pytest.approx((gain,) * 3)
    with pytest.raises(params.CCEncodeError) as info:
        cc_mapping.encode_value((-1.0, -1.0, -1.0), mapping, spec)
    assert info.value.reason_code == "non_positive_gain"
    with pytest.raises(params.CCEncodeError) as info:
        cc_mapping.encode_value((2.0, 2.0, 3.0), mapping, spec)
    assert info.value.reason_code == "rgb_not_uniform"
    with pytest.raises(params.CCDecodeError) as info:
        cc_mapping.decode_value(4096.0, mapping, spec)
    assert info.value.reason_code == "non_finite"


def test_pow2_stops_range_limit():
    mapping = CCParamMapping(
        parameter="gain", attribute="exposure", type="float",
        encoding="pow2_stops", range=(-10.0, 10.0))
    spec = _spec(LOADER, "gain")
    with pytest.raises(params.CCEncodeError) as info:
        cc_mapping.encode_value((2.0 ** 11,) * 3, mapping, spec)
    assert info.value.reason_code == "out_of_range"


def test_hue_degrees_roundtrip_period_center_and_range():
    hue_spec = _spec(LOADER, "hue")
    arnold = _mapping(LOADER, "aiColorCorrect", "hue")
    for raw in (-1.0, -0.5, -0.25, 0.0, 0.25, 0.5, 1.0):
        degrees = cc_mapping.decode_value(raw, arnold, hue_spec)
        assert degrees == pytest.approx(raw * 360.0)
        assert cc_mapping.encode_value(degrees, arnold, hue_spec) == pytest.approx(raw)
    # 90 degrees is 0.25 turns in Arnold, never the old 0.5 half-turn bug.
    assert cc_mapping.encode_value(90.0, arnold, hue_spec) == pytest.approx(0.25)

    centered = CCParamMapping(
        parameter="hue", attribute="hue", type="float",
        encoding="hue_degrees", period=360.0, center=10.0,
        range=(0.0, 360.0))
    assert cc_mapping.decode_value(10.0, centered, hue_spec) == pytest.approx(0.0)
    assert cc_mapping.decode_value(40.0, centered, hue_spec) == pytest.approx(30.0)
    assert cc_mapping.encode_value(0.0, centered, hue_spec) == pytest.approx(10.0)
    assert cc_mapping.encode_value(30.0, centered, hue_spec) == pytest.approx(40.0)

    maya = _mapping(LOADER, "colorCorrect", "hue")
    assert cc_mapping.encode_value(-30.0, maya, hue_spec) == pytest.approx(330.0)
    assert cc_mapping.encode_value(30.0, maya, hue_spec) == pytest.approx(30.0)
    assert cc_mapping.encode_value(0.0, maya, hue_spec) == pytest.approx(0.0)

    no_range = CCParamMapping(
        parameter="hue", attribute="hue", type="float",
        encoding="hue_degrees", period=360.0, center=0.0)
    assert cc_mapping.decode_value(42.0, no_range, hue_spec) == pytest.approx(42.0)
    assert cc_mapping.encode_value(-7.0, no_range, hue_spec) == pytest.approx(-7.0)

    one_sided_low = CCParamMapping(
        parameter="hue", attribute="hue", type="float",
        encoding="hue_degrees", period=360.0, center=0.0,
        range=(0.0, None))
    assert cc_mapping.encode_value(-30.0, one_sided_low, hue_spec) == pytest.approx(330.0)

    narrow = CCParamMapping(
        parameter="hue", attribute="hue", type="float",
        encoding="hue_degrees", period=360.0, center=0.0,
        range=(0.0, 100.0))
    with pytest.raises(params.CCEncodeError) as info:
        cc_mapping.encode_value(180.0, narrow, hue_spec)
    assert info.value.reason_code == "hue_unreachable"


def test_hue_across_real_configs():
    hue_spec = _spec(LOADER, "hue")
    mappings = {
        "redshift": _mapping(LOADER, "RedshiftColorCorrection", "hue"),
        "arnold": _mapping(LOADER, "aiColorCorrect", "hue"),
        "maya": _mapping(LOADER, "colorCorrect", "hue"),
        "vray": _mapping(LOADER, "VRayColorCorrection", "hue", "hue_shift"),
    }
    samples = {
        "maya": (0, 30, 90, 180, 270, 340),
        "arnold": (-1, -0.5, 0, 0.25, 0.5, 1),
        "redshift": (0, 30, 90, 180, 270, 340),
        "vray": (-180, -90, 0, 90, 180),
    }
    for renderer, values in samples.items():
        for value in values:
            degrees = cc_mapping.decode_value(value, mappings[renderer], hue_spec)
            assert cc_mapping.encode_value(
                degrees, mappings[renderer], hue_spec) == pytest.approx(value)
    assert cc_mapping.encode_value(30.0, mappings["arnold"], hue_spec) == pytest.approx(30.0 / 360.0)
    assert cc_mapping.encode_value(30.0, mappings["vray"], hue_spec) == pytest.approx(30.0)


def test_rounded_reference_combination_values():
    """Spot-check fixed values from the Phase 2B reference model tables."""
    gain_spec = _spec(LOADER, "gain")
    multiply = _mapping(LOADER, "aiColorCorrect", "gain", "multiply")
    exposure = _mapping(LOADER, "aiColorCorrect", "gain", "exposure")
    assert cc_mapping.encode_value((2.0, 1.0, 0.5), multiply, gain_spec) == (
        2.0, 1.0, 0.5)
    assert cc_mapping.decode_value(math.log2(1.25), exposure, gain_spec) == pytest.approx((1.25,) * 3)
    assert cc_mapping.decode_value(1.25, _mapping(
        LOADER, "RedshiftColorCorrection", "gain"), gain_spec) == pytest.approx((1.25,) * 3)


# --------------------------------------------------------------------------- #
# Read state and source evaluation
# --------------------------------------------------------------------------- #

def test_observe_parameter_states():
    mapping = _mapping(LOADER, "aiColorCorrect", "gamma")
    spec = _spec(LOADER, "gamma")

    missing = cc_mapping.observe_parameter(mapping, None, spec)
    assert missing.state == params.ReadState.MISSING
    assert missing.reason_code == "missing_attribute"

    read_failed = cc_mapping.observe_parameter(
        mapping, RawObservation("gamma", state="read_failed",
                                reason_code="read_failed",
                                detail="locked"), spec)
    assert read_failed.state == params.ReadState.READ_FAILED
    assert read_failed.reason_code == "read_failed"

    driven = cc_mapping.observe_parameter(
        mapping, RawObservation("gamma", state="driven",
                                detail="driver cannot be preserved"), spec)
    assert driven.state == params.ReadState.DRIVEN
    assert driven.reason_code == "driven"

    nonfinite = cc_mapping.observe_parameter(
        mapping, RawObservation("gamma", state="ok", raw=float("nan")), spec)
    assert nonfinite.state == params.ReadState.READ_FAILED
    assert nonfinite.reason_code == "non_finite"

    bad_shape = cc_mapping.observe_parameter(
        mapping, RawObservation("gamma", state="ok", raw=(1.0, 2.0)), spec)
    assert bad_shape.state == params.ReadState.READ_FAILED
    assert bad_shape.reason_code == "invalid_shape"

    neutral = cc_mapping.observe_parameter(
        mapping, RawObservation("gamma", state="ok", raw=1.0), spec)
    assert neutral.state == params.ReadState.OK_NEUTRAL
    assert neutral.value == 1.0

    invalid_gamma = cc_mapping.observe_parameter(
        mapping, RawObservation("gamma", state="ok", raw=-1.0), spec)
    assert invalid_gamma.state == params.ReadState.OK_NON_NEUTRAL
    assert invalid_gamma.reason_code == "gamma_non_positive"


def test_select_source_mode_matches_updated_and_reports_unknown():
    config = LOADER.get_cc_config_by_node_type("RedshiftColorCorrection")
    mode, issues = cc_mapping.select_source_mode(
        config, "cc1", _switches(xsiMode=False, updatedMode=True))
    assert mode.id == "updated" and issues == ()

    mode, issues = cc_mapping.select_source_mode(
        config, "cc1", _switches(xsiMode=False, updatedMode=False))
    assert mode.id == "default" and issues == ()

    mode, issues = cc_mapping.select_source_mode(
        config, "cc1", _switches(xsiMode=True, updatedMode=False))
    assert mode is None
    assert issues[0].reason_code == "no_mode_match"
    assert "xsiMode" in issues[0].message

    mode, issues = cc_mapping.select_source_mode(
        config, "cc1", _switches(xsiMode=False))
    assert mode is None
    assert issues[0].reason_code == "switch_missing"
    assert issues[0].parameter == "updatedMode"

    mode, issues = cc_mapping.select_source_mode(
        config, "cc1", {
            "xsiMode": SwitchReading("xsiMode", state="driven"),
            "updatedMode": SwitchReading("updatedMode", state="ok", value=False),
        })
    assert mode is None
    assert issues[0].reason_code == "switch_driven"
    assert "driver cannot be preserved" in issues[0].message

    mode, issues = cc_mapping.select_source_mode(
        config, "cc1", {
            "xsiMode": SwitchReading("xsiMode", state="read_failed",
                                     detail="locked"),
            "updatedMode": SwitchReading("updatedMode", state="ok", value=False),
        })
    assert mode is None
    assert issues[0].reason_code == "switch_read_failed"


def test_select_source_mode_reports_unsupported_printer_lights():
    config = LOADER.get_cc_config_by_node_type("VRayColorCorrection")
    mode, issues = cc_mapping.select_source_mode(
        config, "cc1", _switches(lightness_mode=1, adv_exposure_mode=2))
    assert mode is None
    assert issues[0].reason_code == "unsupported_mode"
    assert "Printer Lights" in issues[0].message


def test_select_source_mode_ambiguous_guard():
    config = SimpleNamespace(modes=(
        CCMode("a", (), None, ()),
        CCMode("b", (), None, ()),
    ))
    mode, issues = cc_mapping.select_source_mode(config, "cc1", {})
    assert mode is None
    assert issues[0].reason_code == "ambiguous_mode"


def test_evaluate_source_redshift_level_and_detection_only_params():
    config = LOADER.get_cc_config_by_node_type("RedshiftColorCorrection")
    switches = _switches(xsiMode=False, updatedMode=True)
    analysis = cc_mapping.evaluate_source(
        config, "cc1", switches,
        _raw_obs({"level": 2.0, "gamma": 1.0, "contrast": 0.5,
                  "saturation": 1.0, "hue": 0.0}))
    assert analysis.mode.id == "updated"
    assert analysis.issues == ()
    assert set(analysis.parameters) == {"gain"}
    assert analysis.parameters["gain"].value == (2.0, 2.0, 2.0)
    assert any(item[0] == "gamma" for item in analysis.omitted_neutral)

    analysis = cc_mapping.evaluate_source(
        config, "cc1", switches,
        _raw_obs({"level": 0.0, "gamma": 1.0, "contrast": 0.5,
                  "saturation": 1.0, "hue": 0.0}))
    assert analysis.parameters["gain"].value == (0.0, 0.0, 0.0)

    analysis = cc_mapping.evaluate_source(
        config, "cc1", switches,
        _raw_obs({"level": 2.0, "gamma": 1.0, "contrast": 0.5,
                  "saturation": 0.7, "hue": 30.0}))
    assert set(analysis.parameters) == {"gain", "saturation"}
    assert analysis.parameters["saturation"].value == pytest.approx(0.7)
    reasons = {(issue.parameter, issue.reason_code) for issue in analysis.issues}
    assert ("hue", "not_writable") in reasons
    assert all(issue.target_renderer == "" for issue in analysis.issues)


def test_evaluate_source_arnold_combines_duplicate_gain_and_offset():
    config = LOADER.get_cc_config_by_node_type("aiColorCorrect")
    values = {
        "multiply": (0.5, 1.0, 2.0),
        "exposure": 1.0,
        "add": (0.1, 0.2, 0.3),
        "gamma": 1.0,
        "contrastPivot": 0.18,
        "contrast": 1.0,
        "saturation": 0.7,
        "hueShift": 0.25,
    }
    analysis = cc_mapping.evaluate_source(
        config, "cc1", {}, _raw_obs(values))
    assert analysis.issues == ()
    assert analysis.parameters["gain"].value == pytest.approx((1.0, 2.0, 4.0))
    assert analysis.parameters["offset"].value == pytest.approx((0.1, 0.2, 0.3))
    assert analysis.parameters["saturation"].value == pytest.approx(0.7)
    assert analysis.parameters["saturation"].algorithm == "hsv_scale"
    assert analysis.parameters["hue"].value == pytest.approx(90.0)
    assert analysis.parameters["hue"].algorithm == "hsv_rotation"
    assert analysis.omitted_neutral == (("gamma", "gamma", 1.0),) or \
        any(item[0] == "gamma" for item in analysis.omitted_neutral)


def test_evaluate_source_contrast_pivot_pair_rules():
    arnold = LOADER.get_cc_config_by_node_type("aiColorCorrect")
    values = {
        "multiply": (1.0, 1.0, 1.0), "exposure": 0.0,
        "add": (0.0, 0.0, 0.0), "gamma": 1.0,
        "contrastPivot": 0.5, "contrast": 2.0,
        "saturation": 1.0, "hueShift": 0.0,
    }
    analysis = cc_mapping.evaluate_source(
        arnold, "cc1", {}, _raw_obs(values))
    assert analysis.issues == ()
    assert analysis.parameters["contrast"].value == pytest.approx(2.0)
    assert analysis.parameters["contrast"].algorithm == "linear"
    assert analysis.parameters["contrast_pivot"].value == pytest.approx(0.5)

    values["contrast"] = 1.0
    values["contrastPivot"] = 0.5
    analysis = cc_mapping.evaluate_source(
        arnold, "cc1", {},
        _raw_obs(values, contrastPivot=RawObservation(
            "contrastPivot", state="driven")))
    assert analysis.issues == ()
    assert "contrast" not in analysis.parameters
    assert "contrast_pivot" not in analysis.parameters

    values["contrast"] = 2.0
    analysis = cc_mapping.evaluate_source(
        arnold, "cc1", {},
        _raw_obs(values, contrastPivot=RawObservation(
            "contrastPivot", state="driven")))
    assert set(analysis.parameters) == set()
    assert any(issue.parameter == "contrast_pivot"
               and issue.reason_code == "driven" for issue in analysis.issues)

    vray = LOADER.get_cc_config_by_node_type("VRayColorCorrection")
    analysis = cc_mapping.evaluate_source(
        vray, "cc1", _switches(lightness_mode=0, adv_exposure_mode=0),
        _raw_obs({"brightness": 0.0, "contrast": 1.5,
                  "saturation": 0.0, "hue_shift": 0.0}))
    assert analysis.issues == ()
    assert analysis.parameters["contrast"].value == pytest.approx(1.5)
    assert analysis.parameters["contrast_pivot"].value == pytest.approx(0.5)

    analysis = cc_mapping.evaluate_source(
        vray, "cc1", _switches(lightness_mode=1, adv_exposure_mode=0),
        _raw_obs({"adv_brightness": 1.0, "adv_offset": 0.0,
                  "adv_contrast": 1.5, "saturation": 0.0,
                  "hue_shift": 0.0}))
    assert any(issue.parameter == "contrast"
               and issue.reason_code == "approximate_rule"
               for issue in analysis.issues)


def test_evaluate_source_maya_all_non_neutral_mappings_are_report_only():
    config = LOADER.get_cc_config_by_node_type("colorCorrect")
    analysis = cc_mapping.evaluate_source(
        config, "cc1", {},
        _raw_obs({"valGain": 2.0, "colOffset": (0.1, 0.2, 0.3),
                  "satGain": 0.5, "hueShift": 30.0}))
    assert analysis.parameters == {}
    reasons = {(issue.parameter, issue.reason_code) for issue in analysis.issues}
    assert ("gain", "not_writable") in reasons
    assert ("offset", "not_writable") in reasons
    assert ("saturation", "unsupported_algorithm") in reasons
    assert ("hue", "unsupported_algorithm") in reasons


def test_evaluate_source_read_failures_and_driven_do_not_propagate():
    config = LOADER.get_cc_config_by_node_type("aiColorCorrect")
    values = {
        "multiply": (1.0, 1.0, 1.0), "exposure": 0.0,
        "add": (0.0, 0.0, 0.0), "gamma": 1.0,
        "contrastPivot": 0.18, "contrast": 1.0,
        "saturation": 0.7, "hueShift": 0.0,
    }
    analysis = cc_mapping.evaluate_source(
        config, "cc1", {},
        _raw_obs(values,
                 gamma=RawObservation("gamma", state="missing"),
                 saturation=RawObservation("saturation", state="driven")))
    assert set(analysis.parameters) == set()
    reasons = {(issue.parameter, issue.reason_code) for issue in analysis.issues}
    assert ("gamma", "missing_attribute") in reasons
    assert ("saturation", "driven") in reasons
    assert any("driver cannot be preserved" in issue.message
               for issue in analysis.issues)

    analysis = cc_mapping.evaluate_source(
        config, "cc1", {},
        _raw_obs(values, multiply=RawObservation(
            "multiply", state="ok", raw=(float("nan"), 1.0, 1.0))))
    assert any(issue.parameter == "gain"
               and issue.reason_code == "non_finite" for issue in analysis.issues)
    assert "gain" not in analysis.parameters


def test_evaluate_source_duplicate_single_mapping_is_config_error():
    spec = CCParameterSpec("gamma", "float", 1.0, "single")
    mapping = CCParamMapping("gamma", "gamma", "float", "identity_float")
    mode = CCMode("default", (), None, (mapping, mapping))
    config = SimpleNamespace(
        modes=(mode,), parameters={"gamma": spec},
    )
    with pytest.raises(params.CCConfigurationError):
        cc_mapping.evaluate_source(
            config, "cc1", {},
            _raw_obs({"gamma": 2.0}))


# --------------------------------------------------------------------------- #
# Target planning
# --------------------------------------------------------------------------- #

def _common(parameter, value, algorithm=None):
    return {parameter: CommonParameterValue(
        name=parameter, value=value, algorithm=algorithm)}


def test_target_plan_redshift_level_to_arnold_resets_other_gain_path():
    config = LOADER.get_cc_target_config("arnold")
    plan = cc_mapping.plan_target_params(
        config, "cc1", _common("gain", (2.0, 2.0, 2.0)), "arnold")
    assert plan.mode.id == "default"
    assert plan.issues == ()
    assert [(op.parameter, op.mapping.attribute, op.raw, op.is_reset)
            for op in plan.operations] == [
        ("gain", "exposure", 0.0, True),
        ("gain", "multiply", (2.0, 2.0, 2.0), False),
    ]


def test_target_plan_rs_level_supported_for_all_targets():
    common = _common("gain", (2.0, 2.0, 2.0))
    vray = cc_mapping.plan_target_params(
        LOADER.get_cc_target_config("vray"), "cc1", common, "vray")
    assert vray.mode.id == "advanced_gain"
    assert [(op.mapping.attribute, op.raw) for op in vray.operations] == [
        ("adv_brightness", 2.0)]
    redshift = cc_mapping.plan_target_params(
        LOADER.get_cc_target_config("redshift"), "cc1", common, "redshift")
    assert [(op.mapping.attribute, op.raw) for op in redshift.operations] == [
        ("level", 2.0)]
    arnold = cc_mapping.plan_target_params(
        LOADER.get_cc_target_config("arnold"), "cc1", common, "arnold")
    assert any(op.mapping.attribute == "multiply" and not op.is_reset
               for op in arnold.operations)


def test_target_plan_vray_mode_coverage_and_tie_order():
    config = LOADER.get_cc_target_config("vray")
    offset_only = cc_mapping.plan_target_params(
        config, "cc1", _common("offset", (0.2, 0.2, 0.2)), "vray")
    assert offset_only.mode.id == "advanced_gain"
    assert offset_only.operations[0].mapping.attribute == "adv_offset"

    standard_full = cc_mapping.plan_target_params(
        config, "cc1", {
            "offset": CommonParameterValue("offset", (0.2, 0.2, 0.2)),
            "contrast": CommonParameterValue(
                "contrast", 1.5, algorithm="linear"),
            "contrast_pivot": CommonParameterValue("contrast_pivot", 0.5),
            "saturation": CommonParameterValue(
                "saturation", 1.5, algorithm="midpoint_scale"),
        }, "vray")
    assert standard_full.mode.id == "standard"
    assert standard_full.issues == ()
    assert [(op.mapping.attribute, op.raw) for op in standard_full.operations] == [
        ("brightness", 0.2),
        ("contrast", 1.5),
        ("saturation", 0.5),
    ]


def test_target_plan_algorithm_families_are_not_interchanged():
    vray_sat = _common("saturation", 1.5, algorithm="midpoint_scale")
    arnold = cc_mapping.plan_target_params(
        LOADER.get_cc_target_config("arnold"), "cc1", vray_sat, "arnold")
    assert arnold.operations == ()
    assert any(issue.parameter == "saturation"
               and issue.reason_code == "algorithm_mismatch"
               for issue in arnold.issues)
    assert arnold.issues[0].target_renderer == "arnold"
    assert arnold.issues[0].raw == 1.5

    arnold_sat = _common("saturation", 0.7, algorithm="hsv_scale")
    redshift = cc_mapping.plan_target_params(
        LOADER.get_cc_target_config("redshift"), "cc1", arnold_sat,
        "redshift")
    assert redshift.operations == ()
    issue = redshift.issues[0]
    assert issue.reason_code == "not_writable"
    assert issue.parameter == "saturation"
    assert issue.attribute == "saturation"
    assert "0.7" in issue.message


def test_target_plan_contrast_pivot_fixed_and_writable():
    arnold_config = LOADER.get_cc_target_config("arnold")
    common = {
        "contrast": CommonParameterValue("contrast", 1.5, algorithm="linear"),
        "contrast_pivot": CommonParameterValue("contrast_pivot", 0.5),
    }
    plan = cc_mapping.plan_target_params(arnold_config, "cc1", common, "arnold")
    assert plan.issues == ()
    assert [(op.parameter, op.mapping.attribute, op.raw)
            for op in plan.operations] == [
        ("contrast_pivot", "contrastPivot", 0.5),
        ("contrast", "contrast", 1.5),
    ]

    vray_config = LOADER.get_cc_target_config("vray")
    plan = cc_mapping.plan_target_params(vray_config, "cc1", common, "vray")
    assert plan.mode.id == "standard"
    assert plan.issues == ()
    assert [(op.parameter, op.mapping.attribute, op.raw)
            for op in plan.operations] == [
        ("contrast", "contrast", 1.5),
    ]

    mismatched = {
        "contrast": CommonParameterValue("contrast", 1.5, algorithm="linear"),
        "contrast_pivot": CommonParameterValue("contrast_pivot", 0.3),
    }
    standard_only = _mode_config(LOADER, "VRayColorCorrection", ["standard"])
    plan = cc_mapping.plan_target_params(
        standard_only, "cc1", mismatched, "vray")
    assert plan.operations == ()
    assert any(issue.parameter == "contrast"
               and issue.reason_code == "pivot_mismatch"
               for issue in plan.issues)

    missing_pivot = {
        "contrast": CommonParameterValue("contrast", 1.5, algorithm="linear"),
    }
    plan = cc_mapping.plan_target_params(
        arnold_config, "cc1", missing_pivot, "arnold")
    assert plan.operations == ()
    assert any(issue.reason_code == "pivot_missing" for issue in plan.issues)


def test_target_plan_unrepresentable_rgb_and_no_mutation():
    config = LOADER.get_cc_target_config("redshift")
    before = dict(config.parameters)
    plan = cc_mapping.plan_target_params(
        config, "cc1", _common("gain", (1.0, 2.0, 3.0)), "redshift")
    assert plan.operations == ()
    issue = plan.issues[0]
    assert issue.reason_code == "rgb_not_uniform"
    assert issue.parameter == "gain"
    assert issue.raw == (1.0, 2.0, 3.0)
    assert issue.target_renderer == "redshift"
    assert config.parameters == before
    assert "__result__" not in config.parameters


def test_target_plan_hue_representable_vs_detection_only_target():
    vray = LOADER.get_cc_target_config("vray")
    plan = cc_mapping.plan_target_params(
        vray, "cc1",
        _common("hue", 180.0, algorithm="hsv_rotation"), "vray")
    assert plan.mode.id == "standard"
    assert plan.operations[0].mapping.attribute == "hue_shift"
    assert plan.operations[0].raw == pytest.approx(180.0)

    redshift = LOADER.get_cc_target_config("redshift")
    plan = cc_mapping.plan_target_params(
        redshift, "cc1",
        _common("hue", 180.0, algorithm="hsv_rotation"), "redshift")
    assert plan.operations == ()
    assert plan.issues[0].reason_code == "not_writable"

    # Null common parameters produce no writes and no issues.
    plan = cc_mapping.plan_target_params(vray, "cc1", {}, "vray")
    assert plan.operations == () and plan.issues == ()


def test_target_plan_without_target_mode_is_critical_error():
    config = _mode_config(LOADER, "VRayColorCorrection", [])
    config.target_mode_configs = ()
    config.target_modes = ()
    with pytest.raises(CCModeError):
        cc_mapping.plan_target_params(config, "cc1", {}, "vray")


# --------------------------------------------------------------------------- #
# Guarded Redshift updated scope and derived target outputs
# --------------------------------------------------------------------------- #

def _redshift_updated(**overrides):
    config = LOADER.get_cc_config_by_node_type("RedshiftColorCorrection")
    values = {
        "level": 1.0, "gamma": 1.0, "contrast": 0.5,
        "saturation": 1.0, "hue": 0.0,
    }
    values.update(overrides)
    switches = _switches(xsiMode=False, updatedMode=True)
    analysis = cc_mapping.evaluate_source(
        config, "cc1", switches, _raw_obs(values))
    return analysis


def _plan(target_renderer, analysis):
    return cc_mapping.plan_target_params(
        LOADER.get_cc_target_config(target_renderer), "cc1",
        analysis.parameters, target_renderer,
        unavailable_parameters=analysis.unavailable_parameters)


def _ops_by_attr(plan):
    return {op.mapping.attribute: op.raw for op in plan.operations}


def test_redshift_updated_desaturation_to_arnold_alongside_gain():
    analysis = _redshift_updated(level=2.0, saturation=0.7)
    assert analysis.issues == ()
    assert analysis.parameters["gain"].value == (2.0, 2.0, 2.0)
    assert analysis.parameters["saturation"].value == pytest.approx(0.7)
    plan = _plan("arnold", analysis)
    assert plan.mode.id == "default"
    assert plan.issues == ()
    assert [(op.parameter, op.mapping.attribute, op.raw, op.is_reset)
            for op in plan.operations] == [
        ("gain", "exposure", 0.0, True),
        ("gain", "multiply", (2.0, 2.0, 2.0), False),
        ("saturation", "saturation", 0.7, False),
    ]

    full_desaturation = _redshift_updated(level=1.0, saturation=0.0)
    assert full_desaturation.issues == ()
    assert full_desaturation.parameters["saturation"].value == 0.0
    assert _ops_by_attr(_plan("arnold", full_desaturation))[
        "saturation"] == 0.0

    neutral_saturation = _redshift_updated(level=2.0, saturation=1.0)
    assert neutral_saturation.issues == ()
    assert "saturation" not in neutral_saturation.parameters


@pytest.mark.parametrize("saturation", [1.0001, 1.5, 2.0, 65535.0])
def test_redshift_updated_saturation_above_one_warns_keeps_gain(saturation):
    analysis = _redshift_updated(level=2.0, saturation=saturation)
    assert "saturation" not in analysis.parameters
    assert analysis.parameters["gain"].value == (2.0, 2.0, 2.0)
    issue = next(item for item in analysis.issues
                 if item.parameter == "saturation")
    assert issue.reason_code == "out_of_scope"
    plan = _plan("arnold", analysis)
    assert plan.issues == ()
    assert _ops_by_attr(plan) == {
        "exposure": 0.0, "multiply": (2.0, 2.0, 2.0)}


@pytest.mark.parametrize("saturation", [-0.5, -0.0001])
def test_redshift_updated_negative_saturation_warns_keeps_gain(saturation):
    analysis = _redshift_updated(level=2.0, saturation=saturation)
    assert "saturation" not in analysis.parameters
    assert analysis.parameters["gain"].value == (2.0, 2.0, 2.0)
    assert any(item.parameter == "saturation"
               and item.reason_code == "out_of_scope"
               for item in analysis.issues)


def test_redshift_updated_saturation_to_vray_warns_keeps_gain():
    analysis = _redshift_updated(level=2.0, saturation=0.7)
    assert analysis.issues == ()
    plan = _plan("vray", analysis)
    assert plan.mode.id == "advanced_gain"
    assert [(issue.parameter, issue.reason_code) for issue in plan.issues] == [
        ("saturation", "unsupported_algorithm")]
    assert [(op.parameter, op.mapping.attribute, op.raw)
            for op in plan.operations] == [
        ("gain", "adv_brightness", 2.0)]
    assert "saturation" not in _ops_by_attr(plan)
    assert "adv_contrast" not in _ops_by_attr(plan)


def test_redshift_updated_negative_level_warns_and_keeps_no_parameters():
    analysis = _redshift_updated(level=-1.0)
    assert analysis.parameters == {}
    issue = next(item for item in analysis.issues
                 if item.parameter == "gain")
    assert issue.reason_code == "out_of_scope"
    assert _plan("arnold", analysis).operations == ()
    assert _plan("vray", analysis).operations == ()


@pytest.mark.parametrize("gamma", [1.5, 2.0])
@pytest.mark.parametrize("level", [1.0, 1.25, 2.0])
def test_redshift_updated_gamma_to_arnold_exact_measured_grid(gamma, level):
    analysis = _redshift_updated(level=level, gamma=gamma)
    assert analysis.issues == ()
    assert analysis.parameters["gamma"].value == gamma
    if level == 1.0:
        assert set(analysis.parameters) == {"gamma"}
    else:
        assert analysis.parameters["gain"].value == (level, level, level)
    plan = _plan("arnold", analysis)
    assert plan.mode.id == "default"
    assert plan.issues == ()
    ops = _ops_by_attr(plan)
    assert ops["gamma"] == gamma
    if level == 1.0:
        assert set(ops) == {"gamma"}
    else:
        assert ops == {
            "exposure": 0.0,
            "multiply": (level, level, level),
            "gamma": gamma,
        }


@pytest.mark.parametrize("gamma", [1.5, 2.0])
@pytest.mark.parametrize("level", [1.0, 1.25, 2.0])
def test_redshift_updated_gamma_to_vray_exact_measured_grid(gamma, level):
    analysis = _redshift_updated(level=level, gamma=gamma)
    assert analysis.issues == ()
    plan = _plan("vray", analysis)
    assert plan.mode.id == "advanced_gain"
    assert plan.issues == ()
    assert [(op.parameter, op.mapping.attribute, op.raw, op.is_reset)
            for op in plan.operations] == [
        ("gamma", "adv_contrast", gamma, False),
        ("gamma", "adv_base", 1.0, False),
        ("gamma", "adv_brightness", level ** gamma, False),
    ]
    assert sum(1 for op in plan.operations
               if op.mapping.attribute == "adv_brightness") == 1
    assert "adv_offset" not in _ops_by_attr(plan)
    assert "brightness" not in _ops_by_attr(plan)


def test_redshift_updated_neutral_level_one_gamma_vray_keeps_brightness_one():
    analysis = _redshift_updated(level=1.0, gamma=2.0)
    assert analysis.issues == ()
    assert analysis.parameters == {
        "gamma": analysis.parameters["gamma"],
    }
    plan = _plan("vray", analysis)
    assert plan.issues == ()
    assert _ops_by_attr(plan) == {
        "adv_contrast": 2.0,
        "adv_base": 1.0,
        "adv_brightness": 1.0,
    }


@pytest.mark.parametrize("gamma", [0.5, 1.2, 1.49, 2.01, 2.2, 3.0])
def test_redshift_updated_unmeasured_gamma_warns_keeps_gain(gamma):
    analysis = _redshift_updated(level=2.0, gamma=gamma)
    assert "gamma" not in analysis.parameters
    assert analysis.parameters["gain"].value == (2.0, 2.0, 2.0)
    assert any(item.parameter == "gamma"
               and item.reason_code == "out_of_scope"
               for item in analysis.issues)
    arnold = _plan("arnold", analysis)
    assert arnold.issues == ()
    assert _ops_by_attr(arnold) == {
        "exposure": 0.0, "multiply": (2.0, 2.0, 2.0)}
    vray = _plan("vray", analysis)
    assert vray.issues == ()
    assert _ops_by_attr(vray) == {"adv_brightness": 2.0}


@pytest.mark.parametrize("level", [0.0, 0.5, 1.1, 1.5, 2.5, 3.0, 5.0])
def test_redshift_updated_unmeasured_gamma_level_combination_warns(level):
    analysis = _redshift_updated(level=level, gamma=1.5)
    assert "gamma" not in analysis.parameters
    if level == 0.0:
        assert analysis.parameters["gain"].value == (0.0, 0.0, 0.0)
    else:
        assert analysis.parameters["gain"].value == (level, level, level)
    issue = next(item for item in analysis.issues
                 if item.parameter == "gamma")
    assert issue.reason_code == "unsupported_combination"
    arnold = _plan("arnold", analysis)
    assert arnold.issues == ()
    assert "gamma" not in _ops_by_attr(arnold)
    assert _ops_by_attr(arnold).get("multiply", (1.0, 1.0, 1.0)) == (
        level, level, level)
    vray = _plan("vray", analysis)
    assert vray.issues == ()
    assert _ops_by_attr(vray) == {"adv_brightness": level}


def test_redshift_updated_negative_gamma_warns_keeps_gain():
    analysis = _redshift_updated(level=2.0, gamma=-1.5)
    assert "gamma" not in analysis.parameters
    assert analysis.parameters["gain"].value == (2.0, 2.0, 2.0)
    assert any(item.parameter == "gamma"
               and item.reason_code == "gamma_non_positive"
               for item in analysis.issues)


def test_redshift_updated_gamma_plus_saturation_combo_warns_keeps_supported():
    analysis = _redshift_updated(level=2.0, gamma=1.5, saturation=0.7)
    assert analysis.issues == ()
    assert set(analysis.parameters) == {"gain", "gamma", "saturation"}
    arnold = _plan("arnold", analysis)
    assert [(issue.parameter, issue.reason_code) for issue in arnold.issues] == [
        ("gamma", "unsupported_combination")]
    assert _ops_by_attr(arnold) == {
        "exposure": 0.0,
        "multiply": (2.0, 2.0, 2.0),
        "saturation": 0.7,
    }
    vray = _plan("vray", analysis)
    assert [(issue.parameter, issue.reason_code) for issue in vray.issues] == [
        ("saturation", "unsupported_algorithm")]
    assert _ops_by_attr(vray) == {
        "adv_contrast": 1.5,
        "adv_base": 1.0,
        "adv_brightness": 2.0 ** 1.5,
    }


def test_redshift_updated_contrast_warns_keeps_other_parameters():
    analysis = _redshift_updated(
        level=1.25, gamma=1.5, saturation=0.7, contrast=0.1)
    assert set(analysis.parameters) == {"gain", "gamma", "saturation"}
    assert any(item.parameter == "contrast"
               and item.reason_code == "not_writable"
               for item in analysis.issues)
    arnold = _plan("arnold", analysis)
    assert [(issue.parameter, issue.reason_code) for issue in arnold.issues] == [
        ("gamma", "unsupported_combination")]
    assert _ops_by_attr(arnold) == {
        "exposure": 0.0,
        "multiply": (1.25, 1.25, 1.25),
        "saturation": 0.7,
    }
    vray = _plan("vray", analysis)
    assert [(issue.parameter, issue.reason_code) for issue in vray.issues] == [
        ("saturation", "unsupported_algorithm")]
    assert _ops_by_attr(vray) == {
        "adv_contrast": 1.5,
        "adv_base": 1.0,
        "adv_brightness": 1.25 ** 1.5,
    }


@pytest.mark.parametrize("case,contrast_raw,observation_state,expected_source_reason", [
    ("neutral", 0.5, "ok", None),
    ("not_writable", 0.2, "ok", "not_writable"),
    ("read_failed", 0.5, "read_failed", "read_failed"),
    ("driven", 0.5, "driven", "driven"),
    ("missing", 0.5, "missing", "missing_attribute"),
])
def test_redshift_updated_contrast_failure_blocks_arnold_gamma(
        case, contrast_raw, observation_state, expected_source_reason):
    config = LOADER.get_cc_config_by_node_type("RedshiftColorCorrection")
    values = {
        "level": 1.25, "gamma": 1.5, "contrast": contrast_raw,
        "saturation": 1.0, "hue": 0.0,
    }
    if observation_state == "ok":
        observations = _raw_obs(values)
    else:
        observations = _raw_obs(values, contrast=RawObservation(
            "contrast", state=observation_state))
    analysis = cc_mapping.evaluate_source(
        config, "cc1", _switches(xsiMode=False, updatedMode=True),
        observations)
    assert analysis.parameters["gamma"].value == pytest.approx(1.5)
    assert analysis.parameters["gain"].value == pytest.approx((1.25,) * 3)

    plan = _plan("arnold", analysis)
    ops = _ops_by_attr(plan)
    assert ops["exposure"] == 0.0
    assert ops["multiply"] == pytest.approx((1.25, 1.25, 1.25))

    if expected_source_reason is None:
        assert "contrast" not in analysis.unavailable_parameters
        assert plan.issues == ()
        assert ops["gamma"] == pytest.approx(1.5)
    else:
        assert {"contrast", "contrast_pivot"} <= analysis.unavailable_parameters
        assert "gamma" not in ops
        assert any(issue.reason_code == expected_source_reason
                   for issue in analysis.issues)
        assert [(issue.parameter, issue.reason_code)
                for issue in plan.issues] == [
            ("gamma", "unsupported_combination")]
        assert all(issue.critical is False for issue in plan.issues)


def test_redshift_updated_contrast_temporary_guard_blocks_arnold_gamma():
    config = LOADER.get_cc_config_by_node_type("RedshiftColorCorrection")
    updated = config.get_mode("updated")
    params = tuple(
        replace(mapping, writable=True,
                accepts=_accepts(values=(0.9,)))
        if mapping.parameter == "contrast" else mapping
        for mapping in updated.params)
    config = replace(config, modes=tuple(
        replace(mode, params=params) if mode.id == "updated" else mode
        for mode in config.modes))
    analysis = cc_mapping.evaluate_source(
        config, "cc1", _switches(xsiMode=False, updatedMode=True),
        _raw_obs({"level": 1.25, "gamma": 1.5, "contrast": 0.2,
                  "saturation": 1.0, "hue": 0.0}))

    assert "contrast" not in analysis.parameters
    assert {"contrast", "contrast_pivot"} <= analysis.unavailable_parameters
    assert any(issue.parameter == "contrast"
               and issue.reason_code == "out_of_scope"
               for issue in analysis.issues)
    plan = _plan("arnold", analysis)
    ops = _ops_by_attr(plan)
    assert "gamma" not in ops
    assert ops == {"exposure": 0.0, "multiply": pytest.approx((1.25,) * 3)}
    assert [(issue.parameter, issue.reason_code)
            for issue in plan.issues] == [
        ("gamma", "unsupported_combination")]


def test_redshift_default_mode_does_not_enable_updated_scope():
    config = LOADER.get_cc_config_by_node_type("RedshiftColorCorrection")
    analysis = cc_mapping.evaluate_source(
        config, "cc1", _switches(xsiMode=False, updatedMode=False),
        _raw_obs({"level": 2.0, "gamma": 1.5, "contrast": 0.5,
                  "saturation": 0.7, "hue": 0.0}))
    assert set(analysis.parameters) == {"gain"}
    assert {(item.parameter, item.reason_code)
            for item in analysis.issues} == {
        ("gamma", "not_writable"),
        ("saturation", "not_writable"),
    }
    arnold = _plan("arnold", analysis)
    assert _ops_by_attr(arnold) == {
        "exposure": 0.0, "multiply": (2.0, 2.0, 2.0)}
    vray = _plan("vray", analysis)
    assert _ops_by_attr(vray) == {"adv_brightness": 2.0}


def test_redshift_unverified_mode_reports_without_parameters():
    config = LOADER.get_cc_config_by_node_type("RedshiftColorCorrection")
    analysis = cc_mapping.evaluate_source(
        config, "cc1", _switches(xsiMode=True, updatedMode=True),
        _raw_obs({"level": 2.0, "gamma": 1.5, "contrast": 0.5,
                  "saturation": 0.7, "hue": 0.0}))
    assert analysis.mode is None
    assert analysis.parameters == {}
    assert analysis.issues[0].reason_code == "no_mode_match"


def test_vray_derived_gamma_rule_is_excluded_from_source_decoding():
    config = LOADER.get_cc_config_by_node_type("VRayColorCorrection")
    analysis = cc_mapping.evaluate_source(
        config, "cc1", _switches(lightness_mode=1, adv_exposure_mode=0),
        _raw_obs({"adv_brightness": 1.25, "adv_offset": 0.0,
                  "adv_contrast": 1.5, "saturation": 0.0,
                  "hue_shift": 0.0}))
    assert "gamma" not in analysis.parameters
    assert analysis.parameters["gain"].value == (1.25, 1.25, 1.25)
    assert [(issue.parameter, issue.reason_code)
            for issue in analysis.issues] == [
        ("contrast", "approximate_rule")]


def test_vray_unrelated_power_contrast_remains_detection_only():
    common = {
        "contrast": CommonParameterValue(
            "contrast", 1.5, algorithm="power"),
        "gain": CommonParameterValue("gain", (2.0, 2.0, 2.0)),
    }
    vray = cc_mapping.plan_target_params(
        LOADER.get_cc_target_config("vray"), "cc1", common, "vray")
    assert vray.mode.id == "advanced_gain"
    assert _ops_by_attr(vray) == {"adv_brightness": 2.0}
    assert any(issue.parameter == "contrast"
               and issue.reason_code == "approximate_rule"
               for issue in vray.issues)

    # A V-Ray advanced_gain source must not interpret its power contrast as
    # the target-only Gamma mapping.
    source = LOADER.get_cc_config_by_node_type("VRayColorCorrection")
    analysis = cc_mapping.evaluate_source(
        source, "cc1", _switches(lightness_mode=1, adv_exposure_mode=0),
        _raw_obs({"adv_brightness": 2.0, "adv_offset": 0.0,
                  "adv_contrast": 1.5, "saturation": 0.0,
                  "hue_shift": 0.0}))
    assert set(analysis.parameters) == {"gain"}
    assert any(issue.parameter == "contrast"
               and issue.reason_code == "approximate_rule"
               for issue in analysis.issues)
    assert all(issue.parameter != "gamma" for issue in analysis.issues)


@pytest.mark.parametrize("mode_id,exposure_mode,neutral_brightness", [
    ("advanced_gain", 0, 1.0),
    ("advanced_fstops", 1, 0.0),
])
def test_vray_advanced_saturation_neutral_and_non_neutral_detection(
        mode_id, exposure_mode, neutral_brightness):
    config = LOADER.get_cc_config_by_node_type("VRayColorCorrection")
    mapping = next(item for item in config.get_mode(mode_id).params
                   if item.parameter == "saturation")
    assert mapping.writable is False
    assert mapping.algorithm == "unknown"

    switches = _switches(lightness_mode=1, adv_exposure_mode=exposure_mode)
    values = {
        "adv_brightness": neutral_brightness,
        "adv_offset": 0.0,
        "adv_contrast": 1.0,
        "saturation": 0.0,
        "hue_shift": 0.0,
    }
    neutral = cc_mapping.evaluate_source(
        config, "cc1", switches, _raw_obs(values))
    assert neutral.issues == ()
    assert neutral.parameters == {}
    assert ("saturation", "saturation", 0.0) in neutral.omitted_neutral

    for raw in (-1.0, -0.5, 0.5, 1.0):
        analysis = cc_mapping.evaluate_source(
            config, "cc1", switches, _raw_obs(dict(values, saturation=raw)))
        assert analysis.parameters == {}
        issue = next(item for item in analysis.issues
                     if item.parameter == "saturation")
        assert issue.reason_code == "unsupported_algorithm"
        assert issue.raw == raw
        assert issue.critical is False


def test_vray_gamma_combo_rejects_unmeasured_gain_and_offset_combos():
    config = LOADER.get_cc_target_config("vray")
    for common, expected_attr in (
        ({"gamma": CommonParameterValue("gamma", 1.5),
          "gain": CommonParameterValue("gain", (1.5, 1.5, 1.5))},
         "adv_brightness"),
        ({"gamma": CommonParameterValue("gamma", 1.5),
          "offset": CommonParameterValue("offset", (0.1, 0.1, 0.1))},
         "adv_offset"),
    ):
        plan = cc_mapping.plan_target_params(config, "cc1", common, "vray")
        assert any(issue.parameter == "gamma"
                   and issue.reason_code == "unsupported_combination"
                   for issue in plan.issues)
        ops = _ops_by_attr(plan)
        assert "adv_contrast" not in ops
        assert "adv_base" not in ops
        assert expected_attr in ops


@pytest.mark.parametrize("guard,expected_reason", [
    ("range", "out_of_scope"),
    ("values", "out_of_scope"),
    ("requires", "unsupported_combination"),
])
def test_source_accepts_rejection_blocks_target_dependency(
        guard, expected_reason):
    source_config = LOADER.get_cc_config_by_node_type("aiColorCorrect")
    if guard == "range":
        accepts = _accepts(value_range=(0.0, 0.5))
    elif guard == "values":
        accepts = _accepts(values=(0.5,))
    else:
        accepts = _accepts(requires={"saturation": (0.5,)})
    source_config = _with_accepts(source_config, "gain", accepts)
    analysis = _evaluate_arnold(
        source_config, contrast=1.0, gamma=1.0,
        multiply=(2.0, 2.0, 2.0), add=(0.2, 0.2, 0.2))

    assert "gain" not in analysis.parameters
    assert "gain" in analysis.unavailable_parameters
    assert set(analysis.parameters) == {"offset"}
    assert any(issue.parameter == "gain"
               and issue.reason_code == expected_reason
               for issue in analysis.issues)

    target_config = _with_accepts(
        LOADER.get_cc_target_config("arnold"), "gamma",
        _accepts(requires={"gain": (1.0,)}))
    common = dict(analysis.parameters)
    common["gamma"] = CommonParameterValue("gamma", 1.5)
    plan = cc_mapping.plan_target_params(
        target_config, "cc1", common, "arnold",
        unavailable_parameters=analysis.unavailable_parameters)

    assert _ops_by_attr(plan) == {"add": pytest.approx((0.2, 0.2, 0.2))}
    assert set(plan.supported_parameters) == {"offset"}
    assert [(issue.parameter, issue.reason_code)
            for issue in plan.issues] == [
        ("gamma", "unsupported_combination")]
    assert "'gain'" in plan.issues[0].detail
    assert "unavailable" in plan.issues[0].detail


@pytest.mark.parametrize("dependency,allowed", [
    ("contrast", (1.0,)),
    ("contrast_pivot", (0.5,)),
])
def test_formal_contrast_failure_blocks_ordinary_target_dependency(
        dependency, allowed):
    analysis = _redshift_updated(level=1.25, gamma=1.5, contrast=0.2)
    assert {"contrast", "contrast_pivot"} <= analysis.unavailable_parameters
    assert "gamma" in analysis.parameters

    target_config = _with_accepts(
        LOADER.get_cc_target_config("arnold"), "gamma",
        _accepts(requires={dependency: allowed}))
    plan = cc_mapping.plan_target_params(
        target_config, "cc1", analysis.parameters, "arnold",
        unavailable_parameters=analysis.unavailable_parameters)

    assert _ops_by_attr(plan) == {
        "exposure": 0.0, "multiply": pytest.approx((1.25,) * 3)}
    assert set(plan.supported_parameters) == {"gain"}
    assert [(issue.parameter, issue.reason_code)
            for issue in plan.issues] == [
        ("gamma", "unsupported_combination")]
    assert f"'{dependency}'" in plan.issues[0].detail
    assert "unavailable" in plan.issues[0].detail


def test_target_contrast_dependency_on_source_failed_ordinary_parameter():
    source_config = _with_accepts(
        LOADER.get_cc_config_by_node_type("aiColorCorrect"), "gain",
        _accepts(values=(0.5,)), attribute="multiply")
    analysis = _evaluate_arnold(
        source_config, contrast=2.0, contrastPivot=0.5, gamma=1.0,
        multiply=(2.0, 2.0, 2.0), add=(0.2, 0.2, 0.2))
    assert "gain" in analysis.unavailable_parameters
    assert {"contrast", "contrast_pivot", "offset"} <= set(analysis.parameters)

    target_config = _with_accepts(
        LOADER.get_cc_target_config("arnold"), "contrast",
        _accepts(requires={"gain": (1.0,)}))
    plan = cc_mapping.plan_target_params(
        target_config, "cc1", analysis.parameters, "arnold",
        unavailable_parameters=analysis.unavailable_parameters)

    assert _ops_by_attr(plan) == {"add": pytest.approx((0.2, 0.2, 0.2))}
    assert set(plan.supported_parameters) == {"offset"}
    assert [(issue.parameter, issue.reason_code)
            for issue in plan.issues] == [
        ("contrast", "unsupported_combination")]
    assert "'gain'" in plan.issues[0].detail
    assert "unavailable" in plan.issues[0].detail


def test_unavailable_dependency_with_neutral_default_stays_available():
    target_config = _with_accepts(
        LOADER.get_cc_target_config("arnold"), "gamma",
        _accepts(requires={"gain": (1.0,)}))
    common = {"gamma": CommonParameterValue("gamma", 1.5)}
    plan = cc_mapping.plan_target_params(
        target_config, "cc1", common, "arnold",
        unavailable_parameters=["offset"])

    assert plan.issues == ()
    assert _ops_by_attr(plan) == {"gamma": 1.5}
    assert set(plan.supported_parameters) == {"gamma"}


@pytest.mark.parametrize("parameter", ["gain", "offset"])
def test_partial_duplicate_failure_keeps_value_but_blocks_dependency(parameter):
    source_config = LOADER.get_cc_config_by_node_type("aiColorCorrect")
    if parameter == "gain":
        observations = _raw_obs(
            _arnold_source_values(
                contrast=1.0, gamma=1.0, multiply=(2.0, 2.0, 2.0)),
            exposure=RawObservation("exposure", state="read_failed"))
        expected = (2.0, 2.0, 2.0)
        allowed = 2.0
    else:
        mode = source_config.modes[0]
        offset_mapping = next(
            mapping for mapping in mode.params
            if mapping.parameter == "offset")
        extra = replace(offset_mapping, attribute="extraOffset")
        source_config = replace(
            source_config, modes=(replace(
                mode, params=tuple(mode.params) + (extra,)),))
        observations = _raw_obs(_arnold_source_values(
            contrast=1.0, gamma=1.0, add=(0.2, 0.2, 0.2)))
        expected = (0.2, 0.2, 0.2)
        allowed = 0.2

    analysis = cc_mapping.evaluate_source(
        source_config, "cc1", {}, observations)
    assert analysis.parameters[parameter].value == pytest.approx(expected)
    assert parameter in analysis.unavailable_parameters
    assert any(issue.parameter == parameter for issue in analysis.issues)

    target_config = _with_accepts(
        LOADER.get_cc_target_config("arnold"), "gamma",
        _accepts(requires={parameter: (allowed,)}))
    common = {
        parameter: analysis.parameters[parameter],
        "gamma": CommonParameterValue("gamma", 1.5),
    }
    plan = cc_mapping.plan_target_params(
        target_config, "cc1", common, "arnold",
        unavailable_parameters=analysis.unavailable_parameters)
    ops = _ops_by_attr(plan)

    if parameter == "gain":
        assert ops == {"exposure": 0.0, "multiply": pytest.approx(expected)}
    else:
        assert ops == {"add": pytest.approx(expected)}
    assert "gamma" not in ops
    assert set(plan.supported_parameters) == {parameter}
    assert [(issue.parameter, issue.reason_code)
            for issue in plan.issues] == [
        ("gamma", "unsupported_combination")]
    assert f"'{parameter}'" in plan.issues[0].detail
    assert "unavailable" in plan.issues[0].detail


def test_target_mode_blocks_do_not_leak_between_modes():
    base = _with_accepts(
        LOADER.get_cc_target_config("arnold"), "gamma",
        _accepts(requires={"gain": (2.0,)}))
    mode = base.get_mode(base.target_modes[0])
    reject_params = tuple(
        replace(mapping, accepts=_accepts(values=(0.5,)))
        if mapping.parameter == "gain" else mapping
        for mapping in mode.params)
    config = replace(
        base,
        modes=(
            replace(mode, id="reject_gain", params=reject_params),
            replace(mode, id="accept_gain"),
        ),
        target_modes=("reject_gain", "accept_gain"),
    )
    common = {
        "gain": CommonParameterValue("gain", (2.0, 2.0, 2.0)),
        "gamma": CommonParameterValue("gamma", 1.5),
    }
    source_unavailable = ["offset"]

    plan = cc_mapping.plan_target_params(
        config, "cc1", common, "arnold",
        unavailable_parameters=source_unavailable)

    assert source_unavailable == ["offset"]
    assert plan.mode.id == "accept_gain"
    assert plan.issues == ()
    assert _ops_by_attr(plan) == {
        "exposure": 0.0,
        "multiply": (2.0, 2.0, 2.0),
        "gamma": 1.5,
    }


def test_source_unavailable_dependency_changes_target_mode_selection():
    base = LOADER.get_cc_target_config("arnold")
    mode = base.get_mode(base.target_modes[0])
    needs_contrast = replace(
        mode, id="needs_contrast",
        params=tuple(
            replace(mapping,
                    accepts=_accepts(requires={"contrast": (1.0,)}))
            if mapping.parameter == "gamma" else mapping
            for mapping in mode.params),
    )
    independent = replace(
        mode, id="independent",
        params=tuple(
            replace(mapping,
                    accepts=_accepts(requires={"gain": (2.0,)}))
            if mapping.parameter == "gamma" else mapping
            for mapping in mode.params),
    )
    config = replace(
        base, modes=(needs_contrast, independent),
        target_modes=("needs_contrast", "independent"),
    )
    common = {
        "gain": CommonParameterValue("gain", (2.0, 2.0, 2.0)),
        "gamma": CommonParameterValue("gamma", 1.5),
    }
    source_unavailable = frozenset({"contrast"})

    plan = cc_mapping.plan_target_params(
        config, "cc1", common, "arnold",
        unavailable_parameters=source_unavailable)
    only_dependent = replace(
        config, modes=(needs_contrast,), target_modes=("needs_contrast",))
    dependent = cc_mapping.plan_target_params(
        only_dependent, "cc1", common, "arnold",
        unavailable_parameters=source_unavailable)

    assert plan.mode.id == "independent"
    assert set(plan.supported_parameters) == {"gain", "gamma"}
    assert _ops_by_attr(plan) == {
        "exposure": 0.0, "multiply": pytest.approx((2.0, 2.0, 2.0)),
        "gamma": 1.5,
    }
    assert plan.issues == ()
    assert set(dependent.supported_parameters) == {"gain"}
    assert _ops_by_attr(dependent) == {
        "exposure": 0.0, "multiply": pytest.approx((2.0, 2.0, 2.0))}
    assert [(issue.parameter, issue.reason_code)
            for issue in dependent.issues] == [
        ("gamma", "unsupported_combination")]
    assert source_unavailable == frozenset({"contrast"})


def test_plan_target_params_preserves_source_unavailable_and_is_repeatable():
    analysis = _redshift_updated(level=1.25, gamma=1.5, contrast=0.2)
    unavailable = analysis.unavailable_parameters
    parameters_before = dict(analysis.parameters)
    assert isinstance(unavailable, frozenset)
    assert {"contrast", "contrast_pivot"} <= unavailable

    arnold_first = _plan("arnold", analysis)
    arnold_second = _plan("arnold", analysis)
    vray = _plan("vray", analysis)

    assert arnold_first.mode.id == arnold_second.mode.id
    assert arnold_first.operations == arnold_second.operations
    assert arnold_first.issues == arnold_second.issues
    assert "gamma" not in _ops_by_attr(arnold_first)
    assert "adv_brightness" in _ops_by_attr(vray)
    assert analysis.unavailable_parameters == unavailable
    assert analysis.parameters == parameters_before


# --------------------------------------------------------------------------- #
# accepts guards for contrast / contrast_pivot
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("accepts,contrast,gain,should_pass,reason", [
    (_accepts(values=(2.0,)), 2.0, (1.0, 1.0, 1.0), True, "out_of_scope"),
    (_accepts(values=(2.0,)), 1.5, (1.0, 1.0, 1.0), False, "out_of_scope"),
    (_accepts(values=(2.0,)), 2.0 + 5e-7, (1.0, 1.0, 1.0), True, "out_of_scope"),
    (_accepts(values=(2.0,)), 2.0 + 3e-6, (1.0, 1.0, 1.0), False, "out_of_scope"),
    (_accepts(value_range=(1.5, 2.0)), 1.5 - 5e-7, (1.0, 1.0, 1.0), True, "out_of_scope"),
    (_accepts(value_range=(1.5, 2.0)), 1.5 - 3e-6, (1.0, 1.0, 1.0), False, "out_of_scope"),
    (_accepts(requires={"gain": (2.0,)}), 2.0, (2.0, 2.0, 2.0), True, "unsupported_combination"),
    (_accepts(requires={"gain": (2.0,)}), 2.0, (1.0, 1.0, 1.0), False, "unsupported_combination"),
])
def test_source_contrast_accepts_guard(accepts, contrast, gain, should_pass, reason):
    config = LOADER.get_cc_config_by_node_type("aiColorCorrect")
    config = _with_accepts(config, "contrast", accepts)

    analysis = _evaluate_arnold(config, contrast=contrast, multiply=gain)

    if should_pass:
        assert analysis.issues == ()
        assert analysis.parameters["contrast"].value == pytest.approx(contrast)
        assert analysis.parameters["contrast_pivot"].value == pytest.approx(0.5)
    else:
        assert "contrast" not in analysis.parameters
        assert "contrast_pivot" not in analysis.parameters
        assert [(issue.parameter, issue.reason_code)
                for issue in analysis.issues] == [("contrast", reason)]


@pytest.mark.parametrize("accepts,pivot,gain,should_pass,reason", [
    (_accepts(values=(0.5,)), 0.5, (1.0, 1.0, 1.0), True, "out_of_scope"),
    (_accepts(values=(0.5,)), 0.4, (1.0, 1.0, 1.0), False, "out_of_scope"),
    (_accepts(values=(0.5,)), 0.5000005, (1.0, 1.0, 1.0), True, "out_of_scope"),
    (_accepts(values=(0.5,)), 0.50002, (1.0, 1.0, 1.0), False, "out_of_scope"),
    (_accepts(value_range=(0.3, 0.5)), 0.5000005, (1.0, 1.0, 1.0), True, "out_of_scope"),
    (_accepts(value_range=(0.3, 0.5)), 0.500003, (1.0, 1.0, 1.0), False, "out_of_scope"),
    (_accepts(requires={"gain": (2.0,)}), 0.5, (2.0, 2.0, 2.0), True, "unsupported_combination"),
    (_accepts(requires={"gain": (2.0,)}), 0.5, (1.0, 1.0, 1.0), False, "unsupported_combination"),
])
def test_source_contrast_pivot_accepts_guard(
        accepts, pivot, gain, should_pass, reason):
    config = LOADER.get_cc_config_by_node_type("aiColorCorrect")
    config = _with_accepts(config, "contrast_pivot", accepts)

    analysis = _evaluate_arnold(
        config, contrastPivot=pivot, multiply=gain)

    if should_pass:
        assert analysis.issues == ()
        assert analysis.parameters["contrast"].value == pytest.approx(2.0)
        assert analysis.parameters["contrast_pivot"].value == pytest.approx(pivot)
    else:
        assert "contrast" not in analysis.parameters
        assert "contrast_pivot" not in analysis.parameters
        assert [(issue.parameter, issue.reason_code)
                for issue in analysis.issues] == [("contrast_pivot", reason)]


def test_source_neutral_contrast_does_not_check_pivot_accepts():
    config = LOADER.get_cc_config_by_node_type("aiColorCorrect")
    config = _with_accepts(
        config, "contrast_pivot", _accepts(values=(0.9,)))

    analysis = _evaluate_arnold(
        config, contrast=1.0, contrastPivot=0.5)

    assert analysis.issues == ()
    assert analysis.parameters == {}
    assert any(item[0] == "contrast" for item in analysis.omitted_neutral)
    plan = cc_mapping.plan_target_params(
        LOADER.get_cc_target_config("arnold"), "cc1",
        analysis.parameters, "arnold")
    assert plan.operations == () and plan.issues == ()


def test_source_fixed_pivot_does_not_use_dynamic_pivot_guard():
    config = LOADER.get_cc_config_by_node_type("VRayColorCorrection")
    values = {"brightness": 0.0, "contrast": 1.5,
              "saturation": 0.0, "hue_shift": 0.0}
    switches = _switches(lightness_mode=0, adv_exposure_mode=0)

    accepted = _with_accepts(
        config, "contrast", _accepts(values=(1.5,)), mode_id="standard")
    analysis = cc_mapping.evaluate_source(
        accepted, "cc1", switches, _raw_obs(values))
    assert analysis.issues == ()
    assert analysis.parameters["contrast"].value == pytest.approx(1.5)
    assert analysis.parameters["contrast_pivot"].value == pytest.approx(0.5)

    rejected = _with_accepts(
        config, "contrast", _accepts(values=(1.0,)), mode_id="standard")
    analysis = cc_mapping.evaluate_source(
        rejected, "cc1", switches, _raw_obs(values))
    assert "contrast" not in analysis.parameters
    assert "contrast_pivot" not in analysis.parameters
    assert [(issue.parameter, issue.reason_code)
            for issue in analysis.issues] == [("contrast", "out_of_scope")]


@pytest.mark.parametrize("blocked_parameter", ["contrast", "contrast_pivot"])
def test_source_guard_failure_blocks_dependent_parameters(blocked_parameter):
    base = LOADER.get_cc_config_by_node_type("aiColorCorrect")
    required = {"contrast": (2.0,)} if blocked_parameter == "contrast" \
        else {"contrast_pivot": (0.5,)}
    dependency = _with_accepts(
        base, "gamma", _accepts(requires=required))
    analysis = _evaluate_arnold(dependency, gamma=1.5)
    assert analysis.issues == ()
    assert analysis.parameters["gamma"].value == pytest.approx(1.5)

    if blocked_parameter == "contrast":
        config = _with_accepts(
            dependency, "contrast", _accepts(values=(1.0,)))
    else:
        config = _with_accepts(
            dependency, "contrast_pivot", _accepts(values=(0.4,)))
    analysis = _evaluate_arnold(config, gamma=1.5)

    assert "gamma" not in analysis.parameters
    assert "contrast" not in analysis.parameters
    assert "contrast_pivot" not in analysis.parameters
    assert {(issue.parameter, issue.reason_code)
            for issue in analysis.issues} == {
        (blocked_parameter, "out_of_scope"),
        ("gamma", "unsupported_combination"),
    }


@pytest.mark.parametrize("reorder", [False, True])
def test_source_guard_dependencies_are_order_independent(reorder):
    config = LOADER.get_cc_config_by_node_type("aiColorCorrect")
    config = _with_accepts(
        config, "gain", _accepts(values=(0.5,)), attribute="multiply")
    config = _with_accepts(
        config, "gamma", _accepts(requires={"gain": (2.0,)}))
    if reorder:
        config = _move_parameter_before(config, "default", "gamma", "gain")

    analysis = _evaluate_arnold(
        config, contrast=1.0, gamma=1.5, multiply=(2.0, 2.0, 2.0))

    assert analysis.parameters == {}
    assert {(issue.parameter, issue.reason_code)
            for issue in analysis.issues} == {
        ("gain", "out_of_scope"),
        ("gamma", "unsupported_combination"),
    }


@pytest.mark.parametrize("bad_state,reason", [
    ("missing", "missing_attribute"),
    ("driven", "driven"),
])
def test_source_failed_parameter_is_not_treated_as_neutral(bad_state, reason):
    config = LOADER.get_cc_config_by_node_type("aiColorCorrect")
    config = _with_accepts(
        config, "gamma", _accepts(requires={"contrast": (1.0,)}))
    values = _arnold_source_values(gamma=1.5)
    observations = _raw_obs(values, contrast=RawObservation(
        "contrast", state=bad_state))

    analysis = cc_mapping.evaluate_source(
        config, "cc1", {}, observations)

    assert "contrast" not in analysis.parameters
    assert "contrast_pivot" not in analysis.parameters
    assert "gamma" not in analysis.parameters
    assert {(issue.parameter, issue.reason_code)
            for issue in analysis.issues} == {
        ("contrast", reason),
        ("gamma", "unsupported_combination"),
    }


def test_source_dependency_neutral_is_still_neutral():
    config = LOADER.get_cc_config_by_node_type("aiColorCorrect")
    config = _with_accepts(
        config, "gamma", _accepts(requires={"gain": (1.0,)}))
    analysis = _evaluate_arnold(config, contrast=1.0, gamma=1.5)

    assert analysis.issues == ()
    assert analysis.parameters["gamma"].value == pytest.approx(1.5)


# Target-side guards ---------------------------------------------------------

@pytest.mark.parametrize("accepts,should_pass,reason", [
    (_accepts(values=(1.5,)), True, "out_of_scope"),
    (_accepts(values=(1.0,)), False, "out_of_scope"),
    (_accepts(value_range=(1.0, 1.6)), True, "out_of_scope"),
    (_accepts(value_range=(0.0, 1.2)), False, "out_of_scope"),
    (_accepts(requires={"contrast_pivot": (0.5,)}), True,
     "unsupported_combination"),
    (_accepts(requires={"contrast_pivot": (0.6,)}), False,
     "unsupported_combination"),
])
def test_target_contrast_accepts_guard(accepts, should_pass, reason):
    config = LOADER.get_cc_target_config("arnold")
    config = _with_accepts(config, "contrast", accepts)
    common = {
        "offset": CommonParameterValue("offset", (0.2, 0.2, 0.2)),
        "contrast": CommonParameterValue("contrast", 1.5, algorithm="linear"),
        "contrast_pivot": CommonParameterValue("contrast_pivot", 0.5),
    }
    plan = cc_mapping.plan_target_params(config, "cc1", common, "arnold")
    ops = _ops_by_attr(plan)

    if should_pass:
        assert plan.issues == ()
        assert ops == {
            "add": (0.2, 0.2, 0.2),
            "contrastPivot": 0.5,
            "contrast": 1.5,
        }
    else:
        assert ops == {"add": (0.2, 0.2, 0.2)}
        assert [(issue.parameter, issue.reason_code, issue.attempted)
                for issue in plan.issues] == [
            ("contrast", reason, 1.5)]
        assert "contrast" not in plan.supported_parameters
        assert "contrast_pivot" not in plan.supported_parameters


def test_target_contrast_accepts_boundary_tolerance():
    config = LOADER.get_cc_target_config("arnold")
    config = _with_accepts(
        config, "contrast", _accepts(values=(1.5,)))
    common = {
        "contrast": CommonParameterValue(
            "contrast", 1.5000005, algorithm="linear"),
        "contrast_pivot": CommonParameterValue("contrast_pivot", 0.5),
    }
    plan = cc_mapping.plan_target_params(config, "cc1", common, "arnold")
    assert plan.issues == ()
    assert _ops_by_attr(plan)["contrast"] == pytest.approx(1.5000005)


@pytest.mark.parametrize("accepts,offset,should_pass,reason", [
    (_accepts(values=(0.5,)), (0.2, 0.2, 0.2), True, "out_of_scope"),
    (_accepts(values=(0.4,)), (0.2, 0.2, 0.2), False, "out_of_scope"),
    (_accepts(value_range=(0.4, 0.6)), (0.5, 0.5, 0.5), True, "out_of_scope"),
    (_accepts(value_range=(0.1, 0.4)), (0.5, 0.5, 0.5), False, "out_of_scope"),
    (_accepts(requires={"offset": (0.2,)}), (0.2, 0.2, 0.2), True,
     "unsupported_combination"),
    (_accepts(requires={"offset": (0.2,)}), (0.3, 0.3, 0.3), False,
     "unsupported_combination"),
])
def test_target_contrast_pivot_accepts_guard(
        accepts, offset, should_pass, reason):
    config = LOADER.get_cc_target_config("arnold")
    config = _with_accepts(config, "contrast_pivot", accepts)
    common = {
        "offset": CommonParameterValue("offset", offset),
        "contrast": CommonParameterValue("contrast", 1.5, algorithm="linear"),
        "contrast_pivot": CommonParameterValue("contrast_pivot", 0.5),
    }
    plan = cc_mapping.plan_target_params(config, "cc1", common, "arnold")
    ops = _ops_by_attr(plan)

    if should_pass:
        assert plan.issues == ()
        assert ops["contrast"] == 1.5
        assert ops["contrastPivot"] == 0.5
        assert ops["add"] == pytest.approx(offset)
    else:
        assert ops == {"add": pytest.approx(offset)}
        assert [(issue.parameter, issue.reason_code)
                for issue in plan.issues] == [
            ("contrast_pivot", reason)]
        assert "contrast" not in plan.supported_parameters
        assert "contrast_pivot" not in plan.supported_parameters


@pytest.mark.parametrize("dependency", ["contrast", "contrast_pivot"])
def test_target_guard_failure_blocks_ordinary_dependency(dependency):
    config = LOADER.get_cc_target_config("arnold")
    required = {"contrast": (1.5,)} if dependency == "contrast" \
        else {"contrast_pivot": (0.5,)}
    config = _with_accepts(
        config, "gamma", _accepts(requires=required))
    if dependency == "contrast":
        config = _with_accepts(
            config, "contrast", _accepts(values=(1.0,)))
    else:
        config = _with_accepts(
            config, "contrast_pivot", _accepts(values=(0.4,)))
    common = {
        "gamma": CommonParameterValue("gamma", 1.5),
        "contrast": CommonParameterValue("contrast", 1.5, algorithm="linear"),
        "contrast_pivot": CommonParameterValue("contrast_pivot", 0.5),
    }
    plan = cc_mapping.plan_target_params(config, "cc1", common, "arnold")

    assert plan.operations == ()
    assert {(issue.parameter, issue.reason_code)
            for issue in plan.issues} == {
        (dependency, "out_of_scope"),
        ("gamma", "unsupported_combination"),
    }


def test_target_contrast_dependency_on_blocked_ordinary_parameter():
    config = LOADER.get_cc_target_config("arnold")
    config = _with_accepts(
        config, "gain", _accepts(values=(0.5,)), attribute="multiply")
    config = _with_accepts(
        config, "gain", _accepts(values=(0.5,)), attribute="exposure")
    config = _with_accepts(
        config, "contrast", _accepts(requires={"gain": (2.0,)}))
    common = {
        "contrast": CommonParameterValue("contrast", 1.5, algorithm="linear"),
        "contrast_pivot": CommonParameterValue("contrast_pivot", 0.5),
        "gain": CommonParameterValue("gain", (2.0, 2.0, 2.0)),
    }
    plan = cc_mapping.plan_target_params(config, "cc1", common, "arnold")

    assert plan.operations == ()
    assert {(issue.parameter, issue.reason_code)
            for issue in plan.issues} == {
        ("gain", "out_of_scope"),
        ("contrast", "unsupported_combination"),
    }


@pytest.mark.parametrize("dependency_order", ["normal", "reversed"])
def test_target_ordinary_dependency_uses_blocked_not_raw_value(dependency_order):
    config = LOADER.get_cc_target_config("arnold")
    config = _with_accepts(
        config, "gamma", _accepts(requires={"contrast": (1.5,)}))
    config = _with_accepts(
        config, "contrast", _accepts(values=(1.0,)))
    items = [
        ("gamma", CommonParameterValue("gamma", 1.5)),
        ("contrast", CommonParameterValue("contrast", 1.5, algorithm="linear")),
        ("contrast_pivot", CommonParameterValue("contrast_pivot", 0.5)),
    ]
    if dependency_order == "reversed":
        items.reverse()
    plan = cc_mapping.plan_target_params(config, "cc1", dict(items), "arnold")

    assert plan.operations == ()
    assert {(issue.parameter, issue.reason_code)
            for issue in plan.issues} == {
        ("contrast", "out_of_scope"),
        ("gamma", "unsupported_combination"),
    }


def test_target_fixed_pivot_contrast_accepts_and_no_pivot_write():
    base = replace(
        LOADER.get_cc_target_config("vray"), target_modes=("standard",))
    common = {
        "contrast": CommonParameterValue("contrast", 1.5, algorithm="linear"),
        "contrast_pivot": CommonParameterValue("contrast_pivot", 0.5),
    }

    accepted = _with_accepts(
        base, "contrast", _accepts(values=(1.5,)), mode_id="standard")
    plan = cc_mapping.plan_target_params(accepted, "cc1", common, "vray")
    assert plan.issues == ()
    assert [(op.parameter, op.mapping.attribute, op.raw)
            for op in plan.operations] == [("contrast", "contrast", 1.5)]

    rejected = _with_accepts(
        base, "contrast", _accepts(values=(1.0,)), mode_id="standard")
    plan = cc_mapping.plan_target_params(rejected, "cc1", common, "vray")
    assert plan.operations == ()
    assert [(issue.parameter, issue.reason_code)
            for issue in plan.issues] == [("contrast", "out_of_scope")]


def test_target_missing_mapping_blocks_dependent_parameter():
    config = replace(
        LOADER.get_cc_target_config("vray"), target_modes=("standard",))
    config = _with_accepts(
        config, "saturation", _accepts(requires={"gamma": (1.5,)}),
        mode_id="standard")
    common = {
        "gamma": CommonParameterValue("gamma", 1.5),
        "saturation": CommonParameterValue(
            "saturation", 1.5, algorithm="midpoint_scale"),
    }
    plan = cc_mapping.plan_target_params(config, "cc1", common, "vray")
    assert plan.operations == ()
    assert {(issue.parameter, issue.reason_code)
            for issue in plan.issues} == {
        ("gamma", "not_mapped"),
        ("saturation", "unsupported_combination"),
    }


def test_target_dependency_neutral_is_still_neutral():
    config = LOADER.get_cc_target_config("arnold")
    config = _with_accepts(
        config, "gamma", _accepts(requires={"gain": (1.0,)}))
    common = {"gamma": CommonParameterValue("gamma", 1.5)}
    plan = cc_mapping.plan_target_params(config, "cc1", common, "arnold")
    assert plan.issues == ()
    assert _ops_by_attr(plan) == {"gamma": 1.5}


def test_target_mode_selection_accounts_for_accepts_guards():
    base = LOADER.get_cc_target_config("arnold")
    common = {
        "offset": CommonParameterValue("offset", (0.2, 0.2, 0.2)),
        "contrast": CommonParameterValue("contrast", 1.5, algorithm="linear"),
        "contrast_pivot": CommonParameterValue("contrast_pivot", 0.5),
    }
    reject_contrast = ("contrast", None, _accepts(values=(1.0,)))
    reject_offset = ("offset", None, _accepts(values=(0.5,)))

    # The later mode represents more parameters, so it wins over the earlier
    # mode even though neither covers every required parameter.
    config = _two_mode_config(
        base, "reject_contrast", [reject_contrast],
        "reject_offset", [reject_offset],
        ["reject_contrast", "reject_offset"])
    plan = cc_mapping.plan_target_params(config, "cc1", common, "arnold")
    assert plan.mode.id == "reject_offset"
    assert _ops_by_attr(plan) == {
        "contrastPivot": 0.5,
        "contrast": 1.5,
    }
    assert [(issue.parameter, issue.reason_code)
            for issue in plan.issues] == [("offset", "out_of_scope")]

    # A full-coverage mode wins over a partial earlier mode.
    config = _two_mode_config(
        base, "reject_contrast", [reject_contrast],
        "full", [], ["reject_contrast", "full"])
    plan = cc_mapping.plan_target_params(config, "cc1", common, "arnold")
    assert plan.mode.id == "full"
    assert plan.issues == ()
    assert _ops_by_attr(plan) == {
        "add": (0.2, 0.2, 0.2),
        "contrastPivot": 0.5,
        "contrast": 1.5,
    }

    # Equal coverage keeps the earlier target_modes entry.
    config = _two_mode_config(
        base, "first", [reject_contrast],
        "second", [reject_contrast],
        ["first", "second"])
    plan = cc_mapping.plan_target_params(config, "cc1", common, "arnold")
    assert plan.mode.id == "first"
    assert _ops_by_attr(plan) == {"add": (0.2, 0.2, 0.2)}
    assert [(issue.parameter, issue.reason_code)
            for issue in plan.issues] == [("contrast", "out_of_scope")]
