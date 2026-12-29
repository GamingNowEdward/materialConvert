"""Five-round non-render round trips for emission and inversion paths.

Every round records node creation (including nodes created and later deleted)
and checks scene differences. Only the initial glossiness conversion may
add a reverse alongside the target material.
Shared upstream nodes, their values and their original connections are checked
unchanged after every round.
"""

from __future__ import annotations

import unittest

import support

cmds = support.cmds


class NodeRecorder:
    """Record every Maya node creation and deletion through cmds."""

    def __init__(self):
        self.created = []
        self.deleted = []
        self._original = None

    def __enter__(self):
        self._original = {
            name: getattr(cmds, name)
            for name in ("shadingNode", "createNode", "delete")
        }

        def shading_node(node_type, *args, **kwargs):
            node = self._original["shadingNode"](node_type, *args, **kwargs)
            self.created.append(("shadingNode", node_type, node))
            return node

        def create_node(node_type, *args, **kwargs):
            node = self._original["createNode"](node_type, *args, **kwargs)
            self.created.append(("createNode", node_type, node))
            return node

        def delete(*args, **kwargs):
            self.deleted.append((args, kwargs))
            return self._original["delete"](*args, **kwargs)

        cmds.shadingNode = shading_node
        cmds.createNode = create_node
        cmds.delete = delete
        return self

    def __exit__(self, exc_type, exc, tb):
        for name, original in self._original.items():
            setattr(cmds, name, original)

    def mark(self):
        return len(self.created), len(self.deleted)

    def since(self, mark):
        return self.created[mark[0]:], self.deleted[mark[1]:]


@unittest.skipIf(cmds is None, "mayapy required")
class EmissionRoundTripLive(support.MayaTestCase):

    @classmethod
    def setUpClass(cls):
        cls.loader = support.make_loader()

    def _require_plugin_material(self, node_type, plugin):
        if not support.is_plugin_loaded(plugin):
            self.skipTest("%s plugin not loaded" % plugin)
        cfg = self.loader.get_material_config(node_type)
        if cfg is None:
            self.skipTest("%s config missing" % node_type)
        return cfg

    def _connect_sg(self, mat, name):
        cfg = self.loader.get_material_config(cmds.nodeType(mat))
        sg = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name=name)
        cmds.connectAttr("%s.%s" % (mat, cfg.material_output),
                         sg + ".surfaceShader", force=True)
        return sg

    def _create_file(self, name, texture_name="C:/tex/emission_placeholder.png"):
        tex = cmds.shadingNode("file", asTexture=True, name=name)
        cmds.setAttr(tex + ".fileTextureName", texture_name, type="string")
        if cmds.attributeQuery("alphaIsLuminance", node=tex, exists=True):
            cmds.setAttr(tex + ".alphaIsLuminance", True)
        return tex

    def _values_close(self, actual, expected, message, places=5):
        def compare(left, right):
            if isinstance(left, (list, tuple)) and isinstance(right, (list, tuple)):
                self.assertEqual(len(left), len(right), message)
                for l_item, r_item in zip(left, right):
                    compare(l_item, r_item)
            elif (isinstance(left, (int, float)) and not isinstance(left, bool)
                  and isinstance(right, (int, float)) and not isinstance(right, bool)):
                self.assertAlmostEqual(float(left), float(right),
                                       places=places, msg=message)
            else:
                self.assertEqual(left, right, message)
        compare(actual, expected)

    def _node_state(self, node, attrs, out_plugs):
        values = {}
        for attr in attrs:
            plug = "%s.%s" % (node, attr)
            if cmds.objExists(plug):
                values[attr] = support.read_plug_value(plug)
        outgoing = {}
        for plug in out_plugs:
            if cmds.objExists(plug):
                outgoing[plug] = tuple(sorted(
                    cmds.listConnections(plug, source=False, destination=True,
                                         plugs=True) or []))
        return {node: {"values": values, "outgoing": outgoing}}

    def _file_state(self, node):
        return self._node_state(
            node, ("fileTextureName", "colorSpace", "alphaIsLuminance", "invert"),
            ("%s.outColor" % node, "%s.outAlpha" % node))

    def _assert_node_state(self, state, message):
        states = state if isinstance(state, (list, tuple)) else [state]
        for mapping in states:
            for node, entry in mapping.items():
                self.assertTrue(cmds.objExists(node),
                                "%s: node disappeared" % message)
                for attr, expected in entry["values"].items():
                    plug = "%s.%s" % (node, attr)
                    actual = support.read_plug_value(plug)
                    self._values_close(
                        actual, expected, "%s: %s.%s changed" % (message, node, attr))
                for plug, expected_destinations in entry["outgoing"].items():
                    current = set(cmds.listConnections(
                        plug, source=False, destination=True, plugs=True) or [])
                    self.assertTrue(
                        set(expected_destinations) <= current,
                        "%s: %s original destinations %r lost, now %r"
                        % (message, plug, expected_destinations, sorted(current)))

    def _run_round(self, converter, current, target_type, sg, recorder, reverse_gloss=False):
        mark = recorder.mark()
        before = set(cmds.ls())
        result = converter.convert(current, target_type)
        self.assertTrue(result.created, result.reason)
        self.assertTrue(result.converted, result.reason)
        self.assertEqual(result.wired, 1)
        self.assertEqual(result.total_sgs, 1)
        target = result.new_material
        created, deleted = recorder.since(mark)
        self.assertFalse(deleted, "conversion must not delete nodes: %r" % (deleted,))
        expected = [("shadingNode", target_type, target)]
        if reverse_gloss:
            node = support.upstream_plug(target + ".specularRoughness").split(".")[0]
            expected.append(("shadingNode", "reverse", node))
        self.assertEqual(created, expected)
        after = set(cmds.ls())
        new_nodes = after - before
        self.assertEqual(new_nodes, {item[2] for item in expected},
                         "scene gained unexpected nodes: %r" % (new_nodes,))
        self.assertTrue(before <= after, "existing nodes must be retained")
        self.assertEqual(support.upstream_plug(sg + ".surfaceShader"),
                         target + "." + self.loader.get_material_config(
                             target_type).material_output)
        return result

    def test_five_round_dynamic_weight_scaled_warning_compromise(self):
        """WARN compromise: dynamic weight stays live, scale cannot be applied."""
        from material_convert.core.conversion.converter import MaterialConverter

        standard = self._require_plugin_material("aiStandardSurface", "mtoa")
        pbr = self._require_plugin_material("aiOpenPBRSurface", "mtoa")
        cmds.file(new=True, force=True)
        src = support.create_material("aiStandardSurface", "dw_src")
        cmds.setAttr(src + ".emissionColor", 0.2, 0.4, 0.8)
        driver = self._create_file("dw_weight")
        cmds.connectAttr(driver + ".outAlpha", src + ".emission", force=True)
        sg = self._connect_sg(src, "dw_sg")
        driver_state = self._file_state(driver)
        original_weight_up = support.upstream_plug(src + ".emission")
        self.assertEqual(original_weight_up, driver + ".outAlpha")
        self.assertIn(src + ".emission",
                      driver_state[driver]["outgoing"][driver + ".outAlpha"])
        converter = MaterialConverter(config=self.loader)
        current = src
        current_type = "aiStandardSurface"
        previous = [src]

        with NodeRecorder() as recorder:
            for round_index in range(1, 6):
                target_type = ("aiOpenPBRSurface"
                               if current_type == "aiStandardSurface"
                               else "aiStandardSurface")
                result = self._run_round(converter, current, target_type, sg,
                                         recorder)
                current = result.new_material
                target_cfg = (pbr if target_type == "aiOpenPBRSurface"
                              else standard)
                weight_attr = target_cfg.get_maya_attr("emissionWeight")
                color_attr = target_cfg.get_maya_attr("emissionColor")
                self.assertEqual(
                    support.upstream_plug("%s.%s" % (current, weight_attr)),
                    driver + ".outAlpha")
                support.assert_plug_equal(
                    self, support.read_plug_value("%s.%s" % (current, color_attr)),
                    (0.2, 0.4, 0.8), "static emission color round %d" % round_index)
                scale_text = "x1000" if target_type == "aiOpenPBRSurface" else "x0.001"
                self.assertTrue(
                    any("emissionWeight" in issue and "emission scale" in issue
                        and scale_text in issue and "not applied" in issue
                        for issue in result.issues),
                    "missing warning round %d: %r" % (round_index, result.issues))
                self._assert_node_state(
                    driver_state, "dynamic weight round %d" % round_index)
                self.assertEqual(support.upstream_plug(src + ".emission"),
                                 original_weight_up)
                support.assert_plug_equal(
                    self, support.read_plug_value(src + ".emissionColor"),
                    (0.2, 0.4, 0.8), "original source color unchanged")
                for old in previous:
                    self.assertTrue(cmds.objExists(old),
                                    "old material %s was deleted" % old)
                previous.append(current)
                current_type = target_type

    def test_five_round_double_texture_exact(self):
        """Exact conversion: both texture connections stay live with f == 1."""
        from material_convert.core.conversion.converter import MaterialConverter

        standard = self._require_plugin_material("aiStandardSurface", "mtoa")
        redshift = self._require_plugin_material("RedshiftMaterial",
                                                 "redshift4maya")
        cmds.file(new=True, force=True)
        src = support.create_material("aiStandardSurface", "dt_src")
        color_tex = self._create_file("dt_color", "C:/tex/dt_color.png")
        weight_tex = self._create_file("dt_weight", "C:/tex/dt_weight.png")
        cmds.connectAttr(color_tex + ".outColor", src + ".emissionColor",
                         force=True)
        cmds.connectAttr(weight_tex + ".outAlpha", src + ".emission", force=True)
        sg = self._connect_sg(src, "dt_sg")
        states = [self._file_state(color_tex), self._file_state(weight_tex)]
        original_color_up = support.upstream_plug(src + ".emissionColor")
        original_weight_up = support.upstream_plug(src + ".emission")
        self.assertEqual(original_color_up, color_tex + ".outColor")
        self.assertEqual(original_weight_up, weight_tex + ".outAlpha")
        converter = MaterialConverter(config=self.loader)
        current = src
        current_type = "aiStandardSurface"
        previous = [src]

        with NodeRecorder() as recorder:
            for round_index in range(1, 6):
                target_type = ("RedshiftMaterial"
                               if current_type == "aiStandardSurface"
                               else "aiStandardSurface")
                result = self._run_round(converter, current, target_type, sg,
                                         recorder)
                current = result.new_material
                target_cfg = (redshift if target_type == "RedshiftMaterial"
                              else standard)
                color_attr = target_cfg.get_maya_attr("emissionColor")
                weight_attr = target_cfg.get_maya_attr("emissionWeight")
                self.assertEqual(
                    support.upstream_plug("%s.%s" % (current, color_attr)),
                    color_tex + ".outColor")
                self.assertEqual(
                    support.upstream_plug("%s.%s" % (current, weight_attr)),
                    weight_tex + ".outAlpha")
                self.assertFalse(
                    any("emission" in issue.lower()
                        and ("not folded" in issue or "not applied" in issue
                             or "lost" in issue)
                        for issue in result.issues),
                    "exact conversion warned round %d: %r"
                    % (round_index, result.issues))
                for state in states:
                    self._assert_node_state(
                        state, "double texture round %d" % round_index)
                self.assertEqual(support.upstream_plug(src + ".emissionColor"),
                                 original_color_up)
                self.assertEqual(support.upstream_plug(src + ".emission"),
                                 original_weight_up)
                for old in previous:
                    self.assertTrue(cmds.objExists(old))
                previous.append(current)
                current_type = target_type

    def test_five_round_vray_fold_scaled_connected_exact(self):
        """Exact folded round trip: texture color stays connected across D."""
        from material_convert.core.conversion.converter import MaterialConverter

        vray = self._require_plugin_material("VRayMtl", "vrayformaya")
        pbr = self._require_plugin_material("aiOpenPBRSurface", "mtoa")
        cmds.file(new=True, force=True)
        src = support.create_material("VRayMtl", "vf_src")
        tex = self._create_file("vf_texture", "C:/tex/vf_emission.png")
        cmds.connectAttr(tex + ".outColor", src + ".illumColor", force=True)
        sg = self._connect_sg(src, "vf_sg")
        tex_state = self._file_state(tex)
        original_up = support.upstream_plug(src + ".illumColor")
        self.assertEqual(original_up, tex + ".outColor")
        converter = MaterialConverter(config=self.loader)
        current = src
        current_type = "VRayMtl"
        previous = [src]

        with NodeRecorder() as recorder:
            for round_index in range(1, 6):
                target_type = ("aiOpenPBRSurface"
                               if current_type == "VRayMtl"
                               else "VRayMtl")
                result = self._run_round(converter, current, target_type, sg,
                                         recorder)
                current = result.new_material
                if target_type == "aiOpenPBRSurface":
                    self.assertEqual(
                        support.upstream_plug(current + ".emissionColor"),
                        tex + ".outColor")
                    self.assertAlmostEqual(
                        cmds.getAttr(current + ".emissionLuminance"),
                        1000.0, places=3)
                else:
                    self.assertEqual(
                        support.upstream_plug(current + ".illumColor"),
                        tex + ".outColor")
                    # f = 1000 * (1/1000) leaves an exact unit effective weight.
                    self.assertFalse(
                        any("not applied" in issue or "not folded" in issue
                            for issue in result.issues), result.issues)
                self.assertFalse(
                    any("emission" in issue.lower()
                        and ("not applied" in issue or "lost" in issue)
                        for issue in result.issues), result.issues)
                self._assert_node_state(
                    tex_state, "V-Ray fold round %d" % round_index)
                self.assertEqual(support.upstream_plug(src + ".illumColor"),
                                 original_up)
                for old in previous:
                    self.assertTrue(cmds.objExists(old))
                previous.append(current)
                current_type = target_type

    def test_five_round_vray_fold_static_effective_emission_exact(self):
        """Exact folded constants: compare effective emission every round."""
        from material_convert.core.conversion.converter import MaterialConverter

        vray = self._require_plugin_material("VRayMtl", "vrayformaya")
        standard = self._require_plugin_material("aiStandardSurface", "mtoa")
        cmds.file(new=True, force=True)
        src = support.create_material("aiStandardSurface", "vfstatic_src")
        initial_color = (0.4, 0.6, 0.8)
        initial_weight = 0.5
        initial_effective = tuple(channel * initial_weight
                                  for channel in initial_color)
        cmds.setAttr(src + ".emissionColor", *initial_color)
        cmds.setAttr(src + ".emission", initial_weight)
        sg = self._connect_sg(src, "vfstatic_sg")
        converter = MaterialConverter(config=self.loader)
        current = src
        current_type = "aiStandardSurface"
        previous = [src]

        with NodeRecorder() as recorder:
            for round_index in range(1, 6):
                target_type = ("VRayMtl"
                               if current_type == "aiStandardSurface"
                               else "aiStandardSurface")
                result = self._run_round(converter, current, target_type, sg,
                                         recorder)
                current = result.new_material
                if target_type == "VRayMtl":
                    effective = support.read_plug_value(current + ".illumColor")
                else:
                    color = support.read_plug_value(current + ".emissionColor")
                    weight = cmds.getAttr(current + ".emission")
                    effective = tuple(channel * weight for channel in color)
                self._values_close(
                    effective, initial_effective,
                    "effective emission round %d" % round_index, places=4)
                self.assertFalse(
                    any("emission" in issue.lower()
                        and ("not applied" in issue or "not folded" in issue
                             or "lost" in issue)
                        for issue in result.issues), result.issues)
                for old in previous:
                    self.assertTrue(cmds.objExists(old))
                previous.append(current)
                current_type = target_type

    def test_five_round_glossiness_inversion_once(self):
        """Returning to roughness mode must not accumulate reverse nodes."""
        from material_convert.core.conversion.converter import MaterialConverter

        vray = self._require_plugin_material("VRayMtl", "vrayformaya")
        standard = self._require_plugin_material("aiStandardSurface", "mtoa")
        cmds.file(new=True, force=True)
        src = support.create_material("VRayMtl", "gi_src")
        cmds.setAttr(src + ".useRoughness", 0)
        md = cmds.shadingNode("multiplyDivide", asUtility=True, name="gi_upstream")
        cmds.setAttr(md + ".input1", 0.2, 0.2, 0.2)
        cmds.setAttr(md + ".input2", 1.0, 1.0, 1.0)
        cmds.connectAttr(md + ".outputX", src + ".reflectionGlossiness",
                         force=True)
        sg = self._connect_sg(src, "gi_sg")
        md_state = self._node_state(
            md, ("input1", "input2", "operation", "useInput2"),
            ("%s.outputX" % md,))
        original_up = support.upstream_plug(src + ".reflectionGlossiness")
        self.assertEqual(original_up, md + ".outputX")
        converter = MaterialConverter(config=self.loader)
        current = src
        current_type = "VRayMtl"
        previous = [src]
        rev = None

        with NodeRecorder() as recorder:
            for round_index in range(1, 6):
                target_type = ("aiStandardSurface"
                               if current_type == "VRayMtl"
                               else "VRayMtl")
                result = self._run_round(converter, current, target_type, sg,
                                         recorder, reverse_gloss=round_index == 1)
                current = result.new_material
                if target_type == "VRayMtl":
                    self.assertTrue(cmds.getAttr(current + ".useRoughness"))
                plug = current + (".specularRoughness" if target_type == "aiStandardSurface"
                                  else ".reflectionGlossiness")
                if rev is None:
                    rev = support.upstream_plug(plug).split(".")[0]
                self.assertEqual(support.upstream_plug(plug), rev + ".outputX")
                self.assertEqual(support.upstream_plug(rev + ".inputX"), original_up)
                self.assertAlmostEqual(cmds.getAttr(plug), 0.8, places=4)
                self._assert_node_state(
                    md_state, "glossiness inversion round %d" % round_index)
                self.assertEqual(support.upstream_plug(src + ".reflectionGlossiness"),
                                 original_up)
                self.assertEqual(cmds.getAttr(src + ".useRoughness"), 0)
                self.assertEqual(cmds.ls(type="reverse"), [rev])
                for old in previous:
                    self.assertTrue(cmds.objExists(old))
                previous.append(current)
                current_type = target_type
        self.assertEqual(vray.node_type, "VRayMtl")
        self.assertEqual(standard.node_type, "aiStandardSurface")


if __name__ == "__main__":
    unittest.main()
