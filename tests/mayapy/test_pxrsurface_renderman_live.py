"""Live RenderMan PxrSurface integration tests.

These tests drive real Maya 2027 nodes and the installed RenderMan for Maya
(RenderMan_for_Maya) and Arnold (mtoa) plug-ins.  They never start a render.
The suite covers both conversion directions between aiStandardSurface and
PxrSurface, the configured metallic approximation ``p = 4.2 - 1.05 * m``,
MaterialBuilder/BatchBuilder networks, colour-correction chains, custom
RenderMan shading-engine slots and transactional rollback, bump/normal maps,
displacement nodes, and alphaIsLuminance policy.  Missing renderer plug-ins
skip the class.
"""

from __future__ import annotations

import os
import unittest

import support

cmds = support.cmds


@unittest.skipIf(cmds is None, "mayapy required")
class PxrSurfaceRenderManLive(support.MayaTestCase):

    @classmethod
    def setUpClass(cls):
        cls.loader = support.make_loader()
        cls.renderman_loaded = support.is_plugin_loaded("RenderMan_for_Maya")
        cls.arnold_loaded = support.is_plugin_loaded("mtoa")
        if not cls.renderman_loaded or not cls.arnold_loaded:
            raise unittest.SkipTest(
                "RenderMan_for_Maya and mtoa plugins are both required "
                "(RenderMan=%s, Arnold=%s)"
                % (cls.renderman_loaded, cls.arnold_loaded))
        cls.pxr_cfg = cls.loader.get_material_config("PxrSurface")
        cls.ai_cfg = cls.loader.get_material_config("aiStandardSurface")
        cls.rm_slots = cls.loader.get_renderer_slots("renderman")
        cls.ai_slots = cls.loader.get_renderer_slots("arnold")
        cls.rm_cc = cls.loader.get_cc_target_config("renderman")
        cls.ai_cc = cls.loader.get_cc_target_config("arnold")

    def _require_configs(self):
        if self.pxr_cfg is None:
            self.fail("PxrSurface material config is missing while RenderMan is loaded")
        if self.ai_cfg is None:
            self.fail("aiStandardSurface material config is missing while Arnold is loaded")
        return self.pxr_cfg, self.ai_cfg

    @staticmethod
    def _connected_slot(sg, slot):
        return support.upstream_plug("%s.%s" % (sg, slot))

    @staticmethod
    def _make_sg(name):
        return cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name=name)

    def _convert(self, source, target_type):
        from material_convert.core.conversion.converter import MaterialConverter
        return MaterialConverter(config=self.loader).convert(source, target_type)

    def _build(self, node_type, name, paths, use_full_chain=True, use_qss=False,
               channel_options=None):
        from material_convert.core.builder.context import BuilderContext
        from material_convert.core.builder.material_builder import MaterialBuilder
        ctx = BuilderContext(config_loader=self.loader)
        builder = MaterialBuilder(ctx, config=self.loader)
        mat = builder.build(
            node_type, name, paths, use_qss=use_qss,
            use_full_chain=use_full_chain,
            channel_options=channel_options or {})
        return mat, builder.last_build_issues

    def _assert_values_close(self, actual, expected, message, places=4):
        got = tuple(actual) if isinstance(actual, (tuple, list)) else (actual,)
        want = tuple(expected) if isinstance(expected, (tuple, list)) else (expected,)
        self.assertEqual(len(got), len(want), message)
        for g, w in zip(got, want):
            self.assertAlmostEqual(float(g), float(w), places=places, msg=message)

    # ------------------------------------------------------------------ #
    # Config conventions and real node attributes
    # ------------------------------------------------------------------ #

    def test_pxrsurface_config_conventions_and_real_attributes(self):
        pxr, _ai = self._require_configs()
        self.assertEqual(pxr.node_type, "PxrSurface")
        self.assertEqual(pxr.renderer, "renderman")
        self.assertEqual(pxr.plugin, "RenderMan_for_Maya")
        self.assertEqual(pxr.material_output, "outColor")
        self.assertEqual(self.rm_slots, ("rman__surface", "rman__displacement"))
        self.assertEqual(self.ai_slots, ("surfaceShader", "displacementShader"))

        model = pxr.metallic_model
        self.assertEqual(model["dielectric_power"], 4.2)
        self.assertAlmostEqual(model["metal_power"], 3.15, places=6)
        self.assertAlmostEqual(
            model["dielectric_power"] - model["metal_power"], 1.05, places=6)

        mat = support.create_material("PxrSurface", "rm_convention")
        self.assertEqual(cmds.nodeType(mat), "PxrSurface")
        for common_attr, maya_attr in pxr.attr_map.items():
            if not maya_attr or common_attr in support.SPECIAL_COMMON_ATTRS:
                continue
            self.assertTrue(
                cmds.objExists("%s.%s" % (mat, maya_attr)),
                "PxrSurface lacks mapped attribute %s.%s for %s"
                % (mat, maya_attr, common_attr))
        for key in ("mode_attr", "model_attr", "energy_attr", "face", "edge", "exponent"):
            attr = model[key]
            self.assertTrue(
                cmds.objExists("%s.%s" % (mat, attr)),
                "PxrSurface lacks metallic_model attribute %s" % attr)

    # ------------------------------------------------------------------ #
    # Bidirectional Arnold <-> RenderMan attribute transfer and slots
    # ------------------------------------------------------------------ #

    def test_arnold_to_pxrsurface_transfers_attributes_and_rman_surface_slot(self):
        pxr, ai = self._require_configs()
        mat = support.create_material("aiStandardSurface", "ai_to_rm")
        sg = self._make_sg("ai_to_rmSG")
        cmds.connectAttr(mat + ".outColor", sg + ".surfaceShader", force=True)
        source_values = support.populate_material(
            mat, ai, self.loader.get_common_attrs())
        self.assertTrue(source_values, "no source attributes populated")

        result = self._convert(mat, "PxrSurface")
        self.assertTrue(result.created, result.reason)
        self.assertTrue(result.converted, result.reason)
        self.assertEqual(result.total_sgs, 1)
        self.assertEqual(result.wired, 1)
        target = result.new_material
        self.assertEqual(cmds.nodeType(target), "PxrSurface")

        # RenderMan-specific surface slot receives the new material; the old
        # Arnold material is disconnected from the standard slot and retained.
        self.assertEqual(self._connected_slot(sg, "rman__surface"), target + ".outColor")
        self.assertIsNone(self._connected_slot(sg, "surfaceShader"))
        self.assertIsNone(self._connected_slot(sg, "rman__displacement"))
        self.assertTrue(cmds.objExists(mat))

        # The configured metallic model consumes metallic/base color/weight.
        model = pxr.metallic_model
        m_value = float(source_values["metallic"][0])
        b_value = float(source_values["baseColorWeight"][0])
        base_color = tuple(source_values["baseColor"][0])
        f0 = float(model["f0"])
        consumed = {"metallic", "baseColor", "baseColorWeight"}
        checked = 0
        for common_attr, (src_value, _src_type) in source_values.items():
            if common_attr in consumed:
                continue
            tgt_attr = pxr.get_maya_attr(common_attr)
            if not tgt_attr:
                continue
            tgt_plug = "%s.%s" % (target, tgt_attr)
            if not cmds.objExists(tgt_plug):
                continue
            tgt_type = cmds.getAttr(tgt_plug, type=True)
            expected = support.expected_target_value(src_value, tgt_type)
            self._assert_values_close(
                support.read_plug_value(tgt_plug), expected,
                "%s -> %s (%s)" % (common_attr, tgt_attr, tgt_plug))
            checked += 1
        self.assertGreaterEqual(checked, 8, "too few real attributes compared")

        self.assertEqual(cmds.getAttr(target + "." + model["mode_attr"]),
                         model["mode_value"])
        self.assertEqual(cmds.getAttr(target + "." + model["model_attr"]),
                         model["model_value"])
        self.assertEqual(cmds.getAttr(target + "." + model["energy_attr"]),
                         model["energy_value"])
        self.assertAlmostEqual(
            cmds.getAttr(target + "." + model["exponent"]),
            4.2 - 1.05 * m_value, places=4)
        self.assertAlmostEqual(
            cmds.getAttr(target + "." + pxr.get_maya_attr("baseColorWeight")),
            b_value * (1.0 - m_value), places=4)
        expected_face = tuple(f0 * (1.0 - m_value) + channel * m_value
                              for channel in base_color)
        self._assert_values_close(
            support.read_plug_value(target + "." + model["face"]), expected_face,
            "metallic face color")
        self._assert_values_close(
            support.read_plug_value(target + "." + model["edge"]), (1.0, 1.0, 1.0),
            "metallic edge color")
        self._assert_values_close(
            support.read_plug_value(target + "." + pxr.get_maya_attr("baseColor")),
            base_color, "diffuse base color")

    def test_pxrsurface_to_arnold_transfers_attributes_and_restores_surface_slot(self):
        pxr, ai = self._require_configs()
        mat = support.create_material("PxrSurface", "rm_to_ai")
        sg = self._make_sg("rm_to_aiSG")
        cmds.connectAttr(mat + ".outColor", sg + ".rman__surface", force=True)

        # Configure a valid constant metallic family plus representative mapped
        # channels in the reverse direction.
        model = pxr.metallic_model
        m_value, b_value = 0.45, 0.8
        base_color = (0.62, 0.34, 0.21)
        f0 = float(model["f0"])
        face = tuple(f0 * (1.0 - m_value) + channel * m_value
                     for channel in base_color)
        cmds.setAttr(mat + "." + model["mode_attr"], model["mode_value"])
        cmds.setAttr(mat + "." + model["model_attr"], model["model_value"])
        cmds.setAttr(mat + "." + model["energy_attr"], model["energy_value"])
        cmds.setAttr(mat + "." + model["edge"], 1.0, 1.0, 1.0, type="double3")
        cmds.setAttr(mat + "." + model["face"], *face, type="double3")
        cmds.setAttr(mat + "." + model["exponent"], 4.2 - 1.05 * m_value)
        cmds.setAttr(mat + "." + pxr.get_maya_attr("baseColor"),
                     *base_color, type="double3")
        cmds.setAttr(mat + "." + pxr.get_maya_attr("baseColorWeight"),
                     b_value * (1.0 - m_value))

        source_values = {
            "roughness": (0.27, "float"),
            "specularRoughness": (0.33, "float"),
            "specularAnisotropy": (0.41, "float"),
            "ior": ((1.45, 1.45, 1.45), "float3"),
            "transmissionWeight": (0.23, "float"),
            "transmissionColor": ((0.7, 0.3, 0.2), "float3"),
            "opacity": (0.62, "float"),
            "thinWalled": (True, "bool"),
            "subsurfaceWeight": (0.31, "float"),
            "subsurfaceColor": ((0.8, 0.5, 0.4), "float3"),
            "coatRoughness": (0.37, "float"),
            "fuzzWeight": (0.22, "float"),
            "fuzzColor": ((0.5, 0.6, 0.7), "float3"),
            "emissionWeight": (0.18, "float"),
            "emissionColor": ((0.2, 0.3, 0.4), "float3"),
        }
        for common_attr, (value, value_type) in source_values.items():
            attr = pxr.get_maya_attr(common_attr)
            if not attr:
                continue
            if value_type in ("float3", "double3"):
                cmds.setAttr("%s.%s" % (mat, attr), *value, type="double3")
            elif value_type == "bool":
                cmds.setAttr("%s.%s" % (mat, attr), value)
            else:
                cmds.setAttr("%s.%s" % (mat, attr), value)

        result = self._convert(mat, "aiStandardSurface")
        self.assertTrue(result.created, result.reason)
        self.assertTrue(result.converted, result.reason)
        self.assertEqual(result.wired, 1)
        target = result.new_material
        self.assertEqual(cmds.nodeType(target), "aiStandardSurface")

        self.assertEqual(self._connected_slot(sg, "surfaceShader"), target + ".outColor")
        self.assertIsNone(self._connected_slot(sg, "rman__surface"))
        self.assertTrue(cmds.objExists(mat))

        self._assert_values_close(
            cmds.getAttr(target + "." + ai.get_maya_attr("metallic")),
            m_value, "reverse metallic inference", places=3)
        self._assert_values_close(
            cmds.getAttr(target + "." + ai.get_maya_attr("baseColorWeight")),
            b_value, "reverse baseColorWeight inference", places=3)
        self._assert_values_close(
            support.read_plug_value(target + "." + ai.get_maya_attr("baseColor")),
            base_color, "reverse baseColor", places=4)

        checked = 0
        for common_attr, (src_value, _src_type) in source_values.items():
            tgt_attr = ai.get_maya_attr(common_attr)
            if not tgt_attr:
                continue
            tgt_plug = "%s.%s" % (target, tgt_attr)
            if not cmds.objExists(tgt_plug):
                continue
            tgt_type = cmds.getAttr(tgt_plug, type=True)
            expected = support.expected_target_value(src_value, tgt_type)
            self._assert_values_close(
                support.read_plug_value(tgt_plug), expected,
                "%s -> %s (%s)" % (common_attr, tgt_attr, tgt_plug))
            checked += 1
        self.assertGreaterEqual(checked, 8, "too few reverse attributes compared")
        self.assertTrue(
            any("reverse inference matched" in issue for issue in result.issues),
            "reverse metallic approximation must be reported: %r" % (result.issues,))

    def test_metallic_model_power_constant_roundtrip(self):
        pxr, ai = self._require_configs()
        model = pxr.metallic_model
        f0 = float(model["f0"])
        base_color = (0.5, 0.25, 0.125)
        b_value = 1.0
        for m_value in (0.0, 0.5, 1.0):
            with self.subTest(metallic=m_value):
                cmds.file(new=True, force=True)
                source = support.create_material("aiStandardSurface", "metal_src")
                sg = self._make_sg("metal_sg")
                cmds.connectAttr(source + ".outColor", sg + ".surfaceShader", force=True)
                cmds.setAttr(source + "." + ai.get_maya_attr("baseColor"),
                             *base_color, type="double3")
                cmds.setAttr(source + "." + ai.get_maya_attr("baseColorWeight"),
                             b_value)
                cmds.setAttr(source + "." + ai.get_maya_attr("metallic"), m_value)

                forward = self._convert(source, "PxrSurface")
                self.assertTrue(forward.converted, forward.reason)
                target = forward.new_material
                self.assertEqual(self._connected_slot(sg, "rman__surface"),
                                 target + ".outColor")
                exponent = cmds.getAttr(target + "." + model["exponent"])
                self.assertAlmostEqual(
                    exponent, 4.2 - 1.05 * m_value, places=4)
                self.assertAlmostEqual(
                    cmds.getAttr(target + "." + pxr.get_maya_attr("baseColorWeight")),
                    b_value * (1.0 - m_value), places=4)
                expected_face = tuple(f0 * (1.0 - m_value) + channel * m_value
                                      for channel in base_color)
                self._assert_values_close(
                    support.read_plug_value(target + "." + model["face"]),
                    expected_face, "forward face", places=4)

                reverse = self._convert(target, "aiStandardSurface")
                self.assertTrue(reverse.converted, reverse.reason)
                returned = reverse.new_material
                self._assert_values_close(
                    cmds.getAttr(returned + "." + ai.get_maya_attr("metallic")),
                    m_value, "reverse metallic", places=3)
                self._assert_values_close(
                    cmds.getAttr(returned + "." + ai.get_maya_attr("baseColorWeight")),
                    b_value, "reverse baseColorWeight", places=3)
                self._assert_values_close(
                    support.read_plug_value(returned + "." + ai.get_maya_attr("baseColor")),
                    base_color, "reverse baseColor", places=4)
                self.assertEqual(self._connected_slot(sg, "surfaceShader"),
                                 returned + ".outColor")
                self.assertIsNone(self._connected_slot(sg, "rman__surface"))

    # ------------------------------------------------------------------ #
    # MaterialBuilder / BatchBuilder
    # ------------------------------------------------------------------ #

    def test_builder_pxrsurface_full_chain_channels_and_custom_slots(self):
        pxr, _ai = self._require_configs()
        color_or_scalar = (
            "baseColor", "subsurfaceColor", "specularRoughness", "opacity",
            "emissionColor", "transmissionColor", "fuzzColor", "specularColor",
        )
        paths = {
            common: "C:/tex/px_%s.png" % common
            for common in color_or_scalar if pxr.get_maya_attr(common)
        }
        bump_cfg = self.loader.get_bump_normal_config("renderman")
        if pxr.get_maya_attr("normal_bump") and bump_cfg and bump_cfg.normal:
            paths["normal_bump"] = "C:/tex/px_nrm.png"
        if pxr.displacement_node_type and pxr.displacement_texture:
            paths["displacementTexture"] = "C:/tex/px_disp.png"

        mat, issues = self._build(
            "PxrSurface", "px_full", paths, use_full_chain=True, use_qss=True)
        self.assertEqual(cmds.nodeType(mat), "PxrSurface")
        self.assertTrue(cmds.objExists("QS_" + mat), "quick select set missing")
        self.assertFalse(
            any("unsupported builder channel" in issue for issue in issues),
            "unexpected builder issue: %r" % (issues,))
        sg = mat + "SG"
        self.assertEqual(self._connected_slot(sg, "rman__surface"), mat + ".outColor")
        self.assertIsNone(self._connected_slot(sg, "surfaceShader"))
        if pxr.displacement_node_type and pxr.displacement_texture:
            self.assertIsNotNone(self._connected_slot(sg, "rman__displacement"))
            self.assertIsNone(self._connected_slot(sg, "displacementShader"))

        # Color channel full chain: direct or CC -> layered -> material.
        if "baseColor" in paths:
            attr = pxr.get_maya_attr("baseColor")
            up = support.upstream_plug("%s.%s" % (mat, attr))
            self.assertIsNotNone(up)
            if self.rm_cc and self.rm_cc.node_type:
                lyr = up.split(".")[0]
                self.assertEqual(cmds.nodeType(lyr), "layeredTexture")
                cc_up = support.upstream_plug(lyr + ".inputs[1].color")
                self.assertIsNotNone(cc_up, "CC output not connected to layered chain")
                cc_node = cc_up.split(".")[0]
                self.assertEqual(cmds.nodeType(cc_node), self.rm_cc.node_type)
                input_up = support.upstream_plug(
                    "%s.%s" % (cc_node, self.rm_cc.input))
                self.assertIsNotNone(input_up, "CC input not connected")
                self.assertEqual(cmds.nodeType(input_up.split(".")[0]), "file")
            else:
                self.assertEqual(cmds.nodeType(up.split(".")[0]), "file")

        # specularRoughness uses the ramp in full-chain mode.
        if "specularRoughness" in paths:
            rough_up = support.upstream_plug(
                "%s.%s" % (mat, pxr.get_maya_attr("specularRoughness")))
            self.assertIsNotNone(rough_up)
            ramp = rough_up.split(".")[0]
            self.assertEqual(cmds.nodeType(ramp), "ramp")
            self.assertGreaterEqual(cmds.getAttr(ramp + ".colorEntryList", size=True), 2)

        # opacity remains a direct passthrough even in full-chain mode.
        if "opacity" in paths:
            op_up = support.upstream_plug(
                "%s.%s" % (mat, pxr.get_maya_attr("opacity")))
            self.assertIsNotNone(op_up)
            self.assertEqual(cmds.nodeType(op_up.split(".")[0]), "file")

        # Normal map node type/input and scale.
        if "normal_bump" in paths:
            nb_up = support.upstream_plug(
                "%s.%s" % (mat, pxr.get_maya_attr("normal_bump")))
            self.assertIsNotNone(nb_up)
            self.assertEqual(cmds.nodeType(nb_up.split(".")[0]), "PxrNormalMap")
            mapping = bump_cfg.normal
            self.assertEqual(
                cmds.nodeType(
                    support.upstream_plug(
                        nb_up.split(".")[0] + "." + mapping.input).split(".")[0]),
                "file")
            if mapping.scale:
                self.assertAlmostEqual(
                    cmds.getAttr(nb_up.split(".")[0] + "." + mapping.scale),
                    mapping.default_scale, places=4)

        # PxrDisplace scalar chain and rman__displacement slot.
        if "displacementTexture" in paths:
            disp_up = self._connected_slot(sg, "rman__displacement")
            self.assertIsNotNone(disp_up)
            disp_node = disp_up.split(".")[0]
            self.assertEqual(cmds.nodeType(disp_node), "PxrDisplace")
            self.assertEqual(disp_up, disp_node + "." + pxr.displacement_output)
            scalar_up = support.upstream_plug(
                "%s.%s" % (disp_node, pxr.displacement_texture))
            self.assertIsNotNone(scalar_up)
            layered = scalar_up.split(".")[0]
            self.assertEqual(cmds.nodeType(layered), "layeredTexture")
            self.assertTrue(scalar_up.endswith(".outAlpha"),
                            "PxrDisplace.dispScalar must take layered outAlpha")

    def test_builder_pxrsurface_simple_chain_and_undo(self):
        pxr, _ai = self._require_configs()
        paths = {
            "baseColor": "C:/tex/pxs_base.png",
            "specularRoughness": "C:/tex/pxs_rough.png",
            "normal_bump": "C:/tex/pxs_bump.png",
            "displacementTexture": "C:/tex/pxs_disp.png",
        }
        mat, _issues = self._build(
            "PxrSurface", "px_simple", paths, use_full_chain=False,
            use_qss=True, channel_options={"normal_bump": {"mode": "bump"}})
        sg = mat + "SG"
        self.assertEqual(self._connected_slot(sg, "rman__surface"), mat + ".outColor")
        self.assertIsNotNone(self._connected_slot(sg, "rman__displacement"))
        self.assertIsNone(self._connected_slot(sg, "surfaceShader"))
        self.assertIsNone(self._connected_slot(sg, "displacementShader"))
        self.assertEqual(
            cmds.nodeType(support.upstream_plug(
                "%s.%s" % (mat, pxr.get_maya_attr("normal_bump"))).split(".")[0]),
            "PxrBump")
        self.assertEqual(
            cmds.nodeType(support.upstream_plug(
                "%s.%s" % (mat, pxr.get_maya_attr("specularRoughness"))).split(".")[0]),
            "file")
        disp_up = self._connected_slot(sg, "rman__displacement")
        self.assertIsNotNone(disp_up)
        disp_node = disp_up.split(".")[0]
        self.assertEqual(cmds.nodeType(disp_node), "PxrDisplace")
        scalar_up = support.upstream_plug(
            "%s.%s" % (disp_node, pxr.displacement_texture))
        self.assertIsNotNone(scalar_up)
        self.assertEqual(cmds.nodeType(scalar_up.split(".")[0]), "file")
        self.assertTrue(scalar_up.endswith(".outAlpha"))
        # A single build is one undo chunk.
        cmds.undo()
        self.assertFalse(cmds.objExists(mat), "single undo must remove PxrSurface build")

    def test_batch_builder_builds_pxrsurface_materials(self):
        pxr, _ai = self._require_configs()
        from material_convert.core.builder.batch_builder import BatchBuilder
        from material_convert.core.builder.context import BuilderContext
        bb = BatchBuilder(BuilderContext(config_loader=self.loader))
        materials = [
            {"name": "px_batch1", "channels": {
                "baseColor": {"path": "C:/tex/b1.png"},
                "specularRoughness": {"path": "C:/tex/r1.png"}}},
            {"name": "px_batch2", "channels": {
                "baseColor": {"path": "C:/tex/b2.png"}}},
        ]
        progress = []
        results = bb.build_all(
            materials, "PxrSurface", use_full_chain=False, use_qss=False,
            on_progress=lambda done, total, res: progress.append((done, total)))
        self.assertEqual(len(results), 2)
        self.assertEqual(progress, [(1, 2), (2, 2)])
        for mat_result in results:
            self.assertTrue(mat_result.built, mat_result.reason)
            mat = mat_result.new_material
            self.assertEqual(cmds.nodeType(mat), "PxrSurface")
            sg = mat + "SG"
            self.assertEqual(self._connected_slot(sg, "rman__surface"),
                             mat + ".outColor")
            self.assertIsNone(self._connected_slot(sg, "surfaceShader"))

    # ------------------------------------------------------------------ #
    # CC conversion paths
    # ------------------------------------------------------------------ #

    def test_masked_correction_keeps_source_network(self):
        from material_convert.core.conversion.converter import MaterialConverter

        pxr, ai = self._require_configs()
        mat = support.create_material(pxr.node_type, "maskedSource")
        cc = cmds.shadingNode("PxrColorCorrect", asUtility=True)
        cmds.setAttr(cc + ".inputMask", 0.5)
        cmds.connectAttr(cc + ".resultRGB", mat + ".diffuseColor")
        result = MaterialConverter(config=self.loader).convert(mat, ai.node_type)
        self.assertFalse(result.converted)
        self.assertIn("critical attribute", result.reason)
        self.assertEqual(support.upstream_plug(mat + ".diffuseColor"), cc + ".resultRGB")

    def test_cc_conversion_bidirectional_with_real_cc_nodes(self):
        pxr, ai = self._require_configs()
        if not (self.rm_cc and self.rm_cc.node_type):
            self.skipTest("RenderMan CC config is missing (PxrColorCorrect not configured)")
        if not (self.ai_cc and self.ai_cc.node_type):
            self.skipTest("Arnold CC config is missing")
        from material_convert.core.conversion.converter import MaterialConverter

        pairs = (
            (ai.node_type, pxr.node_type, ai, pxr, self.ai_cc, self.rm_cc),
            (pxr.node_type, ai.node_type, pxr, ai, self.rm_cc, self.ai_cc),
        )
        for src_type, tgt_type, src_cfg, tgt_cfg, src_cc_cfg, tgt_cc_cfg in pairs:
            with self.subTest(src=src_type, tgt=tgt_type):
                cmds.file(new=True, force=True)
                mat = support.create_material(src_type, "cc_src")
                sg = self._make_sg("cc_srcSG")
                src_surface = self.loader.get_renderer_slots(src_cfg.renderer)[0]
                tgt_surface = self.loader.get_renderer_slots(tgt_cfg.renderer)[0]
                cmds.connectAttr(mat + "." + src_cfg.material_output,
                                 "%s.%s" % (sg, src_surface), force=True)
                tex = cmds.shadingNode("file", asTexture=True, name="cc_tex")
                cmds.setAttr(tex + ".fileTextureName", "C:/tex/cc.png", type="string")
                cc = cmds.shadingNode(src_cc_cfg.node_type, asUtility=True, name="cc_old")
                sink = cmds.shadingNode("layeredTexture", asTexture=True, name="cc_sink")
                cmds.connectAttr(tex + ".outColor",
                                 "%s.%s" % (cc, src_cc_cfg.input), force=True)
                source_attr = src_cfg.get_maya_attr("baseColor")
                cmds.connectAttr("%s.%s" % (cc, src_cc_cfg.output),
                                 "%s.%s" % (mat, source_attr), force=True)
                # A shared external consumer must follow the in-place CC replacement.
                cmds.connectAttr("%s.%s" % (cc, src_cc_cfg.output),
                                 sink + ".inputs[0].color", force=True)
                result = MaterialConverter(config=self.loader).convert(mat, tgt_type)
                self.assertTrue(result.converted, result.reason)
                target = result.new_material
                tgt_attr = tgt_cfg.get_maya_attr("baseColor")
                up = support.upstream_plug("%s.%s" % (target, tgt_attr))
                self.assertIsNotNone(up, "target baseColor has no upstream connection")
                target_cc_node = up.split(".")[0]
                self.assertEqual(cmds.nodeType(target_cc_node), tgt_cc_cfg.node_type)
                self.assertNotEqual(target_cc_node, cc, "CC must be replaced in place")
                self.assertEqual(
                    support.upstream_plug("%s.%s" % (target_cc_node, tgt_cc_cfg.input)),
                    tex + ".outColor")
                # Old CC input is disconnected and the old node is retained.
                self.assertIsNone(support.upstream_plug("%s.%s" % (cc, src_cc_cfg.input)))
                self.assertTrue(cmds.objExists(cc))
                # Source material and shared external sink follow the new CC output.
                self.assertEqual(support.upstream_plug("%s.%s" % (mat, source_attr)), up)
                self.assertEqual(
                    support.upstream_plug(sink + ".inputs[0].color"), up)

    # ------------------------------------------------------------------ #
    # Shading engine transaction and custom slots
    # ------------------------------------------------------------------ #

    def test_sg_commit_refuses_unrelated_renderer_slot_connection(self):
        pxr, ai = self._require_configs()
        mat = support.create_material("aiStandardSurface", "conflict_src")
        sg = self._make_sg("conflict_sg")
        cmds.connectAttr(mat + ".outColor", sg + ".surfaceShader", force=True)
        other = support.create_material("PxrSurface", "other_pxr")
        cmds.connectAttr(other + ".outColor", sg + ".rman__surface", force=True)

        result = self._convert(mat, "PxrSurface")
        self.assertFalse(result.converted)
        self.assertEqual(result.wired, 0)
        self.assertTrue(result.total_sgs, 1)
        self.assertIn("refusing to overwrite unrelated", result.reason or "")
        self.assertTrue(result.sg_failures)
        self.assertEqual(self._connected_slot(sg, "rman__surface"),
                         other + ".outColor")
        self.assertEqual(self._connected_slot(sg, "surfaceShader"),
                         mat + ".outColor")
        self.assertTrue(cmds.objExists(mat))

    def test_sg_commit_rolls_back_touched_rman_slots_on_later_failure(self):
        _pxr, _ai = self._require_configs()
        target_slot = self.rm_slots[0]
        mat = support.create_material("aiStandardSurface", "rollback_src")
        sg1 = self._make_sg("rollback_sg1")
        sg2 = self._make_sg("rollback_sg2")
        for sg in (sg1, sg2):
            cmds.connectAttr(mat + ".outColor", sg + ".surfaceShader", force=True)

        original = cmds.connectAttr

        def _connect(src, dst, *args, **kwargs):
            if dst == sg2 + "." + target_slot:
                raise RuntimeError("simulated second SG slot failure")
            return original(src, dst, *args, **kwargs)

        cmds.connectAttr = _connect
        try:
            result = self._convert(mat, "PxrSurface")
        finally:
            cmds.connectAttr = original

        self.assertFalse(result.converted)
        self.assertTrue(result.restored)
        self.assertEqual(result.wired, 0)
        self.assertEqual(result.wired_before_rollback, 1)
        self.assertEqual(result.total_sgs, 2)
        self.assertTrue(result.sg_failures)
        # The first SG was rewired then restored; the second was never touched.
        for sg in (sg1, sg2):
            self.assertIsNone(self._connected_slot(sg, target_slot))
            self.assertEqual(self._connected_slot(sg, "surfaceShader"),
                             mat + ".outColor")

    def test_sg_snapshot_unreadable_aborts_before_any_rewire(self):
        _pxr, _ai = self._require_configs()
        target_slot = self.rm_slots[0]
        mat = support.create_material("aiStandardSurface", "snap_src")
        sg = self._make_sg("snap_sg")
        cmds.connectAttr(mat + ".outColor", sg + ".surfaceShader", force=True)
        target_plug = "%s.%s" % (sg, target_slot)

        original = cmds.listConnections

        def _list_connections(plug, *args, **kwargs):
            if plug == target_plug:
                raise RuntimeError("simulated snapshot read failure")
            return original(plug, *args, **kwargs)

        cmds.listConnections = _list_connections
        try:
            result = self._convert(mat, "PxrSurface")
        finally:
            cmds.listConnections = original

        self.assertFalse(result.converted)
        self.assertEqual(result.reason, "failed to snapshot shading engine wiring")
        self.assertTrue(result.sg_failures)
        self.assertEqual(result.wired, 0)
        self.assertEqual(self._connected_slot(sg, "surfaceShader"),
                         mat + ".outColor")
        self.assertIsNone(self._connected_slot(sg, target_slot))

    # ------------------------------------------------------------------ #
    # Bump / normal conversion
    # ------------------------------------------------------------------ #

    def test_bump_and_normal_convert_bidirectionally(self):
        pxr, ai = self._require_configs()
        rm_bump_cfg = self.loader.get_bump_normal_config("renderman")
        ai_bump_cfg = self.loader.get_bump_normal_config("arnold")
        if rm_bump_cfg is None or ai_bump_cfg is None:
            self.skipTest("bumpNormal config missing for Arnold/RenderMan")

        cases = (
            ("aiStandardSurface", "PxrSurface", ai, pxr, ai_bump_cfg, rm_bump_cfg),
            ("PxrSurface", "aiStandardSurface", pxr, ai, rm_bump_cfg, ai_bump_cfg),
        )
        for mode, is_normal in (("normal", True), ("bump", False)):
            for src_type, tgt_type, src_cfg, tgt_cfg, src_nb, tgt_nb in cases:
                with self.subTest(mode=mode, src=src_type, tgt=tgt_type):
                    cmds.file(new=True, force=True)
                    mat = support.build_material(
                        self.loader, src_type, "bn_%s" % mode,
                        {"normal_bump": "C:/tex/%s.png" % mode},
                        channel_options={"normal_bump": {"mode": mode}},
                        use_full_chain=False)
                    src_plug = "%s.%s" % (mat, src_cfg.get_maya_attr("normal_bump"))
                    self.assertIsNotNone(support.upstream_plug(src_plug))
                    result = self._convert(mat, tgt_type)
                    self.assertTrue(result.converted, result.reason)
                    target = result.new_material
                    tgt_plug = "%s.%s" % (target, tgt_cfg.get_maya_attr("normal_bump"))
                    up = support.upstream_plug(tgt_plug)
                    self.assertIsNotNone(up, "target normal_bump is not connected")
                    mapping = tgt_nb.normal if is_normal else tgt_nb.bump
                    self.assertEqual(cmds.nodeType(up.split(".")[0]),
                                     mapping.node_type)
                    self.assertIsNotNone(
                        support.upstream_plug(up.split(".")[0] + "." + mapping.input))
                    self.assertIsNotNone(support.upstream_plug(src_plug),
                                         "source bump/normal chain must be preserved")

    # ------------------------------------------------------------------ #
    # Displacement conversion
    # ------------------------------------------------------------------ #

    def test_arnold_native_displacement_to_pxrdisplace(self):
        pxr, ai = self._require_configs()
        mat = support.build_material(
            self.loader, "aiStandardSurface", "adisp",
            {"displacementTexture": "C:/tex/adisp.png"},
            use_full_chain=False)
        sg = mat + "SG"
        src_disp_up = self._connected_slot(sg, "displacementShader")
        self.assertIsNotNone(src_disp_up)
        src_disp_node = src_disp_up.split(".")[0]
        self.assertEqual(cmds.nodeType(src_disp_node), "displacementShader")
        cmds.setAttr(src_disp_node + "." + ai.displacement_scale, 0.42)

        result = self._convert(mat, "PxrSurface")
        self.assertTrue(result.converted, result.reason)
        target = result.new_material
        self.assertEqual(self._connected_slot(sg, "rman__surface"),
                         target + ".outColor")
        self.assertIsNone(self._connected_slot(sg, "displacementShader"))
        disp_up = self._connected_slot(sg, "rman__displacement")
        self.assertIsNotNone(disp_up, "rman__displacement not wired")
        disp_node = disp_up.split(".")[0]
        self.assertEqual(cmds.nodeType(disp_node), "PxrDisplace")
        self.assertEqual(disp_up, disp_node + "." + pxr.displacement_output)
        texture_up = support.upstream_plug(
            "%s.%s" % (disp_node, pxr.displacement_texture))
        self.assertIsNotNone(texture_up)
        self.assertTrue(texture_up.endswith(".outAlpha"))
        self.assertAlmostEqual(
            cmds.getAttr("%s.%s" % (disp_node, pxr.displacement_scale)),
            0.42, places=4)
        self.assertTrue(cmds.objExists(src_disp_node))

    def test_vector_component_is_reported_alongside_scalar_displacement(self):
        mat = support.build_material(
            self.loader, "PxrSurface", "vectorDisp",
            {"displacementTexture": "C:/tex/scalar.png"}, use_full_chain=False)
        node = self._connected_slot(mat + "SG", "rman__displacement").split(".")[0]
        cmds.setAttr(node + ".dispVector", 0.1, 0, 0)
        result = self._convert(mat, "aiStandardSurface")
        self.assertTrue(result.converted, result.reason)
        self.assertTrue(any("vector displacement omitted" in issue for issue in result.issues))

    def test_pxrdisplace_to_arnold_native_displacement(self):
        pxr, ai = self._require_configs()
        mat = support.build_material(
            self.loader, "PxrSurface", "rdisp",
            {"displacementTexture": "C:/tex/rdisp.png"},
            use_full_chain=False)
        sg = mat + "SG"
        src_disp_up = self._connected_slot(sg, "rman__displacement")
        self.assertIsNotNone(src_disp_up)
        src_disp_node = src_disp_up.split(".")[0]
        self.assertEqual(cmds.nodeType(src_disp_node), "PxrDisplace")
        cmds.setAttr(src_disp_node + "." + pxr.displacement_scale, 0.37)
        src_texture_up = support.upstream_plug(
            "%s.%s" % (src_disp_node, pxr.displacement_texture))
        self.assertIsNotNone(src_texture_up)

        result = self._convert(mat, "aiStandardSurface")
        self.assertTrue(result.converted, result.reason)
        target = result.new_material
        self.assertEqual(self._connected_slot(sg, "surfaceShader"),
                         target + ".outColor")
        self.assertIsNone(self._connected_slot(sg, "rman__surface"))
        self.assertIsNone(self._connected_slot(sg, "rman__displacement"))
        tgt_disp_up = self._connected_slot(sg, "displacementShader")
        self.assertIsNotNone(tgt_disp_up)
        tgt_disp_node = tgt_disp_up.split(".")[0]
        self.assertEqual(cmds.nodeType(tgt_disp_node), "displacementShader")
        self.assertEqual(tgt_disp_up, tgt_disp_node + ".displacement")
        self.assertAlmostEqual(
            cmds.getAttr("%s.%s" % (tgt_disp_node, ai.displacement_scale)),
            0.37, places=4)
        self.assertEqual(
            support.upstream_plug(tgt_disp_node + "." + ai.displacement_texture),
            src_texture_up)
        self.assertTrue(cmds.objExists(src_disp_node))

    # ------------------------------------------------------------------ #
    # Alpha Is Luminance policy
    # ------------------------------------------------------------------ #

    def test_alpha_luminance_policy_and_metallic_source_export_guard(self):
        pxr, _ai = self._require_configs()
        # The renderer registry declares alpha_is_luminance=false for RenderMan
        # and true for Arnold.
        self.assertFalse(self.loader.alpha_luminance_enabled("renderman"))
        self.assertTrue(self.loader.alpha_luminance_enabled("arnold"))

        # Arnold -> RenderMan: RenderMan target must skip the alpha fix.
        mat = support.create_material("aiStandardSurface", "al_ai")
        sg = self._make_sg("al_aiSG")
        cmds.connectAttr(mat + ".outColor", sg + ".surfaceShader", force=True)
        tex = cmds.shadingNode("file", asTexture=True, name="al_tex")
        cmds.setAttr(tex + ".fileTextureName", "C:/tex/al.png", type="string")
        cmds.setAttr(tex + ".alphaIsLuminance", False)
        cmds.connectAttr(tex + ".outAlpha", mat + ".specularRoughness", force=True)
        result = self._convert(mat, "PxrSurface")
        self.assertTrue(result.converted, result.reason)
        self.assertFalse(cmds.getAttr(tex + ".alphaIsLuminance"),
                         "RenderMan target must skip alphaIsLuminance")

        # RenderMan PxrSurface source has a metallic_model; cross-renderer
        # export must not mutate its shared source textures after commit.
        cmds.file(new=True, force=True)
        mat2 = support.create_material("PxrSurface", "al_rm")
        sg2 = self._make_sg("al_rmSG")
        cmds.connectAttr(mat2 + ".outColor", sg2 + ".rman__surface", force=True)
        tex2 = cmds.shadingNode("file", asTexture=True, name="al_tex2")
        cmds.setAttr(tex2 + ".fileTextureName", "C:/tex/al2.png", type="string")
        cmds.setAttr(tex2 + ".alphaIsLuminance", False)
        cmds.connectAttr(tex2 + ".outAlpha",
                         "%s.%s" % (mat2, pxr.get_maya_attr("specularRoughness")),
                         force=True)
        result2 = self._convert(mat2, "aiStandardSurface")
        self.assertTrue(result2.converted, result2.reason)
        self.assertEqual(
            support.upstream_plug(
                result2.new_material + "." +
                self.ai_cfg.get_maya_attr("specularRoughness")),
            tex2 + ".outAlpha")
        self.assertFalse(cmds.getAttr(tex2 + ".alphaIsLuminance"),
                         "metallic-model source export must not mutate shared textures")


if __name__ == "__main__":
    unittest.main()
