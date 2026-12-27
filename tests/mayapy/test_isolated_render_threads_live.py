"""Live/offline tests for scripts/isolated_render_threads.py.

No render process is launched here.  Pure tests cover the RenderMan hook command
rewriting, idempotence, evidence parsing, isolation copy safety, and command/env
construction.  Maya tests prepare real throwaway scenes under temporary
directories and verify hook readback and source-preservation invariants.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import tempfile
import unittest

import support

cmds = support.cmds


def _load_tool():
    path = os.path.join(support.PROJECT_ROOT, "scripts", "isolated_render_threads.py")
    spec = importlib.util.spec_from_file_location(
        "materialconvert_isolated_render_threads_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


TOOL = _load_tool()


def _file_sha(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _decoded_hook_source(mel):
    if not (mel.startswith('python("') and mel.endswith('")')):
        raise AssertionError("hook MEL must use python(...) syntax")
    bootstrap = mel[len('python("'):-2]
    match = re.search(r"b64decode\('([A-Za-z0-9+/=]+)'\)", bootstrap)
    if not match:
        raise AssertionError("hook MEL bootstrap does not embed base64 source")
    return base64.b64decode(match.group(1)).decode("utf-8")


def _make_fake_rfm_render():
    calls = []

    def original(command):
        calls.append(command)
        return "called:" + command

    module = type("FakeRfmRender", (), {})()
    module.rman_cmd = original
    module.calls = calls
    module.original = original
    return module


class RenderThreadPolicyTests(unittest.TestCase):

    def test_limit_validation(self):
        for value in (1, 10, 20):
            self.assertEqual(TOOL.validate_thread_limit(value), value)
        for value in (0, -1, 21, True, False, 1.5, "20", None):
            with self.subTest(value=value):
                with self.assertRaises((TypeError, ValueError)):
                    TOOL.validate_thread_limit(value)

    def test_render_command_appends_or_confirms_existing_flags(self):
        base = "render -blocking 1 -s 1 -e 1 -camera cam scene.ma"
        self.assertEqual(TOOL.render_command_with_thread_limit(base, 20),
                         base + " -numThreads 20")
        matching = [
            "render -blocking 1 -numThreads 20 scene.ma",
            "render -blocking 1 -t 20 scene.ma",
            "render -blocking 1 -numThreads=20 scene.ma",
            "render -blocking 1 -t=20 scene.ma",
            "render -blocking 1 -t20 scene.ma",
            'render "C:/path with space/scene.ma" -numThreads 20 -t 20',
        ]
        for command in matching:
            with self.subTest(command=command):
                self.assertEqual(TOOL.render_command_with_thread_limit(command, 20), command)

    def test_non_render_commands_are_untouched(self):
        for command in ("ctxOpen -variant ris scene.ma",
                        "setCropWindow 0 1 0 1",
                        "nodeDescBegin -name test",
                        "renderOther -numThreads 99"):
            with self.subTest(command=command):
                self.assertEqual(TOOL.render_command_with_thread_limit(command, 20), command)

    def test_conflicting_or_unverifiable_flags_stop(self):
        bad_commands = [
            "render -numThreads 8 scene.ma",
            "render -t 8 scene.ma",
            "render -numThreads 20 -t 8 scene.ma",
            "render -numThreads scene.ma",
            "render -t",
            "render -numThreads=abc scene.ma",
            "render -t=0 scene.ma",
            "render -t-4 scene.ma",
            'render "unterminated scene.ma',
        ]
        for command in bad_commands:
            with self.subTest(command=command):
                with self.assertRaises(RuntimeError):
                    TOOL.render_command_with_thread_limit(command, 20)

    def test_embedded_hook_is_self_contained_and_never_uses_sys_path(self):
        mel = TOOL.thread_hook_mel(20)
        source = _decoded_hook_source(mel)
        self.assertIn("MATERIALCONVERT", source)
        self.assertNotIn("sys.path", source)
        self.assertNotIn("light_lab", source)
        self.assertNotIn("material_convert", source)
        self.assertIn("def install_thread_limit", source)
        self.assertIn("_materialconvert_thread_limit", source)
        with self.assertRaises(ValueError):
            TOOL.thread_hook_mel(0)
        with self.assertRaises(ValueError):
            TOOL.thread_hook_mel(21)

    def test_embedded_hook_wraps_once_and_rewrites_render_only(self):
        limit = 20
        mel = TOOL.thread_hook_mel(limit)
        source = _decoded_hook_source(mel)
        executable = re.sub(
            r"\ninstall_thread_limit\(\d+\)\s*$",
            "\ninstall_thread_limit(%d, _fake_rfm)\n" % limit,
            source)
        self.assertIn("_fake_rfm", executable)
        fake = _make_fake_rfm_render()
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            exec(compile(executable, "<test-hook>", "exec"),
                 {"_fake_rfm": fake})
            installed = fake.rman_cmd
            self.assertIsNot(installed, fake.original)
            self.assertEqual(getattr(installed, "_materialconvert_thread_limit"), limit)

            rewritten = installed("render -blocking 1 -camera cam scene.ma")
            self.assertEqual(
                rewritten, "called:render -blocking 1 -camera cam scene.ma -numThreads 20")
            self.assertEqual(fake.calls[-1],
                             "render -blocking 1 -camera cam scene.ma -numThreads 20")

            untouched = installed("ctxOpen -variant ris")
            self.assertEqual(untouched, "called:ctxOpen -variant ris")
            self.assertEqual(fake.calls[-1], "ctxOpen -variant ris")

            confirmed = installed("render -blocking 1 -t 20 scene.ma")
            self.assertEqual(confirmed, "called:render -blocking 1 -t 20 scene.ma")
            self.assertEqual(fake.calls[-1], "render -blocking 1 -t 20 scene.ma")

            with self.assertRaises(RuntimeError):
                installed("render -t 8 scene.ma")
            self.assertEqual(len(fake.calls), 3)
        self.assertIn("MATERIALCONVERT_RMAN_THREAD_HOOK_INSTALLED=20", output.getvalue())
        self.assertIn("MATERIALCONVERT_RMAN_THREAD_LIMIT_COMMAND=20", output.getvalue())

    def test_repeated_hook_execution_is_idempotent_not_nested(self):
        limit = 20
        source = _decoded_hook_source(TOOL.thread_hook_mel(limit))
        executable = re.sub(
            r"\ninstall_thread_limit\(\d+\)\s*$",
            "\ninstall_thread_limit(%d, _fake_rfm)\n" % limit,
            source)
        fake = _make_fake_rfm_render()
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            exec(compile(executable, "<test-hook>", "exec"), {"_fake_rfm": fake})
            first_wrapper = fake.rman_cmd
            exec(compile(executable, "<test-hook>", "exec"), {"_fake_rfm": fake})
        self.assertIs(fake.rman_cmd, first_wrapper)
        self.assertEqual(output.getvalue().count("HOOK_INSTALLED=20"), 1)
        result = fake.rman_cmd("render scene.ma")
        self.assertEqual(result, "called:render scene.ma -numThreads 20")
        self.assertEqual(len(fake.calls), 1)
        self.assertNotIn("-numThreads 20 -numThreads 20", fake.calls[0])

    def test_different_limit_hook_stops_instead_of_renesting(self):
        source = _decoded_hook_source(TOOL.thread_hook_mel(20))
        executable = re.sub(
            r"\ninstall_thread_limit\(\d+\)\s*$",
            "\ninstall_thread_limit(20, _fake_rfm)\n", source)
        other_source = _decoded_hook_source(TOOL.thread_hook_mel(10))
        other_executable = re.sub(
            r"\ninstall_thread_limit\(\d+\)\s*$",
            "\ninstall_thread_limit(10, _fake_rfm)\n", other_source)
        fake = _make_fake_rfm_render()
        with contextlib.redirect_stdout(io.StringIO()):
            exec(compile(executable, "<test-hook>", "exec"), {"_fake_rfm": fake})
            with self.assertRaises(RuntimeError):
                exec(compile(other_executable, "<test-hook>", "exec"),
                     {"_fake_rfm": fake})
        self.assertEqual(getattr(fake.rman_cmd, "_materialconvert_thread_limit"), 20)

    def test_renderman_evidence_requires_all_observed_counts_within_limit(self):
        good = ("Rendering with RIS at 256x256 pixels, 64 maxsamples, 20 render threads.\n"
                "Rendering with RIS at 256x256 pixels, 64 maxsamples, 12 render threads.\n")
        result = TOOL.parse_renderman_thread_evidence(good, 20)
        self.assertTrue(result["ok"])
        self.assertEqual(result["observed_render_threads"], [20, 12])
        over = "Rendering with RIS at 256x256 pixels, 64 maxsamples, 21 render threads.\n"
        result = TOOL.parse_renderman_thread_evidence(over, 20)
        self.assertFalse(result["ok"])
        self.assertIn("exceed", result["reason"])
        result = TOOL.parse_renderman_thread_evidence("render finished\n", 20)
        self.assertFalse(result["ok"])
        self.assertIn("no RenderMan", result["reason"])
        marker_over = ("Rendering with RIS at 128x128 pixels, 4 maxsamples, 20 render threads.\n"
                       "MATERIALCONVERT_RMAN_THREAD_LIMIT_COMMAND=24 render scene.ma\n")
        self.assertFalse(TOOL.parse_renderman_thread_evidence(marker_over, 20)["ok"])

    def test_redshift_and_exr_evidence_parsers(self):
        self.assertTrue(TOOL.parse_redshift_thread_evidence(
            "Various systems will use up to 20 threads\n", 20)["ok"])
        self.assertFalse(TOOL.parse_redshift_thread_evidence(
            "Various systems will use up to 21 threads\n", 20)["ok"])
        self.assertFalse(TOOL.parse_redshift_thread_evidence("no line\n", 20)["ok"])
        self.assertTrue(TOOL.parse_exr_thread_evidence(
            "arnold", "    arnold/threads: 20\n", 20)["ok"])
        self.assertFalse(TOOL.parse_exr_thread_evidence(
            "arnold", "    arnold/threads: 24\n", 20)["ok"])
        self.assertTrue(TOOL.parse_exr_thread_evidence(
            "vray", '    vrayInfo/threads: "20"\n', 20)["ok"])
        self.assertFalse(TOOL.parse_exr_thread_evidence(
            "vray", '    vrayInfo/threads: "24"\n', 20)["ok"])
        self.assertFalse(TOOL.parse_exr_thread_evidence(
            "arnold", "no metadata\n", 20)["ok"])
        with self.assertRaises(ValueError):
            TOOL.validate_render_thread_evidence("unknown", "", 20)

    def test_command_and_environment_contract(self):
        base_env = {"PATH": "x"}
        redshift_env = TOOL.render_environment("redshift", 12, base_env)
        self.assertEqual(redshift_env["REDSHIFT_CPUAFFINITY"], "12")
        self.assertNotIn("REDSHIFT_CPUAFFINITY", base_env)
        for renderer in ("arnold", "vray"):
            self.assertEqual(TOOL.render_environment(renderer, 12, base_env), base_env)
        with self.assertRaises(RuntimeError) as missing:
            TOOL.render_environment("renderman", 12, base_env)
        self.assertIn("rendermanRenderer.xml", str(missing.exception))
        self.assertIn("RMANTREE", str(missing.exception))
        arnold = TOOL.build_render_command(
            "arnold", "Render.exe", "iso.ma", 13, ["-s", "1"])
        self.assertEqual(
            arnold,
            ["Render.exe", "-r", "arnold", "-ai:threads", "13", "-s", "1", "iso.ma"])
        vray = TOOL.build_render_command(
            "vray", "Render.exe", "iso.ma", 14, ["-s", "1"])
        self.assertEqual(
            vray,
            ["Render.exe", "-r", "vray", "-threads", "14", "-s", "1", "iso.ma"])
        renderman = TOOL.build_render_command(
            "renderman", "Render.exe", "iso.ma", 15, ["-cam", "cam"])
        self.assertEqual(
            renderman, ["Render.exe", "-r", "renderman", "-cam", "cam", "iso.ma"])
        redshift = TOOL.build_render_command(
            "redshift", "Render.exe", "iso.ma", 16)
        self.assertEqual(
            redshift, ["Render.exe", "-r", "redshift", "iso.ma"])
        with self.assertRaises(ValueError):
            TOOL.build_render_command("unknown", "Render.exe", "iso.ma", 12)

    def test_renderman_description_resolution_uses_env_and_plugin_paths(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            rfm_root = os.path.join(temp_dir, "RenderManForMaya-test")
            etc_dir = os.path.join(rfm_root, "etc")
            plugins_dir = os.path.join(rfm_root, "plug-ins")
            os.makedirs(etc_dir)
            os.makedirs(plugins_dir)
            description_file = os.path.join(
                etc_dir, TOOL.RENDERMAN_DESCRIPTION_FILENAME)
            with open(description_file, "w", encoding="utf-8") as handle:
                handle.write("<renderer/>")
            plugin_file = os.path.join(plugins_dir, "RenderMan_for_Maya.py")
            with open(plugin_file, "w", encoding="utf-8") as handle:
                handle.write("# test plugin\n")
            self.assertEqual(
                TOOL.find_renderman_description_dir(
                    env={}, plugin_paths=[plugin_file]), etc_dir)
            self.assertEqual(
                TOOL.find_renderman_description_dir(
                    env={"MAYA_PLUG_IN_PATH": plugins_dir}), etc_dir)
            self.assertEqual(
                TOOL.find_renderman_description_dir(
                    env={"RFMTREE": rfm_root}), etc_dir)
            fake_cmds = type("FakePluginInfoCmds", (), {
                "pluginInfo": staticmethod(
                    lambda name, query=False, path=False: plugin_file
                    if query and path else False)
            })()
            self.assertEqual(
                TOOL.find_renderman_description_dir(
                    env={}, cmds=fake_cmds, plugin_name="RenderMan_for_Maya"),
                etc_dir)

            env = TOOL.render_environment(
                "renderman", 12,
                base_env={"PATH": "x", "RFMTREE": rfm_root,
                          "MAYA_RENDER_DESC_PATH": os.path.join(temp_dir, "other")})
            entries = env["MAYA_RENDER_DESC_PATH"].split(os.pathsep)
            self.assertIn(os.path.normpath(os.path.join(temp_dir, "other")), entries)
            self.assertIn(os.path.normpath(etc_dir), entries)

            # RMANTREE sibling resolution also works without a hard-coded path.
            server_root = os.path.join(temp_dir, "RenderManProServer-test")
            os.makedirs(os.path.join(server_root, "etc"))
            self.assertEqual(
                TOOL.find_renderman_description_dir(
                    env={"RMANTREE": server_root,
                         "RFMTREE": "",
                         "MAYA_PLUG_IN_PATH": "",
                         "MAYA_RENDER_DESC_PATH": ""}),
                etc_dir)
            with self.assertRaises(RuntimeError):
                TOOL.render_environment(
                    "renderman", 12,
                    base_env={"PATH": "x", "RFMTREE": os.path.join(temp_dir, "missing")},
                    description_dir=os.path.join(temp_dir, "missing"))

    def test_script_has_no_hardcoded_machine_install_paths(self):
        path = os.path.join(support.PROJECT_ROOT, "scripts", "isolated_render_threads.py")
        with open(path, "r", encoding="utf-8") as handle:
            source = handle.read()
        self.assertNotIn("Program Files", source)
        self.assertNotIn("C:\\", source)
        self.assertIn(TOOL.RENDERMAN_DESCRIPTION_FILENAME, source)

    def test_run_refuses_renderman_when_description_is_missing_before_spawn(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            run_dir = os.path.join(temp_dir, "run")
            os.makedirs(run_dir)
            source = os.path.join(temp_dir, "source.ma")
            isolated = os.path.join(run_dir, "isolated.ma")
            with open(source, "w", encoding="utf-8") as handle:
                handle.write("// source\n")
            with open(isolated, "w", encoding="utf-8") as handle:
                handle.write("// isolated\n")
            hook = TOOL.thread_hook_mel(20)
            report = {
                "schema": TOOL.REPORT_SCHEMA,
                "status": "prepared",
                "renderer": "renderman",
                "limit": 20,
                "source_scene": source,
                "source_sha256_before": _file_sha(source),
                "source_sha256_after": _file_sha(source),
                "source_scene_unchanged": True,
                "run_dir": run_dir,
                "isolated_scene": isolated,
                "isolated_sha256": _file_sha(isolated),
                "scene_readback": {"preRenderMel": hook, "preMel": hook},
                "hook": {
                    "limit": 20,
                    "hook_mel": hook,
                    "attributes": ["preRenderMel", "preMel"],
                    "readback": {"preRenderMel": hook, "preMel": hook},
                },
                "renderer_description_dir": None,
            }
            report_path = os.path.join(temp_dir, "report.json")
            with open(report_path, "w", encoding="utf-8") as handle:
                json.dump(report, handle)
            log_path = os.path.join(temp_dir, "render.log")
            with self.assertRaises(RuntimeError) as missing:
                TOOL.run_isolated_render(
                    report_path, os.path.join(temp_dir, "missing_Render.exe"),
                    log_path, base_env={"PATH": "x"})
            self.assertIn("rendermanRenderer.xml", str(missing.exception))
            self.assertFalse(os.path.exists(log_path),
                             "no render process may start without description")

    def test_run_passes_resolved_description_path_to_child_environment(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            run_dir = os.path.join(temp_dir, "run")
            os.makedirs(run_dir)
            etc_dir = os.path.join(temp_dir, "rfm", "etc")
            os.makedirs(etc_dir)
            with open(os.path.join(etc_dir, TOOL.RENDERMAN_DESCRIPTION_FILENAME),
                      "w", encoding="utf-8") as handle:
                handle.write("<renderer/>")
            source = os.path.join(temp_dir, "source.ma")
            isolated = os.path.join(run_dir, "isolated.ma")
            with open(source, "w", encoding="utf-8") as handle:
                handle.write("// source\n")
            with open(isolated, "w", encoding="utf-8") as handle:
                handle.write("// isolated\n")
            hook = TOOL.thread_hook_mel(20)
            report = {
                "schema": TOOL.REPORT_SCHEMA,
                "status": "prepared",
                "renderer": "renderman",
                "limit": 20,
                "source_scene": source,
                "source_sha256_before": _file_sha(source),
                "source_sha256_after": _file_sha(source),
                "source_scene_unchanged": True,
                "run_dir": run_dir,
                "isolated_scene": isolated,
                "isolated_sha256": _file_sha(isolated),
                "scene_readback": {"preRenderMel": hook, "preMel": hook},
                "hook": {
                    "limit": 20,
                    "hook_mel": hook,
                    "attributes": ["preRenderMel", "preMel"],
                    "readback": {"preRenderMel": hook, "preMel": hook},
                },
                "renderer_description_dir": etc_dir,
            }
            report_path = os.path.join(temp_dir, "report.json")
            with open(report_path, "w", encoding="utf-8") as handle:
                json.dump(report, handle)
            log_path = os.path.join(temp_dir, "render.log")
            captured = {}

            class FakeProcess:
                def __init__(self, command, cwd=None, env=None, stdout=None,
                             stderr=None, **kwargs):
                    captured["command"] = list(command)
                    captured["cwd"] = cwd
                    captured["env"] = dict(env or {})
                    self.pid = 12345
                    if stdout is not None:
                        stdout.write(
                            "Rendering with RIS at 256x256 pixels, 20 render threads.\n")
                        stdout.flush()

                def poll(self):
                    return 0

                def wait(self, timeout=None):
                    return 0

            original_popen = TOOL.subprocess.Popen
            TOOL.subprocess.Popen = FakeProcess
            try:
                result = TOOL.run_isolated_render(
                    report_path, "FakeRender.exe", log_path,
                    base_env={"PATH": "x"}, timeout=5.0)
            finally:
                TOOL.subprocess.Popen = original_popen
            self.assertTrue(result["ok"], result)
            self.assertTrue(result["thread_evidence"]["ok"])
            # The fake process never executes Render.exe; only the prepared
            # command/environment contract is checked here.
            self.assertEqual(captured["command"][0], "FakeRender.exe")
            self.assertEqual(captured["command"][1:3], ["-r", "renderman"])
            self.assertEqual(captured["command"][-1], isolated)
            desc_path = captured["env"].get(TOOL.RENDERMAN_DESCRIPTION_ENV, "")
            self.assertIn(
                os.path.normpath(etc_dir),
                [os.path.normpath(item) for item in desc_path.split(os.pathsep)])

    def test_copy_for_isolation_preserves_source_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            source = os.path.join(temp_dir, "source.ma")
            with open(source, "w", encoding="utf-8") as handle:
                handle.write("// test scene\nrequires -nodeType \"script\";\n")
            before = _file_sha(source)
            info = TOOL.copy_scene_for_isolation(source, os.path.join(temp_dir, "work"))
            after = _file_sha(source)
            self.assertEqual(before, after)
            self.assertNotEqual(os.path.abspath(info["copy_scene"]), os.path.abspath(source))
            self.assertEqual(_file_sha(info["copy_scene"]), before)
            self.assertNotEqual(
                os.path.abspath(info["isolated_scene"]), os.path.abspath(info["copy_scene"]))
            self.assertTrue(info["isolated_scene"].endswith("_isolated.ma"))
            self.assertFalse(os.path.exists(info["isolated_scene"]))
            with self.assertRaises(RuntimeError):
                TOOL.copy_scene_for_isolation(
                    source, os.path.join(temp_dir, "work"),
                    run_name=os.path.basename(info["run_dir"]))
            with self.assertRaises(RuntimeError):
                TOOL.copy_scene_for_isolation(
                    os.path.join(temp_dir, "missing.ma"),
                    os.path.join(temp_dir, "work2"))


class FakeHookCmds:
    def __init__(self, attrs, readback_override=None):
        self.attrs = dict(attrs)
        self.readback_override = dict(readback_override or {})
        self.written = {}

    def objExists(self, plug):
        node, _, attr = plug.partition(".")
        return node == "defaultRenderGlobals" and attr in self.attrs

    def setAttr(self, plug, value=None, **kwargs):
        node, _, attr = plug.partition(".")
        if attr == "preMel" and self.attrs.get(attr) == "fail-write":
            raise RuntimeError("simulated write failure")
        self.written[attr] = value
        self.attrs[attr] = value

    def getAttr(self, plug):
        node, _, attr = plug.partition(".")
        if attr in self.readback_override:
            return self.readback_override[attr]
        return self.attrs[attr]


class HookReadbackFakeTests(unittest.TestCase):

    def test_writes_only_existing_attributes_and_reads_back(self):
        fake = FakeHookCmds({"preMel": ""})
        result = TOOL.apply_renderman_hook(limit=8, cmds=fake)
        self.assertEqual(result["attributes"], ["preMel"])
        self.assertEqual(set(result["readback"]), {"preMel"})
        hook = TOOL.thread_hook_mel(8)
        self.assertEqual(result["readback"]["preMel"], hook)
        self.assertEqual(fake.written, {"preMel": hook})
        fake_both = FakeHookCmds({"preRenderMel": "", "preMel": ""})
        result = TOOL.apply_renderman_hook(limit=8, cmds=fake_both)
        self.assertEqual(set(result["attributes"]), {"preRenderMel", "preMel"})
        self.assertEqual(fake_both.written, {"preRenderMel": hook, "preMel": hook})

    def test_missing_attributes_or_readback_mismatch_stops(self):
        with self.assertRaises(RuntimeError):
            TOOL.apply_renderman_hook(limit=8, cmds=FakeHookCmds({}))
        with self.assertRaises(RuntimeError):
            TOOL.apply_renderman_hook(
                limit=8,
                cmds=FakeHookCmds({"preRenderMel": "", "preMel": ""},
                                  {"preMel": "wrong"}))
        with self.assertRaises(RuntimeError):
            TOOL.apply_renderman_hook(
                limit=8, cmds=FakeHookCmds({"preMel": "fail-write"}))


@unittest.skipIf(cmds is None, "mayapy required")
class IsolatedRenderThreadsMayaLive(support.MayaTestCase):

    def _require_renderman(self):
        if not support.is_plugin_loaded("RenderMan_for_Maya"):
            self.skipTest("RenderMan_for_Maya plugin missing")

    def test_apply_hook_on_real_default_render_globals(self):
        result = TOOL.apply_renderman_hook(limit=9, cmds=cmds)
        self.assertTrue(result["attributes"])
        hook = TOOL.thread_hook_mel(9)
        for attr in result["attributes"]:
            self.assertEqual(result["readback"][attr], hook)
            self.assertEqual(cmds.getAttr("defaultRenderGlobals." + attr), hook)
        self.assertEqual(TOOL.apply_renderman_hook(limit=9, cmds=cmds)["readback"],
                         result["readback"])

    def test_prepare_isolated_scene_renderman_preserves_source(self):
        self._require_renderman()
        root = self.temp_dir()
        source = os.path.join(root, "source_scene.ma")
        cmds.file(new=True, force=True)
        cmds.createNode("transform", name="sourceMarker")
        cmds.file(rename=source)
        cmds.file(save=True, type="mayaAscii", force=True)
        source_sha = _file_sha(source)
        work_dir = os.path.join(root, "work")
        report = TOOL.prepare_isolated_scene(
            source, work_dir, limit=11, renderer="renderman", cmds=cmds)
        self.assertEqual(report["schema"], TOOL.REPORT_SCHEMA)
        self.assertEqual(report["status"], "prepared")
        self.assertEqual(report["renderer"], "renderman")
        self.assertEqual(report["limit"], 11)
        self.assertTrue(report["source_scene_unchanged"])
        self.assertEqual(report["source_sha256_before"], source_sha)
        self.assertEqual(report["source_sha256_after"], source_sha)
        self.assertEqual(_file_sha(source), source_sha)
        self.assertNotEqual(os.path.abspath(report["isolated_scene"]), os.path.abspath(source))
        self.assertTrue(os.path.isfile(report["isolated_scene"]))
        self.assertTrue(os.path.isfile(report["copy_scene"]))
        self.assertEqual(report["hook"]["limit"], 11)
        hook = report["hook"]["hook_mel"]
        self.assertEqual(hook, TOOL.thread_hook_mel(11))
        self.assertTrue(report["hook"]["attributes"])
        for attr in report["hook"]["attributes"]:
            self.assertEqual(report["hook"]["readback"][attr], hook)
        description_dir = report.get("renderer_description_dir")
        self.assertIsNotNone(
            description_dir,
            "prepare must resolve RenderMan etc/rendermanRenderer.xml via env or plug-in path")
        self.assertEqual(TOOL._valid_description_dir(description_dir), description_dir)
        self.assertTrue(os.path.isfile(os.path.join(
            description_dir, TOOL.RENDERMAN_DESCRIPTION_FILENAME)))

        # Re-open the untouched source: it must not contain the isolated hook.
        cmds.file(source, open=True, force=True)
        self.assertTrue(cmds.objExists("sourceMarker"))
        for attr in ("preRenderMel", "preMel"):
            plug = "defaultRenderGlobals." + attr
            if cmds.objExists(plug):
                self.assertNotEqual(cmds.getAttr(plug), hook)

        # Re-open the isolated scene copy: hook readback and content persist.
        cmds.file(report["isolated_scene"], open=True, force=True)
        self.assertTrue(cmds.objExists("sourceMarker"))
        for attr in report["hook"]["attributes"]:
            self.assertEqual(
                cmds.getAttr("defaultRenderGlobals." + attr), hook)

    def test_prepare_isolated_scene_redshift_records_environment(self):
        root = self.temp_dir()
        source = os.path.join(root, "source_scene.ma")
        cmds.file(new=True, force=True)
        cmds.createNode("transform", name="redshiftMarker")
        cmds.file(rename=source)
        cmds.file(save=True, type="mayaAscii", force=True)
        source_sha = _file_sha(source)
        report = TOOL.prepare_isolated_scene(
            source, os.path.join(root, "work"), limit=12,
            renderer="redshift", cmds=cmds)
        self.assertEqual(report["environment"], {"REDSHIFT_CPUAFFINITY": "12"})
        self.assertIsNone(report["hook"])
        self.assertTrue(report["source_scene_unchanged"])
        self.assertEqual(_file_sha(source), source_sha)
        self.assertEqual(_file_sha(report["copy_scene"]), source_sha)
        self.assertEqual(report["evidence_requirement"], "log")

@unittest.skipIf(cmds is None, "mayapy required")
class PreparedReportPreflightTests(support.MayaTestCase):

    def test_preflight_rejects_tampered_isolated_or_source_scene(self):
        root = self.temp_dir()
        run_dir = os.path.join(root, "run")
        os.makedirs(run_dir)
        source = os.path.join(root, "source.ma")
        isolated = os.path.join(run_dir, "isolated.ma")
        with open(source, "w", encoding="utf-8") as handle:
            handle.write("// source\n")
        with open(isolated, "w", encoding="utf-8") as handle:
            handle.write("// isolated\n")
        report = {
            "schema": TOOL.REPORT_SCHEMA,
            "status": "prepared",
            "renderer": "redshift",
            "limit": 20,
            "source_scene": source,
            "source_sha256_before": _file_sha(source),
            "source_sha256_after": _file_sha(source),
            "source_scene_unchanged": True,
            "run_dir": run_dir,
            "isolated_scene": isolated,
            "isolated_sha256": _file_sha(isolated),
            "scene_readback": {},
            "hook": None,
        }
        self.assertEqual(
            TOOL._preflight_prepared_report(report, "redshift", 20), isolated)
        with self.assertRaises(RuntimeError):
            TOOL._preflight_prepared_report(report, "redshift", 10)
        tampered = dict(report, isolated_sha256="0" * 64)
        with self.assertRaises(RuntimeError):
            TOOL._preflight_prepared_report(tampered, "redshift", 20)
        with open(source, "a", encoding="utf-8") as handle:
            handle.write("// changed\n")
        with self.assertRaises(RuntimeError):
            TOOL._preflight_prepared_report(report, "redshift", 20)
        with self.assertRaises(RuntimeError):
            TOOL._preflight_prepared_report(
                dict(report, status="prepared", source_scene_unchanged=False),
                "redshift", 20)


if __name__ == "__main__":
    unittest.main()
