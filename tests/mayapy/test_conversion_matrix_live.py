"""Cross-material conversion matrix: every available source material type is
converted to every other, and every mapped common attribute is checked.

The plain (non-inverted) mapping is asserted here, so a V-Ray source is forced
into roughness mode (useRoughness=1) to keep glossiness channels direct; the
glossiness inversion itself is covered in test_conversion_special_live.py.
Renderer plugins that are not installed are filtered out generically (the matrix
widens automatically once a renderer is installed).
"""

from __future__ import annotations

import unittest

import support

cmds = support.cmds


@unittest.skipIf(cmds is None, "mayapy required")
class CrossConversionMatrix(support.MayaTestCase):

    @classmethod
    def setUpClass(cls):
        cls.loader = support.make_loader()
        cls.configs = support.available_material_configs(cls.loader)

    def test_every_pair_maps_every_attribute(self):
        self.assertGreaterEqual(
            len(self.configs), 2,
            "need at least two available renderers for cross conversion")
        pairs = 0
        for src in self.configs:
            for tgt in self.configs:
                if src.node_type == tgt.node_type:
                    continue
                with self.subTest(src=src.node_type, tgt=tgt.node_type):
                    self._check_pair(src, tgt)
                pairs += 1
        if len(self.configs) == 7:
            self.assertEqual(pairs, 42)
        self.assertGreater(pairs, 0)

    def _check_pair(self, src, tgt):
        from material_convert.core.conversion.converter import MaterialConverter

        cmds.file(new=True, force=True)
        converter = MaterialConverter(config=self.loader)

        mat = support.create_material(src.node_type, "srcMat")
        # Keep the direct mapping: V-Ray roughness mode stores roughness, not glossiness.
        if cmds.objExists(mat + ".useRoughness"):
            cmds.setAttr(mat + ".useRoughness", 1)

        source_values = support.populate_material(mat, src, self.loader.get_common_attrs())
        self.assertTrue(source_values, "no source material attributes set for %s" % src.node_type)
        factor = support.emission_scale_factor(src, tgt)

        result = converter.convert(mat, tgt.node_type)
        self.assertTrue(result.created, result.reason)
        self.assertTrue(result.converted, result.reason)
        target = result.new_material
        for forbidden in ("multiplyDivide", "reverse", "multDoubleLinear"):
            self.assertEqual(
                cmds.ls(type=forbidden) or [], [],
                "converter created forbidden %s node for %s -> %s"
                % (forbidden, src.node_type, tgt.node_type))

        checked = 0
        for common_attr, (src_value, _src_type) in source_values.items():
            if common_attr == "baseColorWeight" and tgt.metallic_model:
                src_value *= 1 - source_values.get("metallic", (0,))[0]
            tgt_attr = tgt.get_maya_attr(common_attr)
            if not tgt_attr:
                continue
            tgt_plug = "%s.%s" % (target, tgt_attr)
            self.assertTrue(
                cmds.objExists(tgt_plug),
                "target plug missing for %s: %s" % (common_attr, tgt_plug))
            tgt_type = cmds.getAttr(tgt_plug, type=True)
            # VRayMtl stores effective emission in a single color input.
            if (common_attr == "emissionColor" and tgt.node_type == "VRayMtl"
                    and "emissionWeight" in source_values):
                weight, _ = source_values["emissionWeight"]
                src_value = tuple(channel * weight * factor for channel in src_value)
            elif common_attr == "emissionWeight":
                src_value = src_value * factor
            places = 4 if common_attr in ("emissionColor", "emissionWeight") else 5
            expected = support.expected_target_value(src_value, tgt_type)
            actual = support.read_plug_value(tgt_plug)
            support.assert_plug_equal(
                self, actual, expected,
                "%s -> %s | %s (%s): got %r want %r"
                % (src.node_type, tgt.node_type, common_attr, tgt_attr, actual, expected),
                places=places)
            checked += 1

        if (src.folds_weight("emissionColor")
                and not tgt.folds_weight("emissionColor")):
            weight_attr = tgt.get_maya_attr("emissionWeight")
            color_attr = tgt.get_maya_attr("emissionColor")
            if weight_attr and color_attr:
                source_color = source_values["emissionColor"][0]
                pure_black = all(float(channel) == 0.0 for channel in source_color)
                expected_weight = 0.0 if pure_black else factor
                actual_weight = support.read_plug_value(
                    "%s.%s" % (target, weight_attr))
                support.assert_plug_equal(
                    self, actual_weight, (expected_weight,),
                    "folded emission weight %s -> %s" % (src.node_type, tgt.node_type),
                    places=4)
                checked += 1

        self.assertGreater(
            checked, 0,
            "no attributes compared for %s -> %s" % (src.node_type, tgt.node_type))
