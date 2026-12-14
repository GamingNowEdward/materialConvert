"""Acceptance checks for the read-only preview and editable texture builds."""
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

    def _surface(self, source, name):
        sg = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name=name)
        cmds.connectAttr(source + ".outColor", sg + ".surfaceShader", force=True)
        return sg

    def test_preview_leaves_scene_and_undo_queue_intact(self):
        if not support.is_plugin_loaded("vrayformaya"):
            self.skipTest("V-Ray required")
        src = support.create_material("VRayMtl", "previewSource")
        peer = support.create_material("VRayMtl", "sharedConsumer")
        texture = cmds.shadingNode("file", asTexture=True, name="sharedAlpha")
        cmds.setAttr(texture + ".alphaIsLuminance", False)
        for mat in (src, peer):
            cmds.setAttr(mat + ".useRoughness", 0)
            cmds.connectAttr(texture + ".outAlpha", mat + ".reflectionGlossiness")
        sgs = [self._surface(src, "previewSG%d" % n) for n in (1, 2)]
        cmds.select(peer, replace=True)

        def snapshot():
            return (
                sorted(cmds.ls(uuid=True)),
                tuple(support.upstream_plug(sg + "." + attr) for sg in sgs
                      for attr in ("surfaceShader", "displacementShader")),
                cmds.getAttr(texture + ".alphaIsLuminance"),
                cmds.ls(selection=True),
                cmds.undoInfo(query=True, undoName=True),
                cmds.undoInfo(query=True, undoQueueEmpty=True),
                cmds.undoInfo(query=True, redoQueueEmpty=True),
                cmds.file(query=True, modified=True),
            )

        before = snapshot()
        row = self._preview(src, "aiStandardSurface")
        self.assertEqual(snapshot(), before)
        self.assertEqual(row.status.lower(), "warning")
        self.assertIn("sharedAlpha", str(row))
        self.assertIn("previewSG1", str(row))
        self.assertIn("previewSG2", str(row))

        cmds.setAttr(sgs[1] + ".surfaceShader", lock=True)
        before = snapshot()
        blocked = self._preview(src, "aiStandardSurface")
        self.assertEqual(snapshot(), before)
        self.assertEqual(blocked.status.lower(), "blocked")

    def _preview(self, material, target):
        from core.converter import MaterialConverter

        converter = MaterialConverter(config=self.loader)
        return converter.preview_conversion([material], target).materials[0]

    def test_replaced_source_is_skipped_and_other_material_converts(self):
        from core.converter import MaterialConverter

        converter = MaterialConverter(config=self.loader)
        first = support.create_material("aiStandardSurface", "first")
        second = support.create_material("aiStandardSurface", "second")
        sg = self._surface(second, "secondSG")
        target = "aiOpenPBRSurface"
        if not cmds.pluginInfo("mtoa", query=True, loaded=True):
            self.skipTest("Requires Arnold")
        report = converter.preview_conversion([first, second], target)
        cmds.delete(first)
        self.assertEqual(support.create_material("aiStandardSurface", first), first)

        stale, valid = converter.convert_preview(report, [first, second], target)

        self.assertTrue(stale.skipped, stale.reason)
        self.assertIn("UUID", stale.reason)
        self.assertTrue(valid.converted, valid.reason)
        self.assertEqual(support.upstream_plug(sg + ".surfaceShader"),
                         valid.new_material + ".outColor")
        cmds.undo()
        self.assertEqual(support.upstream_plug(sg + ".surfaceShader"),
                         second + ".outColor")
        self.assertFalse(cmds.objExists(valid.new_material))

    def test_preview_legacy_normal_does_not_create_file_or_uv_nodes(self):
        if not support.is_plugin_loaded("redshift4maya"):
            self.skipTest("Redshift required")
        mat = support.create_material("RedshiftMaterial", "legacyPreview")
        self._surface(mat, "legacySG")
        normal = cmds.shadingNode("RedshiftNormalMap", asTexture=True, name="legacyNormal")
        cmds.setAttr(normal + ".tex0", "C:/tex/legacy_nrm.png", type="string")
        cmds.connectAttr(normal + ".outDisplacementVector", mat + ".bump_input")
        nodes = sorted(cmds.ls(uuid=True))
        result = self._preview(mat, "aiStandardSurface")
        self.assertEqual(sorted(cmds.ls(uuid=True)), nodes)
        self.assertNotEqual(result.status, "Blocked", result.reasons)
        self.assertIn("legacy", str(result).lower())

    def test_edited_build_uses_correct_paths_and_can_be_undone_once(self):
        from core.batch_builder import BatchBuilder
        from core.builder_context import BuilderContext
        from core.texture_model import TextureScanModel
        from core.texture_scanner import TextureScanner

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
