"""Plain-Python Markdown report body generation from structured operation data."""
import time

from .formatting import (
    code_span,
    escape_cell,
    fenced_block,
    one_line,
    render_raw_log,
    table,
    value_repr,
)
from .sanitize import sanitize_text

_OPERATION_TITLES = {
    "Conversion": "Conversion Report",
    "MaterialBuild": "Material Build Report",
    "BatchBuild": "Batch Build Report",
    "BatchScan": "Batch Scan Report",
    "ConfigValidation": "Config Validation Report",
    "ColorspaceRefresh": "Colorspace Refresh Report",
    "ColorspaceApplySelected": "Colorspace Apply Selected Report",
    "ColorspaceApplyAll": "Colorspace Apply All Report",
    "ColorspaceManual": "Colorspace Manual Assignment Report",
    "ColorspaceIgnoreRules": "Colorspace Ignore Rules Report",
}

_ACTION_ORDER = (
    "create", "replace", "reuse", "commit", "rollback", "abort",
    "disconnect_old", "enable", "transform", "bypass", "redirect", "apply",
)
_ACTION_LABELS = {
    "create": "create",
    "replace": "replace",
    "reuse": "reuse",
    "commit": "commit",
    "rollback": "rollback",
    "abort": "abort",
    "disconnect_old": "disconnect old",
    "enable": "enable",
    "transform": "transform",
    "bypass": "bypass",
    "redirect": "redirect",
    "apply": "apply",
}
_CATEGORY_ORDER = (
    "material", "sg", "bump", "normal", "bump_normal", "displacement",
    "invert", "color_correction", "builder_support",
)
_CATEGORY_LABELS = {
    "material": "Material creation",
    "sg": "Shading engine wiring",
    "bump": "Bump",
    "normal": "Normal",
    "bump_normal": "Bump / Normal",
    "displacement": "Displacement",
    "invert": "Glossiness inversion",
    "color_correction": "Color correction",
    "builder_support": "Builder support nodes",
}

_SUGGESTIONS = {
    "failed to snapshot shading engine wiring": (
        "Verify every shading engine slot can be queried and retry; "
        "no wiring was changed by this attempt."),
    "refusing to overwrite unrelated shading engine connection": (
        "Inspect the affected shading engine slots, remove or redirect the "
        "unrelated connection, then retry."),
    "shading engine commit failed": (
        "Check locked/invalid shading engine slots; when restoration succeeded "
        "the old material is still active, otherwise inspect the listed slots."),
    "CC edge rollback failed": (
        "Inspect the source CC edges named in the rollback failure and repair "
        "the network manually before retrying."),
    "critical attribute transfer failure": (
        "Review the critical CC/prerequisite diagnostics for the material and "
        "resolve the named channels before retrying."),
    "bump/normal conversion failed": (
        "Check the source bump/normal node, its input connection and the "
        "target renderer bump/normal mapping."),
    "displacement conversion failed": (
        "Check the source displacement setup and the target displacement "
        "mapping/attribute compatibility."),
    "failed to apply prerequisites": (
        "Check that the target material exposes every required prerequisite "
        "attribute declared by the configuration."),
    "failed to create target material": (
        "Verify the target renderer plugin is loaded and the material name is valid."),
    "failed to enumerate shading engines": (
        "Verify the source material output plug can be queried and the scene "
        "connection state is readable."),
    "failed to collect attributes": (
        "Inspect the source material attributes for read errors before retrying."),
    "failed to identify source material type": (
        "Verify the source node still exists and its node type is readable."),
    "unknown source material type": (
        "Register or correct the source material configuration under config/material."),
    "unknown target material type": (
        "Choose a configured target material and rerun config validation."),
    "shading engine reconnection failed": (
        "Inspect the source material shading engine connections and retry; "
        "no shading engine accepted the new material."),
    "conversion failed": (
        "Inspect the detailed log for the exception and resolve the reported "
        "channel or node error."),
    "conversion raised": (
        "Inspect the detailed log for the exception and resolve the reported error."),
    "conversion_exception": (
        "Inspect the detailed log for the exception and resolve the reported error."),
    "shading_engine_query_failed": (
        "Verify the source material output plug can be queried and the scene "
        "connection state is readable."),
    "material_create_failed": (
        "Verify the target renderer plugin is loaded and the target material "
        "type is available."),
    "bump_normal_conversion_failed": (
        "Check the source bump/normal node, its input connection and the target "
        "bump/normal mapping."),
    "attribute_transfer_critical": (
        "Review the critical CC/prerequisite diagnostics for the material."),
    "displacement_conversion_failed": (
        "Check the source displacement setup and the target displacement mapping."),
    "unsupported_cc_chain": (
        "The source CC chain topology cannot be replaced safely; convert or "
        "edit the CC network manually."),
    "cc_conversion_incomplete": (
        "Review the critical CC diagnostics above and the scene wiring before retrying."),
    "bump_normal_incomplete": (
        "Review the bump/normal connection failures and target mapping."),
    "displacement_scale_not_set": (
        "Check the target displacement scale attribute and value range; strength "
        "may have fallen back to the node default."),
    "output_role_missing": (
        "Choose a target CC configuration that provides the required output role."),
    "target_cc_missing": (
        "The target renderer has no CC configuration; this CC was bypassed. "
        "Verify the colour result manually."),
    "bypass_input_missing": (
        "The CC has no upstream input to bypass; inspect the source CC input wiring."),
    "bypass_connect_failed": (
        "Inspect the target material plug and source CC input connection."),
    "input_connect_failed": (
        "Inspect the CC input plug and upstream connection compatibility."),
    "input_read_failed": (
        "Verify the constant CC input value can be read from the source node."),
    "input_write_failed": (
        "Check the target CC input attribute type, range and lock state."),
    "input_verify_failed": (
        "Check the target CC input attribute after writing; it did not read back "
        "as expected."),
    "mode_configuration_failed": (
        "Review the CC target mode configuration and switch attributes."),
    "mode_switch_failed": (
        "Check the target CC mode switch attributes for existence, type, range "
        "and lock state."),
    "mode_verify_failed": (
        "Verify the target CC mode switch values can be set and read back."),
    "node_create_failed": (
        "Verify the target renderer plugin is loaded and the CC node type exists."),
    "edge_snapshot_failed": (
        "Verify the source CC node and its downstream connections are readable "
        "before retrying; nothing was rewired."),
    "edge_redirect_failed": (
        "Inspect the listed CC output connection; the conversion was rolled back."),
    "input_disconnect_failed": (
        "Check whether the old CC input connection is locked before retrying."),
    "recovery_failed": (
        "The linked CC parameter group could not be restored safely; inspect "
        "the target CC attributes manually before retrying."),
    "write_failed": (
        "Check the target CC attribute value, type, range and lock state."),
    "readback_failed": (
        "Check whether the target CC attribute can be read after writing."),
    "readback_mismatch": (
        "Check the target CC attribute encoding/range; the written value did "
        "not read back as expected."),
    "readback_out_of_range": (
        "Check the target CC attribute range and the mapped parameter value."),
    "algorithm_mismatch": (
        "The source and target algorithms are not mathematically equivalent; "
        "verify the rendered result manually."),
    "unsupported_algorithm": (
        "This parameter/algorithm combination is not verified as writable; "
        "keep it unapplied and verify the material manually."),
    "not_writable": (
        "This mapping is detection-only/not verified writable; verify the "
        "result manually."),
    "unsupported_range": (
        "The source value lies outside the verified range; verify the result manually."),
    "driven": (
        "The source parameter is driven by a connection and cannot be converted "
        "as a constant; preserve or recreate the driver manually."),
    "missing_attribute": (
        "The configured source attribute is missing; check the source material "
        "type and configuration."),
    "read_failed": (
        "The source attribute could not be read; verify the node and attribute state."),
    "displacement_not_converted": (
        "The target material cannot represent this source displacement; inspect "
        "the displacement setup and target configuration."),
    "native_displacement_slot_mismatch": (
        "Native displacement remains on the source renderer slot; move or "
        "recreate it for the target renderer slot if needed."),
    "displacement_read_failed": (
        "Verify the source displacement node, texture and scale are readable."),
    "displacement_create_failed": (
        "Verify the target displacement node type exists and the target renderer "
        "plugin is loaded."),
    "displacement_commit_failed": (
        "Inspect the target shading engine displacement slot and connection "
        "compatibility."),
    "displacement_disconnect_failed": (
        "Check whether the old displacement connection is locked before retrying."),
    "vector_displacement_omitted": (
        "Only scalar displacement is supported; recreate vector displacement manually."),
    "bump_input_missing": (
        "Check the source bump/normal input connection or embedded texture path."),
    "normal_space_unsupported": (
        "The target renderer cannot express the source normal space; the map "
        "is interpreted in the renderer default space. Verify the result manually."),
    "glossiness_invert_failed": (
        "The reverse node could not be created/connected; inspect the target "
        "plug and retry."),
    "connected_invert_unsupported": (
        "Connected glossiness cannot be inverted without a helper node in this "
        "direction; verify the roughness result manually."),
    "colorspace_write_failed": (
        "Check the file node colorSpace attribute and the requested colorspace name."),
    "colorspace_ignore_rule_failed": (
        "Check the file node ignoreColorSpaceFileRules attribute and lock state."),
    "colorspace_recommendation_stale": (
        "Refresh the Colorspace list and re-check the stale recommendation "
        "before applying again."),
    "operation_exception": (
        "Inspect the exception message and the detailed log, resolve the cause "
        "and retry the operation."),
    "plugin_load_failed": (
        "Install/load the renderer plugin and rerun the operation."),
    "prerequisite_failed": (
        "Check the prerequisite attributes declared by the material configuration."),
    "missing_material_config": (
        "Check config/material for the selected target type and run config validation."),
    "invalid_ramp_stops": (
        "Check builder_naming.json ramp_stops and rerun the build."),
}
_PREFIX_SUGGESTIONS = (
    ("conversion failed", "conversion failed"),
    ("conversion raised", "conversion raised"),
    ("failed to create target material", "failed to create target material"),
    ("failed to apply prerequisites", "failed to apply prerequisites"),
    ("failed to identify source material type", "failed to identify source material type"),
    ("failed to enumerate shading engines", "failed to enumerate shading engines"),
    ("failed to collect attributes", "failed to collect attributes"),
    ("unknown source material type", "unknown source material type"),
    ("unknown target material type", "unknown target material type"),
    ("Missing material config", "missing_material_config"),
    ("Plugin remains unloaded", "plugin_load_failed"),
    ("prerequisites failed", "prerequisite_failed"),
    ("no valid 'ramp_stops'", "invalid_ramp_stops"),
)

_DEFAULT_STATUS_REASON = {
    "failed to snapshot shading engine wiring": "snapshot_failed",
    "refusing to overwrite unrelated shading engine connection": "wiring_conflict",
    "shading engine commit failed": "sg_commit_failed",
}


def suggestion_for(code_or_reason):
    """Return a suggestion for a known structured reason code or result reason."""
    if not code_or_reason:
        return ""
    text = str(code_or_reason).strip()
    if text in _SUGGESTIONS:
        return _SUGGESTIONS[text]
    lowered = text.lower()
    for prefix, key in _PREFIX_SUGGESTIONS:
        if lowered.startswith(prefix.lower()):
            return _SUGGESTIONS.get(key, "")
    return ""


def _title_for(operation):
    return _OPERATION_TITLES.get(operation, "%s Report" % (operation or "Operation"))


def _percent(count, total):
    if not total:
        return "n/a"
    return "%.1f%%" % (100.0 * count / total)


def _local_time(ts):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))


def _q(value):
    return code_span(value)


def _join_codes(values, limit=30):
    items = [str(value) for value in values if value]
    unique = list(dict.fromkeys(items))
    if not unique:
        return "—"
    shown = ", ".join(_q(item) for item in unique[:limit])
    if len(unique) > limit:
        shown += " (+%d more)" % (len(unique) - limit)
    return shown


def _overview_section(data):
    meta = data["metadata"]
    result = data["status"]
    lines = ["## Overview", ""]
    lines.append("- **Result:** %s" % escape_cell(result))
    lines.append("- **Operation:** %s" % escape_cell(meta.get("operation", "")))
    lines.append("- **Scene:** %s" % escape_cell(meta.get("scene", "Untitled")))
    lines.append("- **Time:** %s" % escape_cell(_local_time(data["started_at"])))
    lines.append("- **Duration:** %.3f s" % float(data["duration"]))
    lines.append("- **Maya version:** %s" % escape_cell(
        meta.get("maya_version") or "Unknown"))
    renderer = meta.get("renderer") or ""
    renderer_label = meta.get("renderer_label") or ""
    if renderer or renderer_label:
        if renderer and renderer_label and renderer_label != renderer:
            lines.append("- **Target renderer:** %s (%s)" % (
                escape_cell(renderer_label), escape_cell(renderer)))
        else:
            lines.append("- **Target renderer:** %s" % escape_cell(
                renderer_label or renderer))
    target = meta.get("target") or ""
    target_display = meta.get("target_display") or ""
    if target or target_display:
        if target and target_display and target_display != target:
            lines.append("- **Target material:** %s (%s)" % (
                escape_cell(target_display), escape_cell(target)))
        else:
            lines.append("- **Target material:** %s" % escape_cell(
                target_display or target))
    if meta.get("scope"):
        lines.append("- **Scope:** %s" % escape_cell(meta.get("scope")))
    report_name = meta.get("report_filename") or ""
    if report_name:
        scene_stem = meta.get("scene_stem") or "Untitled"
        state = "" if data.get("file_complete") else " (incomplete on disk)"
        lines.append("- **Report file:** `logs/%s/%s`%s" % (
            escape_cell(scene_stem), escape_cell(report_name), state))
    else:
        lines.append("- **Report file:** not written to disk (in-memory copy available)")
    lines.append("")
    return lines


def _summary_section(data):
    kind = data["kind"]
    conversion = data.get("conversion")
    build = data.get("build")
    validation = data.get("validation")
    generic = data.get("generic_summary") or {}
    extra = data.get("extra_summary") or {}
    if not ((kind == "conversion" and conversion)
            or (kind == "build" and build)
            or (kind == "validation" and validation)
            or generic or extra):
        return []
    lines = ["## Summary", ""]

    if kind == "conversion" and conversion:
        rows = conversion["results"]
        summary = conversion["summary"]
        total = len(rows)
        converted = summary["converted"]
        with_issues = summary["with_issues"]
        clean = max(0, converted - with_issues)
        failed = summary["failed"]
        skipped = summary["skipped"]
        lines.append("**Denominator:** %d submitted material(s); each material is counted once."
                     % total)
        if total:
            lines.append("**Success rate:** %d / %d (%s) — converted includes "
                         "converted-with-issues." % (converted, total,
                                                       _percent(converted, total)))
        else:
            lines.append("**Success rate:** n/a (0 / 0; empty batch).")
        lines.append("")
        summary_rows = [
            ["Converted (clean)", clean, _percent(clean, total)],
            ["Converted with issues", with_issues, _percent(with_issues, total)],
            ["Failed (includes unwired)", failed, _percent(failed, total)],
            ["— Unwired (created, no SG wired)", summary["unwired"],
             _percent(summary["unwired"], total)],
            ["— Partially wired (diagnostic)", summary["partial_wired"],
             _percent(summary["partial_wired"], total)],
            ["Skipped", skipped, _percent(skipped, total)],
        ]
        lines.append(table(["Outcome", "Count", "Share"], [
            [escape_cell(a), b, c] for a, b, c in summary_rows]))
        lines.append("")
        counts = {}
        for row in rows:
            source_type = row.get("source_type") or "Unknown"
            counts[source_type] = counts.get(source_type, 0) + 1
        if counts:
            lines.append("**Source material type distribution**")
            lines.append("")
            dist_rows = []
            for source_type, count in sorted(counts.items(),
                                             key=lambda item: (-item[1], item[0])):
                dist_rows.append([
                    escape_cell(source_type), count, _percent(count, total)])
            lines.append(table(["Source type", "Count", "Share"], dist_rows))
            lines.append("")
    elif kind == "build" and build:
        rows = build["results"]
        summary = build["summary"]
        total = len(rows)
        built = summary["built"]
        with_issues = summary["with_issues"]
        clean = max(0, built - with_issues)
        failed = summary["failed"]
        lines.append("**Denominator:** %d material(s); each material is counted once."
                     % total)
        if total:
            lines.append("**Success rate:** %d / %d (%s) — built includes "
                         "built-with-issues." % (built, total, _percent(built, total)))
        else:
            lines.append("**Success rate:** n/a (0 / 0; empty batch).")
        lines.append("")
        rows_table = [
            [escape_cell("Built (clean)"), clean, _percent(clean, total)],
            [escape_cell("Built with issues"), with_issues,
             _percent(with_issues, total)],
            [escape_cell("Failed"), failed, _percent(failed, total)],
        ]
        lines.append(table(["Outcome", "Count", "Share"], rows_table))
        lines.append("")
    elif kind == "validation" and validation:
        summary = validation["summary"]
        total = summary.get("total", 0)
        lines.append("**Denominator:** %d configuration check(s)." % total)
        lines.append("")
        rows = []
        for key, label in (("ok", "OK"), ("error", "ERROR"), ("warn", "WARN"),
                           ("skip", "SKIP"), ("info", "INFO")):
            count = summary.get(key, 0)
            rows.append([escape_cell(label), count, _percent(count, total)])
        lines.append(table(["Result", "Count", "Share"], rows))
        lines.append("")
    elif generic:
        rows = []
        for key, value in generic.items():
            if isinstance(value, float):
                value_text = "%.3f" % value
            else:
                value_text = str(value)
            rows.append([escape_cell(key), escape_cell(value_text)])
        lines.append(table(["Summary item", "Value"], rows))
        lines.append("")

    if extra:
        for key, value in extra.items():
            if isinstance(value, (list, tuple)):
                value_text = ", ".join(str(item) for item in value) or "—"
            else:
                value_text = str(value)
            lines.append("- **%s:** %s" % (
                escape_cell(key), escape_cell(value_text)))
        lines.append("")
    return lines


def _format_failure_impact(row):
    if row.get("rollback_failures"):
        return ("Rollback failure: CC edge changes could not be fully restored; "
                "inspect the scene manually.")
    if row.get("unwired"):
        return "Scene still renders the old material; the new material remains in the scene unwired."
    if row.get("sg_failures") or row.get("sg_commit_failed"):
        if row.get("restored"):
            return ("Pre-conversion shading engine wiring was restored; the old "
                    "material remains active. New nodes remain in the scene.")
        if row.get("wired_before_rollback"):
            return ("Rollback could not be confirmed; the scene may still contain "
                    "partially rewired shading engines.")
        return ("Shading engine wiring was not changed; created target nodes "
                "remain in the scene.")
    if row.get("created"):
        return ("Shading engines were not modified; the created target/network "
                "nodes remain in the scene.")
    return "No scene changes were committed by this material."


def _rollback_state(row):
    reason = row.get("reason") or ""
    if row.get("rollback_failures"):
        return "Rollback failed: " + "; ".join(row["rollback_failures"])
    if reason in ("failed to snapshot shading engine wiring",
                  "refusing to overwrite unrelated shading engine connection"):
        return "Aborted before rewiring; no SG connections changed."
    if row.get("sg_failures"):
        wired_before = row.get("wired_before_rollback", 0)
        if row.get("restored"):
            return ("Restored to pre-conversion wiring (%d/%d SG had been wired "
                    "before rollback)." % (wired_before, row.get("total_sgs", 0)))
        if wired_before:
            return ("Rollback not confirmed after %d/%d SG had been wired."
                    % (wired_before, row.get("total_sgs", 0)))
        return "SG commit failed before any shading engine was rewired."
    if row.get("restored"):
        return "Changed CC edges were rolled back."
    return "No rollback required."


def _failure_bullets(rows):
    lines = []
    for row in rows:
        material = row.get("material") or "?"
        new_material = row.get("new_material") or ""
        target_text = "%s -> %s" % (_q(material), _q(new_material)) \
            if new_material else _q(material)
        lines.append("- **Material %s** — Failed" % target_text)
        lines.append("  - Reason: %s" % escape_cell(row.get("reason") or "unknown"))
        if row.get("total_sgs") == 0:
            lines.append(
                "  - Shading engine wiring: 0 / 0 (no shading engines found or "
                "enumerated; no SG commit occurred)")
        else:
            lines.append("  - Shading engine wiring: %d / %d wired" % (
                row.get("wired", 0), row.get("total_sgs", 0)))
        lines.append("  - Rollback state: %s" % escape_cell(_rollback_state(row)))
        failures = row.get("sg_failures") or []
        if failures:
            parts = []
            for item in failures:
                if isinstance(item, dict):
                    sg = item.get("sg") or "?"
                    reason = item.get("reason") or "unknown"
                    parts.append("%s: %s" % (_q(sg), escape_cell(reason)))
                else:
                    parts.append(escape_cell(item))
            lines.append("  - Slots / SG failures: " + "<br>".join(parts))
        lines.append("  - Scene impact: %s" % escape_cell(_format_failure_impact(row)))
        suggestion = suggestion_for(row.get("reason"))
        if suggestion:
            lines.append("  - Suggested action: %s" % escape_cell(suggestion))
        elif row.get("rollback_failures"):
            lines.append("  - Suggested action: %s" % escape_cell(
                suggestion_for("CC edge rollback failed")))
    if lines:
        lines.append("")
    return lines


def _structured_diagnostic_groups(diagnostics):
    groups = {}
    order = []
    for item in diagnostics:
        details = item.get("details") or {}
        reason = details.get("reason_code") or details.get("code") or ""
        parameter = details.get("parameter") or details.get("channel") or ""
        attribute = details.get("attribute") or details.get("slot") or ""
        critical = bool(details.get("critical"))
        key = (critical, reason, parameter, attribute)
        group = groups.get(key)
        if group is None:
            group = {
                "critical": critical,
                "reason": reason,
                "parameter": parameter,
                "attribute": attribute,
                "materials": [],
                "nodes": [],
                "raw": [],
                "attempted": [],
                "details": [],
                "count": 0,
                "messages": [],
                "suggestions": [],
            }
            groups[key] = group
            order.append(key)
        group["count"] += 1
        material = item.get("material")
        if material and material not in group["materials"]:
            group["materials"].append(material)
        for node in item.get("nodes") or ():
            if node and node not in group["nodes"]:
                group["nodes"].append(node)
        if details.get("raw") is not None:
            raw_text = value_repr(details.get("raw"))
            if raw_text not in group["raw"] and len(group["raw"]) < 3:
                group["raw"].append(raw_text)
        if details.get("attempted") is not None:
            att_text = value_repr(details.get("attempted"))
            if att_text not in group["attempted"] and len(group["attempted"]) < 3:
                group["attempted"].append(att_text)
        detail = details.get("detail") or item.get("message") or ""
        detail = one_line(detail)
        if detail and detail not in group["details"] and len(group["details"]) < 3:
            group["details"].append(detail)
        suggestion = suggestion_for(reason)
        if suggestion and suggestion not in group["suggestions"]:
            group["suggestions"].append(suggestion)
    return [groups[key] for key in order]


def _diagnostic_rows(groups):
    rows = []
    for group in groups:
        severity = "Critical" if group["critical"] else "Warning"
        parameter = group["parameter"] or "—"
        attribute = group["attribute"] or "—"
        raw_text = "<br>".join(escape_cell(v) for v in group["raw"]) or "—"
        attempted_text = "<br>".join(escape_cell(v) for v in group["attempted"]) or "—"
        detail = "<br>".join(group["details"]) or "—"
        suggestion = "<br>".join(escape_cell(s) for s in group["suggestions"]) or "—"
        rows.append([
            escape_cell(severity),
            _q(group["reason"] or "—"),
            escape_cell(parameter),
            escape_cell(attribute),
            raw_text,
            attempted_text,
            escape_cell(group["count"]),
            _join_codes(group["materials"]),
            _join_codes(group["nodes"]),
            detail,
            suggestion,
        ])
    return rows


def _issues_section(data):
    kind = data["kind"]
    lines = ["## Issues & Failures", ""]
    conversion = data.get("conversion")
    build = data.get("build")
    validation = data.get("validation")
    diagnostics = data.get("diagnostics") or []
    structured = _structured_diagnostic_groups(diagnostics)
    structured_messages = {
        str(item.get("message") or "") for item in diagnostics
    }
    content_added = False

    error = data.get("finish_error")
    if error:
        lines.append("### Operation Failure")
        lines.append("")
        lines.append("- Error: %s" % escape_cell(error.get("message") or "unknown"))
        if error.get("type"):
            lines.append("- Type: %s" % escape_cell(error.get("type")))
        lines.append("- Suggested action: %s" % escape_cell(
            suggestion_for("operation_exception")))
        lines.append("")
        content_added = True

    failure_rows = []
    warning_groups = []
    critical_groups = [group for group in structured if group["critical"]]
    noncritical_groups = [group for group in structured if not group["critical"]]

    if kind == "conversion" and conversion:
        rows = conversion["results"]
        failure_rows = [
            row for row in rows
            if not row.get("skipped")
            and (row.get("unwired") or not (row.get("created") and row.get("converted")))
        ]
        issue_groups = {}
        issue_order = []
        for row in rows:
            for issue in row.get("issues") or []:
                if issue in structured_messages:
                    continue
                group = issue_groups.get(issue)
                if group is None:
                    group = {"issue": issue, "materials": []}
                    issue_groups[issue] = group
                    issue_order.append(issue)
                material = row.get("material") or "?"
                if material not in group["materials"]:
                    group["materials"].append(material)
        warning_groups = [issue_groups[issue] for issue in issue_order]
        partial = [row for row in rows if row.get("partially_wired")]
        if partial and not failure_rows:
            warning_groups.append({
                "issue": "Partially wired material(s) detected",
                "materials": [row.get("material") for row in partial],
            })
    elif kind == "build" and build:
        failure_rows = [row for row in build["results"] if not row.get("built")]
        issue_groups = {}
        issue_order = []
        for row in build["results"]:
            for issue in (row.get("issues") or []):
                if issue in structured_messages:
                    continue
                group = issue_groups.get(issue)
                if group is None:
                    group = {"issue": issue, "materials": []}
                    issue_groups[issue] = group
                    issue_order.append(issue)
                material = row.get("material") or row.get("new_material") or "?"
                if material not in group["materials"]:
                    group["materials"].append(material)
        warning_groups = [issue_groups[issue] for issue in issue_order]
    elif kind == "validation" and validation:
        checks = validation.get("checks") or []
        validation_errors = [check for check in checks
                             if str(check.get("level")).upper() == "ERROR"]
        validation_warnings = [check for check in checks
                               if str(check.get("level")).upper() == "WARN"]
        if validation_errors:
            lines.append("### Failed Checks")
            lines.append("")
            lines.append(table(
                ["Scope", "Detail"],
                [[_q(c.get("scope") or "—"), escape_cell(c.get("detail") or "")]
                 for c in validation_errors]))
            lines.append("")
            content_added = True
        if validation_warnings:
            lines.append("### Warnings")
            lines.append("")
            lines.append(table(
                ["Scope", "Detail"],
                [[_q(c.get("scope") or "—"), escape_cell(c.get("detail") or "")]
                 for c in validation_warnings]))
            lines.append("")
            content_added = True
        validation_critical = []
    else:
        validation_critical = []

    if failure_rows:
        lines.append("### Failures")
        lines.append("")
        for row in failure_rows:
            if "sg_failures" in row or kind == "conversion":
                lines.extend(_failure_bullets([row]))
            else:
                lines.append("- **Material %s** — Failed" % _q(row.get("material") or "?"))
                lines.append("  - Reason: %s" % escape_cell(row.get("reason") or "unknown"))
                details = row.get("failures") or []
                if details:
                    lines.append("  - Details: " + "<br>".join(
                        escape_cell(item) for item in details))
                suggestion = suggestion_for(row.get("reason"))
                if suggestion:
                    lines.append("  - Suggested action: %s" % escape_cell(suggestion))
        content_added = True
    if not (kind == "conversion" and conversion) and critical_groups:
        lines.append("### Critical Issues")
        lines.append("")
        lines.append(table(
            ["Severity", "Code", "Parameter / Channel", "Attribute / Slot",
             "Raw", "Attempted", "Count", "Affected materials", "Nodes",
             "Detail", "Suggestion"],
            _diagnostic_rows(critical_groups)))
        lines.append("")
        content_added = True
    if kind == "conversion" and conversion and critical_groups:
        lines.append("### Critical Issues")
        lines.append("")
        lines.append(table(
            ["Severity", "Code", "Parameter / Channel", "Attribute / Slot",
             "Raw", "Attempted", "Count", "Affected materials", "Nodes",
             "Detail", "Suggestion"],
            _diagnostic_rows(critical_groups)))
        lines.append("")
        content_added = True

    if noncritical_groups:
        lines.append("### Warnings")
        lines.append("")
        lines.append(table(
            ["Severity", "Code", "Parameter / Channel", "Attribute / Slot",
             "Raw", "Attempted", "Count", "Affected materials", "Nodes",
             "Detail", "Suggestion"],
            _diagnostic_rows(noncritical_groups)))
        lines.append("")
        content_added = True
    if warning_groups:
        if not noncritical_groups:
            lines.append("### Warnings")
        lines.append("")
        lines.append(table(
            ["Cause / Issue", "Affected materials", "Suggested action"],
            [[escape_cell(group["issue"]), _join_codes(group["materials"]),
              escape_cell(suggestion_for(group["issue"]) or "—")]
             for group in warning_groups]))
        lines.append("")
        content_added = True
    if not (kind == "conversion" and conversion) and not (kind == "build" and build) \
            and not (kind == "validation" and validation):
        record_groups = _aggregate_record_diagnostics(data)
        if record_groups:
            lines.append("### Logged Warnings and Errors")
            lines.append("")
            lines.append(_record_diagnostics_table(record_groups))
            lines.append("")
            content_added = True
    if not content_added:
        return []
    return lines


def _record_diagnostic_key(record):
    details = record.details or {}
    code = details.get("reason_code") or details.get("code") or ""
    parameter = details.get("parameter") or details.get("channel") or ""
    attribute = details.get("attribute") or details.get("slot") or ""
    return (
        str(record.level),
        str(record.source),
        str(record.event),
        str(code),
        str(parameter),
        str(attribute),
        str(record.message),
    )


def _aggregate_record_diagnostics(data):
    groups = {}
    order = []
    for record in data.get("records") or ():
        if record.level not in ("WARN", "ERROR"):
            continue
        key = _record_diagnostic_key(record)
        group = groups.get(key)
        if group is None:
            group = {
                "level": record.level,
                "source": record.source,
                "event": record.event,
                "code": (record.details or {}).get("reason_code")
                or (record.details or {}).get("code") or "",
                "parameter": (record.details or {}).get("parameter")
                or (record.details or {}).get("channel") or "",
                "attribute": (record.details or {}).get("attribute")
                or (record.details or {}).get("slot") or "",
                "message": record.message,
                "count": 0,
                "materials": [],
                "nodes": [],
            }
            groups[key] = group
            order.append(key)
        group["count"] += 1
        material = record.context.get("material") if record.context else None
        if material and material not in group["materials"]:
            group["materials"].append(material)
        for node in record.nodes:
            if node and node not in group["nodes"]:
                group["nodes"].append(node)
    return [groups[key] for key in order]


def _record_diagnostics_table(groups):
    rows = []
    for group in groups:
        suggestion = suggestion_for(group["code"]) or suggestion_for(group["message"])
        rows.append([
            escape_cell(group["level"]),
            escape_cell(group["source"]),
            _q(group["code"] or "—"),
            escape_cell(group["parameter"] or "—"),
            escape_cell(group["attribute"] or "—"),
            escape_cell(group["count"]),
            _join_codes(group["materials"]),
            _join_codes(group["nodes"]),
            escape_cell(group["message"]),
            escape_cell(suggestion or "—"),
        ])
    return table(
        ["Level", "Source", "Code", "Parameter / Channel", "Attribute / Slot",
         "Count", "Affected materials", "Nodes", "Message", "Suggestion"],
        rows)


def _results_section(data):
    kind = data["kind"]
    lines = []
    conversion = data.get("conversion")
    build = data.get("build")
    if kind == "conversion" and conversion:
        rows = conversion["results"]
        table_rows = []
        for row in rows:
            status = _conversion_status(row)
            total_sgs = row.get("total_sgs", 0)
            if row.get("skipped"):
                sg_text = "—"
            elif total_sgs == 0:
                sg_text = ("0 / 0 (floating)"
                           if row.get("converted") else "0 / 0")
            else:
                sg_text = "%d / %d" % (row.get("wired", 0), total_sgs)
            table_rows.append([
                _q(row.get("material") or "?"),
                _q(row.get("new_material")) if row.get("new_material") else "—",
                escape_cell(row.get("source_type") or "Unknown"),
                escape_cell(sg_text),
                escape_cell(status),
            ])
        if table_rows:
            lines = ["## Material Results", ""]
            lines.append(table(
                ["Material", "New material", "Source type", "SG wired / total", "Status"],
                table_rows))
            lines.append("")
    elif kind == "build" and build:
        rows = build["results"]
        table_rows = []
        for row in rows:
            if not row.get("built"):
                status = "Failed"
            elif row.get("issues"):
                status = "Built with issues (%d)" % len(row["issues"])
            else:
                status = "Built"
            table_rows.append([
                _q(row.get("material") or "?"),
                _q(row.get("new_material")) if row.get("new_material") else "—",
                escape_cell(status),
                escape_cell(row.get("reason") or "—"),
            ])
        if table_rows:
            lines = ["## Material Results", ""]
            lines.append(table(
                ["Material", "New material", "Status", "Failure reason"],
                table_rows))
            lines.append("")
    return lines


def _conversion_status(row):
    if row.get("skipped"):
        return "Skipped"
    if row.get("unwired"):
        status = "Failed — unwired"
    elif not (row.get("created") and row.get("converted")):
        status = "Failed"
    elif row.get("has_issues") or row.get("partially_wired"):
        status = "Converted with issues (%d)" % len(row.get("issues") or [])
    else:
        status = "Converted"
    if row.get("total_sgs", 0) == 0 and row.get("converted"):
        status += " — floating"
    return status


def _op_nodes(op):
    nodes = []
    for key in ("node",):
        value = op.get(key)
        if isinstance(value, str) and value:
            nodes.append(value)
    values = op.get("nodes")
    if isinstance(values, (list, tuple)):
        for value in values:
            if isinstance(value, str) and value and value not in nodes:
                nodes.append(value)
    return nodes


def _network_section(data):
    ops = data.get("network_ops") or []
    if not ops:
        return []
    grouped = {}
    case_order = []
    for op in ops:
        key = (op.get("category") or "other", op.get("action") or "other")
        if key not in grouped:
            grouped[key] = []
            case_order.append(key)
        grouped[key].append(op)

    def sort_key(item):
        category, action = item
        try:
            c_idx = _CATEGORY_ORDER.index(category)
        except ValueError:  # noqa: silent-fallback unknown category sorts last
            c_idx = len(_CATEGORY_ORDER)
        try:
            a_idx = _ACTION_ORDER.index(action)
        except ValueError:  # noqa: silent-fallback unknown action sorts last
            a_idx = len(_ACTION_ORDER)
        return (c_idx, category, a_idx, action)

    rows = []
    notes = []
    for key in sorted(case_order, key=sort_key):
        category, action = key
        entries = grouped[key]
        nodes = []
        consumers = []
        shared_seen = False
        uncertain = False
        reused_many = False
        already_created = False
        for op in entries:
            for node in _op_nodes(op):
                if node not in nodes:
                    nodes.append(node)
            details = op.get("details") or {}
            for consumer in op.get("consumers") or details.get("consumers") or []:
                if consumer and consumer not in consumers:
                    consumers.append(consumer)
            if op.get("shared") or details.get("shared"):
                shared_seen = True
            if op.get("impact_uncertain") or details.get("impact_uncertain"):
                uncertain = True
            if action == "create" and (op.get("reused") or details.get("reused")):
                already_created = True
            if action == "reuse" and len(entries) > 1:
                reused_many = True
            impact = op.get("impact") or details.get("impact") or ""
            if impact and impact not in notes:
                notes.append(str(impact))
        impact_parts = []
        if consumers:
            impact_parts.append("consumers: " + ", ".join(consumers[:10]))
            if len(consumers) > 10:
                impact_parts.append("(+%d more)" % (len(consumers) - 10))
        if shared_seen:
            impact_parts.append("shared node(s)")
        if uncertain:
            impact_parts.append("impact scope not fully confirmed")
        if reused_many:
            impact_parts.append("nodes reused/deduplicated")
        if already_created:
            impact_parts.append("existing node reused")
        if len(nodes) and len(entries) > len(nodes) and action in ("create", "reuse", "commit"):
            impact_parts.append("%d operation(s) on %d unique node(s)" % (
                len(entries), len(nodes)))
        rows.append([
            escape_cell(_CATEGORY_LABELS.get(category, category)),
            escape_cell(_ACTION_LABELS.get(action, action)),
            escape_cell(len(entries)),
            escape_cell(len(nodes)),
            _join_codes(nodes),
            escape_cell("; ".join(impact_parts) or "—"),
        ])
    lines = ["## Network Changes", ""]
    lines.append(table(
        ["Category", "Operation", "Operations", "Unique nodes", "Nodes / scope", "Impact notes"],
        rows))
    lines.append("")
    lines.append("Shared nodes are listed once in the unique-node count; operations "
                 "counts every recorded action.")
    if notes:
        lines.append("")
        for note in notes:
            lines.append("- %s" % one_line(note))
    if any(op.get("impact_uncertain") or (op.get("details") or {}).get("impact_uncertain")
           for op in ops):
        lines.append("")
        lines.append("Some events could not confirm the full impact scope; treat the "
                     "listed nodes/consumers as the known evidence and verify the scene.")
    lines.append("")
    return lines


def _diagnostics_section(data):
    groups = _aggregate_record_diagnostics(data)
    if not groups:
        return []
    lines = ["## Diagnostics", ""]
    lines.append(_record_diagnostics_table(groups))
    lines.append("")
    return lines


def build_full_report(body, records):
    raw = render_raw_log(records)
    detailed = fenced_block(raw, "text")
    full = body
    if not full.endswith("\n"):
        full += "\n"
    full += "\n## Detailed Log\n\n" + detailed
    return full


def build_report_body(data):
    title = _title_for(data["metadata"].get("operation", ""))
    lines = ["# %s" % sanitize_text(title), ""]
    lines.extend(_overview_section(data))
    lines.extend(_summary_section(data))
    lines.extend(_issues_section(data))
    lines.extend(_results_section(data))
    lines.extend(_network_section(data))
    lines.extend(_diagnostics_section(data))
    return "\n".join(lines).rstrip() + "\n"
