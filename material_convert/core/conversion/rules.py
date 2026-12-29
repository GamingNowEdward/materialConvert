"""Configuration-driven conversion decisions shared by validation and execution.

Only the callers read and write the Maya scene. Inputs here are material
configurations, universal color/weight pairs and collected source attributes.
"""

import math
from dataclasses import dataclass

from ..logger import get_logger


INDEPENDENT_TO_FOLDED = "independent_to_folded"
FOLDED_TO_INDEPENDENT = "folded_to_independent"


@dataclass(frozen=True)
class WeightRule:
    color: str
    weight: str
    direction: str
    source_color: str
    source_weight: str


def resolve_weight_rules(source_config, target_config, pairs):
    """Return only pairs requiring a transformation. All others map directly."""
    rules = []
    for pair in pairs:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            continue
        color, weight = pair
        src_folded = source_config.folds_weight(color)
        dst_folded = target_config.folds_weight(color)
        if src_folded == dst_folded:
            continue
        src_color = source_config.get_maya_attr(color)
        if not src_color or not target_config.get_maya_attr(color):
            continue
        src_weight = source_config.get_maya_attr(weight)
        dst_weight = target_config.get_maya_attr(weight)
        if dst_folded and src_weight and not dst_weight:
            direction = INDEPENDENT_TO_FOLDED
        elif src_folded and dst_weight and not src_weight:
            direction = FOLDED_TO_INDEPENDENT
        else:
            continue
        rules.append(WeightRule(color, weight, direction, src_color, src_weight))
    return tuple(rules)


def folded_weight_keys(weight_rules):
    return {rule.weight for rule in weight_rules if rule.direction == INDEPENDENT_TO_FOLDED}


def target_weight_for_folded_color(color_data):
    """A connected color may become nonblack at any time."""
    if not color_data:
        return 0
    if color_data.get("connection"):
        return 1
    value = color_data.get("value")
    channels = value if isinstance(value, (tuple, list)) else (value,)
    return int(any(isinstance(c, (int, float)) and c != 0 for c in channels))


@dataclass(frozen=True)
class LimitNotice:
    channel: str
    attributes: tuple
    missing_on: str
    active_when: str
    text: str


def resolve_limitations(source_config, target_config):
    """Only report controls available on the opposite side of a declared gap."""
    source_name = source_config.uiPanel_display_name or source_config.node_type
    target_name = target_config.uiPanel_display_name or target_config.node_type
    notices = []
    for side, limited, other, action in (
        ("source", source_config, target_config, "missing on source, so target defaults will be used"),
        ("target", target_config, source_config, "cannot be transferred to the target"),
    ):
        for rule in limited.limitations:
            missing = tuple(attr for attr in rule["attributes"]
                            if not limited.get_maya_attr(attr) and other.get_maya_attr(attr))
            if missing:
                text = (f"{source_name} -> {target_name} ({rule['channel']}): "
                        f"{', '.join(missing)} {action}. {rule['message']}")
                notices.append(LimitNotice(rule["channel"], missing, side,
                                           rule["active_when"], text))
    return tuple(notices)


def limitation_connected(notice, source_config, attr_info):
    return any(attr_info.get(source_config.get_maya_attr(attr), {}).get("connection")
               for attr in notice.attributes)


def limitation_active(notice, source_config, attr_info):
    """A driven or unreadable (None) control may be active at render time."""
    control = attr_info.get(source_config.get_maya_attr(notice.active_when), {})
    return bool(control.get("connection") or control.get("value", 0) != 0
                or limitation_connected(notice, source_config, attr_info))


def classify_limitations(notices, source_config, attr_info):
    active = []
    inactive = []
    for notice in notices or ():
        if limitation_active(notice, source_config, attr_info):
            active.append(notice)
        else:
            inactive.append(notice)
    return tuple(active), tuple(inactive)


# --------------------------------------------------------------------------- #
# Emission scale resolution (pure Python, Maya access goes through probe)
# --------------------------------------------------------------------------- #

@dataclass(frozen=True)
class EmissionResolution:
    ok: bool
    divisor: float = None
    origin: str = ""
    detail: str = ""
    error: str = ""


def _positive_finite(value):
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(float(value)) and float(value) > 0.0)


def _number_text(value):
    return f"{float(value):.12g}"


def _spec_attr(spec, name, default=None):
    if spec is None:
        return default
    if isinstance(spec, dict):
        return spec.get(name, default)
    return getattr(spec, name, default)


def emission_ratio(source_divisor, target_divisor):
    """Return the single conversion multiplier ``D_target / D_source``."""
    if not _positive_finite(source_divisor):
        raise ValueError(f"invalid emission source divisor {source_divisor!r}")
    if not _positive_finite(target_divisor):
        raise ValueError(f"invalid emission target divisor {target_divisor!r}")
    return float(target_divisor) / float(source_divisor)


def resolve_emission_scale(spec, probe):
    """Resolve one declared emission divisor using scene probe or default."""
    if spec is None:
        return EmissionResolution(True, 1.0, "constant", "constant divisor 1")
    kind = _spec_attr(spec, "kind", "constant")
    if kind == "constant":
        value = _spec_attr(spec, "value", 1.0)
        if not _positive_finite(value):
            return EmissionResolution(
                False, error=f"constant divisor {value!r} is not a positive finite number")
        divisor = float(value)
        return EmissionResolution(
            True, divisor, "constant",
            f"constant divisor {_number_text(divisor)} (source=constant)")
    node = _spec_attr(spec, "node", "")
    attribute = _spec_attr(spec, "attribute", "")
    if kind not in ("number", "switch") or not node or not attribute:
        return EmissionResolution(
            False, error=f"invalid emission_scale declaration kind={kind!r}")
    plug = f"{node}.{attribute}"
    try:
        state, raw = probe(node, attribute)
    except Exception as exc:
        get_logger().debug(
            f"Emission scale probe failed for {plug}: {exc}",
            source="EmissionScale", nodes=(node,))
        return EmissionResolution(
            False, error=f"{plug}: failed to query setting: {exc}")
    if state == "missing":
        default = _spec_attr(spec, "default")
        if not _positive_finite(default):
            return EmissionResolution(
                False, error=f"{plug}: missing validated default divisor")
        divisor = float(default)
        return EmissionResolution(
            True, divisor, "default",
            f"{plug}: setting node missing; using validated default divisor "
            f"{_number_text(divisor)} (source=default)")
    if state != "value":
        return EmissionResolution(False, error=f"{plug}: {raw}")
    if kind == "number":
        if not _positive_finite(raw):
            return EmissionResolution(
                False,
                error=f"{plug}: value {raw!r} is not a positive finite number")
        divisor = float(raw)
        return EmissionResolution(
            True, divisor, "scene",
            f"{plug}={_number_text(divisor)}: divisor {_number_text(divisor)} "
            f"(source=scene)")
    flag = None
    if isinstance(raw, bool):
        flag = raw
    elif (isinstance(raw, (int, float)) and not isinstance(raw, bool)
            and float(raw) in (0.0, 1.0)):
        flag = bool(raw)
    if flag is None:
        return EmissionResolution(
            False, error=f"{plug}: value {raw!r} is not a boolean switch")
    when_true = _spec_attr(spec, "when_true")
    when_false = _spec_attr(spec, "when_false")
    divisor_value = when_true if flag else when_false
    if not _positive_finite(divisor_value):
        return EmissionResolution(
            False, error=f"{plug}: switch mapping for {flag} is not a positive finite number")
    divisor = float(divisor_value)
    return EmissionResolution(
        True, divisor, "scene",
        f"{plug}={flag}: divisor {_number_text(divisor)} (source=scene)")


class EmissionScaleSnapshot:
    """Per-batch cache of resolved scene values; cleared by its owner."""

    def __init__(self, probe, on_resolved=None):
        self._probe = probe
        self._on_resolved = on_resolved
        self._cache = {}

    @staticmethod
    def _key(spec):
        return (
            _spec_attr(spec, "kind", "constant"),
            _spec_attr(spec, "value", 1.0),
            _spec_attr(spec, "node", ""),
            _spec_attr(spec, "node_type", ""),
            _spec_attr(spec, "attribute", ""),
            _spec_attr(spec, "default"),
            _spec_attr(spec, "when_true"),
            _spec_attr(spec, "when_false"),
        )

    def resolve(self, spec):
        key = self._key(spec)
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        resolution = resolve_emission_scale(spec, self._probe)
        self._cache[key] = resolution
        if self._on_resolved is not None:
            self._on_resolved(spec, resolution)
        return resolution

    def clear(self):
        self._cache.clear()
