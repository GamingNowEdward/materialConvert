"""Downstream channel tracing and colorspace role matching.

Maya-facing driver: BFS traces a file node's downstream connections and maps
material attribute names to colorspace roles.
"""

from collections import deque

import maya.cmds as cmds

from ..config.loader import ConfigLoader, normalize_keyword
from ..logger import get_logger
from .models import (
    ChannelDriverResult,
    TraceResult,
    _result_from_roles,
)

_SOURCE = "ColorSpaceCore"


class ChannelDriver:

    _TRACE_NODE_BUDGET = 1000

    _TRACE_SKIP_NODES = {
        # Maya default bookkeeping containers (matched by node *name*).
        "defaultTextureList1", "defaultRenderUtilityList1",
        "defaultShaderList1", "defaultColorMgtGlobals",
    }

    #: Node *types* that are not material targets and must never be traversed as
    #: downstream shading nodes.  Matching them by node name was a dead check
    #: (a node literally called "file" is rare).
    _TRACE_SKIP_TYPES = {"file", "place2dTexture"}

    _DEFAULT_MAX_DEPTH = 4

    def __init__(self, config_loader=None, logger=None):
        self.config = config_loader or ConfigLoader()
        self.log = logger or get_logger()
        self.expanded_keywords = self.config.get_expanded_attribute_keywords()
        self._shader_types = None
        self._material_node_cache = {}

    def _is_skip_node(self, dnode):
        """Whether *dnode* is a bookkeeping container or a texture source node."""
        if dnode in self._TRACE_SKIP_NODES:
            return True
        try:
            return cmds.nodeType(dnode) in self._TRACE_SKIP_TYPES
        except Exception as exc:
            self.log.debug(f"Failed to identify node type for {dnode}: {exc}", source=_SOURCE)
            return False

    def reset(self):
        """Clear per-refresh caches (material node lookups, shader types)."""
        self._shader_types = None
        self._material_node_cache = {}

    def _get_shader_types(self):
        if self._shader_types is None:
            try:
                self._shader_types = set(cmds.listNodeTypes("shader") or [])
            except Exception as exc:
                self.log.warn(f"Failed to list shader node types: {exc}", source=_SOURCE)
                self._shader_types = set()
        return self._shader_types

    def _is_material_node(self, node):
        """Return True when *node* is a shader node type.

        Uses ``listNodeTypes("shader")`` instead of probing ``node.outColor``.
        Probing ``.outColor`` is both expensive and invalid for utility nodes
        such as place2dTexture, which produced warning floods and slowed large
        Auto Match operations to a crawl.
        """
        cached = self._material_node_cache.get(node)
        if cached is not None:
            return cached

        try:
            result = cmds.nodeType(node) in self._get_shader_types()
        except Exception as exc:
            self.log.warn(f"Failed to identify node type for {node}: {exc}", source=_SOURCE)
            result = False

        self._material_node_cache[node] = result
        return result

    def trace_channel_targets(self, file_node, max_depth=_DEFAULT_MAX_DEPTH):
        """BFS trace all output endpoints of a file node.

        Returns a :class:`TraceResult` whose ``complete`` flag records whether the
        search was exhaustive; truncated evidence must not be treated as proof
        that no conflicting channel exists.
        """
        trace = TraceResult()
        targets = []
        material_targets = set()
        visited = {file_node}
        queue = deque([(file_node, 0)])
        checked = 0
        budget_exceeded = False

        while queue:
            node, depth = queue.popleft()
            if depth >= max_depth:
                # Only mark the trace incomplete when there really is more to
                # explore beyond the depth limit.
                try:
                    probe = cmds.listConnections(
                        node, plugs=True, source=False, destination=True) or []
                except Exception as exc:  # noqa: silent-fallback recorded in trace.errors
                    trace.errors.append(f"failed to probe downstream of {node}: {exc}")
                    trace.complete = False
                    continue
                if any(not self._is_skip_node(dest.split(".", 1)[0])
                       for dest in probe if "." in dest):
                    trace.depth_limited = True
                    trace.complete = False
                continue
            try:
                destinations = cmds.listConnections(
                    node, plugs=True, source=False, destination=True
                ) or []
            except Exception as exc:
                trace.errors.append(f"failed to trace downstream from {node}: {exc}")
                trace.complete = False
                self.log.warn(f"Failed to trace downstream from {node}: {exc}", source=_SOURCE)
                continue

            for dest in dict.fromkeys(destinations):
                if "." not in dest:
                    continue
                dnode, attr_path = dest.split(".", 1)
                if self._is_skip_node(dnode):
                    continue

                if self._is_material_node(dnode):
                    target_attr = attr_path.rsplit(".", 1)[-1]
                    key = (dnode, target_attr)
                    if key not in material_targets:
                        material_targets.add(key)
                        targets.append(target_attr)
                    continue

                if dnode in visited:
                    continue

                checked += 1
                if checked > self._TRACE_NODE_BUDGET:
                    budget_exceeded = True
                    break

                visited.add(dnode)
                queue.append((dnode, depth + 1))

            if budget_exceeded:
                trace.truncated = True
                trace.complete = False
                self.log.warn(
                    f"Channel trace budget exceeded for {file_node} "
                    f"({self._TRACE_NODE_BUDGET} nodes); using partial targets",
                    source=_SOURCE,
                )
                break

        trace.targets = targets
        return trace

    def match(self, file_node):
        """Match a file node to colorspace roles from its downstream material
        channel attributes. Multiple conflicting channel roles -> AMBIGUOUS.
        """
        trace = self.trace_channel_targets(file_node)
        roles = []
        for attr_name in trace.targets:
            n_attr = normalize_keyword(attr_name)
            for role, keywords in self.expanded_keywords.items():
                if n_attr in keywords:
                    if role not in roles:
                        roles.append(role)

        status, roles, reason = _result_from_roles(
            roles,
            "no material channel matched",
            f"conflicting channels resolved to multiple roles: {', '.join(roles)}",
        )
        return ChannelDriverResult(
            status=status,
            roles=roles,
            reason=reason,
            evidence_complete=trace.complete,
            truncated=trace.truncated,
            depth_limited=trace.depth_limited,
            errors=list(trace.errors),
        )
