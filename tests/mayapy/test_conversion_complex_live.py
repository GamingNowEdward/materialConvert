"""Live conversion of complex, Builder-built texture architectures.

Each available source renderer is built with the full Builder pipeline
(``file -> CC -> layeredTexture`` for colour, ``file -> ramp`` for roughness) and
converted to every other material.  Cross-renderer colour chains through the
layeredTexture replace the source CC in place: one target CC is created, the
layeredTexture stays in place (no clone), the old CC keeps its input
disconnected, and both source and target materials use the same final
layeredTexture plug.  Same-renderer conversions reuse the existing layered chain
unchanged.  Roughness stays connected and the shading engine is rewired in both
cases.
"""

from __future__ import annotations

import unittest

import support

cmds = support.cmds


@unittest.skipIf(cmds is None, "mayapy required")
class ComplexConversionLive(support.MayaTestCase):

    @classmethod
    def setUpClass(cls):
        cls.loader = support.make_loader()
        cls.configs = support.available_material_configs(cls.loader)

    def test_builder_built_chains_convert_across_renderers(self):
        checked = 0
        for src in self.configs:
            for tgt in self.configs:
                if src.node_type == tgt.node_type:
                    continue
                with self.subTest(src=src.node_type, tgt=tgt.node_type):
                    if self._check(src, tgt):
                        checked += 1
        self.assertGreater(checked, 0)

    def _check(self, src, tgt):
        from material_convert.core.conversion.converter import MaterialConverter

        cmds.file(new=True, force=True)
        mat = support.build_material(
            self.loader, src.node_type, "cx",
            {"baseColor": "C:/tex/cx_base.png",
             "specularRoughness": "C:/tex/cx_rough.png"},
            use_full_chain=True,
        )
        src_base = "%s.%s" % (mat, src.get_maya_attr("baseColor"))
        src_rough = "%s.%s" % (mat, src.get_maya_attr("specularRoughness"))
        src_base_up = support.upstream_plug(src_base)
        src_rough_up = support.upstream_plug(src_rough)
        self.assertIsNotNone(src_base_up)
        self.assertIsNotNone(src_rough_up)

        lyr = src_base_up.split(".")[0]
        self.assertEqual(cmds.nodeType(lyr), "layeredTexture")
        src_cc_cfg = self.loader.get_cc_target_config(src.renderer)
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
            "%s.%s" % (mat, src.material_output), type="shadingEngine") or []
        self.assertEqual(len(source_sgs), 1)
        source_sg = source_sgs[0]
        source_slot = self.loader.get_renderer_slots(src.renderer)[0]
        self.assertEqual(support.upstream_plug(source_sg + "." + source_slot),
                         "%s.%s" % (mat, src.material_output))

        result = MaterialConverter(config=self.loader).convert(mat, tgt.node_type)
        self.assertTrue(result.converted, result.reason)
        target = result.new_material
        target_base = "%s.%s" % (target, tgt.get_maya_attr("baseColor"))
        target_rough = "%s.%s" % (target, tgt.get_maya_attr("specularRoughness"))

        # shading engine rewired to the new material in every case
        self.assertEqual(result.total_sgs, 1)
        self.assertEqual(result.wired, 1)
        target_slot = self.loader.get_renderer_slots(tgt.renderer)[0]
        self.assertEqual(support.upstream_plug(source_sg + "." + target_slot),
                         "%s.%s" % (target, tgt.material_output))
        if source_slot != target_slot:
            self.assertIsNone(support.upstream_plug(source_sg + "." + source_slot))

        # roughness stays connected; its source ramp is reused
        self.assertEqual(support.upstream_plug(target_rough), src_rough_up)
        # the intermediate layeredTexture is reused and the target uses the
        # same final plug as the source material
        self.assertEqual(support.upstream_plug(target_base), src_base_up)
        self.assertEqual(set(cmds.ls(type="layeredTexture") or []), {lyr})
        self.assertTrue(cmds.objExists(cc))
        self.assertEqual(support.upstream_plug(src_base), src_base_up)
        self.assertEqual(support.upstream_plug(src_rough), src_rough_up)

        if src.renderer == tgt.renderer:
            # same renderer: reuse the original layered chain directly, no CC
            # conversion, no clone and no multi-hop issue
            self.assertEqual(
                [support.upstream_plug("%s.inputs[%d].color" % (lyr, index))
                 for index in range(3)],
                lyr_inputs,
            )
            self.assertEqual(
                support.upstream_plug("%s.%s" % (cc, src_cc_cfg.input)),
                cc_input_up)
            self.assertEqual(set(cmds.ls(type=src_cc_cfg.node_type) or []), {cc})
            self.assertFalse(
                any("multi-hop" in issue for issue in result.issues),
                "same-renderer conversion must not report multi-hop: %r" % (result.issues,),
            )
        else:
            # cross renderer: in-place CC replacement redirects the layered
            # input to one new target CC; old CC is kept with input disconnected
            self.assertFalse(
                any("multi-hop" in issue for issue in result.issues),
                "in-place CC conversion must not report multi-hop: %r" % (result.issues,),
            )
            tgt_cc_cfg = self.loader.get_cc_target_config(tgt.renderer)
            self.assertIsNotNone(tgt_cc_cfg)
            target_ccs = [
                node for node in (cmds.ls(type=tgt_cc_cfg.node_type) or [])
                if node != cc
            ]
            self.assertEqual(len(target_ccs), 1, target_ccs)
            tgt_cc = target_ccs[0]
            expected_lyr_inputs = list(lyr_inputs)
            expected_lyr_inputs[1] = "%s.%s" % (
                tgt_cc, tgt_cc_cfg.output)
            self.assertEqual(
                [support.upstream_plug("%s.inputs[%d].color" % (lyr, index))
                 for index in range(3)],
                expected_lyr_inputs,
            )
            self.assertIsNone(
                support.upstream_plug("%s.%s" % (cc, src_cc_cfg.input)))
            self.assertEqual(
                support.upstream_plug("%s.%s" % (tgt_cc, tgt_cc_cfg.input)),
                cc_input_up)
            self.assertEqual(set(cmds.ls(type=src_cc_cfg.node_type) or []), {cc})
        return True

    def test_vray_complex_roughness_chain_inverted_at_target_edge(self):
        vray = self.loader.get_material_config("VRayMtl")
        arnold = self.loader.get_material_config("aiStandardSurface")
        if vray is None or arnold is None:
            self.skipTest("VRayMtl / aiStandardSurface config missing")

        cmds.file(new=True, force=True)
        mat = support.build_material(
            self.loader, "VRayMtl", "cxg",
            {"specularRoughness": "C:/tex/cxg_rough.png"},
            use_full_chain=True,
        )
        cmds.setAttr(mat + ".useRoughness", 0)

        from material_convert.core.conversion.converter import MaterialConverter
        result = MaterialConverter(config=self.loader).convert(mat, "aiStandardSurface")
        self.assertTrue(result.converted, result.reason)
        target = result.new_material

        up = support.upstream_plug("%s.specularRoughness" % target)
        self.assertIsNotNone(up)
        rev = up.split(".")[0]
        self.assertEqual(cmds.nodeType(rev), "reverse")
        # the ramp (source chain) is reused behind the reverse node
        rev_in = support.upstream_plug(rev + ".inputX")
        self.assertEqual(cmds.nodeType(rev_in.split(".")[0]), "ramp")
        # source chain untouched
        self.assertIsNotNone(support.upstream_plug("%s.reflectionGlossiness" % mat))
