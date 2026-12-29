"""Live non-render emission conversion coverage.

Covers OpenPBR scene divisors, unit states, defaults, read failures, zero/HDR
values, textures, animation, shared CC replacement, batch snapshot lifecycle,
the PxrSurface-to-V-Ray folding loss cases and batch undo.
"""

from __future__ import annotations

import unittest

import support

cmds = support.cmds


@unittest.skipIf(cmds is None, "mayapy required")
class EmissionConversionLive(support.MayaTestCase):

    @classmethod
    def setUpClass(cls):
        cls.loader = support.make_loader()

    def _require(self, node_type):
        cfg = self.loader.get_material_config(node_type)
        if cfg is None:
            self.skipTest("%s config missing" % node_type)
        return cfg

    def _convert(self, mat, target_type):
        from material_convert.core.conversion.converter import MaterialConverter
        return MaterialConverter(config=self.loader).convert(mat, target_type)

    def _create_settings(self, node_type, name, **attrs):
        if not cmds.objExists(name):
            cmds.createNode(node_type, name=name)
        for attr, value in attrs.items():
            try:
                cmds.setAttr("%s.%s" % (name, attr), value)
            except Exception:
                if isinstance(value, bool):
                    cmds.setAttr("%s.%s" % (name, attr), 1 if value else 0)
                else:
                    raise

    def _forbidden_nodes(self):
        return {
            kind: set(cmds.ls(type=kind) or [])
            for kind in ("multiplyDivide", "reverse", "multDoubleLinear",
                         "addDoubleLinear", "blendColors")
        }

    def test_missing_setting_nodes_use_defaults_and_are_not_created(self):
        self._require("aiStandardSurface")
        self._require("aiOpenPBRSurface")
        cmds.file(new=True, force=True)
        self.assertFalse(cmds.objExists("defaultArnoldRenderOptions"))
        self.assertFalse(cmds.objExists("redshiftOptions"))
        mat = support.create_material("aiStandardSurface", "emit_src")
        cmds.setAttr(mat + ".emission", 2.0)
        cmds.setAttr(mat + ".emissionColor", 0.2, 0.4, 0.8)

        result = self._convert(mat, "aiOpenPBRSurface")
        self.assertTrue(result.converted, result.reason)
        self.assertFalse(result.issues, result.issues)
        target = result.new_material
        self.assertAlmostEqual(
            cmds.getAttr(target + ".emissionLuminance"), 2000.0, places=3)
        support.assert_plug_equal(
            self, support.read_plug_value(target + ".emissionColor"),
            (0.2, 0.4, 0.8), "default OpenPBR color")
        self.assertFalse(cmds.objExists("defaultArnoldRenderOptions"))
        self.assertFalse(cmds.objExists("redshiftOptions"))

    def test_typical_chain_and_both_redshift_unit_states(self):
        self._require("aiStandardSurface")
        self._require("aiOpenPBRSurface")
        self._require("RedshiftOpenPBRMaterial")
        self._require("VRayMtl")
        cmds.file(new=True, force=True)
        src = support.create_material("aiStandardSurface", "chain_src")
        cmds.setAttr(src + ".emission", 5.0)
        cmds.setAttr(src + ".emissionColor", 1.0, 1.0, 1.0)

        to_arnold = self._convert(src, "aiOpenPBRSurface")
        self.assertTrue(to_arnold.converted, to_arnold.reason)
        arnold = to_arnold.new_material
        self.assertAlmostEqual(
            cmds.getAttr(arnold + ".emissionLuminance"), 5000.0, places=3)

        self._create_settings("RedshiftOptions", "redshiftOptions",
                              enableUnits=True)
        to_rs_on = self._convert(arnold, "RedshiftOpenPBRMaterial")
        self.assertTrue(to_rs_on.converted, to_rs_on.reason)
        rs_on = to_rs_on.new_material
        self.assertAlmostEqual(
            cmds.getAttr(rs_on + ".emission_luminance"), 3415.0, places=3)
        self.assertFalse(to_rs_on.issues, to_rs_on.issues)

        back_on = self._convert(rs_on, "aiStandardSurface")
        self.assertTrue(back_on.converted, back_on.reason)
        self.assertAlmostEqual(
            cmds.getAttr(back_on.new_material + ".emission"), 5.0, places=4)

        cmds.setAttr("redshiftOptions.enableUnits", False)
        to_rs_off = self._convert(arnold, "RedshiftOpenPBRMaterial")
        self.assertTrue(to_rs_off.converted, to_rs_off.reason)
        rs_off = to_rs_off.new_material
        self.assertAlmostEqual(
            cmds.getAttr(rs_off + ".emission_luminance"), 5000.0, places=3)
        self.assertFalse(to_rs_off.issues, to_rs_off.issues)

        back_off = self._convert(rs_off, "aiStandardSurface")
        self.assertTrue(back_off.converted, back_off.reason)
        self.assertAlmostEqual(
            cmds.getAttr(back_off.new_material + ".emission"), 5.0, places=4)

    def test_non_default_arnold_divisor_is_read_from_scene(self):
        self._require("aiStandardSurface")
        self._require("aiOpenPBRSurface")
        cmds.file(new=True, force=True)
        self._create_settings("aiOptions", "defaultArnoldRenderOptions",
                              nitsPerUnit=250.0)
        src = support.create_material("aiStandardSurface", "nits_src")
        cmds.setAttr(src + ".emission", 5.0)
        cmds.setAttr(src + ".emissionColor", 0.5, 0.25, 0.75)

        forward = self._convert(src, "aiOpenPBRSurface")
        self.assertTrue(forward.converted, forward.reason)
        target = forward.new_material
        self.assertAlmostEqual(
            cmds.getAttr(target + ".emissionLuminance"), 1250.0, places=3)
        support.assert_plug_equal(
            self, support.read_plug_value(target + ".emissionColor"),
            (0.5, 0.25, 0.75), "scaled color kept")

        reverse = self._convert(target, "aiStandardSurface")
        self.assertTrue(reverse.converted, reverse.reason)
        back = reverse.new_material
        self.assertAlmostEqual(
            cmds.getAttr(back + ".emission"), 5.0, places=4)
        support.assert_plug_equal(
            self, support.read_plug_value(back + ".emissionColor"),
            (0.5, 0.25, 0.75), "reverse color kept")

    def test_zero_and_hdr_values_are_not_clamped_or_reblacked(self):
        self._require("aiStandardSurface")
        self._require("aiOpenPBRSurface")
        cmds.file(new=True, force=True)
        zero = support.create_material("aiStandardSurface", "zero_src")
        cmds.setAttr(zero + ".emission", 0.0)
        cmds.setAttr(zero + ".emissionColor", 1.0, 1.0, 1.0)
        result = self._convert(zero, "aiOpenPBRSurface")
        self.assertTrue(result.converted, result.reason)
        self.assertAlmostEqual(
            cmds.getAttr(result.new_material + ".emissionLuminance"), 0.0)
        support.assert_plug_equal(
            self, support.read_plug_value(result.new_material + ".emissionColor"),
            (1.0, 1.0, 1.0), "zero-weight color kept")

        hdr = support.create_material("aiStandardSurface", "hdr_src")
        cmds.setAttr(hdr + ".emission", 6.0)
        cmds.setAttr(hdr + ".emissionColor", 4.0, 8.0, 2.0)
        hdr_result = self._convert(hdr, "aiOpenPBRSurface")
        self.assertTrue(hdr_result.converted, hdr_result.reason)
        self.assertAlmostEqual(
            cmds.getAttr(hdr_result.new_material + ".emissionLuminance"),
            6000.0, places=3)
        support.assert_plug_equal(
            self, support.read_plug_value(hdr_result.new_material + ".emissionColor"),
            (4.0, 8.0, 2.0), "HDR color kept")
        back = self._convert(hdr_result.new_material, "aiStandardSurface")
        self.assertTrue(back.converted, back.reason)
        self.assertAlmostEqual(
            cmds.getAttr(back.new_material + ".emission"), 6.0, places=4)
        support.assert_plug_equal(
            self, support.read_plug_value(back.new_material + ".emissionColor"),
            (4.0, 8.0, 2.0), "HDR color roundtrip")

        black = support.create_material("aiStandardSurface", "black_src")
        cmds.setAttr(black + ".emission", 3.0)
        cmds.setAttr(black + ".emissionColor", 0.0, 0.0, 0.0)
        black_result = self._convert(black, "aiOpenPBRSurface")
        self.assertTrue(black_result.converted, black_result.reason)
        self.assertAlmostEqual(
            cmds.getAttr(black_result.new_material + ".emissionLuminance"), 0.0)

    def test_zero_current_texture_keeps_folded_source_driver(self):
        self._require("VRayMtl")
        self._require("aiOpenPBRSurface")
        cmds.file(new=True, force=True)
        src = support.create_material("VRayMtl", "fold_tex_src")
        tex = cmds.shadingNode("file", asTexture=True, name="fold_tex")
        cmds.setAttr(tex + ".fileTextureName", "C:/tex/zero_emission.png",
                     type="string")
        cmds.setAttr(tex + ".colorSpace", "Raw", type="string")
        cmds.connectAttr(tex + ".outColor", src + ".illumColor", force=True)
        before_attrs = (cmds.getAttr(tex + ".fileTextureName"),
                        cmds.getAttr(tex + ".colorSpace"),
                        cmds.getAttr(tex + ".alphaIsLuminance"))

        result = self._convert(src, "aiOpenPBRSurface")
        self.assertTrue(result.converted, result.reason)
        target = result.new_material
        self.assertEqual(support.upstream_plug(target + ".emissionColor"),
                         tex + ".outColor")
        self.assertAlmostEqual(
            cmds.getAttr(target + ".emissionLuminance"), 1000.0, places=3)
        self.assertEqual(
            (cmds.getAttr(tex + ".fileTextureName"),
             cmds.getAttr(tex + ".colorSpace"),
             cmds.getAttr(tex + ".alphaIsLuminance")),
            before_attrs)
        self.assertEqual(support.upstream_plug(src + ".illumColor"),
                         tex + ".outColor")

    def test_zero_current_animation_keeps_dynamic_weight_driver(self):
        self._require("aiStandardSurface")
        self._require("RedshiftMaterial")
        cmds.file(new=True, force=True)
        src = support.create_material("aiStandardSurface", "anim_src")
        cmds.setAttr(src + ".emissionColor", 0.5, 0.5, 0.5)
        cmds.currentTime(1)
        cmds.setAttr(src + ".emission", 0.0)
        cmds.setKeyframe(src + ".emission", time=1)
        cmds.setAttr(src + ".emission", 2.0)
        cmds.setKeyframe(src + ".emission", time=2)
        cmds.currentTime(1)
        weight_upstream = support.upstream_plug(src + ".emission")
        self.assertIsNotNone(weight_upstream)

        result = self._convert(src, "RedshiftMaterial")
        self.assertTrue(result.converted, result.reason)
        target = result.new_material
        self.assertEqual(support.upstream_plug(target + ".emission_weight"),
                         weight_upstream)
        emission_issues = [issue for issue in result.issues if "emission" in issue]
        self.assertEqual(len(emission_issues), 1, result.issues)
        self.assertIn(target + ".emission_weight", emission_issues[0])
        self.assertIn("does not support shader connections", emission_issues[0])
        cmds.currentTime(1)
        self.assertAlmostEqual(
            cmds.getAttr(target + ".emission_weight"), 0.0, places=5)
        cmds.currentTime(2)
        self.assertAlmostEqual(
            cmds.getAttr(target + ".emission_weight"), 2.0, places=5)
        cmds.currentTime(1)
        self.assertEqual(support.upstream_plug(src + ".emission"),
                         weight_upstream)

    def test_shared_cc_on_emission_color_is_replaced_in_place(self):
        if not (support.is_plugin_loaded("mtoa")
                and support.is_plugin_loaded("vrayformaya")):
            self.skipTest("Arnold and V-Ray plugins required")
        self._require("aiStandardSurface")
        self._require("VRayMtl")
        cmds.file(new=True, force=True)
        src = support.create_material("aiStandardSurface", "cc_emit_src")
        other = support.create_material("aiStandardSurface", "cc_other")
        cmds.setAttr(src + ".emission", 1.0)
        tex = cmds.shadingNode("file", asTexture=True, name="cc_emit_tex")
        cmds.setAttr(tex + ".fileTextureName", "C:/tex/cc_emit.png", type="string")
        cc = cmds.shadingNode("aiColorCorrect", asUtility=True, name="cc_emit_old")
        cmds.connectAttr(tex + ".outColor", cc + ".input", force=True)
        cmds.connectAttr(cc + ".outColor", src + ".emissionColor", force=True)
        cmds.connectAttr(cc + ".outColor", other + ".baseColor", force=True)
        before_forbidden = self._forbidden_nodes()

        result = self._convert(src, "VRayMtl")
        self.assertTrue(result.converted, result.reason)
        self.assertFalse(any("emission" in issue.lower() and
                             ("not folded" in issue or "not applied" in issue)
                             for issue in result.issues), result.issues)
        target = result.new_material
        up = support.upstream_plug(target + ".illumColor")
        self.assertIsNotNone(up)
        new_cc = up.split(".")[0]
        self.assertEqual(cmds.nodeType(new_cc), "VRayColorCorrection")
        self.assertNotEqual(new_cc, cc)
        self.assertTrue(cmds.objExists(cc))
        self.assertIsNone(support.upstream_plug(cc + ".input"))
        self.assertEqual(support.upstream_plug(new_cc + ".texture_map"),
                         tex + ".outColor")
        self.assertEqual(support.upstream_plug(other + ".baseColor"), up)
        self.assertEqual(support.upstream_plug(src + ".emissionColor"), up)
        after_forbidden = self._forbidden_nodes()
        for kind, nodes in before_forbidden.items():
            self.assertEqual(after_forbidden[kind], nodes,
                             "unexpected %s node created" % kind)

    def test_setting_read_failure_skips_emission_writes(self):
        self._require("aiStandardSurface")
        self._require("aiOpenPBRSurface")
        from material_convert.core.conversion.converter import MaterialConverter
        from material_convert.core.logger import Logger

        cmds.file(new=True, force=True)
        self._create_settings("aiOptions", "defaultArnoldRenderOptions",
                              nitsPerUnit=1000.0)
        src = support.create_material("aiStandardSurface", "badsetting_src")
        cmds.setAttr(src + ".emission", 2.0)
        cmds.setAttr(src + ".emissionColor", 0.3, 0.4, 0.5)
        original_get = cmds.getAttr

        def flaky(plug, *args, **kwargs):
            if plug == "defaultArnoldRenderOptions.nitsPerUnit":
                raise RuntimeError("simulated locked setting")
            return original_get(plug, *args, **kwargs)

        log = Logger()
        cmds.getAttr = flaky
        try:
            converter = MaterialConverter(logger=log, config=self.loader)
            result = converter.convert(src, "aiOpenPBRSurface")
        finally:
            cmds.getAttr = original_get

        self.assertTrue(result.converted, result.reason)
        self.assertTrue(any("skipped emission transfer" in issue
                            for issue in result.issues), result.issues)
        target = result.new_material
        self.assertAlmostEqual(
            cmds.getAttr(target + ".emissionLuminance"), 0.0, places=5)
        support.assert_plug_equal(
            self, support.read_plug_value(target + ".emissionColor"),
            (1.0, 1.0, 1.0), "default color must remain when emission is skipped")
        warns = [r for r in log.poll(0)
                 if r.level == "WARN" and "skipped emission transfer" in r.message]
        self.assertTrue(warns)
        self.assertTrue(any(src in (r.nodes or ()) or target in (r.nodes or ())
                            for r in warns))

        retry = self._convert(src, "aiOpenPBRSurface")
        self.assertTrue(retry.converted, retry.reason)
        self.assertAlmostEqual(
            cmds.getAttr(retry.new_material + ".emissionLuminance"),
            2000.0, places=3)

    def test_batch_snapshot_shared_fresh_and_cleared(self):
        self._require("aiStandardSurface")
        self._require("aiOpenPBRSurface")
        from material_convert.core.conversion.converter import MaterialConverter

        cmds.file(new=True, force=True)
        mats = [support.create_material("aiStandardSurface", "cache%d" % i)
                for i in (1, 2, 3)]
        for mat in mats:
            cmds.setAttr(mat + ".emission", 1.0)
            cmds.setAttr(mat + ".emissionColor", 1.0, 1.0, 1.0)
        converter = MaterialConverter(config=self.loader)
        original_probe = converter.attr_converter._probe_emission_setting
        probes = []

        def counting(node, attr):
            probes.append((node, attr))
            return original_probe(node, attr)

        converter.attr_converter._probe_emission_setting = counting
        results = converter.convert_all(mats[:2], "aiOpenPBRSurface")
        self.assertTrue(all(r.converted for r in results),
                        [r.reason for r in results])
        self.assertEqual(probes, [("defaultArnoldRenderOptions", "nitsPerUnit")])
        self.assertIsNone(converter.attr_converter._emission_snapshot)

        single = converter.convert(mats[2], "aiOpenPBRSurface")
        self.assertTrue(single.converted, single.reason)
        self.assertEqual(len(probes), 2)
        self.assertIsNone(converter.attr_converter._emission_snapshot)

        original_transfer = converter.attr_converter._transfer_all_impl

        def exploding(*args, **kwargs):
            raise RuntimeError("forced transfer failure")

        converter.attr_converter._transfer_all_impl = exploding
        try:
            failed = converter.convert_all([mats[0]], "aiOpenPBRSurface")
        finally:
            converter.attr_converter._transfer_all_impl = original_transfer
        self.assertFalse(failed[0].converted)
        self.assertIsNone(converter.attr_converter._emission_snapshot)

        after = converter.convert(mats[0], "aiOpenPBRSurface")
        self.assertTrue(after.converted, after.reason)
        self.assertEqual(len(probes), 3)
        self.assertIsNone(converter.attr_converter._emission_snapshot)

    def test_pxrsurface_to_vray_fold_loss_cases(self):
        if not (support.is_plugin_loaded("RenderMan_for_Maya")
                and support.is_plugin_loaded("vrayformaya")):
            self.skipTest("RenderMan and V-Ray plugins required")
        self._require("PxrSurface")
        self._require("VRayMtl")
        from material_convert.core.conversion.converter import MaterialConverter

        cases = (
            ("color_tex_weight_1", "connected_tex", ("value", 1.0),
             "no_issue", None),
            ("color_tex_weight_0", "connected_tex", ("value", 0.0),
             "black", (0.0, 0.0, 0.0)),
            ("color_tex_weight_0_5", "connected_tex", ("value", 0.5),
             "issue", "emissionWeight 0.5"),
            ("color_tex_dynamic_weight", "connected_tex", ("connected", "texAlpha"),
             "issue", "dynamic emissionWeight"),
            ("static_color_dynamic_weight", "static_color", ("connected", "texAlpha"),
             "issue", "dynamic emissionWeight"),
        )
        for name, color_kind, weight_kind, expected_kind, fragment in cases:
            with self.subTest(case=name):
                cmds.file(new=True, force=True)
                src = support.create_material("PxrSurface", "pxfold_src")
                tex = cmds.shadingNode("file", asTexture=True, name="pxfold_tex")
                cmds.setAttr(tex + ".fileTextureName", "C:/tex/solid.png",
                             type="string")
                if color_kind == "connected_tex":
                    cmds.connectAttr(tex + ".outColor", src + ".glowColor",
                                     force=True)
                else:
                    cmds.setAttr(src + ".glowColor", 0.25, 0.5, 0.75)
                if weight_kind[0] == "value":
                    cmds.setAttr(src + ".glowGain", weight_kind[1])
                else:
                    cmds.connectAttr(tex + ".outAlpha", src + ".glowGain",
                                     force=True)
                before = self._forbidden_nodes()
                result = MaterialConverter(config=self.loader).convert(
                    src, "VRayMtl")
                self.assertTrue(result.converted, result.reason)
                target = result.new_material
                after = self._forbidden_nodes()
                for kind, nodes in before.items():
                    self.assertEqual(after[kind], nodes,
                                     "created forbidden %s node for %s"
                                     % (kind, name))
                if expected_kind == "black":
                    support.assert_plug_equal(
                        self, support.read_plug_value(target + ".illumColor"),
                        fragment, "weight zero sets black")
                    self.assertIsNone(support.upstream_plug(target + ".illumColor"))
                elif expected_kind == "no_issue":
                    self.assertEqual(support.upstream_plug(target + ".illumColor"),
                                     tex + ".outColor")
                    self.assertFalse(any("emission" in issue
                                         for issue in result.issues),
                                     result.issues)
                elif expected_kind == "issue":
                    self.assertTrue(any(fragment in issue
                                        for issue in result.issues), result.issues)
                    if color_kind == "connected_tex":
                        self.assertEqual(
                            support.upstream_plug(target + ".illumColor"),
                            tex + ".outColor")
                    else:
                        self.assertIsNone(
                            support.upstream_plug(target + ".illumColor"))
                        support.assert_plug_equal(
                            self,
                            support.read_plug_value(target + ".illumColor"),
                            (0.25, 0.5, 0.75),
                            "unweighted static color kept")

    def test_batch_conversion_undo_restores_emission_scaling(self):
        self._require("aiStandardSurface")
        self._require("aiOpenPBRSurface")
        from material_convert.core.conversion.converter import MaterialConverter

        cmds.file(new=True, force=True)
        sources = []
        sgs = []
        for index in (1, 2):
            mat = support.create_material("aiStandardSurface", "undo%d" % index)
            cmds.setAttr(mat + ".emission", 5.0)
            cmds.setAttr(mat + ".emissionColor", 0.25, 0.5, 0.75)
            sg = cmds.sets(renderable=True, noSurfaceShader=True, empty=True,
                           name="undo%dSG" % index)
            cmds.connectAttr(mat + ".outColor", sg + ".surfaceShader", force=True)
            sources.append(mat)
            sgs.append(sg)
        converter = MaterialConverter(config=self.loader)
        results = converter.convert_all(sources, "aiOpenPBRSurface")
        self.assertTrue(all(r.converted and r.wired == 1 for r in results),
                        [r.reason for r in results])
        targets = [r.new_material for r in results]
        for target in targets:
            self.assertAlmostEqual(
                cmds.getAttr(target + ".emissionLuminance"), 5000.0, places=3)
        for sg, target in zip(sgs, targets):
            self.assertEqual(support.upstream_plug(sg + ".surfaceShader"),
                             target + ".outColor")

        cmds.undo()
        for target in targets:
            self.assertFalse(cmds.objExists(target))
        for sg, mat in zip(sgs, sources):
            self.assertEqual(support.upstream_plug(sg + ".surfaceShader"),
                             mat + ".outColor")
            self.assertAlmostEqual(
                cmds.getAttr(mat + ".emission"), 5.0, places=4)


if __name__ == "__main__":
    unittest.main()
