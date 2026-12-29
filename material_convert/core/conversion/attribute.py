import math

import maya.cmds as cmds

from dataclasses import dataclass, field

from .rules import (
    FOLDED_TO_INDEPENDENT,
    INDEPENDENT_TO_FOLDED,
    EmissionScaleSnapshot,
    emission_ratio,
    folded_weight_keys,
    resolve_weight_rules,
    target_weight_for_folded_color,
)
from ..logger import get_logger
from ..scene.prerequisites import apply_attr_prerequisites
from .results import TransferOutcome

_SOURCE = "AttributeConverter"


@dataclass
class TransferReport(TransferOutcome):
    """Outcome of one ``transfer_all`` pass.

    ``critical`` holds failures that make the whole conversion unusable
    (prerequisites, CC chains) and must fail the material; ``issues`` holds
    non-critical channel failures that leave a partially-built material.  A
    ``critical`` entry is also mirrored into ``critical`` of the shared
    :class:`core.conversion.results.TransferOutcome` contract.
    """
    issues: list = field(default_factory=list)
    critical: list = field(default_factory=list)


class AttributeConverter:

    def __init__(self, config, utils, cc_converter, logger=None):
        self.config = config
        self.utils = utils
        self.cc_converter = cc_converter
        self.log = logger or get_logger()
        self._emission_snapshot = None

    def begin_emission_batch(self):
        """Start one shared, lazily populated scene-settings snapshot."""
        self.end_emission_batch()
        self._emission_snapshot = EmissionScaleSnapshot(
            self._probe_emission_setting,
            on_resolved=self._log_emission_resolution,
        )

    def end_emission_batch(self):
        snapshot = self._emission_snapshot
        self._emission_snapshot = None
        if snapshot is not None:
            snapshot.clear()

    def _probe_emission_setting(self, node, attribute):
        try:
            exists = cmds.objExists(node)
        except Exception as exc:
            self.log.debug(
                f"Failed to query emission setting node {node}: {exc}",
                source=_SOURCE, nodes=(node,))
            return "error", f"failed to query node: {exc}"
        if not exists:
            return "missing", None
        plug = f"{node}.{attribute}"
        try:
            return "value", cmds.getAttr(plug)
        except Exception as exc:
            self.log.debug(
                f"Failed to read emission setting {plug}: {exc}",
                source=_SOURCE, nodes=(node,))
            return "error", f"failed to read {plug}: {exc}"

    def _log_emission_resolution(self, spec, resolution):
        if not resolution.ok:
            return
        if resolution.origin in ("default", "scene"):
            self.log.info(
                f"Emission scale: {resolution.detail}",
                source=_SOURCE,
            )

    @staticmethod
    def _scale_is_one(value):
        return math.isclose(float(value), 1.0, rel_tol=1e-12, abs_tol=0.0)

    @staticmethod
    def _is_unit_weight(value):
        return math.isclose(float(value), 1.0, rel_tol=1e-9, abs_tol=1e-12)

    @staticmethod
    def _scale_text(value):
        return f"{float(value):.12g}"

    def _resolve_emission_transfer(self, source_config, target_config):
        snapshot = self._emission_snapshot
        if snapshot is None:
            raise RuntimeError("emission snapshot is not active")
        source_res = snapshot.resolve(getattr(source_config, "emission_scale", None))
        target_res = snapshot.resolve(getattr(target_config, "emission_scale", None))
        problems = []
        if not source_res.ok:
            problems.append(f"source {source_res.error}")
        if not target_res.ok:
            problems.append(f"target {target_res.error}")
        if problems:
            return None, (
                "emissionColor: skipped emission transfer; emission scale "
                "setting is unreliable (" + "; ".join(problems) + ")"
            )
        try:
            scale = emission_ratio(source_res.divisor, target_res.divisor)
        except ValueError as exc:
            self.log.debug(
                f"Emission scale ratio rejected: {exc}",
                source=_SOURCE,)
            return None, f"emissionColor: skipped emission transfer; {exc}"
        return scale, None

    def _static_rgb(self, color_data):
        if not color_data:
            raise ValueError("missing color data")
        rgb = color_data.get("value")
        if self._is_finite_number(rgb):
            rgb = (rgb, rgb, rgb)
        if (not isinstance(rgb, (tuple, list)) or len(rgb) != 3
                or not all(self._is_finite_number(v) for v in rgb)):
            raise ValueError("invalid static color")
        return tuple(float(v) for v in rgb)

    def _set_black(self, target_plug, target_mat):
        try:
            cmds.setAttr(target_plug, 0, 0, 0)
            return True
        except Exception as exc:
            self.log.warn(
                f"Could not set {target_plug} to black: {exc}",
                source=_SOURCE, nodes=(target_mat,),
            )
            return False

    def collect_attrs(self, mat, source_config):
        attrs_to_collect = set()
        for common_attr in self.config.get_common_attrs():
            maya_attr = source_config.get_maya_attr(common_attr)
            if maya_attr:
                attrs_to_collect.add(maya_attr)

        bump_attrs = source_config.attr_map.get("normal_bump", "")
        if bump_attrs:
            attrs_to_collect.add(bump_attrs)

        self.log.debug(
            f"Collecting {len(attrs_to_collect)} source attribute(s): {sorted(attrs_to_collect)}",
            source=_SOURCE,
            nodes=(mat,),
        )
        return self.utils.collect_attribute_info(mat, list(attrs_to_collect), logger=self.log)

    def _zero_black_colors(self, attr_info, source_config):
        changed = []
        for color_ca, weight_ca in self.config.get_color_weight_pairs():
            color_attr = source_config.get_maya_attr(color_ca)
            weight_attr = source_config.get_maya_attr(weight_ca)
            if not (color_attr and weight_attr):
                continue

            color_data = attr_info.get(color_attr)
            weight_data = attr_info.get(weight_attr)
            if (not color_data or not weight_data
                    or color_data.get("connection")
                    or weight_data.get("connection")):
                continue

            color_val = color_data.get("value")
            weight_val = weight_data.get("value")
            if (isinstance(color_val, (tuple, list)) and tuple(color_val) == (0, 0, 0)
                    and isinstance(weight_val, (int, float)) and weight_val > 0):
                weight_data["value"] = 0
                changed.append(f"{color_attr}/{weight_attr}")

        if changed:
            self.log.info(
                f"Zeroed weight for black source color(s): {', '.join(changed)}",
                source=_SOURCE,
            )
        else:
            self.log.debug("No black-color weight pairs required zeroing", source=_SOURCE)

    _FIX_ALPHA_SKIP = {"opacity", "displacementScale", "displacementTexture"}

    def _fix_alpha_luminance(self, target_mat, target_renderer, target_config):
        if not self.config.alpha_luminance_enabled(target_renderer):
            self.log.debug(
                f"Alpha Is Luminance fix skipped for target renderer {target_renderer}",
                source=_SOURCE,
            )
            return [], []

        failed = []
        fixed = []
        notes = []
        found_alpha = False
        checked = 0
        seen_plugs = set()
        for common_attr, maya_attr in target_config.attr_map.items():
            if common_attr in self._FIX_ALPHA_SKIP or not maya_attr:
                continue

            plug = f"{target_mat}.{maya_attr}"
            if plug in seen_plugs:
                # Several common attrs can share one target attribute (color and
                # its weight often both resolve to the same outAlpha plug): trace
                # it once instead of repeating the whole upstream walk.
                continue
            seen_plugs.add(plug)

            try:
                plug_exists = cmds.objExists(plug)
            except Exception as exc:
                self.log.warn(f"Failed to query {plug}: {exc}", source=_SOURCE, nodes=(target_mat,))
                failed.append(common_attr)
                continue

            if not plug_exists:
                continue

            checked += 1
            alpha_plug = self._trace_alpha_plug(plug)
            if not alpha_plug:
                # A material maps ~30 attributes; one line each would flood the
                # log and the ring buffer. The outcome is summarized once per
                # material below, and a *found* source is already logged by
                # _trace_alpha_plug at DEBUG.
                continue

            found_alpha = True
            tex_node = alpha_plug.split(".")[0]
            try:
                if cmds.attributeQuery("alphaIsLuminance", node=tex_node, exists=True):
                    if cmds.getAttr(f"{tex_node}.alphaIsLuminance"):
                        self.log.debug(
                            f"Alpha Is Luminance already enabled on {tex_node}",
                            source=_SOURCE,
                            nodes=(tex_node,),
                        )
                    else:
                        cmds.setAttr(f"{tex_node}.alphaIsLuminance", True)
                        if tex_node not in fixed:
                            fixed.append(tex_node)
                            self.log.info(
                                f"Enabled Alpha Is Luminance on {tex_node}",
                                source=_SOURCE,
                                nodes=(tex_node,),
                            )
            except Exception as exc:
                self.log.warn(f"Failed to enable alphaIsLuminance on {tex_node}: {exc}", source=_SOURCE, nodes=(tex_node,))
                failed.append(common_attr)

        if checked and not found_alpha:
            self.log.debug(
                f"Alpha Is Luminance: no alpha source on {checked} checked plug(s)",
                source=_SOURCE,
                nodes=(target_mat,),
            )
        return failed, notes

    def _trace_alpha_plug(self, start, visited=None, depth=0):
        """Recursively trace upstream from an attribute/node to find the bitmap texture
        source plug feeding *.outAlpha.
        """
        if depth > 10 or not start:
            self.log.debug(f"Alpha trace stopped at {start!r} (depth={depth})", source=_SOURCE, nodes=(self.utils.node_name_from_plug(start),))
            return None
        if visited is None:
            visited = set()

        try:
            conns = cmds.listConnections(start, plugs=True, source=True, destination=False) or []
        except Exception as exc:
            self.log.warn(f"Failed to trace alpha upstream from {start}: {exc}", source=_SOURCE, nodes=(self.utils.node_name_from_plug(start),))
            return None

        for conn in conns:
            if conn.endswith(".outAlpha"):
                node = conn.split(".")[0]
                try:
                    has_file = cmds.attributeQuery("fileTextureName", node=node, exists=True)
                except Exception as exc:
                    self.log.warn(f"Failed to query fileTextureName on {node}: {exc}", source=_SOURCE, nodes=(node,))
                    has_file = False
                if has_file:
                    self.log.debug(f"Alpha source found: {conn}", source=_SOURCE, nodes=(node,))
                    return conn
                if node in visited:
                    continue
                visited.add(node)
                result = self._trace_alpha_plug(node, visited, depth + 1)
                if result:
                    return result

        for conn in conns:
            src_node = conn.split(".")[0]
            if src_node in visited:
                continue
            visited.add(src_node)
            result = self._trace_alpha_plug(src_node, visited, depth + 1)
            if result:
                return result
        return None

    @staticmethod
    def _is_finite_number(value):
        return (isinstance(value, (int, float)) and not isinstance(value, bool)
                and math.isfinite(value))

    def _transfer_scaled_weight(self, target_mat, target_attr, src_attr_name,
                                src_data, cc_cache, target_renderer, report,
                                scale, connection_warning=""):
        """Transfer an independent scalar emission weight with ``W * scale``."""
        if not src_data:
            message = f"{src_attr_name}: missing weight data"
            self.log.warn(message, source=_SOURCE, nodes=(target_mat,))
            report.issues.append(message)
            return False
        if src_data.get("connection"):
            unsupported_before = len(report.unsupported)
            ok = self._transfer_one(
                target_mat, target_attr, src_attr_name, src_data,
                cc_cache, target_renderer, report=report)
            if ok and len(report.unsupported) == unsupported_before and connection_warning:
                report.issues.append(
                    f"emissionWeight ({target_mat}.{target_attr}): {connection_warning}")
            if ok and not self._scale_is_one(scale):
                report.issues.append(
                    f"emissionWeight: retained connected weight through "
                    f"{src_attr_name}; emission scale x{self._scale_text(scale)} "
                    f"was not applied")
            return ok
        value = src_data.get("value")
        if not self._is_finite_number(value):
            return self._transfer_one(
                target_mat, target_attr, src_attr_name, src_data,
                cc_cache, target_renderer, report=report)
        scaled = float(value) * float(scale)
        if not math.isfinite(scaled):
            message = (
                f"emissionWeight: scaled value from {src_attr_name} is non-finite "
                f"(scale x{self._scale_text(scale)})")
            self.log.warn(message, source=_SOURCE, nodes=(target_mat,))
            report.issues.append(message)
            return False
        scaled_data = dict(src_data)
        scaled_data["value"] = scaled
        scaled_data["connection"] = None
        return self._transfer_one(
            target_mat, target_attr, src_attr_name, scaled_data,
            cc_cache, target_renderer, report=report)

    def _transfer_folded_color_scaled(self, target_mat, target_attr,
                                      src_attr_name, color_data,
                                      cc_cache, target_renderer, report,
                                      scale):
        """Transfer a folded-to-folded color, scaling static values by ``scale``."""
        if color_data and color_data.get("connection"):
            ok = self._transfer_one(
                target_mat, target_attr, src_attr_name, color_data,
                cc_cache, target_renderer, report=report)
            if ok and not self._scale_is_one(scale):
                report.issues.append(
                    f"emissionColor: retained connected folded color; emission "
                    f"scale x{self._scale_text(scale)} was not applied")
            return ok
        target_plug = f"{target_mat}.{target_attr}"
        try:
            rgb = self._static_rgb(color_data)
            effective = tuple(channel * float(scale) for channel in rgb)
            if not all(math.isfinite(channel) for channel in effective):
                raise ValueError("non-finite scaled color")
        except Exception as exc:
            message = f"emissionColor: {exc}"
            self.log.warn(message, source=_SOURCE, nodes=(target_mat,))
            report.issues.append(message)
            self._set_black(target_plug, target_mat)
            return False
        return self._transfer_one(
            target_mat, target_attr, src_attr_name,
            {"value": effective, "connection": None},
            cc_cache, target_renderer, report=report)

    def _transfer_weighted_color(self, target_mat, target_attr,
                                 src_attr_name, color_data,
                                 rule, weight_data,
                                 cc_cache, target_renderer, report,
                                 scale=1.0):
        """Fold color and weight into one target color without helper nodes.

        Static constants are computed directly. A connected color can only be
        passed through exactly when its effective weight ``W * scale`` is one;
        otherwise the live color is retained and every unapplied weight, scale
        or driver is reported as a non-critical issue.
        """
        target_plug = f"{target_mat}.{target_attr}"
        color_key = rule.color
        weight_key = rule.weight
        try:
            if not weight_data:
                raise ValueError(f"missing {weight_key} data")
            driven = weight_data.get("connection")
            weight = weight_data.get("value")
            if not driven and not self._is_finite_number(weight):
                raise ValueError(f"invalid {weight_key} value {weight!r}")
            if not driven and weight == 0:
                cmds.setAttr(target_plug, 0, 0, 0)
                return True

            if not color_data:
                raise ValueError(f"missing {color_key} data")
            color_driven = color_data.get("connection")
            rgb = None if color_driven else self._static_rgb(color_data)

            if not color_driven and not driven:
                effective_weight = float(weight) * float(scale)
                effective = tuple(channel * effective_weight for channel in rgb)
                if not all(math.isfinite(channel) for channel in effective):
                    raise ValueError("non-finite weighted color")
                cmds.setAttr(target_plug, *effective)
                return True

            if color_driven and not driven:
                effective_weight = float(weight) * float(scale)
                if self._is_unit_weight(effective_weight):
                    return self._transfer_one(
                        target_mat, target_attr, src_attr_name, color_data,
                        cc_cache, target_renderer, report=report)
                ok = self._transfer_one(
                    target_mat, target_attr, src_attr_name, color_data,
                    cc_cache, target_renderer, report=report)
                if not ok:
                    return False
                if not self._is_unit_weight(weight):
                    report.issues.append(
                        f"{color_key}: retained connected color; {weight_key} "
                        f"{self._scale_text(weight)} was not folded")
                if not self._scale_is_one(scale):
                    report.issues.append(
                        f"{color_key}: emission scale x{self._scale_text(scale)} "
                        f"was not applied to the connected folded color")
                return True

            if not color_driven and driven:
                ok = self._transfer_one(
                    target_mat, target_attr, src_attr_name,
                    {"value": rgb, "connection": None},
                    cc_cache, target_renderer, report=report)
                if not ok:
                    return False
                report.issues.append(
                    f"{color_key}: retained static color; dynamic {weight_key} "
                    f"was lost because it cannot be folded")
                if not self._scale_is_one(scale):
                    report.issues.append(
                        f"{color_key}: emission scale x{self._scale_text(scale)} "
                        f"was not applied to the dynamic folded weight")
                return True

            ok = self._transfer_one(
                target_mat, target_attr, src_attr_name, color_data,
                cc_cache, target_renderer, report=report)
            if not ok:
                return False
            report.issues.append(
                f"{color_key}: retained connected color; dynamic {weight_key} "
                f"was lost because it cannot be folded")
            if not self._scale_is_one(scale):
                report.issues.append(
                    f"{color_key}: emission scale x{self._scale_text(scale)} "
                    f"was not applied to the dynamic folded weight")
            return True
        except Exception as exc:
            message = f"{color_key}: {exc}"
            self.log.warn(message, source=_SOURCE, nodes=(target_mat,))
            report.issues.append(message)
            self._set_black(target_plug, target_mat)
            return False

    def apply_alpha_luminance(self, target_mat, target_renderer, target_config):
        """Apply the non-critical texture fix only after a successful SG commit."""
        try:
            alpha_failed, alpha_notes = self._fix_alpha_luminance(
                target_mat, target_renderer, target_config)
        except Exception as exc:
            self.log.warn(
                f"Failed to apply Alpha Is Luminance fix on {target_mat}: {exc}",
                source=_SOURCE, nodes=(target_mat,),
            )
            return [f"alphaIsLuminance fix failed: {exc}"]
        issues = [f"{failed}: alphaIsLuminance not enabled"
                  for failed in alpha_failed]
        issues.extend(alpha_notes)
        if issues:
            self.log.warn(
                f"Non-critical transfer issue(s): {'; '.join(issues)}",
                source=_SOURCE, nodes=(target_mat,),
            )
        return issues

    def _check_patterns(self, source_config, target_renderer, attr_info, report):
        """Report foreign pattern nodes before a compatible Maya plug hides the loss."""
        if source_config.renderer == target_renderer:
            return
        lookup = getattr(self.config, "incompatible_patterns", None)
        patterns = lookup(target_renderer) if lookup else ()
        if not patterns:
            return
        checked = set()
        for data in attr_info.values():
            connection = data.get("connection") or {}
            node = connection.get("node")
            if not node or node in checked:
                continue
            try:
                for upstream in [node] + list(cmds.listHistory(node, pruneDagObjects=True) or []):
                    if upstream in checked:
                        continue
                    checked.add(upstream)
                    kind = cmds.nodeType(upstream)
                    if kind in patterns:
                        report.issues.append(
                            f"Native pattern {upstream} ({kind}) may not evaluate in {target_renderer}")
            except Exception as exc:
                self.log.warn(f"Could not inspect upstream nodes of {node}: {exc}",
                              source=_SOURCE, nodes=(node,))
                report.issues.append(f"Unverified upstream pattern: {node}")

    def _metallic_inputs(self, source_mat, target_mat, source, target, data,
                         cc_cache, renderer, report):
        from ..scene.metallic import apply_metallic, extract_metallic

        def unpack(record):
            return {"value": record.get("value"),
                    "connection": (record.get("connection") or {}).get("plug")}

        inputs = {key: unpack(data[attr]) for key, attr in source.attr_map.items()
                  if attr in data}
        overrides = {}
        consumed = set()
        if source.metallic_model:
            overrides, issues = extract_metallic(source, source_mat, inputs, self.log)
            report.issues.extend(issues)
            inputs.update(overrides)
        if target.metallic_model:
            # A converted color chain must feed both native lobes from the
            # replacement plug. Never reconnect a retired source CC output.
            key = source.get_maya_attr("baseColor")
            if key in cc_cache:
                attr = target.get_maya_attr("baseColor")
                if not self._transfer_one(target_mat, attr, key, data[key], cc_cache,
                                          renderer, report=report):
                    report.critical.append("Failed to transfer metallic base color chain")
                    return {}, set()
                plug = cmds.connectionInfo(f"{target_mat}.{attr}", sourceFromDestination=True)
                inputs["baseColor"] = {"value": None, "connection": plug or None}
            for common in ("metallic", "baseColorWeight"):
                if source.get_maya_attr(common) in cc_cache:
                    inputs.pop(common, None)
                    report.issues.append(f"{common}: driven correction cannot be approximated safely")
            consumed, issues = apply_metallic(target, target_mat, inputs, self.log)
            report.issues.extend(issues)
        records = {}
        for key, entry in overrides.items():
            plug = entry.get("connection")
            records[key] = {"value": entry.get("value"), "connection": (
                {"node": plug.split(".", 1)[0], "plug": plug} if plug else None)}
        return records, consumed

    def transfer_all(self, target_mat, source_config, target_config, target_renderer,
                     attr_info, cc_cache, invert_attrs=None, source_mat=None):
        owned = self._emission_snapshot is None
        if owned:
            self.begin_emission_batch()
        try:
            return self._transfer_all_impl(
                target_mat, source_config, target_config, target_renderer,
                attr_info, cc_cache, invert_attrs=invert_attrs,
                source_mat=source_mat)
        finally:
            if owned:
                self.end_emission_batch()

    def _transfer_all_impl(self, target_mat, source_config, target_config, target_renderer,
                           attr_info, cc_cache, invert_attrs=None, source_mat=None):
        invert_attrs = invert_attrs or set()
        report = TransferReport()
        self._check_patterns(source_config, target_renderer, attr_info, report)
        joint = any(isinstance(getattr(cfg, "metallic_model", None), dict)
                    and cfg.metallic_model for cfg in (source_config, target_config))
        overrides, consumed = {}, set()
        if joint:
            overrides, consumed = self._metallic_inputs(
                source_mat, target_mat, source_config, target_config, attr_info,
                cc_cache, target_renderer, report)
            if report.critical:
                report.ok = False
                return report
            for name, neutral, detail in (
                    ("opacity", 1, "cutout presence and RGB opacity can differ"),
                    ("transmissionWeight", 0, "glass reflection and refraction use separate controls"),
                    ("coatWeight", 0, "independent coat weight is not represented")):
                entry = attr_info.get(source_config.get_maya_attr(name), {})
                value = entry.get("value")
                values = value if isinstance(value, (list, tuple)) else (value,)
                if entry.get("connection") or any(v is not None and v != neutral for v in values):
                    report.issues.append(f"{name}: {detail}")
        self._zero_black_colors(attr_info, source_config)
        emission_scale, emission_issue = self._resolve_emission_transfer(
            source_config, target_config)
        emission_blocked = emission_scale is None
        if emission_blocked:
            report.issues.append(emission_issue)
        source_emission_folded = source_config.folds_weight("emissionColor")
        target_emission_folded = target_config.folds_weight("emissionColor")
        weight_rules = resolve_weight_rules(
            source_config, target_config, self.config.get_color_weight_pairs())
        to_folded = {rule.color: rule for rule in weight_rules
                     if rule.direction == INDEPENDENT_TO_FOLDED}
        folded_weights = folded_weight_keys(weight_rules)
        # Route derived weights through the usual prerequisites and plug checks.
        derived_weights = {rule.weight: rule for rule in weight_rules
                           if rule.direction == FOLDED_TO_INDEPENDENT}

        transferred = 0
        skipped = 0
        skip_attrs = {"normal_bump", "displacementScale", "displacementTexture"} | set(consumed)
        if emission_blocked:
            skip_attrs.update(("emissionColor", "emissionWeight"))
        declared = {a for rule in getattr(target_config, "limitations", ())
                    for a in rule["attributes"]}
        for common_attr in self.config.get_common_attrs():
            if common_attr in skip_attrs:
                self.log.debug(f"Skipping specialized attribute {common_attr}", source=_SOURCE)
                continue

            if common_attr in folded_weights:
                self.log.debug(f"{common_attr} is folded into its color channel",
                               source=_SOURCE, nodes=(target_mat,))
                continue

            derived = derived_weights.get(common_attr)
            src_maya_attr = (derived.source_color if derived
                             else source_config.get_maya_attr(common_attr))
            tgt_maya_attr = target_config.get_maya_attr(common_attr)
            if common_attr in overrides and not src_maya_attr:
                src_maya_attr = common_attr

            if not src_maya_attr or not tgt_maya_attr:
                missing = overrides.get(common_attr, attr_info.get(src_maya_attr, {}))
                value = missing.get("value")
                neutral = False
                if joint and target_config.metallic_model and not missing.get("connection"):
                    if common_attr in ("specularColor", "specularWeight"):
                        neutral = value == 1 or value == (1, 1, 1)
                    elif common_attr in ("coatColor", "coatIor"):
                        coat = attr_info.get(source_config.get_maya_attr("coatWeight"), {})
                        neutral = not coat.get("connection") and coat.get("value") == 0
                if (not neutral and not tgt_maya_attr and common_attr not in declared and
                        (missing.get("connection") or (isinstance(value, (int, float)) and value)
                         or (isinstance(value, (tuple, list)) and any(value)))):
                    report.issues.append(f"{common_attr}: no target mapping; source value omitted")
                self.log.debug(
                    f"{common_attr}: unmapped (src={src_maya_attr!r}, tgt={tgt_maya_attr!r})",
                    source=_SOURCE,
                    nodes=(target_mat,),
                )
                skipped += 1
                continue

            weighted_rule = to_folded.get(common_attr)
            src_data = overrides.get(common_attr, attr_info.get(src_maya_attr))
            if derived:
                derived_weight = target_weight_for_folded_color(src_data)
                if common_attr == "emissionWeight":
                    src_data = {"value": derived_weight * emission_scale}
                else:
                    src_data = {"value": derived_weight}
            if not src_data and not weighted_rule:
                self.log.debug(f"{common_attr}: no source data for {src_maya_attr}", source=_SOURCE, nodes=(target_mat,))
                skipped += 1
                continue

            prereq_outcome = apply_attr_prerequisites(
                target_mat, target_config, common_attr, logger=self.log)
            if not prereq_outcome:
                # the mapping is meaningless without its switch (e.g. V-Ray useRoughness)
                detail = "; ".join(prereq_outcome.failures) or "unknown cause"
                report.critical.append(f"{common_attr}: prerequisite failed ({detail})")
                skipped += 1
                continue

            crit_before = len(report.critical)
            issues_before = len(report.issues)
            if weighted_rule:
                factor = (emission_scale if weighted_rule.color == "emissionColor"
                          else 1.0)
                ok = self._transfer_weighted_color(
                    target_mat, tgt_maya_attr, src_maya_attr, src_data,
                    weighted_rule,
                    attr_info.get(weighted_rule.source_weight),
                    cc_cache, target_renderer, report, scale=factor)
            elif (common_attr == "emissionWeight" and not derived
                  and not source_emission_folded and not target_emission_folded):
                ok = self._transfer_scaled_weight(
                    target_mat, tgt_maya_attr, src_maya_attr, src_data,
                    cc_cache, target_renderer, report, emission_scale,
                    getattr(target_config, "emission_weight_connection_warning", ""))
            elif (common_attr == "emissionColor"
                  and source_emission_folded and target_emission_folded):
                ok = self._transfer_folded_color_scaled(
                    target_mat, tgt_maya_attr, src_maya_attr, src_data,
                    cc_cache, target_renderer, report, emission_scale)
            else:
                reverse_gloss = (
                    common_attr in invert_attrs
                    and common_attr in ("specularRoughness", "coatRoughness", "fuzzRoughness")
                    and bool(src_data.get("connection"))
                )
                unsupported_before = len(report.unsupported)
                ok = self._transfer_one(
                    target_mat, tgt_maya_attr, src_maya_attr, src_data, cc_cache,
                    target_renderer, invert=common_attr in invert_attrs and not reverse_gloss,
                    report=report)
                if ok and reverse_gloss and len(report.unsupported) == unsupported_before:
                    self._reverse_glossiness(target_mat, tgt_maya_attr, src_maya_attr, report)
            if ok:
                transferred += 1
            else:
                skipped += 1
                if len(report.critical) == crit_before and len(report.issues) == issues_before:
                    report.issues.append(f"{common_attr}: transfer failed")

        self.log.info(
            f"Attribute transfer finished: {transferred} transferred, {skipped} skipped, "
            f"{len(report.issues)} issue(s), {len(report.critical)} critical",
            source=_SOURCE,
            nodes=(target_mat,),
            event="attribute_transfer_summary",
            details={
                "target_material": target_mat,
                "transferred": transferred,
                "skipped": skipped,
                "issues": len(report.issues),
                "critical": len(report.critical),
            },
        )
        if report.critical:
            self.log.warn(
                f"Critical transfer failure(s): {'; '.join(report.critical)}",
                source=_SOURCE, nodes=(target_mat,),
            )
        if report.issues:
            self.log.warn(
                f"Non-critical transfer issue(s): {'; '.join(report.issues)}",
                source=_SOURCE, nodes=(target_mat,),
            )
        # Keep ``ok`` consistent with the documented TransferOutcome contract:
        # a report with critical entries must not be truthy.
        report.ok = not report.critical
        return report

    def _reverse_glossiness(self, target_mat, target_attr, source_attr, report):
        """Invert the final transferred scalar, including any replaced CC output."""
        target = f"{target_mat}.{target_attr}"
        try:
            upstream = cmds.connectionInfo(target, sourceFromDestination=True)
            if not upstream:
                raise RuntimeError("no incoming connection")
            node = cmds.shadingNode("reverse", asUtility=True,
                                    name=f"{target_mat}_{source_attr}_invert")
            if not node:
                raise RuntimeError("reverse creation failed")
            # Keep the direct connection until the replacement input is ready.
            cmds.connectAttr(upstream, f"{node}.inputX")
            cmds.connectAttr(f"{node}.outputX", target, force=True)
            self.log.debug(
                f"{source_attr}: connected reverse node {node} -> {target}",
                source=_SOURCE,
                nodes=(node, target_mat),
                event="invert",
                details={
                    "category": "invert",
                    "action": "create",
                    "node": node,
                    "material": target_mat,
                    "channel": source_attr,
                    "attribute": target_attr,
                    "mode": "reverse_node",
                },
            )
        except Exception as exc:
            message = f"{source_attr}: glossiness inversion failed on {target}: {exc}"
            report.issues.append(message)
            self.log.warn(
                message,
                source=_SOURCE,
                nodes=(target_mat,),
                event="diagnostic",
                details={
                    "reason_code": "glossiness_invert_failed",
                    "critical": False,
                    "material": target_mat,
                    "channel": source_attr,
                    "attribute": target_attr,
                    "detail": message,
                },
            )

    def _transfer_one(self, target_mat, target_attr, src_attr_name,
                      src_data, cc_cache, target_renderer, invert=False, report=None):
        target_plug = f"{target_mat}.{target_attr}"
        try:
            plug_exists = cmds.objExists(target_plug)
        except Exception as exc:
            self.log.warn(f"Failed to query {target_plug}: {exc}", source=_SOURCE, nodes=(target_mat,))
            return False

        if not plug_exists:
            self.log.warn(f"{src_attr_name}: target plug {target_plug} does not exist", source=_SOURCE, nodes=(target_mat,))
            return False

        connection = src_data.get("connection")
        value = src_data.get("value")

        if not connection and invert and isinstance(value, (int, float)) and not isinstance(value, bool):
            value = 1.0 - value
            self.log.debug(
                f"{src_attr_name}: inverted scalar value -> {value}",
                source=_SOURCE, nodes=(target_mat,),
                event="invert",
                details={
                    "category": "invert",
                    "action": "transform",
                    "node": target_mat,
                    "material": target_mat,
                    "channel": src_attr_name,
                    "attribute": target_attr,
                    "mode": "constant",
                },
            )

        if connection:
            if invert:
                message = (
                    f"{src_attr_name}: connected value kept without 1 - x inversion "
                    f"(no helper nodes allowed)")
                if report is not None:
                    report.issues.append(message)
                    self.log.debug(
                        message,
                        source=_SOURCE,
                        nodes=(target_mat,),
                        event="diagnostic",
                        details={
                            "reason_code": "connected_invert_unsupported",
                            "critical": False,
                            "material": target_mat,
                            "channel": src_attr_name,
                            "attribute": target_attr,
                            "detail": message,
                        },
                    )
                else:
                    self.log.warn(message, source=_SOURCE, nodes=(target_mat,))
            cc_entry = cc_cache.get(src_attr_name)

            if cc_entry:
                if report is None:
                    report = TransferReport()
                cc_outcome = self.cc_converter.transfer(cc_entry, target_plug, target_renderer)
                # An unsupported (e.g. multi-hop shared) chain is a known limit:
                # the source network is untouched, so this is not a hard failure
                # but it must be reported instead of looking like a plain success.
                report.issues.extend(cc_outcome.issues)
                report.issues.extend(cc_outcome.unsupported)
                report.unsupported.extend(cc_outcome.unsupported)
                if not cc_outcome:
                    report.critical.extend(
                        cc_outcome.critical or [f"{src_attr_name}: CC conversion failed"])
                    self.log.warn(f"{src_attr_name}: CC chain conversion failed for {target_plug}", source=_SOURCE, nodes=(target_mat,))
                    return False
                if cc_outcome.unsupported:
                    self.log.debug(
                        f"{src_attr_name}: CC chain left unconverted for {target_plug}",
                        source=_SOURCE, nodes=(target_mat,))
                    return True
                self.log.debug(f"{src_attr_name}: transferred CC chain to {target_plug}", source=_SOURCE, nodes=(target_mat, self.utils.node_name_from_plug(cc_entry.get("output_plug"))))
                return True

            src_conn_plug = connection.get("plug")
            if not src_conn_plug:
                self.log.warn(
                    f"{src_attr_name}: source connection has no plug for {target_plug}",
                    source=_SOURCE,
                    nodes=(target_mat,),
                )
                return False

            if self.utils.smart_connect(src_conn_plug, target_plug, logger=self.log):
                self.log.debug(f"{src_attr_name}: connected {src_conn_plug} -> {target_plug}", source=_SOURCE, nodes=(self.utils.node_name_from_plug(src_conn_plug), target_mat))
                return True
            self.log.warn(f"{src_attr_name}: failed to connect {src_conn_plug} -> {target_plug}", source=_SOURCE, nodes=(self.utils.node_name_from_plug(src_conn_plug), target_mat))
            return False

        if isinstance(value, (int, float)):
            if not math.isfinite(value):
                # Maya accepts NaN/Inf silently and the value would then corrupt
                # the material (black spots / render artifacts) with no hint in
                # the log or the result.
                self.log.warn(
                    f"{src_attr_name}: refusing to write non-finite value {value!r} "
                    f"to {target_plug}",
                    source=_SOURCE, nodes=(target_mat,),
                )
                return False
            try:
                attr_type = cmds.getAttr(target_plug, type=True)
                if attr_type in ("float3", "double3"):
                    cmds.setAttr(target_plug, value, value, value)
                    self.log.debug(f"{src_attr_name}: broadcast float {value} -> {target_plug}", source=_SOURCE, nodes=(target_mat,))
                else:
                    cmds.setAttr(target_plug, value)
                    self.log.debug(f"{src_attr_name}: set {target_plug} = {value}", source=_SOURCE, nodes=(target_mat,))
                return True
            except Exception as exc:
                self.log.warn(f"{src_attr_name}: failed to set float value on {target_plug}: {exc}", source=_SOURCE, nodes=(target_mat,))
                return False

        if isinstance(value, (tuple, list)) and len(value) >= 3:
            try:
                cmds.setAttr(target_plug, *value)
                self.log.debug(f"{src_attr_name}: set color {target_plug} = {tuple(value)}", source=_SOURCE, nodes=(target_mat,))
                return True
            except Exception as first_exc:
                self.log.debug(
                    f"{src_attr_name}: color set failed on {target_plug}, trying first channel: {first_exc}",
                    source=_SOURCE,
                    nodes=(target_mat,),
                )
                try:
                    cmds.setAttr(target_plug, value[0])
                    self.log.info(
                        f"{src_attr_name}: color fell back to first channel on {target_plug}",
                        source=_SOURCE,
                        nodes=(target_mat,),
                    )
                    return True
                except Exception as second_exc:
                    self.log.warn(
                        f"{src_attr_name}: failed to set color value on {target_plug}: "
                        f"first={first_exc}, second={second_exc}",
                        source=_SOURCE,
                        nodes=(target_mat,),
                    )
                    return False

        self.log.warn(f"{src_attr_name}: unsupported value type {type(value).__name__}", source=_SOURCE, nodes=(target_mat,))
        return False
