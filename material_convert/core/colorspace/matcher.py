"""Shared colorspace matching orchestrator.

Single source of truth for automatic colorspace matching: combines the
filename name driver, downstream channel BFS driver and role -> alias -> Maya
colorspace resolver.  All rules still come from the existing configuration
system (``colorSpace.json`` / ``texture_channels.json`` / material configs via
``ConfigLoader``); no second rule set is defined here.
"""

import os

import maya.cmds as cmds

from ..logger import get_logger
from ..texture.filename_match import normalize_stem, shared_keywords
from .channel_driver import ChannelDriver
from .models import (
    DriverStatus,
    MatchResult,
    MatchState,
)
from .name_driver import NameDriver
from .resolver import ColorSpaceResolver

_SOURCE = "ColorSpaceCore"


class ColorSpaceMatcher:

    def __init__(self, resolver=None, name_driver=None, channel_driver=None, logger=None,
                 config_loader=None):
        self.log = logger or get_logger()
        self.resolver = resolver or ColorSpaceResolver(
            config_loader=config_loader, logger=self.log)
        self.name_driver = name_driver or NameDriver(
            config_loader=config_loader, logger=self.log)
        self.channel_driver = channel_driver or ChannelDriver(
            config_loader=config_loader, logger=self.log)

    def reset(self):
        """Clear per-refresh caches without touching the scene."""
        self.resolver.reset()
        self.channel_driver.reset()

    def reload_name_driver(self):
        """Rebuild the name driver from the current ``ConfigLoader`` state.

        Session-only channel overrides can change the aliases after the matcher
        was built, so a scan must be able to pick them up without rebuilding the
        whole matcher (which would drop the resolver's OCIO cache).  The shared
        ``ConfigLoader`` instance is kept.
        """
        self.name_driver = NameDriver(
            config_loader=self.name_driver.config, logger=self.log)

    def available_spaces(self):
        return self.resolver.available_spaces()

    def _fresh_matches(self, candidates=None):
        """Use all sibling filenames but trace only requested shader networks."""
        self.reload_name_driver()
        self.reset()
        scene_nodes = cmds.ls(type="file") or []
        nodes = scene_nodes if candidates is None else candidates
        paths = {node: self._read_path_quiet(node)
                 for node in dict.fromkeys([*scene_nodes, *nodes])}
        directories = {os.path.dirname(paths[node]) for node in nodes}
        siblings = {}
        for path in paths.values():
            if path and os.path.dirname(path) in directories:
                siblings.setdefault(os.path.dirname(path), []).append(path)

        manual = {normalize_stem(token) for token in self.name_driver.config.get_session_ignores()}
        ignored = {}
        for directory, files in siblings.items():
            stems = [os.path.splitext(os.path.basename(path))[0] for path in files]
            common = shared_keywords(stems, self.name_driver.aliases) - manual
            if not common:
                continue
            # Restore automatic keywords only if no filename in this directory
            # resolves without them. Explicit user ignores always take precedence.
            combined = common | manual
            if any(self.name_driver.match(path, combined).status == DriverStatus.MATCH
                   for path in files):
                ignored[directory] = combined
                self.log.info(
                    f"Ignoring common filename keyword(s) in {directory}: "
                    f"{', '.join(sorted(common))}", source=_SOURCE)
            else:
                self.log.info(
                    f"No filename role resolved in {directory} with common keywords "
                    f"ignored; using only manual ignores", source=_SOURCE)

        return {node: self.match(node, ignore_aliases=ignored.get(
            os.path.dirname(paths[node]), manual)) for node in nodes}

    def scan(self):
        results = list(self._fresh_matches().values())
        counts = {}
        for result in results:
            key = result.state.value
            counts[key] = counts.get(key, 0) + 1
        self.log.debug(
            f"Colorspace scan finished: {len(results)} file node(s)",
            source=_SOURCE,
            event="colorspace_scan",
            details={"total": len(results), "counts": counts},
        )
        return results

    def apply_matched(self, results, revalidate=False):
        """Apply prematch colorspaces for MATCHED ``MatchResult`` entries only.

        Accepts the ``MatchResult`` objects returned by :meth:`scan`; every
        non-MATCHED result is counted as skipped and never applied.  With
        ``revalidate=True`` each candidate is re-evaluated against the live scene
        right before applying, so a stale scan (re-path, OCIO change) can never
        silently write an outdated colorspace.
        """
        assignments = []
        skip_count = 0
        stale = []
        if revalidate:
            results = list(results)
            candidates = [result.file_node for result in results
                          if result.state == MatchState.MATCHED]
            fresh_map = self._fresh_matches(candidates) if candidates else {}
        for result in results:
            if result.state != MatchState.MATCHED:
                skip_count += 1
                continue
            if revalidate:
                fresh = fresh_map[result.file_node]
                if (fresh.state != MatchState.MATCHED
                        or fresh.prematch_colorspace != result.prematch_colorspace):
                    stale.append(result.file_node)
                    skip_count += 1
                    message = (
                        f"Colorspace recommendation for {result.file_node} is stale "
                        f"({result.prematch_colorspace!r} -> "
                        f"{fresh.prematch_colorspace!r}); not applied")
                    self.log.warn(
                        message,
                        source=_SOURCE,
                        event="diagnostic",
                        details={
                            "reason_code": "colorspace_recommendation_stale",
                            "critical": False,
                            "channel": "colorspace",
                            "node": result.file_node,
                            "detail": message,
                        },
                    )
                    continue
            assignments.append((result.file_node, result.prematch_colorspace))
        outcome = self._set_colorspaces(assignments, skip_count=skip_count)
        outcome["stale"] = stale
        return outcome

    def set_colorspace(self, nodes, colorspace):
        return self._set_colorspaces([(node, colorspace) for node in nodes])

    def ignore_color_space_file_rules(self):
        file_nodes = cmds.ls(type="file") or []
        applied = []
        failed = []
        try:
            cmds.undoInfo(openChunk=True)
        except Exception as exc:
            self.log.warn(f"Failed to open undo chunk: {exc}", source=_SOURCE)

        try:
            for node in file_nodes:
                try:
                    cmds.setAttr(f"{node}.ignoreColorSpaceFileRules", 1)
                    applied.append(node)
                except Exception as exc:
                    failed.append((node, exc))
                    message = f"Failed to set ignoreColorSpaceFileRules on {node}: {exc}"
                    self.log.warn(
                        message,
                        source=_SOURCE,
                        event="diagnostic",
                        details={
                            "reason_code": "colorspace_ignore_rule_failed",
                            "critical": False,
                            "channel": "colorspace",
                            "node": node,
                            "detail": message,
                        },
                    )
        finally:
            try:
                cmds.undoInfo(closeChunk=True)
            except Exception as exc:
                self.log.warn(f"Failed to close undo chunk: {exc}", source=_SOURCE)

        self.log.debug(
            f"Colorspace ignore-rule update: {len(applied)} applied, "
            f"{len(failed)} failed",
            source=_SOURCE,
            event="colorspace_result",
            details={
                "action": "ignore_rules",
                "nodes": list(file_nodes),
                "applied": len(applied),
                "failed": [[node, str(exc)] for node, exc in failed],
            },
        )
        return {"nodes": file_nodes, "applied": applied, "failed": failed}

    def _set_colorspaces(self, assignments, skip_count=0):
        applied = []
        failed = []
        try:
            cmds.undoInfo(openChunk=True)
        except Exception as exc:
            self.log.warn(f"Failed to open undo chunk: {exc}", source=_SOURCE)

        try:
            for node, colorspace in assignments:
                if not colorspace:
                    skip_count += 1
                    continue
                try:
                    cmds.setAttr(f"{node}.colorSpace", colorspace, type="string")
                    applied.append((node, colorspace))
                except Exception as exc:
                    failed.append((node, exc))
                    message = f"Failed to set color space on {node}: {exc}"
                    self.log.warn(
                        message,
                        source=_SOURCE,
                        event="diagnostic",
                        details={
                            "reason_code": "colorspace_write_failed",
                            "critical": False,
                            "channel": "colorspace",
                            "node": node,
                            "detail": message,
                        },
                    )
        finally:
            try:
                cmds.undoInfo(closeChunk=True)
            except Exception as exc:
                self.log.warn(f"Failed to close undo chunk: {exc}", source=_SOURCE)

        self.log.debug(
            f"Colorspace assignments applied: {len(applied)} applied, "
            f"{len(failed)} failed, {skip_count} skipped",
            source=_SOURCE,
            event="colorspace_result",
            details={
                "action": "apply",
                "applied": [[node, colorspace] for node, colorspace in applied],
                "failed": [[node, str(exc)] for node, exc in failed],
                "skipped": skip_count,
            },
        )
        return {"applied": applied, "failed": failed, "skipped": skip_count}

    def match(self, file_node, ignore_aliases=()):
        """Compute the match result for a single Maya file node. Read-only."""
        errors = []
        path = self._read_file_path(file_node, errors)
        actual = self._read_actual_colorspace(file_node, errors)

        name_res = self.name_driver.match(path, ignore_aliases)
        channel_res = self.channel_driver.match(file_node)

        state, prematch, diagnostic = self._combine(name_res, channel_res)
        evidence_complete = name_res.evidence_complete and channel_res.evidence_complete
        if errors:
            diagnostic = "; ".join(errors) + (f" | {diagnostic}" if diagnostic else "")
            evidence_complete = False

        return MatchResult(
            file_node=file_node,
            file_path=path,
            actual_colorspace=actual,
            name_driver_result=name_res,
            channel_driver_result=channel_res,
            prematch_colorspace=prematch,
            state=state,
            diagnostic=diagnostic,
            evidence_complete=evidence_complete,
        )

    def _read_file_path(self, file_node, errors):
        try:
            return cmds.getAttr(f"{file_node}.fileTextureName") or ""
        except Exception as exc:
            self.log.warn(f"Failed to read fileTextureName on {file_node}: {exc}", source=_SOURCE)
            errors.append(f"error reading file path: {exc}")
            return ""

    def _read_path_quiet(self, file_node):
        """Read a file path for the pre-pass, without duplicating error reports."""
        try:
            return cmds.getAttr(f"{file_node}.fileTextureName") or ""
        except Exception as exc:
            self.log.debug(f"Failed to read fileTextureName on {file_node}: {exc}", source=_SOURCE)
            return ""

    def _read_actual_colorspace(self, file_node, errors):
        try:
            return cmds.getAttr(f"{file_node}.colorSpace") or ""
        except Exception as exc:
            self.log.warn(f"Failed to read colorSpace on {file_node}: {exc}", source=_SOURCE)
            errors.append(f"error reading colorSpace: {exc}")
            return ""

    def _combine(self, name_res, channel_res):
        """Reduce driver results to a final match state and prematch colorspace."""
        if (name_res.status == DriverStatus.AMBIGUOUS
                or channel_res.status == DriverStatus.AMBIGUOUS):
            diagnostic = (
                f"name: {self._driver_line(name_res)}; "
                f"channel: {self._driver_line(channel_res)}"
            )
            return MatchState.AMBIGUOUS, "", diagnostic

        if name_res.status == DriverStatus.MATCH and channel_res.status == DriverStatus.MATCH:
            name_role = name_res.roles[0]
            channel_role = channel_res.roles[0]
            if name_role != channel_role:
                return (
                    MatchState.CONFLICT,
                    "",
                    f"filename -> {name_role}, channel -> {channel_role}",
                )
            role = name_role
        elif name_res.status == DriverStatus.MATCH:
            role = name_res.roles[0]
        elif channel_res.status == DriverStatus.MATCH:
            if not channel_res.evidence_complete:
                # A partial trace can only prove what it saw, not that nothing
                # else exists: do not auto-apply on that basis.
                detail = self._incomplete_reason(channel_res)
                return (
                    MatchState.AMBIGUOUS,
                    "",
                    f"channel match '{channel_res.roles[0]}' rests on incomplete "
                    f"evidence ({detail}); manual confirmation required",
                )
            role = channel_res.roles[0]
        else:
            diagnostic = "no match from filename or channel"
            if not channel_res.evidence_complete:
                diagnostic += (
                    f" (channel trace incomplete: {self._incomplete_reason(channel_res)}; "
                    f"result is not exhaustive)"
                )
            return MatchState.UNMATCHED, "", diagnostic

        prematch = self.resolver.resolve(role)
        if prematch is None:
            return (
                MatchState.INVALID,
                "",
                f"role '{role}' could not be resolved to an available Maya colorspace",
            )
        return MatchState.MATCHED, prematch, f"matched role '{role}'"

    @staticmethod
    def _incomplete_reason(result):
        parts = []
        if getattr(result, "truncated", False):
            parts.append("node budget exceeded")
        if getattr(result, "depth_limited", False):
            parts.append("depth limit reached")
        errors = getattr(result, "errors", None) or []
        if errors:
            parts.append(f"{len(errors)} read error(s)")
        return ", ".join(parts) or "incomplete trace"

    @staticmethod
    def _driver_line(result):
        if result.status == DriverStatus.MATCH:
            return result.roles[0]
        if result.status == DriverStatus.NO_MATCH:
            return "no match"
        return f"ambiguous ({', '.join(result.roles)})"
