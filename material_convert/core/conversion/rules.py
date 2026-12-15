"""Configuration-driven conversion decisions shared by validation and execution.

Only the callers read and write the Maya scene. Inputs here are material
configurations, universal color/weight pairs and collected source attributes.
"""

from dataclasses import dataclass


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
