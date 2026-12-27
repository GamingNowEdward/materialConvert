"""Single source of colour-correction encoding type information.

Node mappings and derived outputs infer the native Maya type from the
encoding. Common parameters still declare their type in common.json.
"""

from dataclasses import dataclass
from types import MappingProxyType


@dataclass(frozen=True)
class CCEncodingType:
    native: str
    common: str


CC_ENCODING_TYPES = MappingProxyType({
    "identity_rgb": CCEncodingType("rgb", "rgb"),
    "broadcast_float": CCEncodingType("float", "rgb"),
    "pow2_stops": CCEncodingType("float", "rgb"),
    "identity_float": CCEncodingType("float", "float"),
    "plus_one_float": CCEncodingType("float", "float"),
    "scale2_float": CCEncodingType("float", "float"),
    "hue_degrees": CCEncodingType("float", "float"),
    "uniform_rgb": CCEncodingType("rgb", "rgb"),
    "uniform_rgb_float": CCEncodingType("rgb", "float"),
    "power_contrast_rgb": CCEncodingType("rgb", "float"),
    "power_contrast_float": CCEncodingType("float", "float"),
    "hsv_hue_turns": CCEncodingType("rgb", "float"),
    "hsv_saturation": CCEncodingType("rgb", "float"),
})

CC_DERIVED_ENCODING_TYPES = MappingProxyType({
    "constant": "float",
    "power": "float",
    "shift_rgb": "rgb",
    "parameter_copy": "float",
})


def cc_encoding_native_type(encoding):
    try:
        return CC_ENCODING_TYPES[encoding].native
    except (KeyError, TypeError) as exc:
        raise ValueError(f"unknown CC encoding {encoding!r}") from exc


def cc_derived_encoding_native_type(encoding):
    try:
        return CC_DERIVED_ENCODING_TYPES[encoding]
    except (KeyError, TypeError) as exc:
        raise ValueError(f"unknown derived CC encoding {encoding!r}") from exc
