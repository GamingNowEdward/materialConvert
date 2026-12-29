"""Live special-case behaviour: V-Ray glossiness inversion (value + texture),
black-colour weight zeroing, V-Ray emission, and the same-renderer reuse path."""

from __future__ import annotations

import unittest

import support

cmds = support.cmds


@unittest.skipIf(cmds is None, "mayapy required")
class ConversionSpecialLive(support.MayaTestCase):

    @classmethod
    def setUpClass(cls):
        cls.loader = support.make_loader()

    def _require(self, node_type):
        cfg = self.loader.get_material_config(node_type)
        if cfg is None:
            self.skipTest("%s config missing" % node_type)
        return cfg

    def test_vray_glossiness_inverted_in_glossiness_mode(self):
        self._require("VRayMtl")
        self._require("aiStandardSurface")

        cmds.file(new=True, force=True)
        mat = support.create_material("VRayMtl", "ginv_src")
        cmds.setAttr(mat + ".useRoughness", 0)
        cmds.setAttr(mat + ".reflectionGlossiness", 0.2)
        cmds.setAttr(mat + ".coatGlossiness", 0.3)
        cmds.setAttr(mat + ".sheenGlossiness", 0.4)
        cmds.setAttr(mat + ".roughnessAmount", 0.5)

        from material_convert.core.conversion.converter import MaterialConverter
        result = MaterialConverter(config=self.loader).convert(mat, "aiStandardSurface")
        self.assertTrue(result.converted, result.reason)
        target = result.new_material

        self.assertAlmostEqual(cmds.getAttr(target + ".specularRoughness"), 0.8, places=4)
        self.assertAlmostEqual(cmds.getAttr(target + ".coatRoughness"), 0.7, places=4)
        self.assertAlmostEqual(cmds.getAttr(target + ".sheenRoughness"), 0.6, places=4)
        self.assertAlmostEqual(cmds.getAttr(target + ".diffuseRoughness"), 0.5, places=4)
        self.assertEqual(cmds.ls(type="reverse") or [], [])

    def test_vray_glossiness_not_inverted_in_roughness_mode(self):
        self._require("VRayMtl")
        self._require("aiStandardSurface")

        cmds.file(new=True, force=True)
        mat = support.create_material("VRayMtl", "grgh_src")
        cmds.setAttr(mat + ".useRoughness", 1)
        cmds.setAttr(mat + ".reflectionGlossiness", 0.2)
        cmds.setAttr(mat + ".coatGlossiness", 0.3)
        cmds.setAttr(mat + ".sheenGlossiness", 0.4)

        from material_convert.core.conversion.converter import MaterialConverter
        result = MaterialConverter(config=self.loader).convert(mat, "aiStandardSurface")
        self.assertTrue(result.converted, result.reason)
        target = result.new_material

        self.assertAlmostEqual(cmds.getAttr(target + ".specularRoughness"), 0.2, places=4)
        self.assertAlmostEqual(cmds.getAttr(target + ".coatRoughness"), 0.3, places=4)
        self.assertAlmostEqual(cmds.getAttr(target + ".sheenRoughness"), 0.4, places=4)

    def test_black_colour_weight_zeroed(self):
        self._require("VRayMtl")
        self._require("aiStandardSurface")

        cmds.file(new=True, force=True)
        mat = support.create_material("VRayMtl", "blk_src")
        cmds.setAttr(mat + ".sheenColor", 0.0, 0.0, 0.0)
        cmds.setAttr(mat + ".sheenColorAmount", 1.0)

        from material_convert.core.conversion.converter import MaterialConverter
        result = MaterialConverter(config=self.loader).convert(mat, "aiStandardSurface")
        self.assertTrue(result.converted, result.reason)
        self.assertAlmostEqual(cmds.getAttr(result.new_material + ".sheen"), 0.0, places=5)

    def test_vray_emission_enables_target_weight(self):
        self._require("VRayMtl")
        self._require("aiStandardSurface")

        cmds.file(new=True, force=True)
        mat = support.create_material("VRayMtl", "emit_src")
        cmds.setAttr(mat + ".illumColor", 1.0, 0.5, 0.25)

        from material_convert.core.conversion.converter import MaterialConverter
        result = MaterialConverter(config=self.loader).convert(mat, "aiStandardSurface")
        self.assertTrue(result.converted, result.reason)
        target = result.new_material
        self.assertAlmostEqual(cmds.getAttr(target + ".emission"), 1.0, places=5)
        color = support.read_plug_value(target + ".emissionColor")
        for got, want in zip(color, (1.0, 0.5, 0.25)):
            self.assertAlmostEqual(float(got), want, places=4)

    def test_weighted_emission_round_trip_through_vray(self):
        self._require("VRayMtl")
        vray = self.loader.get_material_config("VRayMtl")
        from material_convert.core.conversion.converter import MaterialConverter

        for cfg in support.available_material_configs(self.loader):
            weight = cfg.get_maya_attr("emissionWeight")
            if not weight:
                continue
            color = cfg.get_maya_attr("emissionColor")
            factor = support.emission_scale_factor(cfg, vray)
            for w in (0.0, 0.5, 1.0):
                with self.subTest(src=cfg.node_type, weight=w):
                    cmds.file(new=True, force=True)
                    cv = MaterialConverter(config=self.loader)
                    mat = support.create_material(cfg.node_type, "weighted")
                    rgb = (1.0, 0.5, 0.25)
                    cmds.setAttr(mat + "." + weight, w)
                    cmds.setAttr(mat + "." + color, *rgb)
                    vr = cv.convert(mat, "VRayMtl")
                    self.assertTrue(vr.converted, vr.reason)
                    expected = tuple(x * w for x in rgb)
                    expected_vray = tuple(x * factor for x in expected)
                    support.assert_plug_equal(self, support.read_plug_value(
                        vr.new_material + ".illumColor"), expected_vray,
                        "V-Ray emission", places=4)
                    back = cv.convert(vr.new_material, cfg.node_type)
                    self.assertTrue(back.converted, back.reason)
                    strength = cmds.getAttr(back.new_material + "." + weight)
                    returned = support.read_plug_value(back.new_material + "." + color)
                    support.assert_plug_equal(
                        self, tuple(x * strength for x in returned),
                        expected, "effective emission after return", places=4)
                    if not w:
                        self.assertEqual(strength, 0)

    def test_driven_emission_keeps_color_and_reports_the_lost_weight_driver(self):
        self._require("VRayMtl")
        self._require("aiStandardSurface")
        from material_convert.core.conversion.converter import MaterialConverter

        cmds.file(new=True, force=True)
        mat = support.create_material("aiStandardSurface", "driven")
        rgb = cmds.createNode("multiplyDivide")
        driver = cmds.createNode("multDoubleLinear")
        cmds.setAttr(rgb + ".input1", 0.6, 0.4, 0.2)
        cmds.setAttr(driver + ".input2", 1)
        cmds.connectAttr(rgb + ".output", mat + ".emissionColor")
        cmds.connectAttr(driver + ".output", mat + ".emission")
        weight_plug = support.upstream_plug(mat + ".emission")
        color_plug = support.upstream_plug(mat + ".emissionColor")
        before_nodes = {
            kind: set(cmds.ls(type=kind) or [])
            for kind in ("multiplyDivide", "multDoubleLinear", "reverse",
                         "multDoubleLinear", "addDoubleLinear")
        }
        cv = MaterialConverter(config=self.loader)
        result = cv.convert(mat, "VRayMtl")
        self.assertTrue(result.converted, result.reason)
        self.assertTrue(any("dynamic emissionWeight" in issue and "lost" in issue
                            for issue in result.issues), result.issues)
        target = result.new_material
        self.assertEqual(support.upstream_plug(target + ".illumColor"),
                         rgb + ".output")
        for kind, existing in before_nodes.items():
            self.assertEqual(set(cmds.ls(type=kind) or []), existing,
                             "converter must not create %s nodes" % kind)

        # The color driver stays live; the dynamic weight driver is not wired
        # through an extra node and values are not scaled when f == 1.
        for channel, value in ((0.5, (0.2, 0.3, 0.7)),
                               (0.0, (0.6, 0.4, 0.2))):
            cmds.setAttr(driver + ".input1", channel)
            cmds.setAttr(rgb + ".input1", *value)
            support.assert_plug_equal(
                self, support.read_plug_value(target + ".illumColor"),
                value, "retained unweighted V-Ray color")
        self.assertEqual(support.upstream_plug(mat + ".emission"), weight_plug)
        self.assertEqual(support.upstream_plug(mat + ".emissionColor"), color_plug)

    def test_same_renderer_reuses_existing_bump_node(self):
        arnold = self.loader.get_material_config("aiStandardSurface")
        arnold_pbr = self.loader.get_material_config("aiOpenPBRSurface")
        if arnold is None or arnold_pbr is None:
            self.skipTest("arnold configs missing")

        cmds.file(new=True, force=True)
        mat = support.build_material(
            self.loader, "aiStandardSurface", "reuse_src",
            {"baseColor": "C:/tex/reuse_base.png",
             "normal_bump": "C:/tex/reuse_nrm.png"},
            channel_options={"normal_bump": {"mode": "normal"}},
        )
        src_bump = support.upstream_plug(mat + ".normalCamera")
        self.assertIsNotNone(src_bump)

        from material_convert.core.conversion.converter import MaterialConverter
        result = MaterialConverter(config=self.loader).convert(mat, "aiOpenPBRSurface")
        self.assertTrue(result.converted, result.reason)
        target = result.new_material

        # same renderer: the existing bump/normal node is reused, not duplicated
        self.assertEqual(support.upstream_plug(target + ".normalCamera"), src_bump)

    def test_vray_target_enables_translucency_mode(self):
        if self.loader.get_material_config("VRayMtl") is None:
            self.skipTest("VRayMtl missing")

        from material_convert.core.conversion.converter import MaterialConverter
        from material_convert.core.logger import Logger
        checked = 0
        for cfg in support.available_material_configs(self.loader):
            if cfg.node_type == "VRayMtl":
                continue
            weight_attr = cfg.get_maya_attr("subsurfaceWeight")
            if not weight_attr:
                continue
            with self.subTest(src=cfg.node_type):
                cmds.file(new=True, force=True)
                mat = support.create_material(cfg.node_type, "sss_%s" % cfg.node_type)
                cmds.setAttr("%s.%s" % (mat, weight_attr), 1.0)
                color_attr = cfg.get_maya_attr("subsurfaceColor")
                if color_attr and cmds.objExists("%s.%s" % (mat, color_attr)):
                    cmds.setAttr("%s.%s" % (mat, color_attr), 0.9, 0.4, 0.3)

                log = Logger()
                cv = MaterialConverter(config=self.loader, logger=log)
                result = cv.convert(mat, "VRayMtl")
                self.assertTrue(result.converted, result.reason)
                has_distance = any(cfg.get_maya_attr(key) for key in
                                   ("subsurfaceRadius", "subsurfaceScale"))
                self.assertEqual(any("Limited SSS support" in issue for issue in result.issues),
                                 has_distance)
                self.assertEqual({e.source for e in log.poll(0)
                                  if e.level == "WARN" and "Limited SSS support" in e.message
                                  and mat in e.nodes}, {"MaterialConverter"} if has_distance else set())
                target = result.new_material
                self.assertEqual(cmds.getAttr(target + ".translucencyMode"), 6,
                                 "translucencyMode (SSS) not enabled")
                if cmds.attributeQuery("sssOn", node=target, exists=True):
                    self.assertFalse(cmds.getAttr(target + ".sssOn"),
                                     "Legacy SSS (sssOn) must stay off")
                self.assertAlmostEqual(cmds.getAttr(target + ".translucencyAmount"), 1.0, places=4)
                checked += 1
        self.assertGreater(checked, 0)

    def test_vray_target_zero_subsurface_weight_stays_off(self):
        if self.loader.get_material_config("VRayMtl") is None:
            self.skipTest("VRayMtl missing")
        cfg = self.loader.get_material_config("aiStandardSurface")
        if cfg is None or not cfg.get_maya_attr("subsurfaceWeight"):
            self.skipTest("arnold subsurface missing")

        cmds.file(new=True, force=True)
        mat = support.create_material("aiStandardSurface", "sss_zero")
        cmds.setAttr(mat + "." + cfg.get_maya_attr("subsurfaceWeight"), 0.0)

        from material_convert.core.conversion.converter import MaterialConverter
        result = MaterialConverter(config=self.loader).convert(mat, "VRayMtl")
        self.assertTrue(result.converted, result.reason)
        self.assertAlmostEqual(cmds.getAttr(result.new_material + ".translucencyAmount"), 0.0, places=4)

    def test_vray_active_sss_warns_on_return_to_both_arnold_materials(self):
        from material_convert.core.conversion.converter import MaterialConverter
        from material_convert.core.logger import Logger

        self._require("VRayMtl")
        for target in ("aiStandardSurface", "aiOpenPBRSurface"):
            self._require(target)
            with self.subTest(target=target):
                cmds.file(new=True, force=True)
                mat = support.create_material("VRayMtl", "scattering")
                sg = cmds.sets(renderable=True, noSurfaceShader=True, empty=True)
                cmds.connectAttr(mat + ".outColor", sg + ".surfaceShader")
                cmds.setAttr(mat + ".useRoughness", 1)
                cmds.setAttr(mat + ".translucencyMode", 6)
                cmds.setAttr(mat + ".translucencyColor", 0.2, 0.3, 0.4)
                cmds.setAttr(mat + ".translucencyAmount", 0.5)
                log = Logger()
                cv = MaterialConverter(config=self.loader, logger=log)
                self.assertEqual(support.upstream_plug(sg + ".surfaceShader"), mat + ".outColor")
                result = cv.convert(mat, target)
                self.assertTrue(result.converted, result.reason)
                self.assertEqual(result.wired, 1)
                self.assertTrue(any("target defaults" in issue for issue in result.issues))
                self.assertEqual({e.source for e in log.poll(0)
                                  if e.level == "WARN" and "target defaults" in e.message
                                  and mat in e.nodes}, {"MaterialConverter"})
