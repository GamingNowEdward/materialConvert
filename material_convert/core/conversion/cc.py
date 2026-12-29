"""Colour-correction node conversion and in-place CC replacement."""

from collections.abc import Mapping

import maya.cmds as cmds

from ..logger import get_logger
from . import cc_mapping
from .cc_parameters import (
    CCConfigurationError,
    CCEncodeError,
    CCModeError,
    CommonParameterValue,
    RawObservation,
    SwitchReading,
    make_issue,
    mapping_unavailable_reason,
    raw_rgb,
    values_close,
)
from .results import TransferOutcome

_SOURCE = "CCConverter"

_OUTPUT_ROLES = ("red", "green", "blue", "alpha")
_COMPONENT_SUFFIXES = {
    "red": "R",
    "green": "G",
    "blue": "B",
}


class CCConverter:

    def __init__(self, config, utils, logger=None):
        self.config = config
        self.utils = utils
        self.log = logger or get_logger()
        self._converted = {}
        self._generated_targets = set()
        self._reported_issues = set()
        self._source_entries = {}
        self._transaction = None

    def reset(self):
        self.log.debug("CC conversion cache reset", source=_SOURCE)
        self._converted.clear()
        self._generated_targets.clear()
        self._reported_issues.clear()
        self._source_entries.clear()
        self._transaction = None

    def begin_batch(self):
        self.reset()

    def end_batch(self):
        self.reset()

    def begin_material(self):
        """Clear per-material state while keeping the batch source cache."""
        self._reported_issues.clear()
        self._source_entries.clear()
        self._transaction = None

    def begin_transaction(self):
        self._transaction = {"changes": [], "mappings": []}

    def commit_transaction(self):
        self._transaction = None

    def has_transaction_changes(self):
        return bool(self._transaction and self._transaction["changes"])

    @staticmethod
    def _node_from_plug(plug):
        return (plug or "").split(".", 1)[0]

    @staticmethod
    def _attr_from_plug(plug):
        parts = (plug or "").split(".", 1)
        return parts[1] if len(parts) == 2 else ""

    @staticmethod
    def _config_output(cc_config):
        output = getattr(cc_config, "output", "") if cc_config else ""
        return output.strip() if isinstance(output, str) else ""

    @staticmethod
    def _output_roles(cc_config):
        raw = getattr(cc_config, "output_roles", None) if cc_config else None
        if not isinstance(raw, Mapping):
            return {}
        roles = {}
        for key, value in raw.items():
            if not isinstance(key, str) or not isinstance(value, str):
                continue
            role = key.strip().lower()
            attr = value.strip()
            if role in _OUTPUT_ROLES and attr:
                roles[role] = attr
        return roles

    @staticmethod
    def _has_output_roles_config(cc_config):
        raw = getattr(cc_config, "output_roles", None) if cc_config else None
        return isinstance(raw, Mapping) and bool(raw)

    def _legacy_output_role(self, cc_config, source_attr):
        """Infer a legacy component role from an output naming convention."""
        output = self._config_output(cc_config)
        if not output or not source_attr:
            return None
        for role, suffix in _COMPONENT_SUFFIXES.items():
            if source_attr == f"{output}{suffix}":
                return role
        alpha_attrs = {f"{output}Alpha"}
        if output.endswith("Color"):
            alpha_attrs.add(f"{output[:-len('Color')]}Alpha")
        if source_attr == "outAlpha":
            alpha_attrs.add(source_attr)
        if source_attr in alpha_attrs:
            return "alpha"
        return None

    def _source_output_role(self, cc_config, source_attr):
        if not source_attr:
            return None
        output = self._config_output(cc_config)
        if output and source_attr == output:
            return "rgb"
        candidates = [source_attr]
        if "." in source_attr:
            tail = source_attr.rsplit(".", 1)[1]
            if tail and tail != source_attr:
                candidates.append(tail)
        roles = self._output_roles(cc_config)
        for role in _OUTPUT_ROLES:
            if any(roles.get(role) == candidate
                   for candidate in candidates):
                return role
        for candidate in candidates:
            role = self._legacy_output_role(cc_config, candidate)
            if role is not None:
                return role
        return None

    def _resolve_output_attribute(self, source_config, target_config,
                                  source_attr):
        """Map a source CC output attribute to a target CC attribute.

        Returns ``(target_attr, failure)`` where *failure* is a
        ``(role, detail)`` tuple when the target configuration has no output
        for that role.  Configurations without ``output_roles`` retain the
        legacy same-named output attribute behaviour.
        """
        if not source_attr:
            return None, ("output", "source CC output attribute is empty")
        if source_config is None:
            return source_attr, None
        role = self._source_output_role(source_config, source_attr)
        if role == "rgb":
            target_output = self._config_output(target_config)
            if target_output:
                return target_output, None
            node_type = getattr(target_config, "node_type", "") or "target CC"
            return None, (
                "output",
                f"target CC {node_type} has no output attribute configured "
                f"for the main RGB output {source_attr!r}",
            )
        if role in _OUTPUT_ROLES:
            target_roles = self._output_roles(target_config)
            mapped = target_roles.get(role)
            if mapped:
                return mapped, None
            if self._has_output_roles_config(target_config):
                node_type = getattr(target_config, "node_type", "") or "target CC"
                configured = ", ".join(sorted(target_roles)) or "(none)"
                return None, (
                    role,
                    f"target CC {node_type} has no output configured for role "
                    f"'{role}' (source attribute {source_attr!r}; configured "
                    f"output_roles: {configured})",
                )
            return source_attr, None
        return source_attr, None

    def _record_output_role_issue(self, outcome, source_node, failure,
                                  source_attr, raw_plug, target_renderer,
                                  target_config):
        role, detail = failure
        parameter = role if role in _OUTPUT_ROLES else "output"
        node_type = getattr(target_config, "node_type", "") or ""
        self._record_issue(outcome, make_issue(
            source_node or "CC", parameter, "output_role_missing",
            detail=(f"{detail} (target renderer '{target_renderer}', "
                    f"target node type '{node_type}')"),
            raw=raw_plug or source_attr, attempted=role,
            target_renderer=target_renderer,
            attribute=source_attr or "", critical=True,
        ))

    def _source_config_for_node(self, node, entries):
        if not node:
            return None
        for entry in entries or ():
            if entry.get("cc_node") == node:
                config = self._entry_cc_config(entry)
                if config is not None:
                    return config
        base = self._source_entries.get(node)
        if base is not None:
            config = self._entry_cc_config(base)
            if config is not None:
                return config
        node_type = self._query_node_type(node)
        if not node_type:
            return None
        return self.config.get_cc_config_by_node_type(node_type)

    def _remap_source_output_plug(self, plug, mapping, target_config, entries,
                                  target_renderer, outcome):
        if not plug:
            return plug
        holder = self._node_from_plug(plug)
        replacement = mapping.get(holder)
        if not replacement:
            return plug
        source_attr = self._attr_from_plug(plug)
        source_config = self._source_config_for_node(holder, entries)
        target_attr, failure = self._resolve_output_attribute(
            source_config, target_config, source_attr)
        if target_attr is None:
            self._record_output_role_issue(
                outcome, holder, failure, source_attr, plug,
                target_renderer, target_config)
            return None
        return f"{replacement}.{target_attr}"

    def _validate_output_roles(self, cc_entry, new_entries, all_entries,
                               snapshots, target_config, target_renderer,
                               outcome):
        planned_sources = set(self._converted)
        for entry in new_entries:
            node = entry.get("cc_node")
            if node:
                planned_sources.add(node)
        checked = set()

        def check(source_node, source_config, source_attr, raw_plug):
            if not source_attr:
                return
            key = (source_node, source_attr)
            if key in checked:
                return
            checked.add(key)
            if source_config is None:
                source_config = self._source_config_for_node(
                    source_node, all_entries)
            target_attr, failure = self._resolve_output_attribute(
                source_config, target_config, source_attr)
            if target_attr is None:
                self._record_output_role_issue(
                    outcome, source_node, failure, source_attr, raw_plug,
                    target_renderer, target_config)

        for snapshot in snapshots:
            source_node = snapshot.get("cc_node")
            source_config = snapshot.get("cc_config")
            for old_src, _dst in snapshot.get("output_edges", ()):
                check(source_node, source_config,
                      self._attr_from_plug(old_src), old_src)

        for entry in new_entries:
            input_plug = entry.get("input_plug")
            if not input_plug:
                continue
            holder = self._node_from_plug(input_plug)
            if holder not in planned_sources:
                continue
            check(holder,
                  self._source_config_for_node(holder, all_entries),
                  self._attr_from_plug(input_plug), input_plug)

        final_plug = (cc_entry.get("attr_connection_plug")
                      or cc_entry.get("output_plug"))
        if final_plug:
            holder = self._node_from_plug(final_plug)
            if holder in planned_sources:
                check(holder,
                      self._source_config_for_node(holder, all_entries),
                      self._attr_from_plug(final_plug), final_plug)
        else:
            for entry in all_entries:
                node = entry.get("cc_node")
                if node not in planned_sources:
                    continue
                source_attr = entry.get("source_output_attr")
                if source_attr:
                    check(node, entry.get("cc_config"),
                          source_attr, None)

    def _remap_plug(self, plug, mapping):
        if not plug:
            return plug
        holder = self._node_from_plug(plug)
        replacement = mapping.get(holder)
        if not replacement:
            return plug
        return f"{replacement}.{self._attr_from_plug(plug)}"

    def _connect_edge(self, src, dst):
        try:
            return bool(
                self.utils.smart_connect(src, dst, logger=self.log))
        except Exception as exc:
            self.log.error(
                f"Failed to connect CC edge {src} -> {dst}: {exc}",
                source=_SOURCE,
                nodes=(self._node_from_plug(src), self._node_from_plug(dst)),
            )
            return False

    def _connect_cc_edge(self, src, dst):
        try:
            cmds.connectAttr(src, dst, force=True)
            return True
        except Exception as exc:
            self.log.error(
                f"Failed to connect CC edge {src} -> {dst}: {exc}",
                source=_SOURCE,
                nodes=(self._node_from_plug(src), self._node_from_plug(dst)),
            )
            return False

    def _disconnect_edge(self, src, dst):
        """Disconnect one edge, returning ``(ok, actually_changed)``."""
        try:
            cmds.disconnectAttr(src, dst)
            return True, True
        except Exception as exc:
            self.log.error(
                f"Failed to disconnect CC edge {src} -> {dst}: {exc}",
                source=_SOURCE,
                nodes=(self._node_from_plug(src), self._node_from_plug(dst)),
            )
            return False, False

    def rollback_transaction(self):
        transaction = self._transaction
        self._transaction = None
        if transaction is None:
            return []
        failures = []
        for change in reversed(transaction["changes"]):
            kind = change.get("kind")
            if kind == "redirect":
                dst = change["dst"]
                old_src = change["old_src"]
                if not self._connect_cc_edge(old_src, dst):
                    message = (
                        f"failed to restore CC edge {old_src} -> {dst} "
                        f"while rolling back")
                    failures.append(message)
            elif kind == "disconnect_input":
                src = change["src"]
                dst = change["dst"]
                if not self._connect_cc_edge(src, dst):
                    message = (
                        f"failed to restore old CC input {src} -> {dst} "
                        f"while rolling back")
                    failures.append(message)
        for source_node, target_node in reversed(transaction["mappings"]):
            if self._converted.get(source_node) == target_node:
                del self._converted[source_node]
            self._generated_targets.discard(target_node)
        if failures:
            for failure in failures:
                self.log.error(
                    f"CC edge rollback failure: {failure}",
                    source=_SOURCE,
                    nodes=tuple(
                        node for change in transaction["changes"]
                        for node in (
                            self._node_from_plug(change.get("src")
                                                 or change.get("old_src")),
                            self._node_from_plug(change.get("new_src")),
                            self._node_from_plug(change.get("dst")),
                        ) if node
                    ),
                    event="cc_rollback",
                    details={
                        "category": "color_correction",
                        "action": "rollback",
                        "node": "",
                        "restored": False,
                        "failures": list(failures),
                        "impact_uncertain": True,
                    },
                )
        elif transaction["changes"]:
            self.log.info(
                f"Rolled back {len(transaction['changes'])} CC edge change(s)",
                source=_SOURCE,
                event="cc_rollback",
                details={
                    "category": "color_correction",
                    "action": "rollback",
                    "node": "",
                    "restored": True,
                    "changes": len(transaction["changes"]),
                },
            )
        return failures

    def _record_issue(self, outcome, issue, target_renderer=None):
        if issue is None:
            return
        if target_renderer is not None:
            issue = issue.with_target(target_renderer)
        key = issue.key()
        if key in self._reported_issues:
            if issue.critical:
                outcome.ok = False
                if issue.message not in outcome.critical:
                    outcome.critical.append(issue.message)
            return
        self._reported_issues.add(key)
        nodes = (issue.source_node,) if issue.source_node else ()
        details = {
            "reason_code": issue.reason_code,
            "code": issue.reason_code,
            "parameter": issue.parameter,
            "channel": "color_correction",
            "attribute": issue.attribute,
            "source_node": issue.source_node,
            "target_renderer": issue.target_renderer,
            "critical": bool(issue.critical),
            "raw": issue.raw,
            "attempted": issue.attempted,
            "detail": issue.detail,
        }
        if issue.critical:
            outcome.ok = False
            outcome.critical.append(issue.message)
            self.log.error(
                issue.message, source=_SOURCE, nodes=nodes,
                event="diagnostic", details=details)
        else:
            outcome.issues.append(issue.message)
            self.log.warn(
                issue.message, source=_SOURCE, nodes=nodes,
                event="diagnostic", details=details)

    def _query_node_type(self, node):
        try:
            return cmds.nodeType(node)
        except Exception as exc:
            self.log.warn(
                f"Failed to identify node type for {node}: {exc}",
                source=_SOURCE, nodes=(node,),
            )
            return None

    def _discover_upstream_cc_nodes(self, start_node, target_renderer=None):
        """Follow actual inputs too, since Maya history can omit utility branches."""
        try:
            history = cmds.listHistory(start_node, future=False, pdo=True) or []
        except Exception as exc:
            self.log.warn(f"Cannot read history of {start_node}: {exc}",
                          source=_SOURCE, nodes=(start_node,))
            history = []
        pending = [start_node, *history]
        visited = set()
        discovered = []
        for node in pending:
            if not node or node in visited:
                continue
            visited.add(node)
            node_type = self._query_node_type(node)
            config = (self.config.get_cc_config_by_node_type(node_type)
                      if node_type else None)
            if (config and node not in self._generated_targets
                    and config.renderer != target_renderer):
                discovered.append((node, config))
            try:
                inputs = cmds.listConnections(
                    node, source=True, destination=False, plugs=True) or []
            except Exception as exc:
                self.log.warn(f"Cannot read inputs of {node}: {exc}",
                              source=_SOURCE, nodes=(node,))
                inputs = []
            if not inputs and config and config.input:
                input_dest = f"{node}.{config.input}"
                try:
                    inputs = cmds.listConnections(
                        input_dest, source=True, destination=False,
                        plugs=True) or []
                except Exception as exc:
                    self.log.warn(
                        f"Cannot read CC input of {input_dest}: {exc}",
                        source=_SOURCE, nodes=(node,),
                    )
                    inputs = []
            pending.extend(self._node_from_plug(plug) for plug in inputs)
        return discovered

    def collect_chains(self, attr_info, target_renderer=None):
        self._source_entries.clear()
        cc_cache = {}
        for attr_name, data in attr_info.items():
            conn = data.get("connection")
            if not conn:
                continue
            node = conn.get("node")
            if not node:
                continue
            plug = conn.get("plug")
            holder = self._node_from_plug(plug) if plug else node

            discovered = self._discover_upstream_cc_nodes(
                node, target_renderer=target_renderer)
            if not discovered:
                continue

            entries = []
            for h_node, src_cc_config in discovered:
                base = self._source_entries.get(h_node)
                if base is None:
                    entry_output = plug if holder == h_node else None
                    base = self._build_source_entry(
                        h_node, src_cc_config, entry_output)
                    self._source_entries[h_node] = base
                entry = dict(base)
                entry["output_plug"] = plug
                entry["attr_connection_plug"] = plug
                entry["source_output_attr"] = (
                    self._attr_from_plug(plug) if holder == h_node else None)
                entry["cc_config"] = src_cc_config
                entries.append(entry)

            primary = next(
                (entry for entry in entries
                 if entry.get("cc_node") == holder),
                entries[0],
            )
            attr_entry = dict(primary)
            attr_entry["output_plug"] = plug
            attr_entry["attr_connection_plug"] = plug
            attr_entry["source_output_attr"] = (
                self._attr_from_plug(plug) if holder == primary.get("cc_node")
                else None)
            attr_entry["cc_entries"] = entries
            cc_cache[attr_name] = attr_entry
            self.log.debug(
                f"{attr_name}: found {len(entries)} upstream CC node(s) "
                f"for {node}",
                source=_SOURCE,
                nodes=tuple(entry.get("cc_node") for entry in entries),
            )

        self.log.info(
            f"CC chain collection found {len(cc_cache)} convertible chain(s)",
            source=_SOURCE,
        )
        return cc_cache

    def _read_raw_attribute(self, node, attr):
        try:
            driven = self.utils.is_cc_attr_driven(node, attr)
        except Exception as exc:  # noqa: silent-fallback converted to read state / _record_issue
            return "read_failed", None, f"driver query failed: {exc}"
        if driven:
            return "driven", None, ""
        try:
            exists = self.utils.cc_attribute_exists(node, attr)
        except Exception as exc:  # noqa: silent-fallback converted to read state / _record_issue
            return "read_failed", None, f"existence query failed: {exc}"
        if not exists:
            return "missing", None, f"{node}.{attr} does not exist"
        try:
            raw = self.utils.read_cc_raw_attr(node, attr)
        except Exception as exc:  # noqa: silent-fallback converted to read state / _record_issue
            return "read_failed", None, f"getAttr failed: {exc}"
        return "ok", raw, ""

    def _read_switch(self, node, attr):
        state, value, detail = self._read_raw_attribute(node, attr)
        if state == "driven":
            detail = "driver cannot be preserved on source mode switch"
        return SwitchReading(attr, state=state, value=value, detail=detail)

    def _read_parameter(self, node, attr):
        state, raw, detail = self._read_raw_attribute(node, attr)
        if state == "ok":
            return RawObservation(attr, state="ok", raw=raw)
        if state == "driven":
            return RawObservation(
                attr, state="driven", reason_code="driven",
                detail="driver cannot be preserved on source parameter",
            )
        if state == "missing":
            return RawObservation(
                attr, state="missing", reason_code="missing_attribute",
                detail=detail,
            )
        return RawObservation(
            attr, state="read_failed", reason_code="read_failed",
            detail=detail,
        )

    def _build_source_entry(self, h_node, cc_config, output_plug):
        if not cc_config:
            self.log.warn(f"No CC config for node {h_node}", source=_SOURCE)
            return None

        switch_readings = {
            attr: self._read_switch(h_node, attr)
            for attr in cc_mapping.switch_attributes(cc_config)
        }
        mode_selection = cc_mapping.select_source_mode(
            cc_config, h_node, switch_readings)
        mode, _mode_issues = mode_selection
        raw_observations = {}
        if mode is not None:
            raw_observations = {
                attr: self._read_parameter(h_node, attr)
                for attr in cc_mapping.source_parameter_attributes(mode)
            }
        analysis = cc_mapping.evaluate_source(
            cc_config, h_node, switch_readings, raw_observations,
            mode_selection=mode_selection)

        input_plug = None
        input_value = None
        input_issue = None
        if cc_config.input:
            try:
                input_plug = self.utils.get_cc_input_plug(h_node, cc_config.input)
            except Exception as exc:  # noqa: silent-fallback converted to structured CC issue
                input_issue = make_issue(
                    h_node, "input", "input_query_failed",
                    detail=f"failed to query CC input {h_node}.{cc_config.input}: {exc}",
                    attribute=cc_config.input, critical=True,
                )
            else:
                if input_plug:
                    self.log.debug(f"CC {h_node} input connection: {input_plug}",
                                   source=_SOURCE, nodes=(h_node,))
                else:
                    try:
                        raw = self.utils.read_cc_raw_attr(h_node, cc_config.input)
                        input_value = raw_rgb(
                            raw, f"{h_node}.{cc_config.input}")
                    except Exception as exc:  # noqa: silent-fallback converted to structured CC issue
                        input_issue = make_issue(
                            h_node, "input", "input_read_failed",
                            detail=f"failed to read constant CC input "
                                   f"{h_node}.{cc_config.input}: {exc}",
                            attribute=cc_config.input, critical=True,
                        )

        mask = getattr(cc_config, "input_mask", "")
        if isinstance(mask, str) and mask and input_issue is None:
            state, value, detail = self._read_raw_attribute(h_node, mask)
            if state != "ok" or not values_close(value, 1.0):
                input_issue = make_issue(
                    h_node, "input", "unsupported_mask",
                    detail=f"Cannot preserve {h_node}.{mask}: {state}, {value!r} {detail}",
                    attribute=mask, critical=True,
                )
        source_output_attr = None
        if output_plug:
            holder, _, attr = output_plug.partition(".")
            if holder == h_node and attr:
                source_output_attr = attr

        return {
            "cc_node": h_node,
            "source_analysis": analysis,
            "input_plug": input_plug,
            "input_value": input_value,
            "input_issue": input_issue,
            "output_plug": output_plug,
            "source_output_attr": source_output_attr,
            "cc_config": cc_config,
        }

    def _cache(self, cc_cache, attr_name, h_node, cc_config, conn):
        output_plug = conn.get("plug")
        entry = self._build_source_entry(h_node, cc_config, output_plug)
        if entry is not None:
            cc_cache[attr_name] = entry

    def _record_source_issues(self, outcome, analysis, target_renderer):
        for issue in analysis.issues:
            self._record_issue(outcome, issue, target_renderer=target_renderer)

    def _entry_list(self, cc_entry):
        entries = cc_entry.get("cc_entries")
        if entries:
            raw_entries = list(entries)
        elif cc_entry.get("cc_node"):
            raw_entries = [cc_entry]
        else:
            raw_entries = []
        result = []
        seen = set()
        for entry in raw_entries:
            cc_node = entry.get("cc_node")
            if not cc_node or cc_node in seen:
                continue
            seen.add(cc_node)
            result.append(entry)
        return result

    def _record_entry_issues(self, outcome, entries, target_renderer):
        for entry in entries:
            if entry.get("cc_node") in self._generated_targets:
                continue
            analysis = entry.get("source_analysis")
            if analysis is None:
                continue
            for parameter, attribute, raw in analysis.omitted_neutral:
                self.log.debug(
                    f"CC {entry.get('cc_node', '')}.{attribute}: parameter "
                    f"'{parameter}' is neutral (raw={raw!r}); omitted",
                    source=_SOURCE,
                    nodes=tuple(n for n in (entry.get("cc_node"),) if n),
                )
            self._record_source_issues(outcome, analysis, target_renderer)

    def _record_all_input_issues(self, outcome, entries, target_renderer):
        for entry in entries:
            if entry.get("cc_node") in self._generated_targets:
                continue
            issue = entry.get("input_issue")
            if issue is not None:
                self._record_issue(
                    outcome, issue, target_renderer=target_renderer)

    def _entry_cc_config(self, entry):
        config = entry.get("cc_config")
        if config is not None:
            return config
        cc_node = entry.get("cc_node")
        if not cc_node:
            return None
        node_type = self._query_node_type(cc_node)
        if not node_type:
            return None
        return self.config.get_cc_config_by_node_type(node_type)

    def _collect_output_edges(self, cc_node, retired_input_dests):
        """Maya returns the local plug first for each outgoing pair."""
        try:
            pairs = cmds.listConnections(
                cc_node, source=False, destination=True,
                plugs=True, connections=True) or []
        except Exception as exc:
            message = f"Failed to query outputs of {cc_node}: {exc}"
            self.log.error(message, source=_SOURCE, nodes=(cc_node,))
            return None, message
        if len(pairs) % 2:
            return None, f"Incomplete output pairs for {cc_node}"
        edges = []
        for first, second in zip(pairs[::2], pairs[1::2]):
            if (self._node_from_plug(first) == cc_node
                    and self._node_from_plug(second) != cc_node):
                src, dst = first, second
            elif (self._node_from_plug(second) == cc_node
                    and self._node_from_plug(first) != cc_node):
                src, dst = second, first
            else:
                src, dst = first, second
            # The message plug registers the node itself, not its signal.
            if (self._attr_from_plug(src) == "message"
                    or dst in retired_input_dests):
                continue
            edges.append((src, dst))
        return edges, None

    def _snapshot_replacement_edges(self, entries, retired_input_dests,
                                    target_renderer, outcome):
        snapshots = []
        for entry in entries:
            cc_node = entry.get("cc_node")
            cc_config = self._entry_cc_config(entry)
            if not cc_node or not cc_config:
                message = f"missing CC configuration for {cc_node}"
                self._record_issue(outcome, make_issue(
                    cc_node or "CC", "edges", "edge_snapshot_failed",
                    detail=message, target_renderer=target_renderer,
                    critical=True,
                ))
                return None
            edges, error = self._collect_output_edges(
                cc_node, retired_input_dests)
            if error is not None:
                self._record_issue(outcome, make_issue(
                    cc_node, "edges", "edge_snapshot_failed",
                    detail=error, target_renderer=target_renderer,
                    critical=True,
                ))
                return None
            input_plug = entry.get("input_plug")
            input_dest = (f"{cc_node}.{cc_config.input}"
                          if cc_config.input else None)
            if input_dest:
                try:
                    input_conns = cmds.listConnections(
                        input_dest, source=True, destination=False,
                        plugs=True) or []
                except Exception as exc:  # noqa: silent-fallback converted to structured CC issue
                    message = (
                        f"failed to snapshot CC input {input_dest}: {exc}")
                    self._record_issue(outcome, make_issue(
                        cc_node, "input", "edge_snapshot_failed",
                        detail=message, target_renderer=target_renderer,
                        attribute=cc_config.input, critical=True,
                    ))
                    return None
                if input_conns:
                    input_plug = input_conns[0]
            snapshots.append({
                "cc_node": cc_node,
                "cc_config": cc_config,
                "output_edges": edges,
                "input_plug": input_plug,
                "input_dest": input_dest,
            })
        return snapshots

    def _resolve_final_output_plug(self, cc_entry, mapping, target_config,
                                   entries, target_renderer, outcome):
        plug = (cc_entry.get("attr_connection_plug")
                or cc_entry.get("output_plug"))
        if plug:
            holder = self._node_from_plug(plug)
            replacement = mapping.get(holder)
            if not replacement:
                return plug
            source_attr = self._attr_from_plug(plug)
            source_config = self._source_config_for_node(holder, entries)
            target_attr, failure = self._resolve_output_attribute(
                source_config, target_config, source_attr)
            if target_attr is None:
                self._record_output_role_issue(
                    outcome, holder, failure, source_attr, plug,
                    target_renderer, target_config)
                return None
            return f"{replacement}.{target_attr}"
        for entry in self._entry_list(cc_entry):
            src_attr = entry.get("source_output_attr")
            target = mapping.get(entry.get("cc_node"))
            if not src_attr or not target:
                continue
            source_config = (entry.get("cc_config")
                             or self._entry_cc_config(entry))
            target_attr, failure = self._resolve_output_attribute(
                source_config, target_config, src_attr)
            if target_attr is None:
                self._record_output_role_issue(
                    outcome, entry.get("cc_node"), failure, src_attr, None,
                    target_renderer, target_config)
                return None
            return f"{target}.{target_attr}"
        return None

    def transfer(self, cc_entry, target_plug, target_renderer):
        """Convert CC nodes upstream of a material channel in place.

        All existing signal consumers of the source CC (source and unselected
        materials, intermediate nodes, downstream branches and exact output
        plugs including alpha/components) are redirected to the replacement.
        Old nodes are kept and their inputs are disconnected after a
        successful replacement.  Existing source edges are snapshotted before
        any mutation and restored when the active transaction rolls back.
        """
        local_transaction = self._transaction is None
        if local_transaction:
            self.begin_transaction()
        try:
            outcome = self._transfer_impl(
                cc_entry, target_plug, target_renderer)
        except Exception as exc:
            self.log.error(f"CC transfer failed: {exc}", source=_SOURCE)
            if local_transaction:
                self.rollback_transaction()
            raise
        if local_transaction:
            if outcome.ok:
                self.commit_transaction()
            else:
                failures = self.rollback_transaction()
                for failure in failures:
                    message = f"CC edge rollback failure: {failure}"
                    if message not in outcome.critical:
                        outcome.critical.append(message)
                if failures:
                    outcome.ok = False
        return outcome

    def _transfer_impl(self, cc_entry, target_plug, target_renderer):
        outcome = TransferOutcome()
        entries = self._entry_list(cc_entry)
        self._record_entry_issues(outcome, entries, target_renderer)
        self._record_all_input_issues(outcome, entries, target_renderer)
        if not outcome.ok:
            return outcome

        target_config = self.config.get_cc_target_config(target_renderer)
        if not target_config or not target_config.node_type:
            topology, plan = self._plan_topology(cc_entry)
            source_name = cc_entry.get("cc_node", "") or "CC"
            if topology == "unsupported":
                reason = plan.get("reason", "unsupported CC chain")
                message = (
                    f"Color correction not converted for "
                    f"{cc_entry.get('cc_node', '')}: {reason}; "
                    f"the source network is left untouched")
                self.log.warn(
                    message,
                    source=_SOURCE,
                    nodes=tuple(
                        n for n in (cc_entry.get("cc_node"),) if n),
                    event="diagnostic",
                    details={
                        "reason_code": "unsupported_cc_chain",
                        "critical": False,
                        "channel": "color_correction",
                        "detail": reason,
                    },
                )
                outcome.unsupported.append(reason)
                return outcome
            input_plug = cc_entry.get("input_plug")
            self.log.info(
                f"Target renderer {target_renderer} has no CC node config; "
                f"connecting raw input {input_plug} -> {target_plug}",
                source=_SOURCE,
                event="cc_operation",
                details={
                    "category": "color_correction",
                    "action": "bypass",
                    "node": cc_entry.get("cc_node", ""),
                    "target_renderer": target_renderer,
                    "input_plug": input_plug,
                    "target_plug": target_plug,
                },
            )
            if input_plug:
                try:
                    connected = bool(self.utils.smart_connect(
                        input_plug, target_plug, logger=self.log))
                except Exception as exc:
                    self.log.error(
                        f"Failed to bypass CC {source_name}: "
                        f"{input_plug} -> {target_plug}: {exc}",
                        source=_SOURCE,
                        nodes=(self._node_from_plug(input_plug),
                               self._node_from_plug(target_plug)),
                    )
                    connected = False
                if connected:
                    outcome.ok = True
                    self._record_issue(outcome, make_issue(
                        source_name, "bypass", "target_cc_missing",
                        detail=(
                            f"target renderer '{target_renderer}' has no CC "
                            f"node config; bypassing color correction by "
                            f"connecting raw input {input_plug} -> "
                            f"{target_plug}"),
                        raw=input_plug, attempted=target_plug,
                        target_renderer=target_renderer,
                    ))
                else:
                    outcome.ok = False
                    self._record_issue(outcome, make_issue(
                        source_name, "bypass", "bypass_connect_failed",
                        detail=(
                            f"failed to bypass CC {source_name} by connecting "
                            f"raw input {input_plug} -> {target_plug}"),
                        raw=input_plug, attempted=target_plug,
                        target_renderer=target_renderer, critical=True,
                    ))
            else:
                outcome.ok = False
                self._record_issue(outcome, make_issue(
                    source_name, "bypass", "bypass_input_missing",
                    detail=f"no CC input to fall back to for {target_plug}",
                    attempted=target_plug,
                    target_renderer=target_renderer, critical=True,
                ))
            return outcome

        for entry in entries:
            if not entry.get("cc_config"):
                entry["cc_config"] = (
                    self._entry_cc_config(entry) or target_config)

        new_entries = []
        seen_new = set()
        for entry in entries:
            cc_node = entry.get("cc_node")
            if not cc_node or cc_node in self._generated_targets:
                continue
            if cc_node in self._converted:
                reused_target = self._converted[cc_node]
                self.log.debug(
                    f"Reusing converted CC node {reused_target} "
                    f"for {cc_node}",
                    source=_SOURCE,
                    nodes=(reused_target,),
                    event="cc_operation",
                    details={
                        "category": "color_correction",
                        "action": "reuse",
                        "node": reused_target,
                        "source_node": cc_node,
                        "target_node": reused_target,
                        "target_renderer": target_renderer,
                        "shared": True,
                        "impact": (
                            "Cached target CC node reused across material "
                            "conversions; downstream consumers are shared."),
                    },
                )
                continue
            if cc_node in seen_new:
                continue
            seen_new.add(cc_node)
            new_entries.append(entry)

        retired_input_dests = set()
        for entry in new_entries:
            src_config = self._entry_cc_config(entry)
            if src_config and src_config.input:
                retired_input_dests.add(
                    f"{entry.get('cc_node')}.{src_config.input}")

        snapshots = self._snapshot_replacement_edges(
            new_entries, retired_input_dests, target_renderer, outcome)
        if snapshots is None:
            return outcome

        self._validate_output_roles(
            cc_entry, new_entries, entries, snapshots, target_config,
            target_renderer, outcome)
        if not outcome.ok:
            return outcome

        plans = []
        for entry in new_entries:
            source_name = entry.get("cc_node", "") or "CC"
            analysis = entry.get("source_analysis")
            try:
                target_plan = cc_mapping.plan_target_params(
                    target_config, source_name, analysis.parameters,
                    target_renderer=target_renderer,
                    unavailable_parameters=analysis.unavailable_parameters,
                )
            except (CCModeError, CCConfigurationError) as exc:  # noqa: silent-fallback converted to read state / _record_issue
                self._record_issue(outcome, make_issue(
                    source_name, "mode", "mode_configuration_failed",
                    detail=str(exc), target_renderer=target_renderer,
                    critical=True,
                ))
                return outcome
            for issue in target_plan.issues:
                self._record_issue(
                    outcome, issue, target_renderer=target_renderer)
            if not outcome.ok:
                return outcome
            plans.append((entry, target_plan))

        staged = []
        renderer_short = self.config.get_renderer_short_name(target_renderer)
        for entry, target_plan in plans:
            source_name = entry.get("cc_node", "") or ""
            base_name = ((source_name + "_" + renderer_short)
                         if source_name else None)
            try:
                cc_node = self.utils.create_cc_node(
                    target_config, base_name, logger=self.log)
            except Exception as exc:  # noqa: silent-fallback converted to read state / _record_issue
                self._record_issue(outcome, make_issue(
                    source_name or "CC", "mode", "node_create_failed",
                    detail=f"failed to create target CC node "
                           f"{target_config.node_type}: {exc}",
                    target_renderer=target_renderer, critical=True,
                ))
                return outcome
            if not cc_node:
                self._record_issue(outcome, make_issue(
                    source_name or "CC", "mode", "node_create_failed",
                    detail=f"failed to create target CC node "
                           f"{target_config.node_type}: no node returned",
                    target_renderer=target_renderer, critical=True,
                ))
                return outcome
            self.log.debug(
                f"Created target CC node {cc_node}",
                source=_SOURCE, nodes=(cc_node,),
                event="cc_operation",
                details={
                    "category": "color_correction",
                    "action": "create",
                    "node": cc_node,
                    "source_node": source_name,
                    "target_node": cc_node,
                    "target_renderer": target_renderer,
                    "node_type": target_config.node_type,
                })
            if not self._apply_target_mode(
                    cc_node, source_name, target_plan.mode,
                    target_renderer, outcome):
                return outcome
            analysis = entry.get("source_analysis")
            self._apply_target_parameters(
                cc_node, source_name, target_plan.operations,
                target_renderer, outcome,
                mode=target_plan.mode,
                source_parameters=analysis.parameters,
                specs=getattr(target_config, "parameters", None),
            )
            if not outcome.ok:
                return outcome
            staged.append((entry, target_plan, cc_node))

        input_map = dict(self._converted)
        for entry, _plan, cc_node in staged:
            input_map[entry.get("cc_node")] = cc_node
        for entry, _plan, cc_node in staged:
            input_entry = dict(entry)
            if entry.get("input_plug"):
                remapped = self._remap_source_output_plug(
                    entry.get("input_plug"), input_map, target_config,
                    entries, target_renderer, outcome)
                if remapped is None:
                    return outcome
                input_entry["input_plug"] = remapped
            if not self._apply_target_input(
                    cc_node, entry.get("cc_node", ""), input_entry,
                    target_config, target_renderer, outcome):
                return outcome

        for entry, _plan, cc_node in staged:
            source_node = entry.get("cc_node")
            self._converted[source_node] = cc_node
            self._generated_targets.add(cc_node)
            if self._transaction is not None:
                self._transaction["mappings"].append(
                    (source_node, cc_node))

        for snapshot in snapshots:
            source_node = snapshot["cc_node"]
            replacement = self._converted.get(source_node)
            if not replacement:
                continue
            source_config = (snapshot.get("cc_config")
                             or self._source_config_for_node(
                                 source_node, entries))
            for old_src, dst in snapshot["output_edges"]:
                source_attr = self._attr_from_plug(old_src)
                target_attr, failure = self._resolve_output_attribute(
                    source_config, target_config, source_attr)
                if target_attr is None:
                    self._record_output_role_issue(
                        outcome, source_node, failure, source_attr, old_src,
                        target_renderer, target_config)
                    return outcome
                new_src = f"{replacement}.{target_attr}"
                if not self._connect_cc_edge(new_src, dst):
                    self._record_issue(outcome, make_issue(
                        source_node, "edges", "edge_redirect_failed",
                        detail=f"failed to redirect {old_src} -> {dst} "
                               f"via {new_src}",
                        raw=old_src, attempted=new_src,
                        target_renderer=target_renderer, critical=True,
                    ))
                    return outcome
                if self._transaction is not None:
                    self._transaction["changes"].append({
                        "kind": "redirect",
                        "old_src": old_src,
                        "new_src": new_src,
                        "dst": dst,
                    })
                self.log.debug(
                    f"Redirected CC edge {old_src} -> {dst} via {new_src}",
                    source=_SOURCE,
                    nodes=(source_node, replacement,
                           self._node_from_plug(dst)),
                )

        for snapshot in snapshots:
            input_plug = snapshot.get("input_plug")
            input_dest = snapshot.get("input_dest")
            if not input_plug or not input_dest:
                continue
            ok, changed = self._disconnect_edge(input_plug, input_dest)
            if not ok:
                self._record_issue(outcome, make_issue(
                    snapshot["cc_node"], "input",
                    "input_disconnect_failed",
                    detail=f"failed to disconnect old CC input "
                           f"{input_plug} -> {input_dest}",
                    raw=input_plug, attempted=input_dest,
                    target_renderer=target_renderer,
                    attribute=snapshot["cc_config"].input,
                    critical=True,
                ))
                return outcome
            if changed and self._transaction is not None:
                self._transaction["changes"].append({
                    "kind": "disconnect_input",
                    "src": input_plug,
                    "dst": input_dest,
                })
            self.log.debug(
                f"Disconnected old CC input {input_plug} -> {input_dest}",
                source=_SOURCE,
                nodes=(snapshot["cc_node"], self._node_from_plug(input_plug)),
            )

        final_plug = self._resolve_final_output_plug(
            cc_entry, dict(self._converted), target_config, entries,
            target_renderer, outcome)
        if not outcome.ok:
            return outcome
        cc_node_for_log = (
            self._node_from_plug(final_plug)
            or cc_entry.get("cc_node", "")
            or (staged[-1][2] if staged else ""))
        if not final_plug:
            outcome.ok = False
            outcome.critical.append(
                f"no CC output to connect to {target_plug}")
            return outcome
        self._connect_output(
            cc_node_for_log, target_plug, target_config, cc_entry,
            outcome, source_plug=final_plug,
            target_renderer=target_renderer, entries=entries)

        converted_targets = []
        for entry in entries:
            target = self._converted.get(entry.get("cc_node"))
            if target and target not in converted_targets:
                converted_targets.append(target)
        if outcome.ok:
            self.log.debug(
                f"Connected CC {final_plug} -> {target_plug}",
                source=_SOURCE,
                nodes=(cc_node_for_log,
                       self.utils.node_name_from_plug(target_plug)),
            )
            staged_targets = {cc_node for _entry, _plan, cc_node in staged}
            snapshots_by_source = {
                snapshot["cc_node"]: snapshot for snapshot in snapshots}
            source_by_target = {}
            for entry in entries:
                source_node = entry.get("cc_node")
                target = self._converted.get(source_node)
                if target and target not in source_by_target:
                    source_by_target[target] = source_node
            target_material_node = self.utils.node_name_from_plug(target_plug)
            for target in converted_targets:
                source_node = source_by_target.get(target, "")
                snapshot = snapshots_by_source.get(source_node) or {}
                consumers = []
                for _old_src, dst in snapshot.get("output_edges") or ():
                    node = self._node_from_plug(dst)
                    if node and node not in consumers:
                        consumers.append(node)
                if target_material_node and target_material_node not in consumers:
                    consumers.append(target_material_node)
                shared = any(node != target_material_node for node in consumers)
                is_new_target = target in staged_targets
                action = "replace" if is_new_target else "commit"
                details = {
                    "category": "color_correction",
                    "action": action,
                    "node": target,
                    "source_node": source_node,
                    "target_node": target,
                    "target_renderer": target_renderer,
                    "target_plug": target_plug,
                    "consumers": consumers,
                    "shared": bool(shared),
                    "redirected_edges": len(snapshot.get("output_edges") or ()),
                    "impact_uncertain": False,
                }
                if is_new_target:
                    details["secondary_action"] = "commit"
                self.log.info(
                    f"Color correction converted: {target}",
                    source=_SOURCE, nodes=(target,),
                    event="cc_operation",
                    details=details,
                )
        else:
            self.log.warn(
                f"Color correction conversion incomplete: {cc_node_for_log}",
                source=_SOURCE, nodes=(cc_node_for_log,),
                event="diagnostic",
                details={
                    "reason_code": "cc_conversion_incomplete",
                    "critical": True,
                    "channel": "color_correction",
                    "node": cc_node_for_log,
                    "target_renderer": target_renderer,
                },
            )
        return outcome

    def _apply_target_input(self, cc_node, source_name, cc_entry, cc_config,
                            target_renderer, outcome):
        input_attr = cc_config.input
        if not input_attr:
            return True
        target_plug = f"{cc_node}.{input_attr}"
        input_plug = cc_entry.get("input_plug")
        if input_plug:
            if self.utils.smart_connect(input_plug, target_plug, logger=self.log):
                return True
            self._record_issue(outcome, make_issue(
                source_name or "CC", "input", "input_connect_failed",
                detail=f"failed to connect CC input {input_plug} -> {target_plug}",
                raw=input_plug, attempted=target_plug,
                target_renderer=target_renderer,
                attribute=input_attr, critical=True,
            ))
            return False
        input_value = cc_entry.get("input_value")
        if input_value is None:
            self._record_issue(outcome, make_issue(
                source_name or "CC", "input", "input_read_failed",
                detail=f"no constant input value available for {target_plug}",
                attempted=target_plug, target_renderer=target_renderer,
                attribute=input_attr, critical=True,
            ))
            return False
        try:
            self.utils.set_cc_raw_attr(cc_node, input_attr, input_value)
        except Exception as exc:  # noqa: silent-fallback converted to structured CC issue
            self._record_issue(outcome, make_issue(
                source_name or "CC", "input", "input_write_failed",
                detail=f"failed to set constant CC input {target_plug} "
                       f"to {input_value!r}: {exc}",
                raw=input_value, attempted=input_value,
                target_renderer=target_renderer,
                attribute=input_attr, critical=True,
            ))
            return False
        try:
            actual = self.utils.read_cc_raw_attr(cc_node, input_attr)
        except Exception as exc:  # noqa: silent-fallback converted to structured CC issue
            self._record_issue(outcome, make_issue(
                source_name or "CC", "input", "input_verify_failed",
                detail=f"failed to read back constant CC input {target_plug}: {exc}",
                raw=input_value, attempted=None,
                target_renderer=target_renderer,
                attribute=input_attr, critical=True,
            ))
            return False
        if not values_close(actual, input_value):
            self._record_issue(outcome, make_issue(
                source_name or "CC", "input", "input_verify_failed",
                detail=f"constant CC input {target_plug} read back "
                       f"{actual!r}, expected {input_value!r}",
                raw=input_value, attempted=actual,
                target_renderer=target_renderer,
                attribute=input_attr, critical=True,
            ))
            return False
        self.log.debug(
            f"Set CC {cc_node}.{input_attr} = {input_value!r} (constant input)",
            source=_SOURCE, nodes=(cc_node,))
        return True

    def _apply_target_mode(self, cc_node, source_name, mode, target_renderer,
                           outcome):
        if mode is None:
            self._record_issue(outcome, make_issue(
                source_name or "CC", "mode", "mode_switch_failed",
                detail="no target CC mode selected",
                target_renderer=target_renderer, critical=True,
            ))
            return False
        for condition in mode.when:
            attr = condition.attribute
            try:
                self.utils.set_cc_raw_attr(cc_node, attr, condition.value)
            except Exception as exc:  # noqa: silent-fallback converted to read state / _record_issue
                self._record_issue(outcome, make_issue(
                    source_name or "CC", "mode", "mode_switch_failed",
                    detail=f"failed to set mode '{mode.id}' switch {attr} "
                           f"to {condition.value!r}: {exc}",
                    raw=condition.value, attempted=condition.value,
                    target_renderer=target_renderer, attribute=attr,
                    critical=True,
                ))
                return False
            try:
                actual = self.utils.read_cc_raw_attr(cc_node, attr)
            except Exception as exc:  # noqa: silent-fallback converted to read state / _record_issue
                self._record_issue(outcome, make_issue(
                    source_name or "CC", "mode", "mode_switch_failed",
                    detail=f"failed to read back mode '{mode.id}' switch "
                           f"{attr}: {exc}",
                    raw=condition.value, attempted=None,
                    target_renderer=target_renderer, attribute=attr,
                    critical=True,
                ))
                return False
            if not values_close(actual, condition.value):
                self._record_issue(outcome, make_issue(
                    source_name or "CC", "mode", "mode_switch_failed",
                    detail=f"mode '{mode.id}' switch {attr} read back "
                           f"{actual!r}, expected {condition.value!r}",
                    raw=condition.value, attempted=actual,
                    target_renderer=target_renderer, attribute=attr,
                    critical=True,
                ))
                return False
            self.log.debug(
                f"Set CC {cc_node}.{attr} = {condition.value!r} for mode "
                f"'{mode.id}'", source=_SOURCE, nodes=(cc_node,))
        try:
            actual_values = {
                condition.attribute: self.utils.read_cc_raw_attr(
                    cc_node, condition.attribute)
                for condition in mode.when
            }
        except Exception as exc:  # noqa: silent-fallback converted to read state / _record_issue
            self._record_issue(outcome, make_issue(
                source_name or "CC", "mode", "mode_verify_failed",
                detail=f"failed to verify mode '{mode.id}': {exc}",
                raw=None, attempted=None,
                target_renderer=target_renderer, critical=True,
            ))
            return False
        if not mode.matches(actual_values):
            self._record_issue(outcome, make_issue(
                source_name or "CC", "mode", "mode_verify_failed",
                detail=f"unexpected switch values {actual_values!r} for mode "
                       f"'{mode.id}'",
                raw=None, attempted=actual_values,
                target_renderer=target_renderer, critical=True,
            ))
            return False
        return True

    def _apply_target_parameters(self, cc_node, source_name, operations,
                                 target_renderer, outcome, mode=None,
                                 source_parameters=None, specs=None):
        if specs is None:
            specs = self.config.get_cc_parameters()
        operations = tuple(operations)
        groups, operation_group = self._derived_operation_groups(operations)
        processed = set()
        for index, operation in enumerate(operations):
            if index in processed:
                continue
            group_key = operation_group.get(index)
            if group_key is not None:
                primary_index, member_indices = groups[group_key]
                processed.update(member_indices)
                group_operations = [
                    operations[item] for item in member_indices]
                if not self._apply_derived_group(
                        cc_node, source_name, operations[primary_index],
                        group_operations, target_renderer, outcome,
                        mode=mode, specs=specs,
                        source_parameters=source_parameters):
                    return False
                continue
            processed.add(index)
            self._write_verified_parameter(
                cc_node, source_name, operation, target_renderer, outcome)
        return outcome.ok

    @staticmethod
    def _mapping_matches_derived(mapping, derived):
        if mapping is derived or mapping == derived:
            return True
        return (
            getattr(mapping, "attribute", None)
            == getattr(derived, "attribute", None)
            and getattr(mapping, "encoding", None)
            == getattr(derived, "encoding", None)
        )

    def _derived_operation_groups(self, operations):
        groups = {}
        operation_group = {}
        for index, operation in enumerate(operations):
            if operation.is_reset:
                continue
            derived_rules = tuple(
                getattr(operation.mapping, "derived", ()) or ())
            if not derived_rules:
                continue
            member_indices = [index]
            for other_index, other in enumerate(operations):
                if other_index == index or other.is_reset:
                    continue
                if any(self._mapping_matches_derived(
                        other.mapping, rule) for rule in derived_rules):
                    member_indices.append(other_index)
            if len(member_indices) < 2:
                continue
            member_indices = tuple(sorted(set(member_indices)))
            group_key = member_indices[0]
            groups[group_key] = (index, member_indices)
            for member in member_indices:
                operation_group[member] = group_key
        return groups, operation_group

    def _write_verified_parameter(self, cc_node, source_name, operation,
                                  target_renderer, outcome):
        attr = operation.mapping.attribute
        try:
            self.utils.set_cc_raw_attr(cc_node, attr, operation.raw)
        except Exception as exc:  # noqa: silent-fallback converted to structured CC issue
            self._record_issue(outcome, make_issue(
                source_name or "CC", operation.parameter, "write_failed",
                detail=f"failed to set {attr} to {operation.raw!r}: {exc}",
                raw=operation.raw, attempted=operation.raw,
                target_renderer=target_renderer, attribute=attr,
            ))
            # A locked constant can already have the required value.
            # Keep the warning and require the normal readback checks.
            if operation.mapping.encoding != "constant":
                return False
            try:
                if self.utils.is_cc_attr_driven(cc_node, attr):
                    return False
            except Exception as exc:
                self.log.warn(f"Cannot verify driver on {cc_node}.{attr}: {exc}",
                              source=_SOURCE, nodes=(cc_node,))
                return False
        try:
            actual = self.utils.read_cc_raw_attr(cc_node, attr)
        except Exception as exc:  # noqa: silent-fallback converted to structured CC issue
            self._record_issue(outcome, make_issue(
                source_name or "CC", operation.parameter,
                "readback_failed",
                detail=f"failed to read back {attr} after setting "
                       f"{operation.raw!r}: {exc}",
                raw=operation.raw, attempted=None,
                target_renderer=target_renderer, attribute=attr,
            ))
            return False
        if not values_close(actual, operation.raw):
            self._record_issue(outcome, make_issue(
                source_name or "CC", operation.parameter,
                "readback_mismatch",
                detail=f"{attr} read back {actual!r}, expected "
                       f"{operation.raw!r}",
                raw=operation.raw, attempted=actual,
                target_renderer=target_renderer, attribute=attr,
            ))
            return False
        if not cc_mapping.encoded_in_range(actual, operation.mapping):
            self._record_issue(outcome, make_issue(
                source_name or "CC", operation.parameter,
                "readback_out_of_range",
                detail=f"{attr} read back {actual!r} outside declared range",
                raw=operation.raw, attempted=actual,
                target_renderer=target_renderer, attribute=attr,
            ))
            return False
        self.log.debug(
            f"Set CC {cc_node}.{attr} = {actual!r} for parameter "
            f"'{operation.parameter}'", source=_SOURCE, nodes=(cc_node,))
        return True

    def _apply_derived_group(self, cc_node, source_name, primary,
                             group_operations, target_renderer, outcome,
                             mode=None, specs=None, source_parameters=None):
        for operation in group_operations:
            if self._write_verified_parameter(
                    cc_node, source_name, operation, target_renderer,
                    outcome):
                continue
            if not self._restore_derived_group(
                    cc_node, source_name, primary, group_operations,
                    target_renderer, outcome, mode=mode, specs=specs,
                    source_parameters=source_parameters):
                return False
            self.log.info(
                f"Restored safe CC parameter state on {cc_node} after "
                f"linked derived-rule failure",
                source=_SOURCE, nodes=(cc_node,),
            )
            return True
        return True

    def _build_derived_recovery(self, primary, group_operations, mode, specs,
                                source_parameters):
        specs = specs or {}
        source_parameters = source_parameters or {}
        actions = {}
        order = []

        def add_action(attribute, raw, mapping, parameter, role):
            existing = actions.get(attribute)
            if existing is not None:
                if not values_close(existing[1], raw):
                    return (
                        f"conflicting recovery values for {attribute}: "
                        f"{existing[1]!r} vs {raw!r}"
                    )
                return None
            actions[attribute] = (
                attribute, raw, mapping, parameter, role)
            order.append(attribute)
            return None

        primary_mapping = primary.mapping
        primary_parameter = primary_mapping.parameter
        primary_spec = specs.get(primary_parameter)
        if primary_spec is None or primary_spec.neutral is None:
            return [], (
                f"no neutral value declared for driver parameter "
                f"'{primary_parameter}'"
            )
        try:
            neutral_raw = cc_mapping.encode_value(
                primary_spec.neutral, primary_mapping, primary_spec)
        except (CCEncodeError, CCConfigurationError) as exc:  # noqa: silent-fallback converted to structured CC recovery issue
            return [], (
                f"failed to encode neutral driver value for "
                f"{primary_mapping.attribute}: {exc}"
            )
        error = add_action(
            primary_mapping.attribute, neutral_raw, primary_mapping,
            primary_parameter, "neutral driver")
        if error:
            return [], error

        derived_rules = tuple(
            getattr(primary_mapping, "derived", ()) or ())
        for operation in group_operations:
            if operation is primary:
                continue
            mapping = operation.mapping
            derived = next(
                (rule for rule in derived_rules
                 if self._mapping_matches_derived(mapping, rule)), None)
            if derived is None:
                return [], (
                    f"linked operation {mapping.attribute} has no matching "
                    f"derived rule"
                )
            encoding = getattr(derived, "encoding", None)
            if encoding in ("shift_rgb", "parameter_copy"):
                # Neutral contrast makes the positive pivot immaterial. An
                # output offset requires restoring both endpoints together.
                raw = (tuple(v + derived.value for v in neutral_raw)
                       if encoding == "shift_rgb" else operation.raw)
                if not cc_mapping.encoded_in_range(raw, mapping):
                    return [], f"invalid recovery value for {mapping.attribute}"
                error = add_action(mapping.attribute, raw, mapping,
                                   primary_parameter, "neutral linked value")
                if error:
                    return [], error
                continue
            if encoding == "constant":
                if not cc_mapping.encoded_in_range(operation.raw, mapping):
                    return [], (
                        f"base value {operation.raw!r} for "
                        f"{mapping.attribute} is outside declared range"
                    )
                error = add_action(
                    mapping.attribute, operation.raw, mapping,
                    primary_parameter, "neutral base")
                if error:
                    return [], error
                continue
            if encoding != "power":
                return [], (
                    f"unsupported derived encoding '{encoding}' for "
                    f"{mapping.attribute}"
                )
            base_parameter = getattr(derived, "parameter", None)
            base_spec = specs.get(base_parameter)
            if base_parameter in source_parameters:
                source_item = source_parameters[base_parameter]
                if isinstance(source_item, CommonParameterValue):
                    source_value = source_item.value
                elif hasattr(source_item, "value"):
                    source_value = source_item.value
                else:
                    source_value = source_item
            elif base_spec is not None and base_spec.neutral is not None:
                source_value = base_spec.neutral
            else:
                return [], (
                    f"no original plan source value for base parameter "
                    f"'{base_parameter}'"
                )
            if mode is None:
                return [], (
                    f"no target mode mappings available to restore plain "
                    f"'{base_parameter}' on {mapping.attribute}"
                )
            errors = []
            plain_found = False
            for candidate in getattr(mode, "params", ()) or ():
                if candidate.parameter != base_parameter:
                    continue
                if candidate.attribute != mapping.attribute:
                    continue
                if self._mapping_matches_derived(candidate, derived):
                    continue
                if getattr(candidate, "encoding", None) in (
                        "power", "constant"):
                    continue
                unavailable = mapping_unavailable_reason(candidate)
                if unavailable is not None:
                    errors.append(
                        f"{candidate.attribute}: {unavailable[1]}")
                    continue
                try:
                    plain_raw = cc_mapping.encode_value(
                        source_value, candidate, base_spec)
                except (CCEncodeError, CCConfigurationError) as exc:  # noqa: silent-fallback converted to structured CC recovery issue
                    errors.append(f"{candidate.attribute}: {exc}")
                    continue
                error = add_action(
                    mapping.attribute, plain_raw, candidate,
                    base_parameter, f"plain {base_parameter}")
                if error:
                    return [], error
                plain_found = True
                break
            if not plain_found:
                detail = "; ".join(errors) or "no plain writable mapping"
                return [], (
                    f"no plain representable '{base_parameter}' on "
                    f"{mapping.attribute}: {detail}"
                )
        return [actions[key] for key in order], None

    def _record_recovery_failure(self, outcome, source_name, primary,
                                 target_renderer, detail, attribute="",
                                 parameter=None, raw=None, attempted=None):
        self._record_issue(outcome, make_issue(
            source_name or "CC",
            parameter or primary.parameter,
            "recovery_failed",
            detail=f"cannot guarantee safe recovery: {detail}",
            raw=raw, attempted=attempted,
            target_renderer=target_renderer,
            attribute=attribute or primary.mapping.attribute,
            critical=True,
        ))

    def _restore_derived_group(self, cc_node, source_name, primary,
                               group_operations, target_renderer, outcome,
                               mode=None, specs=None,
                               source_parameters=None):
        actions, error = self._build_derived_recovery(
            primary, group_operations, mode, specs, source_parameters)
        if error:
            self._record_recovery_failure(
                outcome, source_name, primary, target_renderer,
                detail=error, attribute=primary.mapping.attribute)
            return False
        for attribute, raw, mapping, parameter, role in actions:
            try:
                self.utils.set_cc_raw_attr(cc_node, attribute, raw)
            except Exception as exc:  # noqa: silent-fallback converted to structured CC recovery issue
                self._record_recovery_failure(
                    outcome, source_name, primary, target_renderer,
                    detail=(f"failed to restore {role} {attribute} to "
                            f"{raw!r}: {exc}"),
                    attribute=attribute, parameter=parameter,
                    raw=raw, attempted=raw)
                return False
            try:
                actual = self.utils.read_cc_raw_attr(cc_node, attribute)
            except Exception as exc:  # noqa: silent-fallback converted to structured CC recovery issue
                self._record_recovery_failure(
                    outcome, source_name, primary, target_renderer,
                    detail=(f"failed to read back restored {role} "
                            f"{attribute}: {exc}"),
                    attribute=attribute, parameter=parameter,
                    raw=raw, attempted=None)
                return False
            if not values_close(actual, raw):
                self._record_recovery_failure(
                    outcome, source_name, primary, target_renderer,
                    detail=(f"restored {role} {attribute} read back "
                            f"{actual!r}, expected {raw!r}"),
                    attribute=attribute, parameter=parameter,
                    raw=raw, attempted=actual)
                return False
            if not cc_mapping.encoded_in_range(actual, mapping):
                self._record_recovery_failure(
                    outcome, source_name, primary, target_renderer,
                    detail=(f"restored {role} {attribute} read back "
                            f"{actual!r} outside declared range"),
                    attribute=attribute, parameter=parameter,
                    raw=raw, attempted=actual)
                return False
            self.log.debug(
                f"Restored CC {cc_node}.{attribute} = {actual!r} ({role}) "
                f"for parameter '{parameter}'",
                source=_SOURCE, nodes=(cc_node,),
            )
        return True

    def _connect_output(self, cc_node, dest_plug, cc_config, cc_entry,
                        outcome, source_plug=None, target_renderer=None,
                        entries=None):
        """Connect the final chain output to the target material channel.

        The exact mapped output plug is used when known (``outAlpha`` or a
        color component), falling back to the configured output only for
        legacy entries without a resolved source plug.
        """
        if source_plug:
            src_plug = source_plug
        else:
            source_attr = cc_entry.get("source_output_attr")
            output_attr = (self._config_output(cc_config) or "outColor")
            if source_attr:
                source_node = cc_entry.get("cc_node") or cc_node
                source_config = self._source_config_for_node(
                    source_node, entries)
                if source_config is not None and cc_config is not None:
                    target_attr, failure = self._resolve_output_attribute(
                        source_config, cc_config, source_attr)
                    if target_attr is None:
                        self._record_output_role_issue(
                            outcome, source_node, failure, source_attr,
                            f"{cc_node}.{source_attr}", target_renderer,
                            cc_config)
                        return False
                    output_attr = target_attr
                else:
                    output_attr = source_attr
            src_plug = f"{cc_node}.{output_attr}"
        if self._connect_edge(src_plug, dest_plug):
            return True
        message = f"failed to connect CC {cc_node} -> {dest_plug}"
        outcome.ok = False
        outcome.critical.append(message)
        self.log.warn(
            message, source=_SOURCE,
            nodes=(cc_node, self.utils.node_name_from_plug(dest_plug)),
            event="diagnostic",
            details={
                "reason_code": "edge_redirect_failed",
                "critical": True,
                "node": cc_node,
                "target_slot": dest_plug,
                "channel": "color_correction",
                "detail": message,
            })
        return False

    def _plan_topology(self, cc_entry):
        """Compatibility topology check for targets without CC support."""
        output_plug = (cc_entry.get("attr_connection_plug")
                       or cc_entry.get("output_plug"))
        src_cc_name = cc_entry.get("cc_node")
        entries = self._entry_list(cc_entry)
        if src_cc_name and len(entries) > 1:
            upstream = [
                str(entry.get("cc_node")) for entry in entries
                if entry.get("cc_node")
                and entry.get("cc_node") != src_cc_name
            ]
            if upstream:
                return "unsupported", {
                    "reason": "serial CC chain through "
                              + ", ".join(upstream),
                }
        if not output_plug or not src_cc_name:
            return "direct", {}
        holder = self._node_from_plug(output_plug)
        if holder == src_cc_name:
            input_holder = self._node_from_plug(cc_entry.get("input_plug"))
            if input_holder and input_holder != src_cc_name:
                node_type = self._query_node_type(input_holder)
                upstream_config = (
                    self.config.get_cc_config_by_node_type(node_type)
                    if node_type else None)
                if upstream_config is not None:
                    return "unsupported", {
                        "reason": f"serial CC chain through {input_holder}",
                    }
            return "direct", {}
        return "unsupported", {
            "reason": f"multi-hop CC chain through {holder}",
        }
