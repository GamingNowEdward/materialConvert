"""Live scene round-trip: build a material, save the scene, reopen it, and convert
the persisted material."""

from __future__ import annotations

import os
import unittest

import support

cmds = support.cmds


@unittest.skipIf(cmds is None, "mayapy required")
class SceneRoundTripLive(support.MayaTestCase):

    @classmethod
    def setUpClass(cls):
        cls.loader = support.make_loader()

    def _require(self, node_type):
        cfg = self.loader.get_material_config(node_type)
        if cfg is None:
            self.skipTest("%s missing" % node_type)
        return cfg

    def _assert_full_color_chain_unchanged(self, src_base, src_rough,
                                           src_base_up, src_rough_up,
                                           lyr, lyr_inputs, cc, cc_input_attr,
                                           cc_input_up):
        self.assertEqual(support.upstream_plug(src_base), src_base_up)
        self.assertEqual(support.upstream_plug(src_rough), src_rough_up)
        self.assertEqual(
            [support.upstream_plug("%s.inputs[%d].color" % (lyr, index))
             for index in range(3)],
            lyr_inputs,
        )
        self.assertEqual(
            support.upstream_plug("%s.%s" % (cc, cc_input_attr)),
            cc_input_up,
        )

    def _assert_converted_color_chain(
            self, src_base, src_rough, src_base_up, src_rough_up,
            lyr, lyr_inputs, cc, src_cc_cfg, cc_input_up,
            tgt_cc, tgt_cc_cfg):
        self.assertEqual(support.upstream_plug(src_base), src_base_up)
        self.assertEqual(support.upstream_plug(src_rough), src_rough_up)
        expected_inputs = list(lyr_inputs)
        expected_inputs[1] = "%s.%s" % (tgt_cc, src_cc_cfg.output)
        self.assertEqual(
            [support.upstream_plug("%s.inputs[%d].color" % (lyr, index))
             for index in range(3)],
            expected_inputs,
        )
        self.assertIsNone(
            support.upstream_plug("%s.%s" % (cc, src_cc_cfg.input)))
        self.assertEqual(
            support.upstream_plug("%s.%s" % (tgt_cc, tgt_cc_cfg.input)),
            cc_input_up,
        )
        self.assertTrue(cmds.objExists(cc))
        self.assertEqual(set(cmds.ls(type="layeredTexture") or []), {lyr})
        self.assertEqual(set(cmds.ls(type=src_cc_cfg.node_type) or []), {cc})
        self.assertEqual(
            set(cmds.ls(type=tgt_cc_cfg.node_type) or []), {tgt_cc})

    def test_build_save_reopen_convert(self):
        vray = self._require("VRayMtl")
        src_cfg = self._require("aiStandardSurface")

        cmds.file(new=True, force=True)
        mat = support.build_material(
            self.loader, "aiStandardSurface", "rt",
            {"baseColor": "C:/tex/rt_base.png",
             "specularRoughness": "C:/tex/rt_rough.png"},
            use_full_chain=True,
        )
        src_base = "%s.%s" % (mat, src_cfg.get_maya_attr("baseColor"))
        src_rough = "%s.%s" % (mat, src_cfg.get_maya_attr("specularRoughness"))
        src_base_up = support.upstream_plug(src_base)
        src_rough_up = support.upstream_plug(src_rough)
        self.assertIsNotNone(src_base_up)
        self.assertIsNotNone(src_rough_up)

        lyr = src_base_up.split(".")[0]
        self.assertEqual(cmds.nodeType(lyr), "layeredTexture")
        src_cc_cfg = self.loader.get_cc_target_config(src_cfg.renderer)
        self.assertIsNotNone(src_cc_cfg)
        lyr_inputs = [
            support.upstream_plug("%s.inputs[%d].color" % (lyr, index))
            for index in range(3)
        ]
        self.assertIsNotNone(lyr_inputs[1])
        cc = lyr_inputs[1].split(".")[0]
        self.assertEqual(lyr_inputs[1], "%s.%s" % (cc, src_cc_cfg.output))
        self.assertEqual(cmds.nodeType(cc), src_cc_cfg.node_type)
        cc_input_up = support.upstream_plug("%s.%s" % (cc, src_cc_cfg.input))
        self.assertIsNotNone(cc_input_up)

        source_sgs = cmds.listConnections(
            "%s.%s" % (mat, src_cfg.material_output), type="shadingEngine") or []
        self.assertEqual(len(source_sgs), 1)
        source_sg = source_sgs[0]
        self.assertEqual(support.upstream_plug(source_sg + ".surfaceShader"),
                         "%s.%s" % (mat, src_cfg.material_output))

        path = os.path.join(self.temp_dir(), "roundtrip.ma")
        cmds.file(rename=path)
        cmds.file(save=True, type="mayaAscii")

        cmds.file(new=True, force=True)
        self.assertFalse(cmds.objExists(mat))

        cmds.file(path, open=True, force=True)
        self.assertTrue(cmds.objExists(mat))
        self.assertEqual(cmds.nodeType(mat), "aiStandardSurface")

        # Verify the persisted source chain before conversion.
        self._assert_full_color_chain_unchanged(
            src_base, src_rough, src_base_up, src_rough_up,
            lyr, lyr_inputs, cc, src_cc_cfg.input, cc_input_up,
        )
        self.assertEqual(support.upstream_plug(source_sg + ".surfaceShader"),
                         "%s.%s" % (mat, src_cfg.material_output))

        from material_convert.core.conversion.converter import MaterialConverter
        result = MaterialConverter(config=self.loader).convert(mat, "VRayMtl")
        self.assertTrue(result.converted, result.reason)
        self.assertEqual(result.total_sgs, 1)
        self.assertEqual(result.wired, 1)

        target = result.new_material
        target_base = "%s.%s" % (target, vray.get_maya_attr("baseColor"))
        target_rough = "%s.%s" % (target, vray.get_maya_attr("specularRoughness"))
        self.assertFalse(
            any("multi-hop" in issue for issue in result.issues),
            result.issues,
        )
        self.assertEqual(support.upstream_plug(target_base), src_base_up)
        self.assertIsNotNone(support.upstream_plug(target_rough),
                             "target roughness must stay connected")
        self.assertEqual(support.upstream_plug(source_sg + ".surfaceShader"),
                         "%s.%s" % (target, vray.material_output))

        tgt_cc_cfg = self.loader.get_cc_target_config(vray.renderer)
        self.assertIsNotNone(tgt_cc_cfg)
        target_ccs = cmds.ls(type=tgt_cc_cfg.node_type) or []
        self.assertEqual(len(target_ccs), 1, target_ccs)
        tgt_cc = target_ccs[0]
        self._assert_converted_color_chain(
            src_base, src_rough, src_base_up, src_rough_up,
            lyr, lyr_inputs, cc, src_cc_cfg, cc_input_up,
            tgt_cc, tgt_cc_cfg,
        )

        done_path = os.path.join(self.temp_dir(), "roundtrip_done.ma")
        cmds.file(rename=done_path)
        cmds.file(save=True, type="mayaAscii")
        cmds.file(new=True, force=True)
        cmds.file(done_path, open=True, force=True)

        self.assertTrue(cmds.objExists(target))
        self.assertEqual(cmds.nodeType(target), "VRayMtl")
        self.assertEqual(support.upstream_plug(source_sg + ".surfaceShader"),
                         "%s.%s" % (target, vray.material_output))
        self.assertEqual(support.upstream_plug(target_base), src_base_up)
        self.assertIsNotNone(support.upstream_plug(target_rough))
        self._assert_converted_color_chain(
            src_base, src_rough, src_base_up, src_rough_up,
            lyr, lyr_inputs, cc, src_cc_cfg, cc_input_up,
            tgt_cc, tgt_cc_cfg,
        )

    def test_build_save_reopen_convert_direct_color_chain(self):
        vray = self._require("VRayMtl")
        src_cfg = self._require("aiStandardSurface")

        cmds.file(new=True, force=True)
        mat = support.build_material(
            self.loader, "aiStandardSurface", "rtd",
            {"baseColor": "C:/tex/rtd_base.png",
             "specularRoughness": "C:/tex/rtd_rough.png"},
            use_full_chain=False,
        )
        src_base = "%s.%s" % (mat, src_cfg.get_maya_attr("baseColor"))
        src_rough = "%s.%s" % (mat, src_cfg.get_maya_attr("specularRoughness"))
        src_base_up = support.upstream_plug(src_base)
        src_rough_up = support.upstream_plug(src_rough)
        self.assertIsNotNone(src_base_up)
        self.assertIsNotNone(src_rough_up)
        self.assertEqual(cmds.nodeType(src_base_up.split(".")[0]), "file")
        self.assertTrue(src_base_up.endswith(".outColor"))
        self.assertTrue(src_rough_up.endswith(".outAlpha"))
        self.assertEqual(cmds.ls(type="layeredTexture") or [], [])

        source_sgs = cmds.listConnections(
            "%s.%s" % (mat, src_cfg.material_output), type="shadingEngine") or []
        self.assertEqual(len(source_sgs), 1)
        source_sg = source_sgs[0]
        self.assertEqual(support.upstream_plug(source_sg + ".surfaceShader"),
                         "%s.%s" % (mat, src_cfg.material_output))

        path = os.path.join(self.temp_dir(), "roundtrip_direct.ma")
        cmds.file(rename=path)
        cmds.file(save=True, type="mayaAscii")

        cmds.file(new=True, force=True)
        self.assertFalse(cmds.objExists(mat))

        cmds.file(path, open=True, force=True)
        self.assertTrue(cmds.objExists(mat))
        self.assertEqual(cmds.nodeType(mat), "aiStandardSurface")
        self.assertEqual(support.upstream_plug(src_base), src_base_up)
        self.assertEqual(support.upstream_plug(src_rough), src_rough_up)
        self.assertEqual(support.upstream_plug(source_sg + ".surfaceShader"),
                         "%s.%s" % (mat, src_cfg.material_output))

        from material_convert.core.conversion.converter import MaterialConverter
        result = MaterialConverter(config=self.loader).convert(mat, "VRayMtl")
        self.assertTrue(result.converted, result.reason)
        self.assertEqual(result.total_sgs, 1)
        self.assertEqual(result.wired, 1)
        self.assertFalse(any("multi-hop" in issue for issue in result.issues),
                         result.issues)

        target = result.new_material
        target_base = "%s.%s" % (target, vray.get_maya_attr("baseColor"))
        target_rough = "%s.%s" % (target, vray.get_maya_attr("specularRoughness"))
        self.assertEqual(support.upstream_plug(target_base), src_base_up)
        self.assertEqual(support.upstream_plug(target_rough), src_rough_up)
        self.assertEqual(support.upstream_plug(source_sg + ".surfaceShader"),
                         "%s.%s" % (target, vray.material_output))
        self.assertEqual(support.upstream_plug(src_base), src_base_up)
        self.assertEqual(support.upstream_plug(src_rough), src_rough_up)
        self.assertEqual(cmds.ls(type="layeredTexture") or [], [])

        done_path = os.path.join(self.temp_dir(), "roundtrip_direct_done.ma")
        cmds.file(rename=done_path)
        cmds.file(save=True, type="mayaAscii")
        cmds.file(new=True, force=True)
        cmds.file(done_path, open=True, force=True)

        self.assertTrue(cmds.objExists(target))
        self.assertEqual(cmds.nodeType(target), "VRayMtl")
        self.assertEqual(support.upstream_plug(source_sg + ".surfaceShader"),
                         "%s.%s" % (target, vray.material_output))
        self.assertEqual(support.upstream_plug(target_base), src_base_up)
        self.assertEqual(support.upstream_plug(target_rough), src_rough_up)
        self.assertEqual(support.upstream_plug(src_base), src_base_up)
        self.assertEqual(support.upstream_plug(src_rough), src_rough_up)
        self.assertEqual(cmds.ls(type="layeredTexture") or [], [])
