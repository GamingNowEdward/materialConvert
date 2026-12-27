"""Pure Python tests for the PxrColorCorrect integration and guards."""

import math

import pytest

from material_convert.core.config.loader import ConfigLoader
from material_convert.core.conversion import cc_algorithms
from material_convert.core.conversion import cc_mapping
from material_convert.core.conversion.cc_parameters import (
    CommonParameterValue,
    RawObservation,
    SwitchReading,
)

LOADER = ConfigLoader()
NODE_TYPE = "PxrColorCorrect"


def _observation(attribute, value):
    return RawObservation(attribute, state="ok", raw=value)


def _rm_observations(**overrides):
    values = {
        "rgbGain": (1.0, 1.0, 1.0),
        "exposure": 0.0,
        "outputMin": (0.0, 0.0, 0.0),
        "outputMax": (1.0, 1.0, 1.0),
        "gamma": (1.0, 1.0, 1.0),
        "contrastPivot": (0.5, 0.5, 0.5),
        "contrast": (0.0, 0.0, 0.0),
        "hsv": (0.0, 1.0, 1.0),
    }
    values.update(overrides)
    return {name: _observation(name, value) for name, value in values.items()}


def _evaluate_rm(**overrides):
    config = LOADER.get_cc_config_by_node_type(NODE_TYPE)
    return cc_mapping.evaluate_source(
        config, "rm1", {}, _rm_observations(**overrides))


def _issue_pairs(analysis):
    return {(issue.parameter, issue.reason_code) for issue in analysis.issues}


def _plan(renderer, parameters, unavailable=()):
    return cc_mapping.plan_target_params(
        LOADER.get_cc_target_config(renderer), "cc1", parameters,
        renderer, unavailable_parameters=unavailable)


def _ops_by_attr(plan):
    return {operation.mapping.attribute: operation.raw
            for operation in plan.operations}


def _arnold_observations(**overrides):
    values = {
        "multiply": (1.0, 1.0, 1.0),
        "exposure": 0.0,
        "add": (0.0, 0.0, 0.0),
        "gamma": 1.0,
        "contrastPivot": 0.5,
        "contrast": 1.0,
        "saturation": 1.0,
        "hueShift": 0.0,
    }
    values.update(overrides)
    return {name: _observation(name, value) for name, value in values.items()}


def _evaluate_arnold(**overrides):
    config = LOADER.get_cc_config_by_node_type("aiColorCorrect")
    return cc_mapping.evaluate_source(
        config, "cc1", {}, _arnold_observations(**overrides))


def _switches(**values):
    return {name: SwitchReading(name, state="ok", value=value)
            for name, value in values.items()}


def _evaluate_vray(**overrides):
    config = LOADER.get_cc_config_by_node_type("VRayColorCorrection")
    values = {
        "adv_brightness": 1.0,
        "adv_offset": 0.0,
        "adv_contrast": 1.0,
        "adv_base": 0.5,
        "saturation": 0.0,
        "hue_shift": 0.0,
    }
    values.update(overrides)
    switches = _switches(lightness_mode=1, adv_exposure_mode=0)
    observations = {name: _observation(name, value)
                    for name, value in values.items()}
    return cc_mapping.evaluate_source(config, "cc1", switches, observations)


# --------------------------------------------------------------------------- #
# Configuration and wiring
# --------------------------------------------------------------------------- #

def test_pxr_color_correct_config_contract():
    config = LOADER.get_cc_config_by_node_type(NODE_TYPE)
    assert config is not None
    assert config.node_type == "PxrColorCorrect"
    assert config.renderer == "renderman"
    assert config.plugin == "RenderMan_for_Maya"
    assert config.default_target is True
    assert config.input == "inputRGB"
    assert config.output == "resultRGB"
    assert dict(config.output_roles) == {
        "red": "resultR", "green": "resultG", "blue": "resultB"}
    assert config.target_modes == ("default",)
    mode = config.get_mode("default")
    assert mode.when == ()
    by_parameter = {}
    for mapping in mode.params:
        by_parameter.setdefault(mapping.parameter, []).append(mapping)
    assert [mapping.attribute for mapping in by_parameter["gain"]] == [
        "rgbGain", "exposure"]
    assert by_parameter["offset"][0].attribute == "outputMin"
    assert [rule.attribute for rule in by_parameter["offset"][0].derived] == [
        "outputMax"]
    assert by_parameter["gamma"][0].encoding == "uniform_rgb_float"
    assert by_parameter["contrast"][0].encoding == "power_contrast_rgb"
    assert by_parameter["contrast"][0].algorithm == "power"
    assert by_parameter["contrast_pivot"][0].attribute == "contrastPivot"
    assert by_parameter["saturation"][0].encoding == "hsv_saturation"
    assert by_parameter["hue"][0].encoding == "hsv_hue_turns"


def test_source_parameter_attributes_cover_composites_and_derived():
    rm_config = LOADER.get_cc_config_by_node_type(NODE_TYPE)
    attrs = cc_mapping.source_parameter_attributes(
        rm_config.get_mode("default"))
    assert set(attrs) == {
        "rgbGain", "exposure", "outputMin", "outputMax", "gamma",
        "contrastPivot", "contrast", "hsv",
    }
    assert list(attrs).count("hsv") == 1

    vray = LOADER.get_cc_config_by_node_type("VRayColorCorrection")
    vray_attrs = cc_mapping.source_parameter_attributes(
        vray.get_mode("advanced_gain"))
    assert "adv_contrast" in vray_attrs
    assert "adv_base" in vray_attrs


# --------------------------------------------------------------------------- #
# Source decoding from verified mapping cases
# --------------------------------------------------------------------------- #

def test_pxr_source_decodes_verified_parameters():
    gain = _evaluate_rm(rgbGain=(1.5, 1.5, 1.5))
    assert gain.issues == ()
    assert gain.parameters["gain"].value == pytest.approx((1.5, 1.5, 1.5))

    offset = _evaluate_rm(outputMin=(0.1, 0.1, 0.1),
                          outputMax=(1.1, 1.1, 1.1))
    assert offset.issues == ()
    assert offset.parameters["offset"].value == pytest.approx((0.1, 0.1, 0.1))

    gamma = _evaluate_rm(gamma=(2.0, 2.0, 2.0))
    assert gamma.issues == ()
    assert gamma.parameters["gamma"].value == pytest.approx(2.0)

    contrast = _evaluate_rm(contrast=(0.5, 0.5, 0.5),
                            contrastPivot=(0.5, 0.5, 0.5))
    assert contrast.issues == ()
    assert contrast.parameters["contrast"].value == pytest.approx(
        0.2171472409487541)
    assert contrast.parameters["contrast"].algorithm == "power"
    assert contrast.parameters["contrast_pivot"].value == pytest.approx(0.5)

    pivot = _evaluate_rm(contrast=(0.3, 0.3, 0.3),
                         contrastPivot=(0.3, 0.3, 0.3))
    assert pivot.parameters["contrast"].value == pytest.approx(
        0.28674380986564846)
    assert pivot.parameters["contrast_pivot"].value == pytest.approx(0.3)

    saturation = _evaluate_rm(hsv=(0.0, 0.5, 1.0))
    assert saturation.parameters["saturation"].value == pytest.approx(0.5)
    assert saturation.parameters["saturation"].algorithm == "hsv_scale"

    hue = _evaluate_rm(hsv=(0.1, 1.0, 1.0))
    assert hue.parameters["hue"].value == pytest.approx(36.0)
    assert hue.parameters["hue"].algorithm == "hsv_rotation"

    exposure = _evaluate_rm(exposure=1.0)
    assert exposure.parameters["gain"].value == pytest.approx((2.0,) * 3)


def test_pxr_source_neutral_and_isolated_pivot():
    neutral = _evaluate_rm()
    assert neutral.parameters == {}
    assert neutral.issues == ()

    isolated = _evaluate_rm(contrastPivot=(0.3, 0.3, 0.3))
    assert isolated.parameters == {}
    assert isolated.issues == ()

    # The raw value -0.480111 is the neutral normalized power curve.
    equivalent = _evaluate_rm(
        contrast=(-0.480111155, -0.480111155, -0.480111155),
        contrastPivot=(0.5, 0.5, 0.5))
    assert "contrast" not in equivalent.parameters


def test_pxr_source_hsv_composite_hue_and_saturation():
    analysis = _evaluate_rm(hsv=(0.1, 0.5, 1.0))
    assert analysis.issues == ()
    assert analysis.parameters["hue"].value == pytest.approx(36.0)
    assert analysis.parameters["saturation"].value == pytest.approx(0.5)


def test_pxr_source_combines_gain_and_exposure():
    analysis = _evaluate_rm(rgbGain=(1.5, 1.5, 1.5), exposure=1.0)
    assert analysis.issues == ()
    assert analysis.parameters["gain"].value == pytest.approx((3.0,) * 3)


# --------------------------------------------------------------------------- #
# Guards
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("overrides,parameter,reason", [
    ({"rgbGain": (-1.0, -1.0, -1.0)}, "gain", "out_of_scope"),
    ({"rgbGain": (1.0, 2.0, 1.0)}, "gain", "rgb_not_uniform"),
    ({"outputMin": (-0.1, -0.1, -0.1),
      "outputMax": (0.9, 0.9, 0.9)}, "offset", "out_of_scope"),
    ({"outputMin": (0.1, 0.1, 0.1),
      "outputMax": (1.0, 1.0, 1.0)}, "offset", "out_of_scope"),
    ({"outputMin": (0.1, 0.1, 0.1),
      "outputMax": (1.1, 1.2, 1.1)}, "offset", "out_of_scope"),
    ({"gamma": (2.0, 0.5, 1.0)}, "gamma", "rgb_not_uniform"),
    ({"gamma": (-1.0, -1.0, -1.0)}, "gamma", "gamma_non_positive"),
    ({"contrast": (-1.0, -1.0, -1.0)}, "contrast", "out_of_scope"),
    ({"contrast": (0.5, 0.3, 0.5)}, "contrast", "rgb_not_uniform"),
    ({"contrast": (0.5, 0.5, 0.5),
      "contrastPivot": (0.0, 0.0, 0.0)}, "contrast_pivot", "out_of_scope"),
    ({"contrast": (0.5, 0.5, 0.5),
      "contrastPivot": (-0.2, -0.2, -0.2)}, "contrast_pivot",
     "out_of_scope"),
    ({"hsv": (0.0, -0.5, 1.0)}, "saturation", "out_of_scope"),
    ({"hsv": (0.0, 1.5, 1.0)}, "saturation", "out_of_scope"),
    ({"hsv": (0.1, 0.5, 1.2)}, "hue", "out_of_scope"),
])
def test_pxr_source_guards(overrides, parameter, reason):
    analysis = _evaluate_rm(**overrides)
    assert parameter not in analysis.parameters
    assert (parameter, reason) in _issue_pairs(analysis)


def test_pxr_source_hsv_value_guard_rejects_composite():
    analysis = _evaluate_rm(hsv=(0.1, 0.5, 1.2))
    assert analysis.parameters == {}
    assert _issue_pairs(analysis) == {
        ("hue", "out_of_scope"), ("saturation", "out_of_scope")}


def test_pxr_source_offset_pair_requires_both_attributes():
    config = LOADER.get_cc_config_by_node_type(NODE_TYPE)
    observations = _rm_observations(outputMin=(0.1, 0.1, 0.1))
    observations.pop("outputMax")
    analysis = cc_mapping.evaluate_source(config, "rm1", {}, observations)
    assert "offset" not in analysis.parameters
    assert ("offset", "missing_attribute") in _issue_pairs(analysis)


# --------------------------------------------------------------------------- #
# Target planning across renderers
# --------------------------------------------------------------------------- #

def test_pxr_to_arnold_mapped_parameters():
    assert _ops_by_attr(_plan("arnold", _evaluate_rm(
        rgbGain=(1.5, 1.5, 1.5)).parameters)) == {
        "exposure": 0.0, "multiply": (1.5, 1.5, 1.5)}
    assert _ops_by_attr(_plan("arnold", _evaluate_rm(
        outputMin=(0.1,) * 3, outputMax=(1.1,) * 3).parameters)) == {
        "add": (0.1, 0.1, 0.1)}

    gamma = _plan("arnold", _evaluate_rm(gamma=(2.0,) * 3).parameters)
    assert gamma.issues == ()
    assert _ops_by_attr(gamma) == {"gamma": 2.0}

    saturation = _plan("arnold", _evaluate_rm(hsv=(0.0, 0.5, 1.0)).parameters)
    assert saturation.issues == ()
    assert _ops_by_attr(saturation) == {"saturation": 0.5}

    hue = _plan("arnold", _evaluate_rm(hsv=(0.1, 1.0, 1.0)).parameters)
    assert hue.issues == ()
    assert _ops_by_attr(hue)["hueShift"] == pytest.approx(0.1)

    exposure = _plan("arnold", _evaluate_rm(exposure=1.0).parameters)
    assert exposure.issues == ()
    assert _ops_by_attr(exposure) == {
        "exposure": 0.0, "multiply": (2.0, 2.0, 2.0)}


def test_pxr_to_arnold_rejects_contrast():
    analysis = _evaluate_rm(contrast=(0.5,) * 3,
                            contrastPivot=(0.5,) * 3)
    plan = _plan("arnold", analysis.parameters)
    assert plan.operations == ()
    assert ("contrast", "algorithm_mismatch") in {
        (issue.parameter, issue.reason_code) for issue in plan.issues}


def test_pxr_to_redshift_keeps_existing_writable_scope():
    gain = _plan("redshift", _evaluate_rm(rgbGain=(1.5,) * 3).parameters)
    assert _ops_by_attr(gain) == {"level": 1.5}

    exposure = _plan("redshift", _evaluate_rm(exposure=1.0).parameters)
    assert _ops_by_attr(exposure) == {"level": 2.0}

    for analysis, parameter in (
            (_evaluate_rm(gamma=(2.0,) * 3), "gamma"),
            (_evaluate_rm(hsv=(0.0, 0.5, 1.0)), "saturation"),
            (_evaluate_rm(hsv=(0.1, 1.0, 1.0)), "hue")):
        plan = _plan("redshift", analysis.parameters)
        assert plan.operations == ()
        assert (parameter, "not_writable") in {
            (issue.parameter, issue.reason_code) for issue in plan.issues}

    offset = _plan("redshift", _evaluate_rm(
        outputMin=(0.1,) * 3, outputMax=(1.1,) * 3).parameters)
    assert offset.operations == ()
    assert ("offset", "not_mapped") in {
        (issue.parameter, issue.reason_code) for issue in offset.issues}


def test_pxr_to_vray_mapped_parameters_and_saturation_rejection():
    gain = _plan("vray", _evaluate_rm(rgbGain=(1.5,) * 3).parameters)
    assert gain.mode.id == "advanced_gain"
    assert _ops_by_attr(gain) == {"adv_brightness": 1.5}

    offset = _plan("vray", _evaluate_rm(
        outputMin=(0.1,) * 3, outputMax=(1.1,) * 3).parameters)
    assert _ops_by_attr(offset) == {"adv_offset": 0.1}

    gamma = _plan("vray", _evaluate_rm(gamma=(2.0,) * 3).parameters)
    assert gamma.mode.id == "advanced_gain"
    assert gamma.issues == ()
    assert _ops_by_attr(gamma) == {
        "adv_contrast": 2.0,
        "adv_base": 1.0,
        "adv_brightness": 1.0,
    }

    contrast = _plan("vray", _evaluate_rm(
        contrast=(0.5,) * 3, contrastPivot=(0.5,) * 3).parameters)
    assert contrast.mode.id == "advanced_gain"
    assert contrast.issues == ()
    assert _ops_by_attr(contrast) == pytest.approx({
        "adv_contrast": 0.2171472409487541,
        "adv_base": 0.5,
    })

    hue = _plan("vray", _evaluate_rm(hsv=(0.1, 1.0, 1.0)).parameters)
    assert hue.issues == ()
    assert _ops_by_attr(hue)["hue_shift"] == pytest.approx(36.0)

    exposure = _plan("vray", _evaluate_rm(exposure=1.0).parameters)
    assert _ops_by_attr(exposure) == {"adv_brightness": 2.0}

    saturation = _evaluate_rm(hsv=(0.0, 0.5, 1.0))
    plan = _plan("vray", saturation.parameters)
    assert plan.operations == ()
    assert any(issue.parameter == "saturation"
               for issue in plan.issues)


def test_arnold_to_pxr_mapped_parameters():
    gain = _plan("renderman", _evaluate_arnold(
        multiply=(1.5,) * 3).parameters)
    assert _ops_by_attr(gain) == {
        "exposure": 0.0, "rgbGain": (1.5, 1.5, 1.5)}

    offset = _plan("renderman", _evaluate_arnold(add=(0.1,) * 3).parameters)
    assert offset.issues == ()
    assert _ops_by_attr(offset) == {
        "outputMin": (0.1, 0.1, 0.1),
        "outputMax": (1.1, 1.1, 1.1),
    }

    gamma = _plan("renderman", _evaluate_arnold(gamma=2.0).parameters)
    assert gamma.issues == ()
    assert _ops_by_attr(gamma) == {"gamma": (2.0, 2.0, 2.0)}

    saturation = _plan("renderman", _evaluate_arnold(
        saturation=0.5).parameters)
    assert _ops_by_attr(saturation) == {"hsv": (0.0, 0.5, 1.0)}

    hue = _plan("renderman", _evaluate_arnold(hueShift=0.1).parameters)
    assert _ops_by_attr(hue) == {"hsv": (0.1, 1.0, 1.0)}

    combined = _plan("renderman", _evaluate_arnold(
        saturation=0.5, hueShift=0.1).parameters)
    assert combined.issues == ()
    assert len(combined.operations) == 1
    assert _ops_by_attr(combined) == {"hsv": (0.1, 0.5, 1.0)}

    exposure = _plan("renderman", _evaluate_arnold(exposure=1.0).parameters)
    assert exposure.issues == ()
    assert _ops_by_attr(exposure) == {
        "exposure": 0.0, "rgbGain": (2.0, 2.0, 2.0)}


def test_vray_to_pxr_contrast_and_pivot_conversion():
    source = _evaluate_vray(adv_contrast=2.0, adv_base=0.5)
    assert source.issues == ()
    assert source.parameters["contrast"].value == pytest.approx(2.0)
    assert source.parameters["contrast"].algorithm == "power"
    assert source.parameters["contrast_pivot"].value == pytest.approx(0.5)

    plan = _plan("renderman", source.parameters)
    assert plan.issues == ()
    ops = _ops_by_attr(plan)
    assert ops["contrast"] == pytest.approx((-0.7205296556100369,) * 3)
    assert ops["contrastPivot"] == pytest.approx((0.5, 0.5, 0.5))

    source = _evaluate_vray(adv_contrast=1.5, adv_base=0.25)
    plan = _plan("renderman", source.parameters)
    assert _ops_by_attr(plan)["contrast"] == pytest.approx(
        (-0.6363375066085084,) * 3)
    assert _ops_by_attr(plan)["contrastPivot"] == pytest.approx(
        (0.25, 0.25, 0.25))


def test_vray_to_pxr_gamma_equivalent_power_curve():
    source = _evaluate_vray(adv_contrast=2.0, adv_base=1.0)
    assert source.issues == ()
    plan = _plan("renderman", source.parameters)
    assert plan.issues == ()
    ops = _ops_by_attr(plan)
    assert ops["contrast"] == pytest.approx((-0.7205296556100369,) * 3)
    assert ops["contrastPivot"] == pytest.approx((1.0, 1.0, 1.0))


def test_renderman_to_vray_contrast_power_matches_measured_cases():
    for raw, expected in [
        (0.5, 0.2171472409487541),
        (0.3, 0.28674380986564846),
    ]:
        analysis = _evaluate_rm(contrast=(raw,) * 3,
                                contrastPivot=(0.5,) * 3)
        plan = _plan("vray", analysis.parameters)
        assert _ops_by_attr(plan)["adv_contrast"] == pytest.approx(expected)


def test_pxr_target_guards():
    cases = [
        ("renderman", {"gain": ((-1.0,) * 3, None)}, "gain", "out_of_scope"),
        ("renderman", {"gain": ((1.0, 2.0, 1.0), None)}, "gain",
         "out_of_scope"),
        ("renderman", {"offset": ((-0.1,) * 3, None)}, "offset",
         "out_of_scope"),
        ("renderman", {"offset": ((0.1, 0.2, 0.3), None)}, "offset",
         "out_of_scope"),
        ("renderman", {"saturation": (-0.5, "hsv_scale")}, "saturation",
         "out_of_scope"),
        ("renderman", {"saturation": (1.5, "hsv_scale")}, "saturation",
         "out_of_scope"),
        ("vray", {"contrast": (-1.0, "power")}, "contrast", "out_of_scope"),
        ("vray", {"contrast": (2.0, "power"),
                  "contrast_pivot": (0.0, None)}, "contrast_pivot",
         "out_of_scope"),
    ]
    for renderer, parameters, parameter, reason in cases:
        common = {}
        for name, (value, algorithm) in parameters.items():
            common[name] = CommonParameterValue(
                name, value, algorithm=algorithm)
        plan = _plan(renderer, common)
        assert (parameter, reason) in {
            (issue.parameter, issue.reason_code) for issue in plan.issues}
        assert all(operation.parameter != parameter
                   or operation.mapping.attribute not in {
                       "rgbGain", "outputMin", "hsv", "adv_contrast",
                       "adv_base"}
                   for operation in plan.operations)
        if parameter in ("saturation", "contrast", "contrast_pivot"):
            assert plan.operations == ()


def test_pxr_target_preserves_other_parameters_when_one_guard_fails():
    common = {
        "gain": CommonParameterValue("gain", (1.5, 1.5, 1.5)),
        "offset": CommonParameterValue("offset", (-0.1, -0.1, -0.1)),
    }
    plan = _plan("renderman", common)
    assert _ops_by_attr(plan) == {
        "exposure": 0.0, "rgbGain": (1.5, 1.5, 1.5)}
    assert [(issue.parameter, issue.reason_code)
            for issue in plan.issues] == [("offset", "out_of_scope")]


def test_vray_negative_contrast_and_nonpositive_base_rejected():
    assert _evaluate_vray(adv_contrast=-0.5, adv_base=0.5).parameters == {}
    assert ("contrast", "out_of_scope") in _issue_pairs(
        _evaluate_vray(adv_contrast=-0.5, adv_base=0.5))

    assert _evaluate_vray(adv_contrast=2.0, adv_base=0.0).parameters == {}
    assert ("contrast_pivot", "out_of_scope") in _issue_pairs(
        _evaluate_vray(adv_contrast=2.0, adv_base=0.0))


def test_vray_legacy_missing_base_stays_detection_only():
    config = LOADER.get_cc_config_by_node_type("VRayColorCorrection")
    switches = _switches(lightness_mode=1, adv_exposure_mode=0)
    values = {
        "adv_brightness": 2.0,
        "adv_offset": 0.0,
        "adv_contrast": 1.5,
        "saturation": 0.0,
        "hue_shift": 0.0,
    }
    observations = {name: _observation(name, value)
                    for name, value in values.items()}
    analysis = cc_mapping.evaluate_source(
        config, "cc1", switches, observations)
    assert set(analysis.parameters) == {"gain"}
    assert _issue_pairs(analysis) == {("contrast", "approximate_rule")}


def test_pxr_contrast_helper_matches_mapping_constants():
    assert cc_algorithms.power_contrast_to_scale(0.0) == 1.0
    assert cc_algorithms.power_contrast_to_scale(0.5) == pytest.approx(
        0.2171472409487541)
    assert cc_algorithms.power_contrast_to_scale(0.3) == pytest.approx(
        0.28674380986564846)
    assert cc_algorithms.scale_to_power_contrast(2.0) == pytest.approx(
        -0.7205296556100369)
    assert cc_algorithms.scale_to_power_contrast(1.5) == pytest.approx(
        -0.6363375066085084)
    for value in (-1.0, -2.0, -1e9):
        with pytest.raises(cc_algorithms.ContrastCurveError):
            cc_algorithms.power_contrast_to_scale(value)
    for value in (0.0, -1.0, float("nan"), float("inf")):
        with pytest.raises(cc_algorithms.ContrastCurveError):
            cc_algorithms.scale_to_power_contrast(value)


def test_pxr_target_round_trips_contrast_and_hsv():
    original = _evaluate_rm(contrast=(0.5,) * 3,
                            contrastPivot=(0.3,) * 3,
                            hsv=(0.1, 0.5, 1.0))
    plan = _plan("renderman", original.parameters)
    assert plan.issues == ()
    ops = _ops_by_attr(plan)
    assert ops["contrast"] == pytest.approx((0.5, 0.5, 0.5))
    assert ops["contrastPivot"] == pytest.approx((0.3, 0.3, 0.3))
    assert ops["hsv"] == pytest.approx((0.1, 0.5, 1.0))
    # Both hue and saturation map to one composed HSV vector write.
    assert sum(1 for operation in plan.operations
               if operation.mapping.attribute == "hsv") == 1
