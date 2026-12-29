"""Offline tests for the strict-whitelist release validation and build script."""
from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

EXPECTED_BILINGUAL_PAIRS = (
    ("README.md", "docs/README_zh.md"),
    ("docs/INSTALL.md", "docs/INSTALL_zh.md"),
    ("docs/CHANGELOG.md", "docs/CHANGELOG_zh.md"),
    ("docs/guide/USER_GUIDE.md", "docs/guide/USER_GUIDE_zh.md"),
    ("docs/guide/COMPATIBILITY.md", "docs/guide/COMPATIBILITY_zh.md"),
    ("docs/reference/CONFIGURATION.md", "docs/reference/CONFIGURATION_zh.md"),
    ("docs/reference/CONVERSION.md", "docs/reference/CONVERSION_zh.md"),
    ("docs/reference/COLOR_CORRECTION.md", "docs/reference/COLOR_CORRECTION_zh.md"),
    ("docs/development/ARCHITECTURE.md", "docs/development/ARCHITECTURE_zh.md"),
    ("docs/development/TESTING.md", "docs/development/TESTING_zh.md"),
    ("docs/verification/MATERIALS.md", "docs/verification/MATERIALS_zh.md"),
    ("docs/verification/COLOR_CORRECTION.md", "docs/verification/COLOR_CORRECTION_zh.md"),
)


def _load_builder():
    spec = importlib.util.spec_from_file_location(
        "mc_build_release_test_module", ROOT / "scripts" / "build_release.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


build_release = _load_builder()


def copy_release_tree(destination):
    """Copy only the release source tree into *destination* for mutation tests."""
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    for name in ("install.py", "main.py", "VERSION", "README.md", "LICENSE"):
        shutil.copyfile(ROOT / name, destination / name)
    for directory in ("material_convert", "config", "docs", "icons"):
        shutil.copytree(
            ROOT / directory,
            destination / directory,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo", ".pytest_cache"),
        )
    return destination


class ReleaseBuildTests(unittest.TestCase):

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="materialConvert-release-test-"))
        self.addCleanup(shutil.rmtree, str(self.tmp), ignore_errors=True)

    def test_validate_real_repository(self):
        collected = build_release.collect_release(ROOT, tag="v1.1.2")
        self.assertEqual(collected["version"], "v1.1.2")
        self.assertEqual(collected["tag"], "v1.1.2")
        members = collected["members"]
        for required in (
            "install.py",
            "main.py",
            "VERSION",
            "README.md",
            "LICENSE",
            "icons/materialConvert.svg",
            "icons/materialConvert-32.png",
            "icons/materialConvert-48.png",
            "docs/INSTALL.md",
            "docs/INSTALL_zh.md",
            "docs/CHANGELOG.md",
            "docs/CHANGELOG_zh.md",
            "docs/README_zh.md",
        ):
            self.assertIn(required, members)
        for english, chinese in EXPECTED_BILINGUAL_PAIRS:
            self.assertIn(english, members)
            self.assertIn(chinese, members)
        self.assertTrue(any(path.startswith("material_convert/") and path.endswith(".py") for path in members))
        self.assertTrue(any(path.startswith("config/") and path.endswith(".json") for path in members))
        for path in members:
            self.assertNotIn("__pycache__", path)
            self.assertNotIn(".pyc", path)
            self.assertFalse(path.startswith("tests/"))
            self.assertFalse(path.startswith("scripts/"))
            self.assertFalse(path.startswith(".github/"))
            self.assertNotEqual(path, "AGENTS.md")
            self.assertNotEqual(path, "pytest.ini")
        stats = collected["stats"]
        self.assertGreater(stats["document_links"]["local_links_checked"], 80)
        self.assertEqual(stats["document_links"]["violations"], 0)
        self.assertGreaterEqual(
            stats["bilingual_documents"]["pair_count"],
            len(EXPECTED_BILINGUAL_PAIRS),
        )
        reported_pairs = {
            (entry["english"], entry["chinese"])
            for entry in stats["bilingual_documents"]["pairs"]
        }
        self.assertTrue(set(EXPECTED_BILINGUAL_PAIRS).issubset(reported_pairs))
        self.assertTrue(any(entry["english"] == "docs/INSTALL.md" for entry in stats["bilingual_documents"]["pairs"]))
        self.assertTrue(any(entry["english"] == "docs/CHANGELOG.md" for entry in stats["bilingual_documents"]["pairs"]))

    def test_build_archive_whitelist_root_and_sha256(self):
        output = self.tmp / "dist one"
        result = build_release.build_release(ROOT, output, tag="v1.1.2")
        archive_path = Path(result["archive_path"])
        self.assertEqual(archive_path.name, "materialConvert_v1.1.2.zip")
        self.assertEqual(archive_path.parent, output)
        self.assertTrue(archive_path.is_file())
        sidecar = Path(result["sidecar_path"])
        self.assertEqual(sidecar.name, "materialConvert_v1.1.2.zip.sha256")
        digest = hashlib.sha256(archive_path.read_bytes()).hexdigest()
        self.assertEqual(digest, result["sha256"])
        self.assertEqual(sidecar.read_text(encoding="utf-8"), "%s  materialConvert_v1.1.2.zip\n" % digest)
        with zipfile.ZipFile(archive_path, "r") as archive:
            self.assertIsNone(archive.testzip())
            names = archive.namelist()
            self.assertTrue(all(name.startswith("materialConvert/") for name in names))
            self.assertEqual(len({name.split("/")[0] for name in names}), 1)
            self.assertEqual({name.split("/")[0] for name in names}, {"materialConvert"})
            self.assertTrue(all(not name.endswith("/") for name in names))
            self.assertTrue(all(info.date_time == (2000, 1, 1, 0, 0, 0) for info in archive.infolist()))
            self.assertNotIn("materialConvert/install.py/", names)
            self.assertIn("materialConvert/install.py", names)
            self.assertIn("materialConvert/VERSION", names)
            self.assertIn("materialConvert/LICENSE", names)
            self.assertIn("materialConvert/material_convert/__init__.py", names)
            self.assertIn("materialConvert/config/material/common.json", names)
            self.assertIn("materialConvert/icons/materialConvert-48.png", names)
            self.assertIn("materialConvert/docs/INSTALL_zh.md", names)
            self.assertIn("materialConvert/docs/images/convert_tab.webp", names)
            self.assertIn("materialConvert/docs/CHANGELOG.md", names)
            for english, chinese in EXPECTED_BILINGUAL_PAIRS:
                self.assertIn("materialConvert/" + english, names)
                self.assertIn("materialConvert/" + chinese, names)
            for forbidden in ("materialConvert/tests", "materialConvert/scripts", "materialConvert/.github", "materialConvert/.git"):
                for name in names:
                    self.assertFalse(name == forbidden or name.startswith(forbidden + "/"), name)
            readme = archive.read("materialConvert/README.md").decode("utf-8")
            self.assertIn("install.py", readme)
            self.assertIn("materialConvert_v1.1.2.zip", readme)

    def test_rebuild_is_deterministic_and_refuses_overwrite_without_force(self):
        output1 = self.tmp / "dist1"
        output2 = self.tmp / "dist2"
        first = build_release.build_release(ROOT, output1, tag="v1.1.2")
        second = build_release.build_release(ROOT, output2, tag="v1.1.2")
        self.assertEqual(first["sha256"], second["sha256"])
        self.assertEqual(Path(first["archive_path"]).read_bytes(), Path(second["archive_path"]).read_bytes())
        with self.assertRaises(build_release.ReleaseError):
            build_release.build_release(ROOT, output1, tag="v1.1.2")
        replaced = build_release.build_release(ROOT, output1, tag="v1.1.2", force=True)
        self.assertEqual(replaced["sha256"], first["sha256"])
        leftovers = [name for name in output1.iterdir() if name.name.startswith(".materialConvert-")]
        self.assertEqual(leftovers, [])

    def test_tag_mismatch_invalid_tag_and_missing_changelog_section_fail_before_write(self):
        output = self.tmp / "never"
        with self.assertRaises(build_release.ReleaseError):
            build_release.build_release(ROOT, output, tag="v2.0.0")
        with self.assertRaises(build_release.ReleaseError):
            build_release.build_release(ROOT, output, tag="release-1")
        self.assertFalse(output.exists())
        with self.assertRaises(build_release.ReleaseError):
            build_release.extract_release_notes("# Changes\n\n## v0.9.0 - 2026-01-01\n\n- old\n", "v1.0.0")
        notes = build_release.extract_release_notes(
            "# Changes\n\n## v1.0.0 - 2026-12-24\n\n- Added installer.\n\n## v0.9.0 - 2026-01-01\n\n- old\n",
            "v1.0.0",
        )
        self.assertIn("## v1.0.0 - 2026-12-24", notes)
        self.assertIn("- Added installer.", notes)
        self.assertNotIn("v0.9.0", notes)

    def test_release_notes_file_extraction(self):
        notes_path = self.tmp / "release-notes.md"
        version, notes = build_release.write_release_notes(ROOT, tag="v1.1.2", output_path=notes_path)
        self.assertEqual(version, "v1.1.2")
        text = notes_path.read_text(encoding="utf-8")
        self.assertEqual(text, notes)
        self.assertTrue(text.startswith("## v1.1.2 - 2026-12-29"))
        self.assertIn("Unified Markdown operation reports", text)
        self.assertIn("Converter Copy Report", text)
        self.assertNotIn("## v1.1.1 - 2026-12-29", text)
        with self.assertRaises(build_release.ReleaseError):
            build_release.write_release_notes(ROOT, tag="v9.9.9", output_path=self.tmp / "no.md")
        self.assertFalse((self.tmp / "no.md").exists())

    def test_logs_directory_is_excluded_from_release(self):
        repo = copy_release_tree(self.tmp / "repo-logs")
        logs = repo / "logs" / "LivingRoom_v003"
        logs.mkdir(parents=True)
        (logs / "leak.md").write_text(
            "local marker C:" + "/" + "Users/private/tex.png\n", encoding="utf-8")
        collected = build_release.collect_release(repo)
        members = collected["members"]
        self.assertFalse(any(path == "logs" or path.startswith("logs/")
                             for path in members))
        self.assertIn("/logs/", (ROOT / ".gitignore").read_text(encoding="utf-8"))

    def test_invalid_source_tree_fails_closed_without_writing(self):
        repo = copy_release_tree(self.tmp / "repo-broken-link")
        with open(repo / "README.md", "a", encoding="utf-8", newline="\n") as handle:
            handle.write("\n[Broken link](docs/DOES_NOT_EXIST.md)\n")
        output = self.tmp / "broken-out"
        with self.assertRaises(build_release.ReleaseError) as caught:
            build_release.build_release(repo, output)
        self.assertIn("broken_document_link", str(caught.exception))
        self.assertFalse(output.exists())

        repo2 = copy_release_tree(self.tmp / "repo-sensitive")
        example_drive_path = chr(67) + ":" + chr(47) + "Tools/example"
        with open(repo2 / "docs" / "INSTALL.md", "a", encoding="utf-8", newline="\n") as handle:
            handle.write("\nLocal path example: %s\n" % example_drive_path)
        with self.assertRaises(build_release.ReleaseError) as caught2:
            build_release.collect_release(repo2)
        self.assertIn("absolute_windows_path", str(caught2.exception))

        repo3 = copy_release_tree(self.tmp / "repo-unpaired")
        (repo3 / "docs" / "UNPAIRED.md").write_text("# Unpaired\n", encoding="utf-8")
        with self.assertRaises(build_release.ReleaseError) as caught3:
            build_release.collect_release(repo3)
        self.assertIn("unpaired_document", str(caught3.exception))

        repo4 = copy_release_tree(self.tmp / "repo-version")
        (repo4 / "VERSION").write_text("v1.0.1\n", encoding="utf-8")
        with self.assertRaises(build_release.ReleaseError) as caught4:
            build_release.collect_release(repo4)
        self.assertIn("does not match VERSION", str(caught4.exception))

    def test_cli_modes(self):
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            code = build_release.main(["--root", str(ROOT), "--validate-only", "--tag", "v1.1.2"])
        self.assertEqual(code, 0)
        self.assertIn("Validated materialConvert v1.1.2", stdout.getvalue())
        output = self.tmp / "cli-out"
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            code = build_release.main(["--root", str(ROOT), "--output", str(output), "--tag", "v1.1.2"])
        self.assertEqual(code, 0)
        self.assertIn("Built:", stdout.getvalue())
        self.assertIn("SHA256:", stdout.getvalue())
        self.assertTrue((output / "materialConvert_v1.1.2.zip").is_file())
        self.assertTrue((output / "materialConvert_v1.1.2.zip.sha256").is_file())
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            code = build_release.main(["--root", str(ROOT), "--output", str(output), "--tag", "v2.0.0"])
        self.assertEqual(code, 1)
        self.assertIn("FAIL:", stderr.getvalue())

    def test_workflow_files_and_version_documents_exist(self):
        for rel in (
            ".github/workflows/test.yml",
            ".github/workflows/release.yml",
            "docs/INSTALL.md",
            "docs/INSTALL_zh.md",
            "docs/CHANGELOG.md",
            "docs/CHANGELOG_zh.md",
        ):
            self.assertTrue((ROOT / rel).is_file(), rel)
        test_yml = (ROOT / ".github" / "workflows" / "test.yml").read_text(encoding="utf-8")
        release_yml = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        self.assertIn("pull_request", test_yml)
        self.assertIn("push:\n    branches:\n      - main", test_yml)
        self.assertNotIn("'**'", test_yml)
        self.assertIn("pytest tests/", test_yml)
        self.assertIn("scripts/check_no_silent_pass.py", test_yml)
        self.assertIn("scripts/build_release.py --validate-only", test_yml)
        self.assertNotIn("--output", test_yml)
        self.assertNotIn("upload-artifact", test_yml)
        self.assertIn("workflow_dispatch", release_yml)
        self.assertIn("tags:\n      - \"v*\"", release_yml)
        self.assertIn("permissions:\n  contents: read", release_yml)
        self.assertEqual(release_yml.count("contents: write"), 1)
        self.assertIn("  build:\n    runs-on: ubuntu-latest", release_yml)
        self.assertIn("  publish:\n    needs: build\n    if: github.event_name == 'push' && startsWith(github.ref, 'refs/tags/v')", release_yml)
        build_block = release_yml.split("  build:", 1)[1].split("  publish:", 1)[0]
        publish_block = release_yml.split("  publish:", 1)[1]
        self.assertIn("pytest tests/", build_block)
        self.assertIn("scripts/check_no_silent_pass.py", build_block)
        self.assertIn("scripts/build_release.py", build_block)
        self.assertEqual(release_yml.count("--output dist"), 1)
        self.assertEqual(build_block.count("scripts/build_release.py \"${args[@]}\""), 3)
        self.assertIn("--validate-only", build_block)
        self.assertIn("--release-notes", build_block)
        self.assertIn("sha256sum -c", build_block)
        self.assertIn("materialConvert_*.zip.sha256", build_block)
        self.assertIn("release-notes.md", build_block)
        self.assertIn("upload-artifact", build_block)
        self.assertNotIn("download-artifact", build_block)
        self.assertNotIn("contents: write", build_block)
        self.assertNotIn("gh release create", build_block)
        self.assertIn("permissions:\n      contents: write", publish_block)
        self.assertIn("download-artifact", publish_block)
        self.assertIn("sha256sum -c", publish_block)
        self.assertIn("release-notes.md", publish_block)
        self.assertIn("--draft", publish_block)
        self.assertIn("--verify-tag", publish_block)
        self.assertIn("--notes-file", publish_block)
        self.assertNotIn("scripts/build_release.py --output", publish_block)
        self.assertIn("GITHUB_REF_NAME", publish_block)


if __name__ == "__main__":
    unittest.main()
