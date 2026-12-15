"""Acceptance checks for editable texture builds."""
import unittest
from pathlib import Path

import support

cmds = support.cmds


@unittest.skipIf(cmds is None, "mayapy required")
class MaterialWorkflowLive(support.MayaTestCase):
    def setUp(self):
        super().setUp()
        self.loader = support.make_loader()
        if not support.is_plugin_loaded("mtoa"):
            self.skipTest("Arnold required")

    def test_edited_build_uses_correct_paths_and_can_be_undone_once(self):
        from material_convert.core.builder.batch_builder import BatchBuilder
        from material_convert.core.builder.context import BuilderContext
        from material_convert.core.texture.model import TextureScanModel
        from material_convert.core.texture.scanner import TextureScanner

        root = Path(self.temp_dir())
        for name in ("Cliff", "Pebble"):
            folder = root / name
            folder.mkdir()
            (folder / "rock_BaseColor_2K.png").touch()
        for name in ("BaseColor_4K", "Glossiness", "Roughness", "x17"):
            (root / "Cliff" / ("rock_" + name + ".png")).touch()
        dataset = TextureScanner().scan_candidates(
            str(root), recursive=True, separate_by_directory=True,
            group_resolution_variants=True)
        model = TextureScanModel(dataset)
        ids = {c.filename: c.id for c in dataset.candidates.values()
               if c.relative_dir == "Cliff"}
        cliff = dataset.candidates[ids["rock_Glossiness.png"]].group_id
        model.use_candidate(ids["rock_BaseColor_4K.png"])
        model.assign_channel(ids["rock_x17.png"], "Metallic", group_id=cliff)
        model.use_candidate(ids["rock_Glossiness.png"])
        plan = model.build_plan(skip_conflicts=True)
        self.assertEqual(len(plan.materials), 2)
        model.undo()
        self.assertEqual(model.build_plan(skip_conflicts=True).skipped_conflicts, [cliff])

        builder = BatchBuilder(BuilderContext(config_loader=self.loader))
        results = builder.build_all(plan.materials, "aiStandardSurface",
                                    use_full_chain=False, use_qss=False)
        self.assertTrue(all(r.built for r in results), [r.reason for r in results])
        self.assertEqual(len(results), 2)
        for group_id, result in zip(plan.group_ids, results):
            mat = result.new_material
            color = support.upstream_plug(mat + ".baseColor").split(".")[0]
            path = Path(cmds.getAttr(color + ".fileTextureName"))
            if group_id == cliff:
                self.assertEqual(path, root / "Cliff" / "rock_BaseColor_4K.png")
                rough = support.upstream_plug(mat + ".specularRoughness").split(".")[0]
                self.assertTrue(cmds.getAttr(rough + ".invert"))
                self.assertEqual(Path(cmds.getAttr(rough + ".fileTextureName")),
                                 root / "Cliff" / "rock_Glossiness.png")
                self.assertIsNotNone(support.upstream_plug(mat + ".metalness"))
            else:
                self.assertEqual(path, root / "Pebble" / "rock_BaseColor_2K.png")
        cmds.undo()
        self.assertFalse(any(cmds.objExists(r.new_material) for r in results))
