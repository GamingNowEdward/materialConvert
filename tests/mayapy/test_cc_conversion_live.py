"""Live colour-correction chain conversion.

Builds source CC chains (direct, serial, shared and through intermediate
nodes), converts them and asserts the new target renderer's CC replaces the
old one in place: every signal destination follows the new CC, the old CC is
kept with its input disconnected, no intermediate nodes are cloned, and the
target uses the same final plug.  Same-renderer conversion leaves the chain
unchanged.
"""

from __future__ import annotations

import unittest

import support

cmds = support.cmds
from material_convert.core.conversion.converter import MaterialConverter


@unittest.skipIf(cmds is None, "mayapy required")
class CCConversionLive(support.MayaTestCase):

    @classmethod
    def setUpClass(cls):
        cls.loader = support.make_loader()
        cls.configs = support.available_material_configs(cls.loader)

    def _pairs(self):
        for src in self.configs:
            if not self.loader.get_cc_target_config(src.renderer).node_type:
                continue
            for tgt in self.configs:
                if tgt.node_type != src.node_type:
                    yield src, tgt

    def _setup(self, src, tgt, common_attr, name):
        from material_convert.core.conversion.converter import MaterialConverter

        cmds.file(new=True, force=True)
        cc_cfg = self.loader.get_cc_target_config(src.renderer)
        attr = src.get_maya_attr(common_attr)
        mat = support.create_material(src.node_type, name + "_src")
        tex = cmds.shadingNode("file", asTexture=True, name=name + "_tex")
        cc = cmds.shadingNode(cc_cfg.node_type, asUtility=True, name=name + "_cc")
        cmds.connectAttr(tex + ".outColor", "%s.%s" % (cc, cc_cfg.input), force=True)
        cmds.connectAttr("%s.%s" % (cc, cc_cfg.output), "%s.%s" % (mat, attr), force=True)
        result = MaterialConverter(config=self.loader).convert(mat, tgt.node_type)
        return mat, cc, result

    def test_cc_chain_converted_in_place_and_old_input_disconnected(self):
        checked = 0
        for src, tgt in self._pairs():
            with self.subTest(src=src.node_type, tgt=tgt.node_type):
                mat, cc, result = self._setup(src, tgt, "baseColor", "ccBasic")
                self.assertTrue(result.converted, result.reason)
                target = result.new_material
                tgt_attr = tgt.get_maya_attr("baseColor")
                src_cfg = self.loader.get_cc_target_config(src.renderer)
                tgt_cc_cfg = self.loader.get_cc_target_config(tgt.renderer)
                src_attr = src.get_maya_attr("baseColor")
                upstream = support.upstream_plug("%s.%s" % (target, tgt_attr))
                self.assertIsNotNone(upstream, "target baseColor not connected")
                src_up = support.upstream_plug("%s.%s" % (mat, src_attr))

                if src.renderer == tgt.renderer:
                    # same renderer reuses the existing CC chain unchanged
                    self.assertEqual(cmds.nodeType(upstream.split(".")[0]),
                                     tgt_cc_cfg.node_type)
                    self.assertEqual(upstream, "%s.%s" % (cc, src_cfg.output))
                    self.assertEqual(src_up, "%s.%s" % (cc, src_cfg.output))
                    self.assertEqual(
                        support.upstream_plug("%s.%s" % (cc, src_cfg.input)),
                        "ccBasic_tex.outColor")
                    self.assertEqual(
                        cmds.ls(type=src_cfg.node_type) or [], [cc])
                else:
                    tgt_cc = upstream.split(".")[0]
                    self.assertEqual(cmds.nodeType(tgt_cc), tgt_cc_cfg.node_type)
                    self.assertNotEqual(tgt_cc, cc)
                    expected = "%s.%s" % (tgt_cc, tgt_cc_cfg.output)
                    self.assertEqual(upstream, expected)
                    # all signal destinations, including the source material,
                    # follow the new CC
                    self.assertEqual(src_up, expected)
                    # connected inputs move to the new CC; old CC input is kept
                    # disconnected and the old node remains in the scene
                    self.assertEqual(
                        support.upstream_plug("%s.%s" % (tgt_cc, tgt_cc_cfg.input)),
                        "ccBasic_tex.outColor")
                    self.assertIsNone(
                        support.upstream_plug("%s.%s" % (cc, src_cfg.input)))
                    self.assertTrue(cmds.objExists(cc))
                checked += 1
        self.assertGreater(checked, 0)

    def test_shared_source_cc_reused_for_two_channels(self):
        # Only cross-renderer pairs convert (and cache) CC nodes.
        checked = 0
        for src, tgt in self._pairs():
            if src.renderer == tgt.renderer:
                continue
            with self.subTest(src=src.node_type, tgt=tgt.node_type):
                cmds.file(new=True, force=True)
                cc_cfg = self.loader.get_cc_target_config(src.renderer)
                mat = support.create_material(src.node_type, "ccReuse_src")
                tex = cmds.shadingNode("file", asTexture=True, name="ccReuse_tex")
                cc = cmds.shadingNode(cc_cfg.node_type, asUtility=True, name="ccReuse_cc")
                cmds.connectAttr(tex + ".outColor", "%s.%s" % (cc, cc_cfg.input), force=True)
                channels = ("baseColor", "subsurfaceColor")
                for common in channels:
                    attr = src.get_maya_attr(common)
                    self.assertTrue(attr, "%s has no %s mapping" % (src.node_type, common))
                    cmds.connectAttr("%s.%s" % (cc, cc_cfg.output), "%s.%s" % (mat, attr), force=True)

                from material_convert.core.conversion.converter import MaterialConverter
                result = MaterialConverter(config=self.loader).convert(mat, tgt.node_type)
                self.assertTrue(result.converted, result.reason)
                target = result.new_material
                tgt_cc_type = self.loader.get_cc_target_config(tgt.renderer).node_type

                created = cmds.ls(type=tgt_cc_type) or []
                self.assertEqual(len(created), 1,
                                 "shared source CC should convert once, got %r" % created)
                for common in channels:
                    tgt_channel = tgt.get_maya_attr(common)
                    self.assertTrue(tgt_channel, "%s has no %s mapping" % (tgt.node_type, common))
                    up = support.upstream_plug("%s.%s" % (target, tgt_channel))
                    self.assertEqual(up.split(".")[0], created[0])
                    src_up = support.upstream_plug(
                        "%s.%s" % (mat, src.get_maya_attr(common)))
                    self.assertEqual(src_up, up)
                self.assertIsNone(
                    support.upstream_plug("%s.%s" % (cc, cc_cfg.input)))
                self.assertTrue(cmds.objExists(cc))
                checked += 1
        self.assertGreater(checked, 0)

    def test_shared_external_sink_follows_new_cc(self):
        checked = 0
        for src, tgt in self._pairs():
            if src.renderer == tgt.renderer:
                continue
            with self.subTest(src=src.node_type, tgt=tgt.node_type):
                cmds.file(new=True, force=True)
                cc_cfg = self.loader.get_cc_target_config(src.renderer)
                tgt_cc_cfg = self.loader.get_cc_target_config(tgt.renderer)
                mat = support.create_material(src.node_type, "ccSink_src")
                tex = cmds.shadingNode("file", asTexture=True, name="ccSink_tex")
                cc = cmds.shadingNode(cc_cfg.node_type, asUtility=True, name="ccSink_cc")
                sink = cmds.shadingNode("layeredTexture", asTexture=True, name="ccSink_lyr")
                cmds.connectAttr(tex + ".outColor", "%s.%s" % (cc, cc_cfg.input), force=True)
                cmds.connectAttr("%s.%s" % (cc, cc_cfg.output), sink + ".inputs[0].color", force=True)
                attr = src.get_maya_attr("baseColor")
                cmds.connectAttr("%s.%s" % (cc, cc_cfg.output), "%s.%s" % (mat, attr), force=True)

                from material_convert.core.conversion.converter import MaterialConverter
                result = MaterialConverter(config=self.loader).convert(mat, tgt.node_type)
                self.assertTrue(result.converted, result.reason)

                tgt_up = support.upstream_plug(
                    "%s.%s" % (result.new_material, tgt.get_maya_attr("baseColor")))
                self.assertIsNotNone(tgt_up, "target baseColor not connected")
                self.assertEqual(cmds.nodeType(tgt_up.split(".")[0]),
                                 tgt_cc_cfg.node_type)
                tgt_cc = tgt_up.split(".")[0]
                # source material and the shared external sink all follow the
                # new target CC
                self.assertEqual(
                    support.upstream_plug("%s.%s" % (mat, attr)), tgt_up)
                self.assertEqual(
                    support.upstream_plug(sink + ".inputs[0].color"), tgt_up)
                self.assertEqual(
                    support.upstream_plug("%s.%s" % (tgt_cc, tgt_cc_cfg.input)),
                    tex + ".outColor")
                self.assertTrue(cmds.objExists(cc))
                self.assertIsNone(
                    support.upstream_plug("%s.%s" % (cc, cc_cfg.input)))
                checked += 1
        self.assertGreater(checked, 0)

    def _cc_has_out_alpha(self, renderer):
        """Whether the renderer's CC node exposes ``outAlpha`` (float output)."""
        cc_cfg = self.loader.get_cc_target_config(renderer)
        if not cc_cfg or not cc_cfg.node_type:
            return False
        node = cmds.shadingNode(cc_cfg.node_type, asUtility=True)
        try:
            return cmds.attributeQuery("outAlpha", node=node, exists=True)
        finally:
            cmds.delete(node)

    def test_cc_out_alpha_drives_scalar_channel(self):
        """A CC driving a float channel must connect through outAlpha."""
        checked = 0
        for src, tgt in self._pairs():
            if src.renderer == tgt.renderer:
                continue
            # The scenario only exists when both CC nodes expose a float output.
            if not self._cc_has_out_alpha(src.renderer):
                continue
            if not self._cc_has_out_alpha(tgt.renderer):
                continue
            src_attr = src.get_maya_attr("metallic")
            tgt_attr = tgt.get_maya_attr("metallic")
            if not src_attr or not tgt_attr:
                continue
            with self.subTest(src=src.node_type, tgt=tgt.node_type):
                cmds.file(new=True, force=True)
                cc_cfg = self.loader.get_cc_target_config(src.renderer)
                mat = support.create_material(src.node_type, "ccAlpha_src")
                tex = cmds.shadingNode("file", asTexture=True, name="ccAlpha_tex")
                cc = cmds.shadingNode(cc_cfg.node_type, asUtility=True, name="ccAlpha_cc")
                cmds.connectAttr(tex + ".outColor", "%s.%s" % (cc, cc_cfg.input), force=True)
                # outColor (float3) cannot drive a float attribute: outAlpha is
                # the only viable slot, exactly as in the reported bug.
                cmds.connectAttr("%s.outAlpha" % cc, "%s.%s" % (mat, src_attr), force=True)

                from material_convert.core.conversion.converter import MaterialConverter
                result = MaterialConverter(config=self.loader).convert(mat, tgt.node_type)
                self.assertTrue(result.converted, result.reason)

                up = support.upstream_plug("%s.%s" % (result.new_material, tgt_attr))
                self.assertIsNotNone(up, "target metallic not connected")
                self.assertTrue(up.endswith(".outAlpha"),
                                "scalar channel must be driven by outAlpha, got %r" % up)
                self.assertEqual(
                    support.upstream_plug("%s.%s" % (mat, src_attr)), up)
                self.assertTrue(cmds.objExists(cc))
                self.assertIsNone(
                    support.upstream_plug("%s.%s" % (cc, cc_cfg.input)))
                checked += 1
        self.assertGreater(checked, 0)

    # ------------------------------------------------------------------ #
    # Shared intermediate node between the source CC and the material
    # ------------------------------------------------------------------ #

    def _layer_snapshot(self, node):
        """Topology + non-default parameters of a layeredTexture."""
        inputs = {}
        for index in range(2):
            color = "%s.inputs[%d].color" % (node, index)
            upstream = support.upstream_plug(color)
            # Driven values are evaluated by the renderer, not stored constants.
            inputs[index] = (
                upstream,
                None if upstream else tuple(round(v, 5) for v in cmds.getAttr(color)[0]),
                cmds.getAttr("%s.inputs[%d].blendMode" % (node, index)),
            )
        return {
            "inputs": inputs,
            "out": support.upstream_plug("%s.outColor" % node),
        }

    def test_shared_layered_chain_replaced_in_place(self):
        """One intermediate node stays in place while its CC input is replaced."""
        checked = 0
        for src, tgt in self._pairs():
            if src.renderer == tgt.renderer:
                continue
            with self.subTest(src=src.node_type, tgt=tgt.node_type):
                cmds.file(new=True, force=True)
                cc_cfg = self.loader.get_cc_target_config(src.renderer)
                tgt_cc_cfg = self.loader.get_cc_target_config(tgt.renderer)
                mat = support.create_material(src.node_type, "ccLyr_src")
                tex = cmds.shadingNode("file", asTexture=True, name="ccLyr_tex")
                cc = cmds.shadingNode(cc_cfg.node_type, asUtility=True, name="ccLyr_cc")
                lyr = cmds.shadingNode("layeredTexture", asTexture=True, name="ccLyr_lyr")
                cmds.setAttr(lyr + ".inputs[0].color", 0.25, 0.5, 0.75, type="double3")
                cmds.setAttr(lyr + ".inputs[1].color", 0.1, 0.2, 0.3, type="double3")
                cmds.setAttr(lyr + ".inputs[1].blendMode", 4)
                cmds.connectAttr(tex + ".outColor", "%s.%s" % (cc, cc_cfg.input), force=True)
                cmds.connectAttr("%s.%s" % (cc, cc_cfg.output), lyr + ".inputs[0].color", force=True)
                attr = src.get_maya_attr("baseColor")
                cmds.connectAttr("%s.outColor" % lyr, "%s.%s" % (mat, attr), force=True)
                before = self._layer_snapshot(lyr)

                from material_convert.core.conversion.converter import MaterialConverter
                result = MaterialConverter(config=self.loader).convert(mat, tgt.node_type)
                self.assertTrue(result.converted, result.reason)
                self.assertFalse(
                    any("multi-hop" in issue for issue in result.issues),
                    "in-place CC chain must not report multi-hop: %r" % (result.issues,))

                created = cmds.ls(type=tgt_cc_cfg.node_type) or []
                self.assertEqual(len(created), 1, created)
                tgt_cc = created[0]

                # 1. the intermediate node and source material stay in place;
                # its CC input is redirected to the new target CC
                self.assertEqual(support.upstream_plug("%s.%s" % (mat, attr)),
                                 "%s.outColor" % lyr)
                self.assertEqual(
                    support.upstream_plug("%s.%s" % (
                        result.new_material, tgt.get_maya_attr("baseColor"))),
                    "%s.outColor" % lyr)
                expected = {
                    "inputs": dict(before["inputs"]),
                    "out": before["out"],
                }
                upstream0, color0, blend0 = before["inputs"][0]
                expected["inputs"][0] = (
                    "%s.%s" % (tgt_cc, tgt_cc_cfg.output), color0, blend0)
                self.assertEqual(self._layer_snapshot(lyr), expected)

                # 2. no intermediate copy is created; old CC kept disconnected
                self.assertEqual(set(cmds.ls(type="layeredTexture") or []), {lyr})
                self.assertTrue(cmds.objExists(cc))
                self.assertIsNone(
                    support.upstream_plug("%s.%s" % (cc, cc_cfg.input)))
                self.assertEqual(
                    support.upstream_plug("%s.%s" % (tgt_cc, tgt_cc_cfg.input)),
                    tex + ".outColor")
                checked += 1
        self.assertGreater(checked, 0)

    def test_mixed_direct_and_indirect_cc_follow_new_cc(self):
        """Mixed direct and indirect use of one CC follows one new target CC."""
        checked = 0
        for src, tgt in self._pairs():
            if src.renderer == tgt.renderer:
                continue
            with self.subTest(src=src.node_type, tgt=tgt.node_type):
                cmds.file(new=True, force=True)
                cc_cfg = self.loader.get_cc_target_config(src.renderer)
                tgt_cc_cfg = self.loader.get_cc_target_config(tgt.renderer)
                mat = support.create_material(src.node_type, "ccMix_src")
                tex = cmds.shadingNode("file", asTexture=True, name="ccMix_tex")
                cc = cmds.shadingNode(cc_cfg.node_type, asUtility=True, name="ccMix_cc")
                lyr = cmds.shadingNode("layeredTexture", asTexture=True, name="ccMix_lyr")
                cmds.setAttr(lyr + ".inputs[0].color", 0.25, 0.5, 0.75, type="double3")
                cmds.setAttr(lyr + ".inputs[1].color", 0.1, 0.2, 0.3, type="double3")
                cmds.setAttr(lyr + ".inputs[1].blendMode", 4)
                cmds.connectAttr(tex + ".outColor", "%s.%s" % (cc, cc_cfg.input), force=True)
                cmds.connectAttr("%s.%s" % (cc, cc_cfg.output), lyr + ".inputs[0].color", force=True)
                direct_attr = src.get_maya_attr("baseColor")
                indirect_attr = src.get_maya_attr("subsurfaceColor")
                target_direct_attr = tgt.get_maya_attr("baseColor")
                target_indirect_attr = tgt.get_maya_attr("subsurfaceColor")
                self.assertTrue(direct_attr and indirect_attr, src.node_type)
                self.assertTrue(target_direct_attr and target_indirect_attr,
                                tgt.node_type)
                cmds.connectAttr("%s.%s" % (cc, cc_cfg.output),
                                 "%s.%s" % (mat, direct_attr), force=True)
                cmds.connectAttr("%s.outColor" % lyr,
                                 "%s.%s" % (mat, indirect_attr), force=True)
                before = self._layer_snapshot(lyr)

                from material_convert.core.conversion.converter import MaterialConverter
                result = MaterialConverter(config=self.loader).convert(mat, tgt.node_type)
                self.assertTrue(result.converted, result.reason)
                self.assertFalse(
                    any("multi-hop" in issue for issue in result.issues),
                    "in-place CC chain must not report multi-hop: %r" % (result.issues,))

                created = cmds.ls(type=tgt_cc_cfg.node_type) or []
                self.assertEqual(len(created), 1, created)
                tgt_cc = created[0]
                tgt_out = "%s.%s" % (tgt_cc, tgt_cc_cfg.output)
                # Source direct path, intermediate node and target direct path
                # all follow the new CC; indirect paths keep the final plug.
                self.assertEqual(
                    support.upstream_plug("%s.%s" % (mat, direct_attr)), tgt_out)
                self.assertEqual(
                    support.upstream_plug("%s.%s" % (mat, indirect_attr)),
                    "%s.outColor" % lyr)
                self.assertEqual(
                    support.upstream_plug(
                        "%s.%s" % (result.new_material, target_direct_attr)),
                    tgt_out)
                self.assertEqual(
                    support.upstream_plug(
                        "%s.%s" % (result.new_material, target_indirect_attr)),
                    "%s.outColor" % lyr)
                expected = {
                    "inputs": dict(before["inputs"]),
                    "out": before["out"],
                }
                upstream0, color0, blend0 = before["inputs"][0]
                expected["inputs"][0] = (tgt_out, color0, blend0)
                self.assertEqual(self._layer_snapshot(lyr), expected)
                self.assertEqual(set(cmds.ls(type="layeredTexture") or []), {lyr})
                self.assertTrue(cmds.objExists(cc))
                self.assertIsNone(
                    support.upstream_plug("%s.%s" % (cc, cc_cfg.input)))
                self.assertEqual(
                    support.upstream_plug("%s.%s" % (tgt_cc, tgt_cc_cfg.input)),
                    tex + ".outColor")
                checked += 1
        self.assertGreater(checked, 0)

    def test_multi_hop_chain_replaced_in_place(self):
        """A two-level intermediate chain keeps its final plug and replaces CC."""
        checked = 0
        for src, tgt in self._pairs():
            if src.renderer == tgt.renderer:
                continue
            with self.subTest(src=src.node_type, tgt=tgt.node_type):
                cmds.file(new=True, force=True)
                cc_cfg = self.loader.get_cc_target_config(src.renderer)
                tgt_cc_cfg = self.loader.get_cc_target_config(tgt.renderer)
                mat = support.create_material(src.node_type, "ccHop_src")
                tex = cmds.shadingNode("file", asTexture=True, name="ccHop_tex")
                cc = cmds.shadingNode(cc_cfg.node_type, asUtility=True, name="ccHop_cc")
                mid1 = cmds.shadingNode("layeredTexture", asTexture=True, name="ccHop_lyr")
                mid2 = cmds.shadingNode("multiplyDivide", asUtility=True, name="ccHop_md")
                cmds.connectAttr(tex + ".outColor", "%s.%s" % (cc, cc_cfg.input), force=True)
                cmds.connectAttr("%s.%s" % (cc, cc_cfg.output), mid1 + ".inputs[0].color", force=True)
                cmds.connectAttr(mid1 + ".outColor", mid2 + ".input1", force=True)
                attr = src.get_maya_attr("baseColor")
                cmds.connectAttr(mid2 + ".output", "%s.%s" % (mat, attr), force=True)
                src_before = support.upstream_plug("%s.%s" % (mat, attr))

                from material_convert.core.conversion.converter import MaterialConverter
                result = MaterialConverter(config=self.loader).convert(mat, tgt.node_type)
                self.assertTrue(result.converted, result.reason)
                self.assertFalse(
                    any("multi-hop" in issue for issue in result.issues),
                    "in-place CC chain must not report multi-hop: %r" % (result.issues,))

                created = cmds.ls(type=tgt_cc_cfg.node_type) or []
                self.assertEqual(len(created), 1, created)
                tgt_cc = created[0]
                expected_cc_out = "%s.%s" % (tgt_cc, tgt_cc_cfg.output)
                # Both source and target still read the same final plug.
                self.assertEqual(support.upstream_plug("%s.%s" % (mat, attr)), src_before)
                self.assertEqual(
                    support.upstream_plug(
                        "%s.%s" % (result.new_material,
                                   tgt.get_maya_attr("baseColor"))),
                    src_before)
                self.assertEqual(support.upstream_plug(mid1 + ".inputs[0].color"),
                                 expected_cc_out)
                self.assertEqual(support.upstream_plug(mid2 + ".input1"),
                                 mid1 + ".outColor")
                self.assertTrue(cmds.objExists(cc))
                self.assertIsNone(
                    support.upstream_plug("%s.%s" % (cc, cc_cfg.input)))
                self.assertEqual(
                    support.upstream_plug("%s.%s" % (tgt_cc, tgt_cc_cfg.input)),
                    tex + ".outColor")
                self.assertEqual(set(cmds.ls(type="layeredTexture") or []), {mid1})
                checked += 1
        self.assertGreater(checked, 0)

    def test_serial_cc_chain_converted_in_place(self):
        checked = 0
        for src, tgt in self._pairs():
            if src.renderer == tgt.renderer:
                continue
            with self.subTest(src=src.node_type, tgt=tgt.node_type):
                cmds.file(new=True, force=True)
                src_cc_cfg = self.loader.get_cc_target_config(src.renderer)
                tgt_cc_cfg = self.loader.get_cc_target_config(tgt.renderer)
                mat = support.create_material(src.node_type, "ccSerial_src")
                tex = cmds.shadingNode("file", asTexture=True, name="ccSerial_tex")
                cc1 = cmds.shadingNode(src_cc_cfg.node_type, asUtility=True,
                                       name="ccSerial_cc1")
                cc2 = cmds.shadingNode(src_cc_cfg.node_type, asUtility=True,
                                       name="ccSerial_cc2")
                cmds.connectAttr(tex + ".outColor",
                                 "%s.%s" % (cc1, src_cc_cfg.input), force=True)
                cmds.connectAttr("%s.%s" % (cc1, src_cc_cfg.output),
                                 "%s.%s" % (cc2, src_cc_cfg.input), force=True)
                attr = src.get_maya_attr("baseColor")
                cmds.connectAttr("%s.%s" % (cc2, src_cc_cfg.output),
                                 "%s.%s" % (mat, attr), force=True)

                from material_convert.core.conversion.converter import MaterialConverter
                results = MaterialConverter(config=self.loader).convert_all(
                    [mat], tgt.node_type)
                self.assertEqual(len(results), 1)
                result = results[0]
                self.assertTrue(result.converted, result.reason)

                target_ccs = cmds.ls(type=tgt_cc_cfg.node_type) or []
                self.assertEqual(len(target_ccs), 2, target_ccs)
                src_up = support.upstream_plug("%s.%s" % (mat, attr))
                new_down = src_up.split(".")[0]
                new_up = support.upstream_plug(
                    "%s.%s" % (new_down, tgt_cc_cfg.input)).split(".")[0]
                self.assertIn(new_down, target_ccs)
                self.assertIn(new_up, target_ccs)
                self.assertNotEqual(new_down, new_up)
                # source and target materials use the same final plug
                self.assertEqual(
                    support.upstream_plug(
                        "%s.%s" % (result.new_material,
                                   tgt.get_maya_attr("baseColor"))),
                    "%s.%s" % (new_down, tgt_cc_cfg.output))
                # converted serial chain: tex -> new_up -> new_down
                self.assertEqual(
                    support.upstream_plug("%s.%s" % (new_up, tgt_cc_cfg.input)),
                    tex + ".outColor")
                self.assertEqual(
                    support.upstream_plug("%s.%s" % (new_down, tgt_cc_cfg.input)),
                    "%s.%s" % (new_up, tgt_cc_cfg.output))
                # old serial CC nodes retained with their inputs disconnected
                for old_cc in (cc1, cc2):
                    self.assertTrue(cmds.objExists(old_cc))
                    self.assertIsNone(
                        support.upstream_plug(
                            "%s.%s" % (old_cc, src_cc_cfg.input)))

                # one undo reverts the batch CC replacement of the serial chain
                cmds.undo()
                self.assertEqual(cmds.ls(type=tgt_cc_cfg.node_type) or [], [])
                self.assertFalse(cmds.objExists(result.new_material))
                self.assertEqual(
                    support.upstream_plug("%s.%s" % (mat, attr)),
                    "%s.%s" % (cc2, src_cc_cfg.output))
                self.assertEqual(
                    support.upstream_plug("%s.%s" % (cc2, src_cc_cfg.input)),
                    "%s.%s" % (cc1, src_cc_cfg.output))
                self.assertEqual(
                    support.upstream_plug("%s.%s" % (cc1, src_cc_cfg.input)),
                    tex + ".outColor")
                checked += 1
        self.assertGreater(checked, 0)

    def test_shared_cc_batch_conversion_and_undo(self):
        checked = 0
        for src, tgt in self._pairs():
            if src.renderer == tgt.renderer:
                continue
            with self.subTest(src=src.node_type, tgt=tgt.node_type):
                cmds.file(new=True, force=True)
                src_cc_cfg = self.loader.get_cc_target_config(src.renderer)
                tgt_cc_cfg = self.loader.get_cc_target_config(tgt.renderer)
                tex = cmds.shadingNode("file", asTexture=True, name="ccBatch_tex")
                cc = cmds.shadingNode(src_cc_cfg.node_type, asUtility=True,
                                      name="ccBatch_cc")
                cmds.connectAttr(tex + ".outColor",
                                 "%s.%s" % (cc, src_cc_cfg.input), force=True)
                attr = src.get_maya_attr("baseColor")
                mats = [support.create_material(src.node_type,
                                                "ccBatch_src%d" % index)
                        for index in (1, 2)]
                for mat in mats:
                    cmds.connectAttr("%s.%s" % (cc, src_cc_cfg.output),
                                     "%s.%s" % (mat, attr), force=True)
                sink = cmds.shadingNode("layeredTexture", asTexture=True,
                                        name="ccBatch_sink")
                cmds.connectAttr("%s.%s" % (cc, src_cc_cfg.output),
                                 sink + ".inputs[0].color", force=True)
                old_out = "%s.%s" % (cc, src_cc_cfg.output)
                old_input = "%s.%s" % (cc, src_cc_cfg.input)

                from material_convert.core.conversion.converter import MaterialConverter
                results = MaterialConverter(config=self.loader).convert_all(
                    mats, tgt.node_type)
                self.assertEqual(len(results), 2)
                self.assertTrue(all(r.converted for r in results),
                                [r.reason for r in results])

                created = cmds.ls(type=tgt_cc_cfg.node_type) or []
                self.assertEqual(len(created), 1, created)
                new_cc = created[0]
                new_out = "%s.%s" % (new_cc, tgt_cc_cfg.output)
                for result in results:
                    self.assertEqual(
                        support.upstream_plug(
                            "%s.%s" % (result.new_material,
                                       tgt.get_maya_attr("baseColor"))),
                        new_out)
                for mat in mats:
                    self.assertEqual(
                        support.upstream_plug("%s.%s" % (mat, attr)), new_out)
                self.assertEqual(
                    support.upstream_plug(sink + ".inputs[0].color"), new_out)
                self.assertEqual(
                    support.upstream_plug("%s.%s" % (new_cc, tgt_cc_cfg.input)),
                    tex + ".outColor")
                self.assertTrue(cmds.objExists(cc))
                self.assertIsNone(support.upstream_plug(old_input))

                # one undo reverts the whole batch CC replacement
                cmds.undo()
                self.assertEqual(cmds.ls(type=tgt_cc_cfg.node_type) or [], [])
                for result in results:
                    self.assertFalse(cmds.objExists(result.new_material))
                for mat in mats:
                    self.assertEqual(
                        support.upstream_plug("%s.%s" % (mat, attr)), old_out)
                self.assertEqual(
                    support.upstream_plug(sink + ".inputs[0].color"), old_out)
                self.assertEqual(
                    support.upstream_plug(old_input), tex + ".outColor")
                checked += 1
        self.assertGreater(checked, 0)

    def test_serial_shared_cc_sg_failure_rolls_back_edges(self):
        checked = 0
        for src, tgt in self._pairs():
            if src.renderer == tgt.renderer:
                continue
            with self.subTest(src=src.node_type, tgt=tgt.node_type):
                cmds.file(new=True, force=True)
                src_cc_cfg = self.loader.get_cc_target_config(src.renderer)
                mat = support.create_material(src.node_type, "ccRb_src")
                tex = cmds.shadingNode("file", asTexture=True, name="ccRb_tex")
                cc0 = cmds.shadingNode(src_cc_cfg.node_type, asUtility=True,
                                       name="ccRb_cc0")
                cc = cmds.shadingNode(src_cc_cfg.node_type, asUtility=True,
                                      name="ccRb_cc")
                cmds.connectAttr(tex + ".outColor",
                                 "%s.%s" % (cc0, src_cc_cfg.input), force=True)
                cmds.connectAttr("%s.%s" % (cc0, src_cc_cfg.output),
                                 "%s.%s" % (cc, src_cc_cfg.input), force=True)
                attr = src.get_maya_attr("baseColor")
                cmds.connectAttr("%s.%s" % (cc, src_cc_cfg.output),
                                 "%s.%s" % (mat, attr), force=True)
                sink = cmds.shadingNode("layeredTexture", asTexture=True,
                                        name="ccRb_sink")
                cmds.connectAttr("%s.%s" % (cc, src_cc_cfg.output),
                                 sink + ".inputs[0].color", force=True)
                sg = cmds.sets(renderable=True, noSurfaceShader=True,
                               empty=True, name="ccRb_sg")
                src_out = "%s.%s" % (mat, src.material_output)
                src_slot = self.loader.get_renderer_slots(src.renderer)[0]
                tgt_slot = self.loader.get_renderer_slots(tgt.renderer)[0]
                cmds.connectAttr(src_out, "%s.%s" % (sg, src_slot), force=True)
                cmds.setAttr("%s.%s" % (sg, tgt_slot), lock=True)
                old_out = "%s.%s" % (cc, src_cc_cfg.output)
                old_input = "%s.%s" % (cc, src_cc_cfg.input)
                old_up_input = "%s.%s" % (cc0, src_cc_cfg.input)
                old_up_out = "%s.%s" % (cc0, src_cc_cfg.output)

                from material_convert.core.conversion.converter import MaterialConverter
                result = MaterialConverter(config=self.loader).convert(
                    mat, tgt.node_type)
                self.assertFalse(result.converted)
                self.assertEqual(result.reason, "shading engine commit failed")
                self.assertEqual(result.wired, 0)
                self.assertTrue(result.restored)
                self.assertEqual(result.rollback_failures, [])
                # every redirected edge and disconnected input is restored
                self.assertEqual(
                    support.upstream_plug("%s.%s" % (mat, attr)), old_out)
                self.assertEqual(
                    support.upstream_plug(sink + ".inputs[0].color"), old_out)
                self.assertEqual(support.upstream_plug(old_input), old_up_out)
                self.assertEqual(support.upstream_plug(old_up_input),
                                 tex + ".outColor")
                self.assertTrue(cmds.objExists(cc0))
                self.assertTrue(cmds.objExists(cc))
                self.assertEqual(
                    support.upstream_plug("%s.%s" % (sg, src_slot)), src_out)
                if src_slot != tgt_slot:
                    self.assertIsNone(
                        support.upstream_plug("%s.%s" % (sg, tgt_slot)))
                checked += 1
        self.assertGreater(checked, 0)

    # ------------------------------------------------------------------ #
    # Target mode/parameter mapping and failure injection cases
    # ------------------------------------------------------------------ #

    def _material_config(self, renderer):
        for config in self.configs:
            if config.renderer == renderer:
                return config
        self.skipTest("%s material plugin unavailable" % renderer)

    @staticmethod
    def _param_attr(cc_config, parameter, encoding=None):
        for mode in cc_config.modes:
            for mapping in mode.params:
                if mapping.parameter != parameter:
                    continue
                if encoding is None or mapping.encoding == encoding:
                    return mapping.attribute
        raise AssertionError((cc_config.node_type, parameter, encoding))

    @staticmethod
    def _set_mode(cc_config, cc_node, mode_id):
        mode = cc_config.get_mode(mode_id)
        for condition in mode.when:
            cmds.setAttr("%s.%s" % (cc_node, condition.attribute),
                         condition.value)
        return mode

    def _source_scene(self, renderer, prefix):
        from material_convert.core.conversion.converter import MaterialConverter

        src_mat_cfg = self._material_config(renderer)
        src_cc_cfg = self.loader.get_cc_target_config(renderer)
        mat = support.create_material(src_mat_cfg.node_type, prefix + "_src")
        tex = cmds.shadingNode("file", asTexture=True, name=prefix + "_tex")
        cc = cmds.shadingNode(src_cc_cfg.node_type, asUtility=True,
                              name=prefix + "_cc")
        if cmds.attributeQuery("updatedMode", node=cc, exists=True):
            cmds.setAttr("%s.updatedMode" % cc, True)
        cmds.connectAttr(tex + ".outColor",
                         "%s.%s" % (cc, src_cc_cfg.input), force=True)
        cmds.connectAttr("%s.%s" % (cc, src_cc_cfg.output),
                         "%s.%s" % (mat, src_mat_cfg.get_maya_attr("baseColor")),
                         force=True)
        sg = cmds.sets(renderable=True, noSurfaceShader=True, empty=True,
                       name=prefix + "_sg")
        src_slot = self.loader.get_renderer_slots(src_mat_cfg.renderer)[0]
        cmds.connectAttr("%s.%s" % (mat, src_mat_cfg.material_output),
                         "%s.%s" % (sg, src_slot), force=True)
        return mat, cc, sg, src_cc_cfg, src_mat_cfg

    def _constant_source_scene(self, src_mat_cfg, prefix, rgb):
        src_cc_cfg = self.loader.get_cc_target_config(src_mat_cfg.renderer)
        mat = support.create_material(src_mat_cfg.node_type, prefix + "_src")
        cc = cmds.shadingNode(src_cc_cfg.node_type, asUtility=True,
                              name=prefix + "_cc")
        if cmds.attributeQuery("updatedMode", node=cc, exists=True):
            cmds.setAttr("%s.updatedMode" % cc, True)
        cmds.setAttr("%s.%s" % (cc, src_cc_cfg.input), *rgb)
        cmds.connectAttr("%s.%s" % (cc, src_cc_cfg.output),
                         "%s.%s" % (mat, src_mat_cfg.get_maya_attr("baseColor")),
                         force=True)
        sg = cmds.sets(renderable=True, noSurfaceShader=True, empty=True,
                       name=prefix + "_sg")
        src_slot = self.loader.get_renderer_slots(src_mat_cfg.renderer)[0]
        cmds.connectAttr("%s.%s" % (mat, src_mat_cfg.material_output),
                         "%s.%s" % (sg, src_slot), force=True)
        return mat, cc, sg, src_cc_cfg, src_mat_cfg

    def test_disconnected_cc_input_constant_rgb_is_copied(self):
        checked = 0
        for src, tgt in self._pairs():
            if src.renderer == tgt.renderer:
                continue
            for rgb in ((0.0, 0.0, 0.0), (0.25, 0.5, 0.75)):
                with self.subTest(src=src.node_type, tgt=tgt.node_type,
                                  rgb=rgb):
                    cmds.file(new=True, force=True)
                    mat, cc, _sg, src_cc_cfg, _src_mat_cfg = \
                        self._constant_source_scene(
                            src, "ccConst", rgb)
                    before = set(cmds.ls())
                    result = MaterialConverter(config=self.loader).convert(
                        mat, tgt.node_type)
                    self.assertTrue(result.converted, result.reason)
                    tgt_cc_cfg = self.loader.get_cc_target_config(tgt.renderer)
                    tgt_cc = self._assert_single_target_cc(
                        before, result, tgt_cc_cfg)

                    tgt_attr = tgt.get_maya_attr("baseColor")
                    self.assertEqual(
                        support.upstream_plug("%s.%s" % (
                            result.new_material, tgt_attr)),
                        "%s.%s" % (tgt_cc, tgt_cc_cfg.output))
                    target_input = "%s.%s" % (tgt_cc, tgt_cc_cfg.input)
                    self.assertIsNone(support.upstream_plug(target_input))
                    actual = support.read_plug_value(target_input)
                    self.assertEqual(
                        tuple(round(float(v), 5) for v in actual),
                        tuple(round(float(v), 5) for v in rgb))
                    self.assertEqual(
                        support.upstream_plug("%s.%s" % (
                            mat, src.get_maya_attr("baseColor"))),
                        "%s.%s" % (tgt_cc, tgt_cc_cfg.output))
                    # old CC is kept with its disconnected constant input intact
                    self.assertTrue(cmds.objExists(cc))
                    self.assertIsNone(support.upstream_plug(
                        "%s.%s" % (cc, src_cc_cfg.input)))
                    self.assertEqual(
                        tuple(round(float(v), 5) for v in
                              support.read_plug_value(
                                  "%s.%s" % (cc, src_cc_cfg.input))),
                        tuple(round(float(v), 5) for v in rgb))
                    checked += 1
        self.assertGreater(checked, 0)

    def test_level_maps_to_target_gain_mode_and_parameters(self):
        for target_renderer, mode_id in (("arnold", "default"),
                                         ("vray", "advanced_gain")):
            tgt_mat_cfg = self._material_config(target_renderer)
            with self.subTest(target=target_renderer):
                mat, cc, sg, src_cc_cfg, src_mat_cfg = self._source_scene(
                    "redshift", "ccLevel_" + target_renderer)
                level_attr = self._param_attr(src_cc_cfg, "gain")
                cmds.setAttr("%s.%s" % (cc, level_attr), 2.0)
                result = MaterialConverter(config=self.loader).convert(
                    mat, tgt_mat_cfg.node_type)
                self.assertTrue(result.converted, result.reason)
                self.assertEqual(result.wired, 1)
                self.assertEqual(result.issues, [])

                tgt_cc_cfg = self.loader.get_cc_target_config(target_renderer)
                created = cmds.ls(type=tgt_cc_cfg.node_type) or []
                self.assertEqual(len(created), 1, created)
                tgt_cc = created[0]
                mode = tgt_cc_cfg.get_mode(mode_id)
                for condition in mode.when:
                    self.assertEqual(
                        cmds.getAttr("%s.%s" % (tgt_cc, condition.attribute)),
                        condition.value)
                if target_renderer == "arnold":
                    multiply_attr = self._param_attr(
                        tgt_cc_cfg, "gain", "identity_rgb")
                    exposure_attr = self._param_attr(
                        tgt_cc_cfg, "gain", "pow2_stops")
                    self.assertEqual(
                        tuple(round(v, 5) for v in
                              support.read_plug_value(
                                  "%s.%s" % (tgt_cc, multiply_attr))),
                        (2.0, 2.0, 2.0))
                    self.assertAlmostEqual(
                        support.read_plug_value(
                            "%s.%s" % (tgt_cc, exposure_attr)), 0.0, places=6)
                else:
                    gain_attr = self._param_attr(tgt_cc_cfg, "gain")
                    self.assertAlmostEqual(
                        support.read_plug_value(
                            "%s.%s" % (tgt_cc, gain_attr)), 2.0, places=6)

                # old CC values and input state; both materials follow new CC
                self.assertAlmostEqual(
                    support.read_plug_value("%s.%s" % (cc, level_attr)), 2.0,
                    places=6)
                self.assertTrue(cmds.objExists(cc))
                self.assertIsNone(
                    support.upstream_plug("%s.%s" % (cc, src_cc_cfg.input)))
                self.assertEqual(
                    support.upstream_plug(
                        "%s.%s" % (mat, src_mat_cfg.get_maya_attr("baseColor"))),
                    "%s.%s" % (tgt_cc, tgt_cc_cfg.output))
                self.assertEqual(
                    support.upstream_plug(
                        "%s.%s" % (result.new_material,
                                   tgt_mat_cfg.get_maya_attr("baseColor"))),
                    "%s.%s" % (tgt_cc, tgt_cc_cfg.output))
                self.assertEqual(
                    support.upstream_plug(sg + ".surfaceShader"),
                    "%s.%s" % (result.new_material,
                               tgt_mat_cfg.material_output))

    def test_unverified_source_params_reported_target_stays_neutral(self):
        tgt_mat_cfg = self._material_config("arnold")
        mat, cc, _sg, src_cc_cfg, _src_mat_cfg = self._source_scene(
            "redshift", "ccReport")
        cmds.setAttr("%s.%s" % (cc, self._param_attr(src_cc_cfg, "gain")), 2.0)
        sat_attr = self._param_attr(src_cc_cfg, "saturation")
        hue_attr = self._param_attr(src_cc_cfg, "hue")
        cmds.setAttr("%s.%s" % (cc, sat_attr), 1.5)
        cmds.setAttr("%s.%s" % (cc, hue_attr), 30.0)

        result = MaterialConverter(config=self.loader).convert(
            mat, tgt_mat_cfg.node_type)
        self.assertTrue(result.converted, result.reason)
        joined = " | ".join(result.issues)
        self.assertIn("saturation", joined)
        self.assertIn("out_of_scope", joined)
        self.assertIn("hue", joined)
        self.assertIn("not_writable", joined)

        tgt_cc_cfg = self.loader.get_cc_target_config("arnold")
        tgt_cc = cmds.ls(type=tgt_cc_cfg.node_type)[0]
        self.assertEqual(
            tuple(round(v, 5) for v in support.read_plug_value(
                "%s.%s" % (tgt_cc, self._param_attr(tgt_cc_cfg, "gain",
                                                     "identity_rgb")))),
            (2.0, 2.0, 2.0))
        self.assertAlmostEqual(
            support.read_plug_value(
                "%s.%s" % (tgt_cc, self._param_attr(tgt_cc_cfg, "saturation"))),
            1.0, places=6)
        self.assertAlmostEqual(
            support.read_plug_value(
                "%s.%s" % (tgt_cc, self._param_attr(tgt_cc_cfg, "hue"))),
            0.0, places=6)
        # Source CC values are untouched.
        self.assertAlmostEqual(
            support.read_plug_value("%s.%s" % (cc, sat_attr)), 1.5, places=6)
        self.assertAlmostEqual(
            support.read_plug_value("%s.%s" % (cc, hue_attr)), 30.0, places=5)

    def test_vray_standard_source_to_arnold_maps_verified_params(self):
        tgt_mat_cfg = self._material_config("arnold")
        mat, cc, _sg, src_cc_cfg, _ = self._source_scene("vray", "ccStd")
        self._set_mode(src_cc_cfg, cc, "standard")
        cmds.setAttr("%s.%s" % (cc, self._param_attr(src_cc_cfg, "offset")), 0.2)
        cmds.setAttr("%s.%s" % (cc, self._param_attr(src_cc_cfg, "contrast")), 1.5)
        cmds.setAttr("%s.%s" % (cc, self._param_attr(src_cc_cfg, "saturation")), 0.5)
        cmds.setAttr("%s.%s" % (cc, self._param_attr(src_cc_cfg, "hue")), 30.0)

        result = MaterialConverter(config=self.loader).convert(
            mat, tgt_mat_cfg.node_type)
        self.assertTrue(result.converted, result.reason)
        self.assertTrue(any("saturation" in issue and "algorithm_mismatch" in issue
                            for issue in result.issues), result.issues)
        tgt_cc_cfg = self.loader.get_cc_target_config("arnold")
        tgt_cc = cmds.ls(type=tgt_cc_cfg.node_type)[0]
        self.assertEqual(
            tuple(round(v, 5) for v in support.read_plug_value(
                "%s.%s" % (tgt_cc, self._param_attr(tgt_cc_cfg, "offset")))),
            (0.2, 0.2, 0.2))
        self.assertAlmostEqual(
            support.read_plug_value(
                "%s.%s" % (tgt_cc, self._param_attr(tgt_cc_cfg, "contrast"))),
            1.5, places=5)
        self.assertAlmostEqual(
            support.read_plug_value(
                "%s.%s" % (tgt_cc, self._param_attr(tgt_cc_cfg,
                                                     "contrast_pivot"))),
            0.5, places=5)
        self.assertAlmostEqual(
            support.read_plug_value(
                "%s.%s" % (tgt_cc, self._param_attr(tgt_cc_cfg, "hue"))),
            30.0 / 360.0, places=5)
        self.assertAlmostEqual(
            support.read_plug_value(
                "%s.%s" % (tgt_cc, self._param_attr(tgt_cc_cfg, "saturation"))),
            1.0, places=6)

    def test_arnold_contrast_hue_selects_vray_standard_mode(self):
        tgt_mat_cfg = self._material_config("vray")
        mat, cc, _sg, src_cc_cfg, _ = self._source_scene("arnold", "ccMode")
        cmds.setAttr("%s.%s" % (cc, self._param_attr(src_cc_cfg, "contrast")), 2.0)
        cmds.setAttr("%s.%s" % (cc, self._param_attr(src_cc_cfg,
                                                     "contrast_pivot")), 0.5)
        cmds.setAttr("%s.%s" % (cc, self._param_attr(src_cc_cfg, "hue")), 0.25)

        result = MaterialConverter(config=self.loader).convert(
            mat, tgt_mat_cfg.node_type)
        self.assertTrue(result.converted, result.reason)
        self.assertEqual(result.issues, [])
        tgt_cc_cfg = self.loader.get_cc_target_config("vray")
        tgt_cc = cmds.ls(type=tgt_cc_cfg.node_type)[0]
        for condition in tgt_cc_cfg.get_mode("standard").when:
            self.assertEqual(
                cmds.getAttr("%s.%s" % (tgt_cc, condition.attribute)),
                condition.value)
        self.assertAlmostEqual(
            support.read_plug_value(
                "%s.%s" % (tgt_cc, self._param_attr(tgt_cc_cfg, "contrast"))),
            2.0, places=5)
        self.assertAlmostEqual(
            support.read_plug_value(
                "%s.%s" % (tgt_cc, self._param_attr(tgt_cc_cfg, "hue"))),
            90.0, places=4)

    def _failure_scene(self, prefix):
        mat, cc, sg, src_cc_cfg, src_mat_cfg = self._source_scene(
            "redshift", prefix)
        level_attr = self._param_attr(src_cc_cfg, "gain")
        cmds.setAttr("%s.%s" % (cc, level_attr), 2.0)
        return mat, cc, sg, src_cc_cfg, src_mat_cfg, level_attr

    def test_mode_switch_failure_aborts_before_sg_commit(self):
        from material_convert.core.conversion.converter import MaterialConverter
        from material_convert.core.scene import node_utils

        tgt_mat_cfg = self._material_config("vray")
        tgt_cc_cfg = self.loader.get_cc_target_config("vray")
        switch_attr = tgt_cc_cfg.get_mode("advanced_gain").when[0].attribute
        mat, _cc, sg, _src_cc_cfg, src_mat_cfg, _ = self._failure_scene(
            "ccModeFail")
        original = node_utils.set_cc_raw_attr

        def failing(node, attr, value):
            if attr == switch_attr:
                raise RuntimeError("injected mode lock")
            return original(node, attr, value)

        node_utils.set_cc_raw_attr = failing
        try:
            result = MaterialConverter(config=self.loader).convert(
                mat, tgt_mat_cfg.node_type)
        finally:
            node_utils.set_cc_raw_attr = original
        self.assertFalse(result.converted)
        self.assertTrue(result.reason)
        self.assertEqual(
            support.upstream_plug(sg + ".surfaceShader"),
            "%s.%s" % (mat, src_mat_cfg.material_output))

    def test_param_write_failure_is_reported_and_sg_still_commits(self):
        from material_convert.core.conversion.converter import MaterialConverter
        from material_convert.core.scene import node_utils

        tgt_mat_cfg = self._material_config("vray")
        tgt_cc_cfg = self.loader.get_cc_target_config("vray")
        gain_attr = self._param_attr(tgt_cc_cfg, "gain")
        mat, _cc, sg, _src_cc_cfg, _src_mat_cfg, _ = self._failure_scene(
            "ccParamFail")
        original = node_utils.set_cc_raw_attr

        def failing(node, attr, value):
            if attr == gain_attr:
                raise RuntimeError("injected write lock")
            return original(node, attr, value)

        node_utils.set_cc_raw_attr = failing
        try:
            result = MaterialConverter(config=self.loader).convert(
                mat, tgt_mat_cfg.node_type)
        finally:
            node_utils.set_cc_raw_attr = original
        self.assertTrue(result.converted, result.reason)
        self.assertTrue(result.issues)
        self.assertIn("write_failed", " | ".join(result.issues))
        self.assertIn(gain_attr, " | ".join(result.issues))
        self.assertEqual(result.wired, 1)
        self.assertEqual(
            support.upstream_plug(sg + ".surfaceShader"),
            "%s.%s" % (result.new_material, tgt_mat_cfg.material_output))

    def test_node_creation_failure_aborts_before_sg_commit(self):
        from material_convert.core.conversion.converter import MaterialConverter
        from material_convert.core.scene import node_utils

        tgt_mat_cfg = self._material_config("arnold")
        mat, _cc, sg, _src_cc_cfg, src_mat_cfg, _ = self._failure_scene(
            "ccCreateFail")
        original = node_utils.create_cc_node

        def failing(*args, **kwargs):
            raise RuntimeError("injected create failure")

        node_utils.create_cc_node = failing
        try:
            result = MaterialConverter(config=self.loader).convert(
                mat, tgt_mat_cfg.node_type)
        finally:
            node_utils.create_cc_node = original
        self.assertFalse(result.converted)
        self.assertTrue(result.reason)
        self.assertEqual(
            support.upstream_plug(sg + ".surfaceShader"),
            "%s.%s" % (mat, src_mat_cfg.material_output))

    def test_target_cc_wiring_failure_aborts_before_sg_commit(self):
        from material_convert.core.conversion.converter import MaterialConverter
        from material_convert.core.scene import node_utils

        tgt_mat_cfg = self._material_config("arnold")
        base_attr = tgt_mat_cfg.get_maya_attr("baseColor")
        mat, cc, sg, src_cc_cfg, src_mat_cfg, _ = self._failure_scene(
            "ccWireFail")
        src_attr = src_mat_cfg.get_maya_attr("baseColor")
        old_out = "%s.%s" % (cc, src_cc_cfg.output)
        old_input = support.upstream_plug("%s.%s" % (cc, src_cc_cfg.input))
        target_mat_name = mat + "_" + (tgt_mat_cfg.short_name or "converted")
        original = node_utils.smart_connect

        def failing(src, dst, logger=None):
            if dst == "%s.%s" % (target_mat_name, base_attr):
                return False
            return original(src, dst, logger=logger)

        node_utils.smart_connect = failing
        try:
            result = MaterialConverter(config=self.loader).convert(
                mat, tgt_mat_cfg.node_type)
        finally:
            node_utils.smart_connect = original
        self.assertFalse(result.converted)
        self.assertTrue(result.reason)
        self.assertEqual(
            support.upstream_plug(sg + ".surfaceShader"),
            "%s.%s" % (mat, src_mat_cfg.material_output))
        self.assertTrue(result.restored)
        self.assertEqual(result.rollback_failures, [])
        self.assertEqual(
            support.upstream_plug("%s.%s" % (mat, src_attr)), old_out)
        self.assertEqual(
            support.upstream_plug("%s.%s" % (cc, src_cc_cfg.input)), old_input)

    def _assert_input_failure_aborted(self, result, log, sg, mat,
                                      src_mat_cfg, needle):
        self.assertFalse(result.converted)
        self.assertTrue(result.reason)
        messages = " | ".join(record.message for record in log.poll(0))
        self.assertIn(needle, messages)
        self.assertEqual(
            support.upstream_plug(sg + ".surfaceShader"),
            "%s.%s" % (mat, src_mat_cfg.material_output))

    def test_cc_input_query_failure_aborts_before_sg_commit(self):
        from material_convert.core.conversion.converter import MaterialConverter
        from material_convert.core.logger import Logger
        from material_convert.core.scene import node_utils

        tgt_mat_cfg = self._material_config("arnold")
        mat, cc, sg, _src_cc_cfg, src_mat_cfg = \
            self._constant_source_scene(
                self._material_config("redshift"),
                "ccInputQueryFail", (0.25, 0.5, 0.75))
        log = Logger()
        original = node_utils.get_cc_input_plug

        def failing(node, input_attr):
            if node == cc:
                raise RuntimeError("injected input query failure")
            return original(node, input_attr)

        node_utils.get_cc_input_plug = failing
        try:
            result = MaterialConverter(
                config=self.loader, logger=log).convert(
                    mat, tgt_mat_cfg.node_type)
        finally:
            node_utils.get_cc_input_plug = original
        self._assert_input_failure_aborted(
            result, log, sg, mat, src_mat_cfg,
            "injected input query failure")

    def test_cc_input_read_failure_aborts_before_sg_commit(self):
        from material_convert.core.conversion.converter import MaterialConverter
        from material_convert.core.logger import Logger
        from material_convert.core.scene import node_utils

        tgt_mat_cfg = self._material_config("arnold")
        mat, cc, sg, src_cc_cfg, src_mat_cfg = \
            self._constant_source_scene(
                self._material_config("redshift"),
                "ccInputReadFail", (0.25, 0.5, 0.75))
        log = Logger()
        original = node_utils.read_cc_raw_attr

        def failing(node, attr):
            if node == cc and attr == src_cc_cfg.input:
                raise RuntimeError("injected input read failure")
            return original(node, attr)

        node_utils.read_cc_raw_attr = failing
        try:
            result = MaterialConverter(
                config=self.loader, logger=log).convert(
                    mat, tgt_mat_cfg.node_type)
        finally:
            node_utils.read_cc_raw_attr = original
        self._assert_input_failure_aborted(
            result, log, sg, mat, src_mat_cfg,
            "injected input read failure")

    def test_cc_input_write_failure_aborts_before_sg_commit(self):
        from material_convert.core.conversion.converter import MaterialConverter
        from material_convert.core.logger import Logger
        from material_convert.core.scene import node_utils

        tgt_mat_cfg = self._material_config("arnold")
        tgt_cc_cfg = self.loader.get_cc_target_config("arnold")
        mat, _cc, sg, _src_cc_cfg, src_mat_cfg = \
            self._constant_source_scene(
                self._material_config("redshift"),
                "ccInputWriteFail", (0.25, 0.5, 0.75))
        log = Logger()
        original = node_utils.set_cc_raw_attr

        def failing(node, attr, value):
            if (attr == tgt_cc_cfg.input
                    and cmds.nodeType(node) == tgt_cc_cfg.node_type):
                raise RuntimeError("injected input write failure")
            return original(node, attr, value)

        node_utils.set_cc_raw_attr = failing
        try:
            result = MaterialConverter(
                config=self.loader, logger=log).convert(
                    mat, tgt_mat_cfg.node_type)
        finally:
            node_utils.set_cc_raw_attr = original
        self._assert_input_failure_aborted(
            result, log, sg, mat, src_mat_cfg,
            "injected input write failure")

    def test_cc_input_verify_failure_aborts_before_sg_commit(self):
        from material_convert.core.conversion.converter import MaterialConverter
        from material_convert.core.logger import Logger
        from material_convert.core.scene import node_utils

        tgt_mat_cfg = self._material_config("arnold")
        tgt_cc_cfg = self.loader.get_cc_target_config("arnold")
        mat, _cc, sg, _src_cc_cfg, src_mat_cfg = \
            self._constant_source_scene(
                self._material_config("redshift"),
                "ccInputVerifyFail", (0.25, 0.5, 0.75))
        log = Logger()
        original = node_utils.read_cc_raw_attr

        def failing(node, attr):
            value = original(node, attr)
            if (attr == tgt_cc_cfg.input
                    and cmds.nodeType(node) == tgt_cc_cfg.node_type):
                return [(9.0, 9.0, 9.0)]
            return value

        node_utils.read_cc_raw_attr = failing
        try:
            result = MaterialConverter(
                config=self.loader, logger=log).convert(
                    mat, tgt_mat_cfg.node_type)
        finally:
            node_utils.read_cc_raw_attr = original
        self._assert_input_failure_aborted(
            result, log, sg, mat, src_mat_cfg,
            "input_verify_failed")

    # ------------------------------------------------------------------ #
    # Option A: guarded Redshift updated scope, one native target CC
    # ------------------------------------------------------------------ #

    def _gamma_derived_attrs(self, cc_cfg, mode_id="advanced_gain"):
        mapping = next(
            item for item in cc_cfg.get_mode(mode_id).params
            if item.parameter == "gamma")
        return {
            derived.encoding: derived.attribute
            for derived in mapping.derived
        }

    def _assert_single_target_cc(self, before_nodes, result, tgt_cc_cfg):
        target_ccs = cmds.ls(type=tgt_cc_cfg.node_type) or []
        self.assertEqual(len(target_ccs), 1, target_ccs)
        target_cc = target_ccs[0]
        new_nodes = set(cmds.ls()) - before_nodes
        self.assertEqual(new_nodes, {result.new_material, target_cc})
        return target_cc

    def test_redshift_updated_saturation_to_arnold_live(self):
        from material_convert.core.conversion.converter import MaterialConverter

        tgt_mat_cfg = self._material_config("arnold")
        mat, cc, _sg, src_cc_cfg, src_mat_cfg = self._source_scene(
            "redshift", "ccSatAi")
        level_attr = self._param_attr(src_cc_cfg, "gain")
        sat_attr = self._param_attr(src_cc_cfg, "saturation")
        cmds.setAttr("%s.%s" % (cc, level_attr), 2.0)
        cmds.setAttr("%s.%s" % (cc, sat_attr), 0.7)
        before = set(cmds.ls())

        result = MaterialConverter(config=self.loader).convert(
            mat, tgt_mat_cfg.node_type)

        self.assertTrue(result.converted, result.reason)
        self.assertEqual(result.wired, 1)
        self.assertEqual(result.issues, [])
        tgt_cc_cfg = self.loader.get_cc_target_config("arnold")
        tgt_cc = self._assert_single_target_cc(before, result, tgt_cc_cfg)
        self.assertEqual(
            tuple(round(v, 5) for v in support.read_plug_value(
                "%s.%s" % (tgt_cc, self._param_attr(
                    tgt_cc_cfg, "gain", "identity_rgb")))),
            (2.0, 2.0, 2.0))
        self.assertAlmostEqual(
            support.read_plug_value(
                "%s.%s" % (tgt_cc, self._param_attr(
                    tgt_cc_cfg, "gain", "pow2_stops"))),
            0.0, places=6)
        self.assertAlmostEqual(
            support.read_plug_value(
                "%s.%s" % (tgt_cc, self._param_attr(tgt_cc_cfg, "saturation"))),
            0.7, places=6)
        self.assertAlmostEqual(
            support.read_plug_value(
                "%s.%s" % (tgt_cc, self._param_attr(tgt_cc_cfg, "gamma"))),
            1.0, places=6)
        self.assertAlmostEqual(
            support.read_plug_value("%s.%s" % (cc, sat_attr)), 0.7, places=6)
        self.assertTrue(cmds.objExists(cc))
        self.assertIsNone(
            support.upstream_plug("%s.%s" % (cc, src_cc_cfg.input)))
        self.assertEqual(
            support.upstream_plug(
                "%s.%s" % (mat, src_mat_cfg.get_maya_attr("baseColor"))),
            "%s.%s" % (tgt_cc, tgt_cc_cfg.output))
        self.assertEqual(
            support.upstream_plug(
                "%s.%s" % (result.new_material,
                           tgt_mat_cfg.get_maya_attr("baseColor"))),
            "%s.%s" % (tgt_cc, tgt_cc_cfg.output))

    def test_redshift_updated_gamma_measured_grid_live(self):
        from material_convert.core.conversion.converter import MaterialConverter

        for gamma in (1.5, 2.0):
            for level in (1.0, 1.25, 2.0):
                for target_renderer in ("arnold", "vray"):
                    with self.subTest(gamma=gamma, level=level,
                                      target=target_renderer):
                        cmds.file(new=True, force=True)
                        tgt_mat_cfg = self._material_config(target_renderer)
                        mat, cc, _sg, src_cc_cfg, src_mat_cfg = \
                            self._source_scene(
                                "redshift",
                                "ccGrid_%s" % target_renderer)
                        level_attr = self._param_attr(src_cc_cfg, "gain")
                        gamma_attr = self._param_attr(src_cc_cfg, "gamma")
                        cmds.setAttr("%s.%s" % (cc, level_attr), level)
                        cmds.setAttr("%s.%s" % (cc, gamma_attr), gamma)
                        before = set(cmds.ls())

                        result = MaterialConverter(
                            config=self.loader).convert(
                                mat, tgt_mat_cfg.node_type)

                        self.assertTrue(result.converted, result.reason)
                        self.assertEqual(result.issues, [])
                        tgt_cc_cfg = self.loader.get_cc_target_config(
                            target_renderer)
                        tgt_cc = self._assert_single_target_cc(
                            before, result, tgt_cc_cfg)
                        self.assertEqual(
                            support.upstream_plug(
                                "%s.%s" % (
                                    result.new_material,
                                    tgt_mat_cfg.get_maya_attr("baseColor"))),
                            "%s.%s" % (tgt_cc, tgt_cc_cfg.output))
                        self.assertEqual(
                            support.upstream_plug(
                                "%s.%s" % (
                                    mat,
                                    src_mat_cfg.get_maya_attr("baseColor"))),
                            "%s.%s" % (tgt_cc, tgt_cc_cfg.output))
                        self.assertIsNone(
                            support.upstream_plug(
                                "%s.%s" % (cc, src_cc_cfg.input)))
                        self.assertAlmostEqual(
                            support.read_plug_value(
                                "%s.%s" % (cc, level_attr)),
                            level, places=5)
                        self.assertAlmostEqual(
                            support.read_plug_value(
                                "%s.%s" % (cc, gamma_attr)),
                            gamma, places=5)
                        if target_renderer == "arnold":
                            self._assert_arnold_gamma_grid(
                                tgt_cc, tgt_cc_cfg, gamma, level)
                        else:
                            self._assert_vray_gamma_grid(
                                tgt_cc, tgt_cc_cfg, gamma, level)

    def _assert_arnold_gamma_grid(self, tgt_cc, tgt_cc_cfg, gamma, level):
        mode = tgt_cc_cfg.get_mode("default")
        for condition in mode.when:
            self.assertEqual(
                cmds.getAttr("%s.%s" % (tgt_cc, condition.attribute)),
                condition.value)
        self.assertAlmostEqual(
            support.read_plug_value(
                "%s.%s" % (tgt_cc, self._param_attr(tgt_cc_cfg, "gamma"))),
            gamma, places=5)
        if level == 1.0:
            self.assertEqual(
                tuple(round(v, 5) for v in support.read_plug_value(
                    "%s.%s" % (tgt_cc, self._param_attr(
                        tgt_cc_cfg, "gain", "identity_rgb")))),
                (1.0, 1.0, 1.0))
        else:
            self.assertEqual(
                tuple(round(v, 5) for v in support.read_plug_value(
                    "%s.%s" % (tgt_cc, self._param_attr(
                        tgt_cc_cfg, "gain", "identity_rgb")))),
                (level, level, level))
        self.assertAlmostEqual(
            support.read_plug_value(
                "%s.%s" % (tgt_cc, self._param_attr(
                    tgt_cc_cfg, "gain", "pow2_stops"))),
            0.0, places=6)
        self.assertAlmostEqual(
            support.read_plug_value(
                "%s.%s" % (tgt_cc, self._param_attr(
                    tgt_cc_cfg, "saturation"))),
            1.0, places=6)

    def _assert_vray_gamma_grid(self, tgt_cc, tgt_cc_cfg, gamma, level):
        mode = tgt_cc_cfg.get_mode("advanced_gain")
        for condition in mode.when:
            self.assertEqual(
                cmds.getAttr("%s.%s" % (tgt_cc, condition.attribute)),
                condition.value)
        derived = self._gamma_derived_attrs(tgt_cc_cfg)
        contrast_attr = self._param_attr(tgt_cc_cfg, "gamma")
        self.assertAlmostEqual(
            support.read_plug_value("%s.%s" % (tgt_cc, contrast_attr)),
            gamma, places=5)
        self.assertAlmostEqual(
            support.read_plug_value(
                "%s.%s" % (tgt_cc, derived["constant"])),
            1.0, places=6)
        self.assertAlmostEqual(
            support.read_plug_value(
                "%s.%s" % (tgt_cc, derived["power"])),
            level ** gamma, places=5)

    def test_redshift_updated_unsupported_scope_keeps_params_live(self):
        from material_convert.core.conversion.converter import MaterialConverter

        tgt_mat_cfg = self._material_config("arnold")
        mat, cc, _sg, src_cc_cfg, src_mat_cfg = self._source_scene(
            "redshift", "ccScopeAi")
        cmds.setAttr("%s.%s" % (cc, self._param_attr(src_cc_cfg, "gain")),
                     2.0)
        cmds.setAttr("%s.%s" % (
            cc, self._param_attr(src_cc_cfg, "saturation")), 1.5)
        result = MaterialConverter(config=self.loader).convert(
            mat, tgt_mat_cfg.node_type)
        self.assertTrue(result.converted, result.reason)
        joined = " | ".join(result.issues)
        self.assertIn("saturation", joined)
        self.assertIn("out_of_scope", joined)
        tgt_cc_cfg = self.loader.get_cc_target_config("arnold")
        tgt_cc = cmds.ls(type=tgt_cc_cfg.node_type)[0]
        self.assertEqual(
            tuple(round(v, 5) for v in support.read_plug_value(
                "%s.%s" % (tgt_cc, self._param_attr(
                    tgt_cc_cfg, "gain", "identity_rgb")))),
            (2.0, 2.0, 2.0))
        self.assertAlmostEqual(
            support.read_plug_value(
                "%s.%s" % (tgt_cc, self._param_attr(
                    tgt_cc_cfg, "saturation"))),
            1.0, places=6)
        self.assertEqual(
            support.upstream_plug(
                "%s.%s" % (mat, src_mat_cfg.get_maya_attr("baseColor"))),
            "%s.%s" % (tgt_cc, tgt_cc_cfg.output))
        self.assertIsNone(
            support.upstream_plug("%s.%s" % (cc, src_cc_cfg.input)))

        # Saturation to V-Ray is reported while gain is kept.
        cmds.file(new=True, force=True)
        tgt_mat_cfg = self._material_config("vray")
        mat, cc, _sg, src_cc_cfg, src_mat_cfg = self._source_scene(
            "redshift", "ccScopeVray")
        cmds.setAttr("%s.%s" % (cc, self._param_attr(src_cc_cfg, "gain")),
                     2.0)
        cmds.setAttr("%s.%s" % (
            cc, self._param_attr(src_cc_cfg, "saturation")), 0.7)
        result = MaterialConverter(config=self.loader).convert(
            mat, tgt_mat_cfg.node_type)
        self.assertTrue(result.converted, result.reason)
        joined = " | ".join(result.issues)
        self.assertIn("saturation", joined)
        tgt_cc_cfg = self.loader.get_cc_target_config("vray")
        tgt_cc = cmds.ls(type=tgt_cc_cfg.node_type)[0]
        self.assertAlmostEqual(
            support.read_plug_value(
                "%s.%s" % (tgt_cc, self._param_attr(
                    tgt_cc_cfg, "gain", "broadcast_float"))),
            2.0, places=5)
        self.assertAlmostEqual(
            support.read_plug_value(
                "%s.%s" % (tgt_cc, self._param_attr(tgt_cc_cfg, "gamma"))),
            1.0, places=5)

        # Unmeasured gamma and gamma/saturation combination warn and keep
        # representable parameters.
        cmds.file(new=True, force=True)
        tgt_mat_cfg = self._material_config("arnold")
        mat, cc, _sg, src_cc_cfg, src_mat_cfg = self._source_scene(
            "redshift", "ccScopeCombo")
        cmds.setAttr("%s.%s" % (cc, self._param_attr(src_cc_cfg, "gain")),
                     2.0)
        cmds.setAttr("%s.%s" % (cc, self._param_attr(src_cc_cfg, "gamma")),
                     1.5)
        cmds.setAttr("%s.%s" % (
            cc, self._param_attr(src_cc_cfg, "saturation")), 0.7)
        result = MaterialConverter(config=self.loader).convert(
            mat, tgt_mat_cfg.node_type)
        self.assertTrue(result.converted, result.reason)
        joined = " | ".join(result.issues)
        self.assertIn("gamma", joined)
        self.assertIn("unsupported_combination", joined)
        tgt_cc_cfg = self.loader.get_cc_target_config("arnold")
        tgt_cc = cmds.ls(type=tgt_cc_cfg.node_type)[0]
        self.assertAlmostEqual(
            support.read_plug_value(
                "%s.%s" % (tgt_cc, self._param_attr(tgt_cc_cfg, "gamma"))),
            1.0, places=6)
        self.assertAlmostEqual(
            support.read_plug_value(
                "%s.%s" % (tgt_cc, self._param_attr(
                    tgt_cc_cfg, "saturation"))),
            0.7, places=6)

        cmds.file(new=True, force=True)
        tgt_mat_cfg = self._material_config("vray")
        mat, cc, _sg, src_cc_cfg, src_mat_cfg = self._source_scene(
            "redshift", "ccScopeGammaBad")
        cmds.setAttr("%s.%s" % (cc, self._param_attr(src_cc_cfg, "gain")),
                     2.0)
        cmds.setAttr("%s.%s" % (cc, self._param_attr(src_cc_cfg, "gamma")),
                     2.2)
        result = MaterialConverter(config=self.loader).convert(
            mat, tgt_mat_cfg.node_type)
        self.assertTrue(result.converted, result.reason)
        joined = " | ".join(result.issues)
        self.assertIn("gamma", joined)
        self.assertIn("out_of_scope", joined)
        tgt_cc_cfg = self.loader.get_cc_target_config("vray")
        tgt_cc = cmds.ls(type=tgt_cc_cfg.node_type)[0]
        self.assertAlmostEqual(
            support.read_plug_value(
                "%s.%s" % (tgt_cc, self._param_attr(
                    tgt_cc_cfg, "gain", "broadcast_float"))),
            2.0, places=5)
        self.assertAlmostEqual(
            support.read_plug_value(
                "%s.%s" % (tgt_cc, self._param_attr(tgt_cc_cfg, "gamma"))),
            1.0, places=5)

    def test_redshift_updated_derived_write_failure_is_warn_live(self):
        from material_convert.core.conversion.converter import MaterialConverter
        from material_convert.core.scene import node_utils

        tgt_mat_cfg = self._material_config("vray")
        mat, cc, sg, src_cc_cfg, src_mat_cfg = self._source_scene(
            "redshift", "ccDerivedFail")
        cmds.setAttr("%s.%s" % (cc, self._param_attr(src_cc_cfg, "gain")),
                     1.25)
        cmds.setAttr("%s.%s" % (cc, self._param_attr(src_cc_cfg, "gamma")),
                     1.5)
        tgt_cc_cfg = self.loader.get_cc_target_config("vray")
        derived = self._gamma_derived_attrs(tgt_cc_cfg)
        original = node_utils.set_cc_raw_attr

        def failing(node, attr, value):
            if attr == derived["constant"]:
                raise RuntimeError("injected derived lock")
            return original(node, attr, value)

        node_utils.set_cc_raw_attr = failing
        try:
            result = MaterialConverter(config=self.loader).convert(
                mat, tgt_mat_cfg.node_type)
        finally:
            node_utils.set_cc_raw_attr = original
        self.assertTrue(result.converted, result.reason)
        self.assertEqual(result.wired, 1)
        joined = " | ".join(result.issues)
        self.assertIn("write_failed", joined)
        self.assertIn(derived["constant"], joined)
        tgt_cc = cmds.ls(type=tgt_cc_cfg.node_type)[0]
        self.assertAlmostEqual(
            support.read_plug_value(
                "%s.%s" % (tgt_cc, self._param_attr(tgt_cc_cfg, "gamma"))),
            1.5, places=5)
        self.assertAlmostEqual(
            support.read_plug_value(
                "%s.%s" % (tgt_cc, derived["power"])),
            1.25 ** 1.5, places=5)
        self.assertEqual(
            support.upstream_plug(
                "%s.%s" % (mat, src_mat_cfg.get_maya_attr("baseColor"))),
            "%s.%s" % (tgt_cc, tgt_cc_cfg.output))
        self.assertEqual(
            support.upstream_plug(sg + ".surfaceShader"),
            "%s.%s" % (result.new_material, tgt_mat_cfg.material_output))
