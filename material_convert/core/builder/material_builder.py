import maya.cmds as cmds

from .context import BuilderContext
from ..logger import get_logger
from ..scene.prerequisites import apply_prerequisites, apply_prerequisite_dict
from ..scene import node_utils

_SOURCE = "MaterialBuilder"
_STANDARD_SURFACE_SLOT = "surfaceShader"
_STANDARD_DISPLACEMENT_SLOT = "displacementShader"
_DEFAULT_METALLIC_VALUE = 0

#: Bound lazily to ``core.scene.metallic.apply_metallic`` (a test or caller may
#: substitute it through this module attribute as well).
apply_metallic = None


def _resolve_apply_metallic():
    if apply_metallic is not None:
        return apply_metallic
    from ..scene.metallic import apply_metallic as implementation
    return implementation


class MaterialBuilder:

    P2D_ATTRS = node_utils.P2D_ATTRS

    def __init__(self, ctx: BuilderContext, logger=None, config=None):
        self.ctx = ctx
        self.config = config or ctx.config
        self.log = logger or get_logger()
        self.last_build_issues = []
        self._built_connections = {}

    def _resolve_weight_attr(self, common_attr):
        if not common_attr:
            return ""
        return self.config.get_weight_attr_for_common_attr(common_attr)

    def _material_output_attr(self, mat_config):
        for field in ("material_output", "output"):
            value = getattr(mat_config, field, None)
            if isinstance(value, str) and value.strip():
                return value
        return "outColor"

    def _resolve_renderer_slots(self, renderer):
        defaults = (_STANDARD_SURFACE_SLOT, _STANDARD_DISPLACEMENT_SLOT)
        getter = getattr(self.config, "get_renderer_slots", None)
        if not callable(getter):
            return defaults
        try:
            slots = getter(renderer)
        except Exception as exc:
            self.log.warn(
                f"Failed to resolve shading engine slots for renderer "
                f"{renderer}: {exc}; using standard slots",
                source=_SOURCE,
            )
            return defaults
        if not isinstance(slots, (tuple, list)) or len(slots) != 2:
            self.log.warn(
                f"Invalid shading engine slot configuration for renderer "
                f"{renderer}: {slots!r}; using standard slots",
                source=_SOURCE,
            )
            return defaults
        surface_slot, displacement_slot = slots
        if not isinstance(surface_slot, str) or not surface_slot.strip():
            surface_slot = _STANDARD_SURFACE_SLOT
        if not isinstance(displacement_slot, str) or not displacement_slot.strip():
            displacement_slot = _STANDARD_DISPLACEMENT_SLOT
        return surface_slot, displacement_slot

    def _resolve_slot_attr(self, sg_node, slot, standard, label):
        if not slot or slot == standard:
            return standard
        try:
            exists = cmds.attributeQuery(slot, node=sg_node, exists=True)
        except Exception as exc:
            self.log.warn(
                f"Failed to query {label.lower()} slot {sg_node}.{slot}: {exc}; "
                f"falling back to {standard}",
                source=_SOURCE, nodes=(sg_node,),
            )
            return standard
        if exists:
            return slot
        self.log.warn(
            f"{label} slot {sg_node}.{slot} does not exist; falling back to {standard}",
            source=_SOURCE, nodes=(sg_node,),
        )
        return standard

    def _apply_channel_prereq(self, m_node, mat_config, common_attr):
        builder_prereqs = mat_config.get_builder_prerequisites()
        prereq = builder_prereqs.get(common_attr) if builder_prereqs else None
        if not prereq:
            return
        outcome = apply_prerequisite_dict(m_node, prereq, logger=self.log)
        if not outcome.ok:
            detail = "; ".join(outcome.failures) or "unknown cause"
            self.last_build_issues.append(
                f"{common_attr}: prerequisite failed ({detail})")
            self.log.warn(
                f"Failed to apply builder prerequisite for {common_attr} on {m_node}: {detail}",
                source=_SOURCE, nodes=(m_node,),
            )

    def build(self, node_type, base_name, input_paths, use_qss=True, use_full_chain=True,
              channel_options=None):
        """Build a material network inside a single undo chunk.

        Nested chunks (e.g. when called from BatchBuilder's own chunk) merge into
        the outer step, so a batch still undoes as one action.
        """
        try:
            cmds.undoInfo(openChunk=True)
        except Exception as exc:
            self.log.warn(f"Failed to open undo chunk: {exc}", source=_SOURCE)
        try:
            return self._build(node_type, base_name, input_paths, use_qss,
                               use_full_chain, channel_options)
        finally:
            try:
                cmds.undoInfo(closeChunk=True)
            except Exception as exc:
                self.log.warn(f"Failed to close undo chunk: {exc}", source=_SOURCE)

    def _build(self, node_type, base_name, input_paths, use_qss=True, use_full_chain=True,
               channel_options=None):
        # Reset first: any step below can raise (missing config, plugin load),
        # and a stale list would then report the previous material's issues as
        # this material's failure detail.
        self.last_build_issues = []
        self._built_connections = {}
        mat_config = self.config.get_material_config(node_type)
        if not mat_config:
            raise RuntimeError(f"Missing material config: {node_type}")
        renderer = mat_config.renderer

        self.log.info(f"Building {mat_config.uiPanel_display_name} material: {base_name}", source=_SOURCE)
        self.log.debug(
            f"Build options: use_qss={use_qss}, "
            f"use_full_chain={use_full_chain}, channels={sorted(input_paths)}",
            source=_SOURCE,
        )

        if mat_config.plugin:
            try:
                if not cmds.pluginInfo(mat_config.plugin, query=True, loaded=True):
                    self.log.info(f"Loading plugin: {mat_config.plugin}", source=_SOURCE)
                    cmds.loadPlugin(mat_config.plugin)
                    if not cmds.pluginInfo(mat_config.plugin, query=True, loaded=True):
                        raise RuntimeError(f"Plugin remains unloaded: {mat_config.plugin}")
                    self.log.info(f"Plugin loaded: {mat_config.plugin}", source=_SOURCE)
            except Exception as exc:
                self.log.error(f"Failed to load plugin {mat_config.plugin}: {exc}", source=_SOURCE)
                raise

        self.ctx._current_build_nodes = []
        m_node = self.ctx.create_node(node_type, 'material', base_name, as_type='shader')
        sg_node = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name=f"{m_node}SG")
        self.ctx._current_build_nodes.append(sg_node)
        surface_slot, displacement_slot = self._resolve_renderer_slots(renderer)
        surface_attr = self._resolve_slot_attr(
            sg_node, surface_slot, _STANDARD_SURFACE_SLOT, "Surface")
        displacement_attr = self._resolve_slot_attr(
            sg_node, displacement_slot, _STANDARD_DISPLACEMENT_SLOT, "Displacement")
        output_attr = self._material_output_attr(mat_config)
        self.ctx.connect(m_node, output_attr, sg_node, surface_attr)
        self.log.debug(
            f"Created shading engine {sg_node} "
            f"({m_node}.{output_attr} -> {sg_node}.{surface_attr})",
            source=_SOURCE, nodes=(sg_node,),
            event="sg_connection",
            details={
                "category": "sg",
                "action": "commit",
                "node": sg_node,
                "slot": surface_attr,
                "plug": f"{sg_node}.{surface_attr}",
                "material": m_node,
                "target_material": m_node,
            },
        )

        prereq_outcome = self._apply_material_prereqs(m_node, mat_config)
        if not prereq_outcome.ok:
            # A missing prerequisite invalidates the mapped attributes it gates
            # (e.g. a roughness mode switch): abort this material instead of
            # producing a network with wrong numeric semantics.
            raise RuntimeError(
                "prerequisites failed for %s: %s" % (
                    m_node,
                    "; ".join(prereq_outcome.failures) or "unknown cause",
                )
            )

        p2d = self.ctx.create_node('place2dTexture', 'p2d', base_name)

        channel_options = channel_options or {}

        def make_tex(common_attr, name_key=None, is_alpha=False, invert=False):
            f = self.ctx.create_node(
                'file', 'file', base_name, name_key or common_attr, 'texture'
            )
            path = input_paths.get(common_attr, "")
            if path:
                cmds.setAttr(f"{f}.fileTextureName", path, type="string")
                self.log.debug(f"Set {f}.fileTextureName = {path}", source=_SOURCE, nodes=(f,))
            if is_alpha:
                cmds.setAttr(f"{f}.alphaIsLuminance", 1)
            if invert and cmds.attributeQuery("invert", node=f, exists=True):
                cmds.setAttr(f"{f}.invert", 1)
                self.log.debug(
                    f"Enabled texture invert on {f}",
                    source=_SOURCE, nodes=(f,),
                    event="builder_invert",
                    details={
                        "category": "invert",
                        "action": "enable",
                        "node": f,
                        "channel": common_attr,
                    },
                )
            for src_attr, dst_attr in node_utils.P2D_CONNECTIONS:
                self.ctx.connect(p2d, src_attr, f, dst_attr, quiet=True)
            self.log.debug(
                f"Connected {len(node_utils.P2D_CONNECTIONS)} p2d attribute(s) to {f}",
                source=_SOURCE,
                nodes=(p2d, f),
            )
            return f

        built_channels = []
        built_plugs = {}
        attempted_inputs = set()

        for common_attr, name_key in (('baseColor', 'color'), ('subsurfaceColor', 'sss')):
            if common_attr in input_paths:
                attempted_inputs.add(common_attr)
            connection = self._build_color_chain(
                m_node, renderer, base_name, make_tex, mat_config,
                use_full_chain, input_paths, common_attr, name_key,
            )
            if connection:
                built_channels.append(common_attr)
                resolved = self._built_connections.get(common_attr)
                if not isinstance(resolved, str) and isinstance(connection, str):
                    resolved = connection
                if isinstance(resolved, str):
                    built_plugs[common_attr] = resolved

        metallic_model = getattr(mat_config, "metallic_model", None)
        metallic_consumed = set()
        if metallic_model:
            if "metallic" in input_paths:
                attempted_inputs.add("metallic")
            consumed, metallic_issues = self._build_metallic_model(
                m_node, base_name, mat_config, make_tex, input_paths,
                built_plugs.get("baseColor"),
            )
            metallic_consumed = consumed
            self.last_build_issues.extend(metallic_issues)
            for name in sorted(consumed):
                if name in input_paths and name not in built_channels:
                    built_channels.append(name)

        if "specularRoughness" in input_paths:
            attempted_inputs.add("specularRoughness")
        if self._build_scalar_chain(m_node, base_name, make_tex, mat_config, 'specularRoughness',
                                    'rough', input_paths, use_full_chain,
                                    channel_options.get('specularRoughness', {}).get('invert', False)):
            built_channels.append('specularRoughness')
        # Only specularRoughness takes part in the full chain.  metallic and
        # opacity are plain channel passthroughs (opacity is even a color
        # attribute on several renderers), so routing them through the ramp would
        # only insert a meaningless remap node: they are connected directly on
        # purpose, independent of the Full chain toggle.  A metallic model owns
        # the metallic wiring instead, so the direct mapping must never run too.
        if "metallic" in input_paths:
            attempted_inputs.add("metallic")
        if (not metallic_model and "metallic" not in metallic_consumed
                and self._build_scalar_chain(
                    m_node, base_name, make_tex, mat_config, 'metallic', 'metallic',
                    input_paths, False)):
            built_channels.append('metallic')
        if "opacity" in input_paths:
            attempted_inputs.add("opacity")
        if self._build_scalar_chain(m_node, base_name, make_tex, mat_config, 'opacity', 'opacity',
                                    input_paths, False):
            built_channels.append('opacity')

        for common_attr, name_key in (('emissionColor', 'emission'),
                                      ('transmissionColor', 'transmission'),
                                      ('fuzzColor', 'sheen'),
                                      ('specularColor', 'reflection')):
            if common_attr in input_paths:
                attempted_inputs.add(common_attr)
            if (common_attr not in metallic_consumed
                    and self._build_color_chain(
                        m_node, renderer, base_name, make_tex, mat_config,
                        use_full_chain, input_paths, common_attr, name_key)):
                built_channels.append(common_attr)

        if "normal_bump" in input_paths:
            attempted_inputs.add("normal_bump")
        if self._build_bump_normal(m_node, renderer, base_name, make_tex, mat_config,
                                   channel_options, input_paths):
            built_channels.append('normal_bump')

        if "displacementTexture" in input_paths:
            attempted_inputs.add("displacementTexture")
            if self._build_displacement(m_node, sg_node, base_name, make_tex, mat_config,
                                        use_full_chain, displacement_attr):
                built_channels.append('displacementTexture')

        for unknown in sorted(set(input_paths) - attempted_inputs):
            issue = f"{unknown}: unsupported builder channel"
            self.last_build_issues.append(issue)
            self.log.warn(
                f"Input channel '{unknown}' is not supported by the Builder for "
                f"{node_type}; its texture was not used",
                source=_SOURCE, nodes=(m_node,),
            )

        qss_nodes = list(self.ctx._current_build_nodes)
        if use_qss and qss_nodes:
            self._create_qss(m_node, qss_nodes)

        cmds.select(m_node)
        self.log.info(
            f"Built {len(built_channels)} channel(s): {', '.join(built_channels)}",
            source=_SOURCE, nodes=(m_node,),
            event="build_channels",
            details={
                "material": m_node,
                "channels": list(built_channels),
                "renderer": renderer,
                "target_type": node_type,
            },
        )
        return m_node

    def _create_qss(self, m_node, nodes):
        """Quick select set named after the (uniquified) material node:
        ``QS_<m_node>`` — no name conflicts, no stale sets."""
        qss_name = f"{self.ctx.get_naming()['qss_prefix']}{m_node}"
        actual = cmds.sets(nodes, name=qss_name)
        self.log.info(
            f"Created quick select set {actual} with {len(nodes)} node(s)",
            source=_SOURCE,
            nodes=tuple(nodes),
        )
        return actual

    def _apply_material_prereqs(self, m_node, mat_config):
        """Apply prerequisites and record failures for the result model.

        The caller aborts the build on failure; recording the concrete items
        first is what lets ``BuildResult.failures`` explain *what* is missing.
        """
        outcome = apply_prerequisites(m_node, mat_config, logger=self.log)
        if not outcome.ok:
            self.last_build_issues.extend(
                outcome.failures or [f"{m_node}: prerequisites failed"])
            self.log.error(
                f"Prerequisite failure(s) on {m_node}: "
                f"{'; '.join(outcome.failures) or 'unknown cause'}",
                source=_SOURCE, nodes=(m_node,),
            )
        return outcome

    def _build_metallic_model(self, m_node, base_name, mat_config, make_tex,
                              input_paths, base_connection):
        self._apply_channel_prereq(m_node, mat_config, "metallic")
        metallic_value = _DEFAULT_METALLIC_VALUE
        metallic_connection = None
        metallic_path = input_paths.get("metallic")
        if metallic_path:
            metallic_value = metallic_path
            tex = make_tex('metallic', 'metallic', is_alpha=False)
            metallic_connection = f"{tex}.outColorR"
            self.log.info(
                f"Built metallic input texture: {metallic_connection}",
                source=_SOURCE, nodes=(tex, m_node),
            )

        inputs = {
            "baseColor": {
                "value": input_paths.get("baseColor"),
                "connection": base_connection,
            },
            "metallic": {
                "value": metallic_value,
                "connection": metallic_connection,
            },
        }
        consumed, issues = _resolve_apply_metallic()(
            mat_config, m_node, inputs, self.log)
        consumed_set = set(consumed or ())
        issue_list = [str(issue) for issue in (issues or ())]
        if metallic_connection is not None and "metallic" not in consumed_set:
            issue_list.append(
                "metallic: input texture not consumed by metallic model")
            self.log.warn(
                f"Metallic model did not consume input texture "
                f"{metallic_connection} on {m_node}",
                source=_SOURCE, nodes=(m_node,),
            )
        return consumed_set, issue_list

    def _connect_color_channel(self, m_node, renderer, base_name, name_key, common_attr,
                               attr_name, tex,
                               use_full_chain, cc_config, mat_config):
        if use_full_chain and cc_config and cc_config.node_type:
            cc = self.ctx.create_node(cc_config.node_type, 'cc', base_name, name_key)
            lyr = self.ctx.build_layered_node(base_name, name_key)
            self.ctx.connect(tex, "outColor", cc, cc_config.input)
            self.ctx.connect(cc, cc_config.output, lyr, "inputs[1].color")
            self.ctx.connect(lyr, "outColor", m_node, attr_name)
            connection = f"{lyr}.outColor"
            self.log.debug(f"Built full color chain for {common_attr}: {tex} -> {cc} -> {lyr} -> {m_node}.{attr_name}", source=_SOURCE, nodes=(tex, cc, lyr, m_node))
        else:
            self.ctx.connect(tex, "outColor", m_node, attr_name)
            connection = f"{tex}.outColor"
            self.log.debug(f"Built direct color chain for {common_attr}: {tex}.outColor -> {m_node}.{attr_name}", source=_SOURCE, nodes=(tex, m_node))

        # Per-channel builder prerequisites declared in the material JSON (e.g.
        # V-Ray needs its subsurface switch enabled).  Never hardcode renderer
        # attributes in Python.
        self._apply_channel_prereq(m_node, mat_config, common_attr)

        weight_common = self._resolve_weight_attr(common_attr)
        if weight_common:
            weight_attr = mat_config.get_maya_attr(weight_common)
            if weight_attr and cmds.attributeQuery(weight_attr, node=m_node, exists=True):
                cmds.setAttr(f"{m_node}.{weight_attr}", 1)
                self.log.debug(f"Enabled {m_node}.{weight_attr} for {common_attr}", source=_SOURCE, nodes=(m_node,))
        return connection

    def _build_color_chain(self, m_node, renderer, base_name, make_tex, mat_config,
                           use_full_chain, input_paths, common_attr, name_key):
        if common_attr not in input_paths:
            return False
        attr_name = mat_config.get_maya_attr(common_attr)
        if not attr_name:
            message = f"{common_attr}: no target attribute mapping"
            self.log.skip(message, source=_SOURCE)
            self.last_build_issues.append(message)
            return False
        tex = make_tex(common_attr, name_key)
        cc_config = self.config.get_cc_target_config(renderer)
        connection = self._connect_color_channel(
            m_node, renderer, base_name, name_key, common_attr, attr_name, tex,
            use_full_chain, cc_config, mat_config,
        )
        self._built_connections[common_attr] = connection
        self.log.info(f"Built color channel {common_attr} -> {m_node}.{attr_name}", source=_SOURCE, nodes=(tex, m_node))
        return True

    def _build_scalar_chain(self, m_node, base_name, make_tex, mat_config, common_attr,
                            name_key, input_paths, use_full_chain, invert=False):
        if common_attr not in input_paths:
            return False
        attr_name = mat_config.get_maya_attr(common_attr)
        if not attr_name:
            message = f"{common_attr}: no target attribute mapping"
            self.log.skip(message, source=_SOURCE)
            self.last_build_issues.append(message)
            return False

        tex = make_tex(common_attr, name_key, is_alpha=True, invert=invert)

        if use_full_chain:
            ramp = self.ctx.create_node('ramp', 'ramp', base_name, name_key, 'texture')
            for failure in self._configure_ramp(ramp):
                self.last_build_issues.append(f"{common_attr}: ramp {failure}")
            self.ctx.connect(tex, "outAlpha", ramp, "vCoord")
            # ``smart_connect`` falls back to the ramp's float3 ``outColor`` when
            # the target attribute is not a float, keeping the chain valid for
            # any scalar mapping.
            if node_utils.smart_connect(f"{ramp}.outAlpha", f"{m_node}.{attr_name}", logger=self.log):
                self.log.debug(f"Built scalar chain for {common_attr}: {tex}.outAlpha -> {ramp} -> {m_node}.{attr_name}", source=_SOURCE, nodes=(tex, ramp, m_node))
            else:
                self.last_build_issues.append(f"{common_attr}: texture not connected")
                self.log.warn(f"Failed to connect scalar {common_attr} {ramp} -> {m_node}.{attr_name}", source=_SOURCE, nodes=(tex, ramp, m_node))
        else:
            if node_utils.smart_connect(f"{tex}.outAlpha", f"{m_node}.{attr_name}", logger=self.log):
                self.log.debug(f"Connected scalar {common_attr}: {tex}.outAlpha -> {m_node}.{attr_name}", source=_SOURCE, nodes=(tex, m_node))
            else:
                self.last_build_issues.append(f"{common_attr}: texture not connected")
                self.log.warn(f"Failed to connect scalar {common_attr} {tex}.outAlpha -> {m_node}.{attr_name}", source=_SOURCE, nodes=(tex, m_node))

        # Scalar channels also carry builder-only prerequisites in the material
        # JSON (for example a renderer mode switch gating the scalar).
        self._apply_channel_prereq(m_node, mat_config, common_attr)

        self.log.info(f"Built scalar channel {common_attr} -> {m_node}.{attr_name}", source=_SOURCE, nodes=(tex, m_node))
        return True

    def _configure_ramp(self, ramp):
        """Write the color stops a fresh ``ramp`` node needs to respond to ``vCoord``.

        Maya creates a ramp with a single color entry, so its output is constant:
        a texture driving ``vCoord`` would have no effect.  The stops come
        from ``builder_naming.json`` (``ramp_stops``) so they stay configurable.

        Returns a list of failure descriptions (empty when fully configured) so
        the caller can record them in the build result instead of reporting a
        success whose ramp output does not match the configuration.
        """
        failures = []
        stops = self.ctx.get_naming().get("ramp_stops") or []
        parsed = []
        for entry in stops:
            try:
                position, color = entry
                color = tuple(float(c) for c in color)
                if len(color) != 3:
                    raise ValueError("color must have exactly 3 components")
                parsed.append((float(position), color))
            except Exception as exc:
                failures.append(f"invalid ramp stop {entry!r} ({exc})")
                self.log.warn(f"Ignoring invalid ramp stop {entry!r}: {exc}", source=_SOURCE, nodes=(ramp,))

        if not parsed:
            parsed = [(0.0, (0.0, 0.0, 0.0)), (1.0, (1.0, 1.0, 1.0))]
            failures.append(
                "no valid 'ramp_stops' in builder_naming.json; used a black->white default")
            self.log.warn(
                "No valid 'ramp_stops' in builder_naming.json; using a black->white default",
                source=_SOURCE, nodes=(ramp,),
            )

        for index, (position, color) in enumerate(parsed):
            try:
                cmds.setAttr(f"{ramp}.colorEntryList[{index}].position", position)
                cmds.setAttr(f"{ramp}.colorEntryList[{index}].color", *color, type="double3")
            except Exception as exc:
                failures.append(f"could not write ramp stop {index} ({exc})")
                self.log.warn(f"Failed to write ramp stop {index} on {ramp}: {exc}", source=_SOURCE, nodes=(ramp,))

        if not failures:
            self.log.debug(f"Configured ramp {ramp} with {len(parsed)} color stop(s)", source=_SOURCE, nodes=(ramp,))
        return failures

    def _build_bump_normal(self, m_node, renderer, base_name, make_tex, mat_config,
                           channel_options, input_paths):
        if 'normal_bump' not in input_paths:
            return False
        bn_config = self.config.get_bump_normal_config(renderer)
        if not bn_config:
            message = f"normal_bump: no bump/normal config for renderer {renderer}"
            self.log.skip(message, source=_SOURCE)
            self.last_build_issues.append(message)
            return False

        mode = channel_options.get('normal_bump', {}).get('mode') or 'normal'
        is_normal = mode == 'normal'
        nb_key = 'nrm' if is_normal else 'bump'
        nb_kind = 'normal' if is_normal else 'bump'
        mapping = bn_config.normal if is_normal else bn_config.bump
        if not mapping:
            message = f"normal_bump: no {nb_kind} mapping for renderer {renderer}"
            self.log.skip(message, source=_SOURCE)
            self.last_build_issues.append(message)
            return False

        target_attr = mat_config.get_maya_attr('normal_bump')
        if not target_attr:
            message = "normal_bump: no target attribute mapping"
            self.log.skip(message, source=_SOURCE)
            self.last_build_issues.append(message)
            return False

        tex_nb = make_tex('normal_bump', nb_key, is_alpha=not is_normal)

        if mapping.is_material_attribute:
            if mapping.input:
                self.ctx.connect(tex_nb, mapping.file_source, m_node, mapping.input)
            if mapping.scale and mapping.default_scale is not None:
                if cmds.attributeQuery(mapping.scale, node=m_node, exists=True):
                    cmds.setAttr(f"{m_node}.{mapping.scale}", mapping.default_scale)
            mode_val = mapping.mode_value_for_space("tangent")
            if mode_val is None:
                mode_val = mapping.effective_mode_value()
            if mapping.is_normal and mode_val is not None \
                    and cmds.attributeQuery(mapping.is_normal, node=m_node, exists=True):
                cmds.setAttr(f"{m_node}.{mapping.is_normal}", mode_val)
                self.log.debug(
                    f"Set {m_node}.{mapping.is_normal} = {mode_val!r}",
                    source=_SOURCE, nodes=(m_node,),
                )
            self.log.info(
                f"Built bump/normal as material attribute: {m_node}.{mapping.input}",
                source=_SOURCE, nodes=(m_node,),
                event="bump_normal",
                details={
                    "category": "normal" if is_normal else "bump",
                    "action": "create",
                    "kind": "normal" if is_normal else "bump",
                    "node": m_node,
                    "material": m_node,
                    "channel": "normal_bump",
                    "mode": "material_attribute",
                },
            )
            return True

        bn_node = self.ctx.create_node(mapping.node_type, nb_key, base_name)
        if mapping.scale and mapping.default_scale is not None:
            cmds.setAttr(f"{bn_node}.{mapping.scale}", mapping.default_scale)
        # The Builder has no space switch; built normal maps are tangent space.
        mode_val = mapping.mode_value_for_space("tangent")
        if mode_val is None:
            mode_val = mapping.effective_mode_value()
        if mapping.is_normal and mode_val is not None:
            cmds.setAttr(f"{bn_node}.{mapping.is_normal}", mode_val)
        if mapping.input:
            self.ctx.connect(tex_nb, mapping.file_source, bn_node, mapping.input)
        if mapping.output:
            self.ctx.connect(bn_node, mapping.output, m_node, target_attr)
        self.log.info(f"Built bump/normal node {bn_node} -> {m_node}.{target_attr}", source=_SOURCE, nodes=(bn_node, m_node))
        return True

    def _build_displacement(self, m_node, sg_node, base_name, make_tex, mat_config,
                            use_full_chain,
                            displacement_slot=_STANDARD_DISPLACEMENT_SLOT):
        disp_type = mat_config.displacement_node_type
        disp_in = mat_config.displacement_texture
        if not disp_type or not disp_in:
            message = "displacementTexture: no displacement configuration"
            self.log.skip(message, source=_SOURCE)
            self.last_build_issues.append(message)
            return False

        tex_disp = make_tex('displacementTexture', 'disp', is_alpha=True)
        d_node = self.ctx.create_node(disp_type, 'disp', base_name, as_type='shader')

        if use_full_chain:
            lyr_disp = self.ctx.build_layered_node(base_name, 'disp', layers=2)
            for rgb in 'RGB':
                self.ctx.connect(tex_disp, mat_config.displacement_file_source,
                                 lyr_disp, f"inputs[1].color{rgb}")
            self.ctx.connect(lyr_disp, mat_config.displacement_lyr_src, d_node, disp_in)
            self.log.debug(f"Built full displacement chain for {m_node}", source=_SOURCE, nodes=(tex_disp, lyr_disp, d_node, m_node))
        else:
            if node_utils.smart_connect(
                    f"{tex_disp}.{mat_config.displacement_file_source}",
                    f"{d_node}.{disp_in}",
                    logger=self.log):
                self.log.debug(f"Connected displacement texture to {d_node}.{disp_in}", source=_SOURCE, nodes=(tex_disp, d_node))
            else:
                self.last_build_issues.append("displacementTexture: texture not connected")
                self.log.warn(f"Failed to connect displacement texture to {d_node}.{disp_in}", source=_SOURCE, nodes=(tex_disp, d_node))

        self.ctx.connect(d_node, mat_config.displacement_output, sg_node, displacement_slot)
        self.log.info(
            f"Built displacement: {d_node} -> {sg_node}.{displacement_slot}",
            source=_SOURCE, nodes=(d_node, sg_node),
            event="displacement",
            details={
                "category": "displacement",
                "action": "commit",
                "node": d_node,
                "sg": sg_node,
                "slot": displacement_slot,
                "material": m_node,
                "plug": f"{sg_node}.{displacement_slot}",
            },
        )
        return True
