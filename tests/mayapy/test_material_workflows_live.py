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
        from material_convert.core.converter import MaterialConverter

        converter = MaterialConverter(config=self.loader)
        return converter.preview_conversion([material], target).materials[0]

    def test_replaced_source_is_skipped_and_other_material_converts(self):
        from material_convert.core.converter import MaterialConverter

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

    def test_arnold_strength_recheck_skips_only_changed_material(self):
        from material_convert.core.converter import MaterialConverter
        from material_convert.core.logger import Logger

        if not support.is_plugin_loaded("redshift4maya"):
            self.skipTest("Redshift required")
        target = "RedshiftOpenPBRMaterial"
        if target not in cmds.allNodeTypes():
            self.skipTest("Redshift OpenPBR required")
        log = Logger()
        converter = MaterialConverter(config=self.loader, logger=log)
        materials, normals, groups, files = [], [], [], []
        for name in ("changed", "stable"):
            mat = support.create_material("aiStandardSurface", name)
            materials.append(mat)
            groups.append(self._surface(mat, name + "SG"))
            normal = cmds.shadingNode("aiNormalMap", asUtility=True)
            normals.append(normal)
            texture = cmds.shadingNode("file", asTexture=True)
            files.append(texture)
            cmds.connectAttr(texture + ".outColor", normal + ".input")
            cmds.connectAttr(normal + ".outValue", mat + ".normalCamera")
            cmds.setAttr(normal + ".strength", 0.37)

        report = converter.preview_conversion(materials, target)
        for item in report.materials:
            self.assertEqual(item.status, "Ready", item.reasons)
            self.assertAlmostEqual(item.state["normal"]["scale"], 0.37, places=5)
        self.assertFalse(any("bumpHeight" in r.message for r in log.poll(0)))

        cmds.setAttr(normals[0] + ".strength", 0.62)
        skipped, converted = converter.convert_preview(report, materials, target)
        self.assertTrue(skipped.skipped, skipped.reason)
        self.assertIn("scale changed", skipped.reason)
        self.assertTrue(cmds.isConnected(materials[0] + ".outColor",
                                         groups[0] + ".surfaceShader"))
        self.assertTrue(converted.converted, converted.reason)
        plug = support.upstream_plug(converted.new_material + ".geometry_normal")
        self.assertTrue(plug)
        node = plug.split(".")[0]
        self.assertEqual(cmds.nodeType(node), "RedshiftBumpMap")
        self.assertAlmostEqual(cmds.getAttr(node + ".scale"), 0.37, places=5)
        self.assertEqual(cmds.getAttr(node + ".inputType"), 1)
        self.assertTrue(cmds.isConnected(files[1] + ".outColor", node + ".input"))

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
        from material_convert.core.batch_builder import BatchBuilder
        from material_convert.core.builder_context import BuilderContext
        from material_convert.core.texture_model import TextureScanModel
        from material_convert.core.texture_scanner import TextureScanner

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
