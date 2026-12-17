"""P4 tests for the pure colour-correction parameter contract."""

import math
import pytest

from material_convert.core.config.loader import CCParamMapping, CCParameterSpec
from material_convert.core.conversion import cc_parameters as cc
from material_convert.core.conversion.cc_mapping import decode_value, encode_value


def _spec(name, ptype, neutral, combine="single"):
    return CCParameterSpec(name=name, type=ptype, neutral=neutral,
                           combine=combine)


def _gain_map(attribute="multiply", encoding="identity_rgb", **kw):
    return CCParamMapping(parameter="gain", attribute=attribute,
                          type="float" if encoding != "identity_rgb" else "rgb",
                          encoding=encoding, **kw)


def _gamma_map(**kw):
    return CCParamMapping(parameter="gamma", attribute="gamma", type="float",
                          encoding="identity_float", **kw)


def _hue_map(period=360.0, center=0.0, range_=None, **kw):
    return CCParamMapping(parameter="hue", attribute="hue", type="float",
                          encoding="hue_degrees", algorithm="hsv_rotation",
                          period=period, center=center, range=range_, **kw)


def test_common_parameter_constants():
    assert cc.COMMON_PARAMETERS == (
        "gain", "offset", "gamma", "contrast", "contrast_pivot",
        "saturation", "hue")
    assert cc.RGB_PARAMETERS == frozenset({"gain", "offset"})
    assert cc.ALGORITHM_PARAMETERS == frozenset({
        "contrast", "saturation", "hue"})


def test_unwrap_raw_single_nested_vector():
    assert cc.unwrap_raw([[(0.1, 0.2, 0.3)]]) == (0.1, 0.2, 0.3)
    assert cc.unwrap_raw([0.5]) == [0.5]
    assert cc.unwrap_raw(2.0) == 2.0


@pytest.mark.parametrize("value", [0.0, -1.0, -2.5])
def test_normalize_gamma_rejects_non_positive(value):
    spec = _spec("gamma", "float", 1.0)
    with pytest.raises(cc.CCValueError) as info:
        cc.normalize_common_value("gamma", value, spec)
    assert info.value.reason_code == "gamma_non_positive"


@pytest.mark.parametrize("value,reason", [
    (float("nan"), "non_finite"),
    (float("inf"), "non_finite"),
    (-float("inf"), "non_finite"),
    (True, "invalid_type"),
    ("2", "invalid_type"),
    ((1.0, 2.0), "invalid_shape"),
    ((1.0, 2.0, 3.0, 4.0), "invalid_shape"),
])
def test_normalize_common_value_rejects_bad_inputs(value, reason):
    spec = _spec("gain", "rgb", (1.0, 1.0, 1.0), "multiply")
    with pytest.raises(cc.CCValueError) as info:
        cc.normalize_common_value("gain", value, spec)
    assert info.value.reason_code == reason


def test_normalize_rgb_broadcasts_scalar_and_preserves_tuple():
    spec = _spec("gain", "rgb", (1.0, 1.0, 1.0), "multiply")
    assert cc.normalize_common_value("gain", 0.5, spec) == (0.5, 0.5, 0.5)
    assert cc.normalize_common_value("gain", (1, 2, 3), spec) == (1.0, 2.0, 3.0)


def test_values_close_handles_float32_and_vectors():
    assert cc.values_close(0.20000000298023224, 0.2)
    assert not cc.values_close(0.21, 0.2)
    assert cc.values_close((0.100000001, 0.200000003, 0.300000012),
                           (0.1, 0.2, 0.3))
    assert not cc.values_close((0.1, 0.2, 0.3), (0.1, 0.2, 0.4))
    assert cc.values_close(False, False)
    assert not cc.values_close(float("nan"), 1.0)
    assert not cc.values_close([1.0], [1.0, 2.0])


def test_neutral_comparison_gain_zero_is_not_neutral():
    spec = _spec("gain", "rgb", (1.0, 1.0, 1.0), "multiply")
    assert cc.is_neutral((1.0, 0.9999999, 1.0), spec)
    assert not cc.is_neutral((0.0, 0.0, 0.0), spec)
    assert not cc.is_neutral(0.0, spec)
    pivot_spec = _spec("contrast_pivot", "float", None)
    assert not cc.is_neutral(0.18, pivot_spec)


def test_mapping_precision_and_unavailable_reason():
    exact = _gain_map(writable=True)
    assert cc.classify_mapping_precision(exact) == cc.PrecisionClass.EXACT
    assert cc.mapping_unavailable_reason(exact) is None

    detection = _gamma_map(writable=False)
    assert cc.classify_mapping_precision(detection) == cc.PrecisionClass.UNSUPPORTED
    assert cc.mapping_unavailable_reason(detection)[0] == "not_writable"

    unknown = CCParamMapping(
        parameter="saturation", attribute="sat", type="float",
        encoding="identity_float", algorithm="unknown", writable=True)
    assert cc.classify_mapping_precision(unknown) == cc.PrecisionClass.UNSUPPORTED
    assert cc.mapping_unavailable_reason(unknown)[0] == "unsupported_algorithm"

    power = CCParamMapping(
        parameter="contrast", attribute="contrast", type="float",
        encoding="identity_float", algorithm="power", writable=False)
    assert cc.classify_mapping_precision(power) == cc.PrecisionClass.APPROXIMATE
    assert cc.mapping_unavailable_reason(power)[0] == "approximate_rule"


def test_issue_key_target_and_message_fields():
    issue = cc.make_issue(
        "cc1", "gain", "rgb_not_uniform",
        detail="requires equal RGB", raw=(1, 2, 3),
        attempted=(1, 2, 3), attribute="level")
    assert issue.key() == ("cc1", "", "gain", "rgb_not_uniform")
    assert "cc1.level" in issue.message
    assert "parameter 'gain'" in issue.message
    assert "rgb_not_uniform" in issue.message
    assert "raw=(1, 2, 3)" in issue.message
    assert "attempted=(1, 2, 3)" in issue.message
    targeted = issue.with_target("arnold")
    assert targeted.key() == ("cc1", "arnold", "gain", "rgb_not_uniform")
    assert "-> arnold" in targeted.message


def test_state_value_accepts_enum_and_string():
    assert cc.state_value(cc.ReadState.OK_NEUTRAL) == "ok_neutral"
    assert cc.state_value("driven") == "driven"


def test_raw_scalar_and_rgb_errors_have_reason_codes():
    with pytest.raises(cc.CCDecodeError) as info:
        cc.raw_scalar(float("nan"), "attr")
    assert info.value.reason_code == "non_finite"
    with pytest.raises(cc.CCDecodeError) as info:
        cc.raw_scalar((1.0, 2.0), "attr")
    assert info.value.reason_code == "invalid_shape"
    with pytest.raises(cc.CCDecodeError) as info:
        cc.raw_rgb((1.0, 2.0), "attr")
    assert info.value.reason_code == "invalid_shape"
    with pytest.raises(cc.CCDecodeError):
        cc.raw_rgb((1.0, float("inf"), 2.0), "attr")


def test_scalar_and_pow2_decoding_specs():
    broadcast = _gain_map("level", "broadcast_float")
    spec = _spec("gain", "rgb", (1.0, 1.0, 1.0), "multiply")
    assert decode_value([1.25], broadcast, spec) == (1.25, 1.25, 1.25)

    pow2 = _gain_map("exposure", "pow2_stops")
    assert decode_value(-3.0, pow2, spec) == pytest.approx((0.125,) * 3)
    assert decode_value(2.0, pow2, spec) == pytest.approx((4.0,) * 3)
    assert encode_value((1.25, 1.25, 1.25), pow2, spec) == pytest.approx(
        math.log2(1.25))
    with pytest.raises(cc.CCEncodeError) as info:
        encode_value((0.0, 0.0, 0.0), pow2, spec)
    assert info.value.reason_code == "non_positive_gain"
    with pytest.raises(cc.CCEncodeError) as info:
        encode_value((1.0, 2.0, 1.0), pow2, spec)
    assert info.value.reason_code == "rgb_not_uniform"
    with pytest.raises(cc.CCDecodeError) as info:
        decode_value(2000.0, pow2, spec)
    assert info.value.reason_code == "non_finite"
