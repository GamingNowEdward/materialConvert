"""Pure-Python tests for operation report capture, persistence and rendering."""
import getpass
import os
import socket
import time
from pathlib import Path

import pytest

from material_convert.core.logger import Logger, LogLevel
from material_convert.core.conversion.results import ConversionResult
from material_convert.core.builder.results import BuildResult
from material_convert.core.reporting import sanitize as report_sanitize
from material_convert.core.reporting import session as report_session
from material_convert.core.reporting.session import start_operation
from material_convert.core.reporting.formatting import format_record_line


FIXED_TS = time.mktime(time.strptime("2026-12-29 14:32:08", "%Y-%m-%d %H:%M:%S"))


def _session(logger, tmp_path, **kwargs):
    kwargs.setdefault("operation", "Conversion")
    kwargs.setdefault("renderer", "arnold")
    kwargs.setdefault("renderer_label", "Arnold")
    kwargs.setdefault("scene", "C:/scene/LivingRoom_v003.ma")
    kwargs.setdefault("logs_root", str(tmp_path / "logs"))
    kwargs.setdefault("timestamp", FIXED_TS)
    kwargs.setdefault("maya_version", "2027")
    return start_operation(logger, **kwargs)


def test_logger_events_details_and_sink_bypass_ring(tmp_path):
    log = Logger(max_records=2)
    seen = []
    log.add_sink(seen.append)
    rec = log.info("one", event="custom", details={"a": 1, "b": "x"})
    assert rec.event == "custom"
    assert rec.details == {"a": 1, "b": "x"}
    plain = log.warn("plain")
    assert plain.event == ""
    assert plain.details == {}
    log.debug("evicted")
    log.debug("last")
    assert len(log.poll(0)) == 2
    assert log.dropped >= 2
    assert [r.message for r in seen] == ["one", "plain", "evicted", "last"]
    assert seen[0].details == {"a": 1, "b": "x"}
    # Sink failures never propagate to the caller.
    def broken(record):
        raise RuntimeError("sink broken")
    log.add_sink(broken)
    assert log.info("still works").message == "still works"


def test_session_filename_scene_and_conflict(tmp_path):
    log = Logger()
    sess = _session(log, tmp_path)
    assert sess.logs_dir == os.path.join(str(tmp_path / "logs"), "LivingRoom_v003")
    expected = "%s_Conversion_Arnold.md" % time.strftime(
        "%Y-%m-%d_%H-%M-%S", time.localtime(FIXED_TS))
    snap = sess.finish()
    assert snap.file_complete is True
    assert os.path.basename(snap.report_path) == expected
    assert os.path.isfile(snap.report_path)

    # Same timestamp/scene/operation gets a numeric suffix; same stem shares dir.
    log2 = Logger()
    sess2 = _session(log2, tmp_path, scene="D:/other/LivingRoom_v003.mb")
    snap2 = sess2.finish()
    assert os.path.dirname(snap2.report_path) == os.path.dirname(snap.report_path)
    assert os.path.basename(snap2.report_path).endswith("_2.md")

    # Unsaved scene uses Untitled; illegal filename characters are sanitized.
    log3 = Logger()
    snap3 = _session(log3, tmp_path, scene="", timestamp=FIXED_TS + 1).finish()
    assert os.path.dirname(snap3.report_path) == os.path.join(str(tmp_path / "logs"), "Untitled")
    log4 = Logger()
    snap4 = _session(log4, tmp_path, scene="E:/x/CON.ma", timestamp=FIXED_TS + 2).finish()
    assert os.path.dirname(snap4.report_path) == os.path.join(str(tmp_path / "logs"), "_CON")
    log5 = Logger()
    snap5 = _session(log5, tmp_path, scene="E:/x/a:b?c*.ma", timestamp=FIXED_TS + 3).finish()
    assert os.path.basename(os.path.dirname(snap5.report_path)) == "a_b_c_"


def test_incremental_file_contains_live_records_before_finish(tmp_path):
    log = Logger()
    sess = _session(log, tmp_path)
    log.info("live-line-before-finish", source="LiveSource")
    content = Path(sess.report_path).read_text(encoding="utf-8")
    assert "live-line-before-finish" in content
    assert "Operation Report (in progress)" in content
    assert "## Detailed Log" in content
    snap = sess.finish()
    assert "## Overview" in snap.body
    final = Path(snap.report_path).read_text(encoding="utf-8")
    assert "live-line-before-finish" in final
    assert "## Overview" in final


def test_directory_deleted_and_recreated(tmp_path):
    log = Logger()
    first = _session(log, tmp_path).finish()
    directory = os.path.dirname(first.report_path)
    assert os.path.isdir(directory)
    for name in os.listdir(directory):
        os.remove(os.path.join(directory, name))
    os.rmdir(directory)
    log2 = Logger()
    second = _session(log2, tmp_path, timestamp=FIXED_TS + 5).finish()
    assert second.file_complete is True
    assert os.path.isdir(directory)
    assert os.path.isfile(second.report_path)


def test_body_file_and_full_log_boundaries(tmp_path):
    log = Logger()
    sess = _session(log, tmp_path)
    log.debug("debug-detail", source="TestSource", nodes=("nodeA", "nodeB"), step=1)
    log.info("info-detail", source="TestSource")
    log.warn("warn-detail", source="TestSource")
    snap = sess.finish()
    assert snap.record_count >= 5
    assert snap.file_complete is True
    file_text = Path(snap.report_path).read_text(encoding="utf-8")
    assert file_text == snap.full_text
    assert file_text.startswith(snap.body)
    assert "## Detailed Log" not in snap.body
    assert "## Detailed Log" in snap.full_text
    assert snap.full_text.count("## Detailed Log") == 1
    assert "[DEBUG]" in file_text and "debug-detail" in file_text
    assert "[INFO]" in file_text and "[WARN]" in file_text
    assert "nodeA, nodeB" in file_text
    assert "Operation started: Conversion" in file_text
    assert "Operation finished:" in file_text
    assert "| Key | Value |" not in snap.body  # empty generic summary omitted


def test_empty_summary_section_is_omitted(tmp_path):
    log = Logger()
    snap = _session(log, tmp_path, operation="NodeToolsSelect").finish()
    assert "## Overview" in snap.body
    assert "## Summary" not in snap.body
    assert "## Detailed Log" not in snap.body


def test_write_failure_warns_once_and_keeps_memory_report(tmp_path):
    blocking_file = tmp_path / "not-a-directory"
    blocking_file.write_text("x", encoding="utf-8")
    log = Logger()
    sess = start_operation(
        log, operation="Conversion", renderer="arnold", renderer_label="Arnold",
        scene="C:/x/Scene.ma", logs_root=str(blocking_file), timestamp=FIXED_TS)
    log.warn("business warning", source="Test")
    snap = sess.finish()
    assert snap.file_complete is False
    assert snap.report_path is None
    assert snap.full_available is True
    assert snap.body and snap.full_text
    assert "business warning" in snap.body
    warnings = [r for r in log.poll(0) if r.event == "report_write_failure"]
    assert len(warnings) == 1
    assert not (tmp_path / "logs").exists()


def test_incremental_append_failure_warns_once(tmp_path):
    log = Logger()

    class FailingHandle:
        def __init__(self, real):
            self.real = real
            self.writes = 0
            self.closed = False

        def write(self, text):
            self.writes += 1
            if self.writes >= 2:
                raise OSError("disk full")
            return self.real.write(text)

        def flush(self):
            return self.real.flush()

        def close(self):
            self.closed = True
            return self.real.close()

    sess = _session(log, tmp_path)
    real_handle = sess._file_handle
    wrapper = FailingHandle(real_handle)
    sess._file_handle = wrapper
    log.info("first-business-line", source="Test")
    log.info("second-business-line", source="Test")
    log.info("third-business-line", source="Test")
    snap = sess.finish()
    assert snap.file_complete is True  # finalization succeeded atomically
    warnings = [r for r in log.poll(0) if r.event == "report_write_failure"]
    assert len(warnings) == 1
    assert "second-business-line" in snap.full_text
    assert "third-business-line" in snap.full_text


def test_finalize_failure_preserves_partial_file_and_memory_copy(tmp_path, monkeypatch):
    log = Logger()
    sess = _session(log, tmp_path)
    log.info("partial-record-kept", source="Test")

    def broken_replace(src, dst):
        raise OSError("replace denied")

    monkeypatch.setattr(report_session.os, "replace", broken_replace)
    snap = sess.finish()
    log.remove_sink(sess._on_record)
    assert snap.file_complete is False
    assert snap.report_path
    partial = Path(snap.report_path).read_text(encoding="utf-8")
    assert "partial-record-kept" in partial
    assert "## Detailed Log" in partial
    assert "## Overview" not in partial  # original partial file is not replaced
    assert snap.body and "partial-record-kept" not in snap.body
    assert snap.full_available is True and "partial-record-kept" in snap.full_text
    warnings = [r for r in log.poll(0) if r.event == "report_write_failure"]
    assert len(warnings) == 1
    leftovers = [p.name for p in Path(snap.logs_dir).iterdir() if p.name.endswith(".tmp")]
    assert leftovers == []


def test_exception_ends_session_and_does_not_mask(tmp_path):
    log = Logger()
    with pytest.raises(RuntimeError, match="original boom"):
        with _session(log, tmp_path) as sess:
            log.info("before-exception", source="Test")
            raise RuntimeError("original boom")
    snap = sess.snapshot
    assert snap.status == "Failed"
    assert "RuntimeError" in snap.body and "original boom" in snap.body
    assert "before-exception" in snap.full_text
    assert "original boom" in snap.full_text


def test_privacy_redacts_paths_user_and_host(tmp_path, monkeypatch):
    monkeypatch.setattr(report_sanitize.getpass, "getuser", lambda: "AliceUser")
    monkeypatch.setattr(report_sanitize.socket, "gethostname",
                        lambda: "WORKSTATION-X")
    monkeypatch.setattr(report_sanitize.platform, "node", lambda: "WORKSTATION-X")
    monkeypatch.setenv("USERNAME", "AliceUser")
    monkeypatch.setenv("USER", "AliceUser")

    log = Logger()
    sess = _session(log, tmp_path, scene="D:/Users/AliceUser/project/HeroScene.ma")
    log.warn(
        "texture C:\\Users\\AliceUser\\project\\tex\\rock_col.png missing; "
        "UNC \\\\buildhost\\share\\tex\\normal.png; POSIX /home/AliceUser/a/b.png; "
        "user AliceUser on WORKSTATION-X",
        source="Test",
    )
    snap = sess.finish()
    for text in (snap.body, snap.full_text,
                 Path(snap.report_path).read_text(encoding="utf-8")):
        assert "AliceUser" not in text
        assert "WORKSTATION-X" not in text
        assert "C:\\Users" not in text
        assert "buildhost" not in text
        assert "/home/AliceUser" not in text
        assert "HeroScene.ma" in text


def test_markdown_escaping_tables_nodes_and_fences(tmp_path):
    log = Logger()
    sess = _session(log, tmp_path)
    log.warn("message with ``` triple fence\nand | pipe", source="T",
             nodes=("node`tick", "node|pipe"))
    result = ConversionResult(
        material="mat|one", new_material="mat_ai", created=True,
        converted=True, wired=1, total_sgs=1,
        issues=["issue | pipe\nsecond line ``` fence"],
    )
    sess.record_conversion_results([result])
    snap = sess.finish()
    body = snap.body
    full = snap.full_text
    assert "issue \\| pipe<br>second line ``` fence" in body
    assert "````text" in full  # fence longer than triple backticks in raw/body
    assert full.split("````text", 1)[1].startswith("\n")
    # Table rows remain single-line and escaped.
    table_lines = [line for line in body.splitlines() if line.startswith("|")]
    assert table_lines
    assert all(line.count("|") >= 2 for line in table_lines)


def _emit_source(log, material, source_type):
    log.info(
        "Converting: %s" % material, source="MaterialConverter",
        event="material_start",
        details={"material": material, "source_type": source_type},
    )


def test_conversion_report_content_and_sections(tmp_path):
    log = Logger()
    sess = _session(log, tmp_path, scope="5 material(s) selected for conversion")
    # Source material type events
    _emit_source(log, "cleanMat", "aiStandardSurface")
    _emit_source(log, "issueMat", "RedshiftMaterial")
    _emit_source(log, "unwiredMat", "VRayMtl")
    _emit_source(log, "rollbackMat", "PxrSurface")
    _emit_source(log, "floatMat", "aiStandardSurface")
    # Structured events: diagnostics + network operations
    log.error(
        "Failed shading engine wiring", source="MaterialConverter", nodes=("mat_cont", "sg1"),
        event="diagnostic",
        details={"reason_code": "edge_redirect_failed", "critical": True,
                 "material": "issueMat", "parameter": "gain", "attribute": "outColor",
                 "raw": 1.5, "attempted": 1.0, "channel": "color_correction",
                 "detail": "redirect failed"}),
    with log.scope(source="MaterialConverter", material="issueMat"):
        log.warn(
            "CC issue", source="CCConverter", nodes=("cc_src",),
            event="diagnostic",
            details={"reason_code": "algorithm_mismatch", "critical": False,
                     "parameter": "saturation", "attribute": "outColor",
                     "raw": 0.7, "attempted": 0.7, "channel": "color_correction",
                     "detail": "algorithm mismatch"})
    log.info(
        "Created: cleanMat_ai", source="MaterialConverter",
        nodes=("cleanMat_ai",), event="material_creation",
        details={"category": "material", "action": "create", "node": "cleanMat_ai"})
    log.info(
        "Reconnected shading engine", source="MaterialConverter",
        nodes=("cleanMat_ai", "sg1"), event="sg_connection",
        details={"category": "sg", "action": "commit", "node": "sg1",
                 "slot": "surfaceShader", "material": "cleanMat",
                 "target_material": "cleanMat_ai"})
    log.info(
        "Disconnected old material", source="MaterialConverter",
        nodes=("cleanMat", "sg1"), event="sg_connection",
        details={"category": "sg", "action": "replace", "node": "sg1",
                 "slot": "surfaceShader", "material": "cleanMat",
                 "target_material": "cleanMat_ai"})
    log.info(
        "Reused CC node", source="CCConverter", nodes=("cc_t",), event="cc_operation",
        details={"category": "color_correction", "action": "reuse",
                 "node": "cc_t", "shared": True,
                 "impact": "Cached target CC reused."})
    log.info(
        "Replaced CC node", source="CCConverter", nodes=("cc_t2",), event="cc_operation",
        details={"category": "color_correction", "action": "replace",
                 "node": "cc_t2", "consumers": ["mat_old", "mat_new"],
                 "shared": True, "impact_uncertain": True})
    log.info(
        "Rolled back CC", source="CCConverter", event="cc_rollback",
        details={"category": "color_correction", "action": "rollback",
                 "node": "cc_src", "restored": True})
    log.debug(
        "Gloss inversion", source="AttributeConverter", event="invert",
        details={"category": "invert", "action": "create", "node": "rev1",
                 "channel": "specularRoughness"})
    log.warn(
        "ordinary warning log", source="SomeSource", nodes=("nodeW",))

    results = [
        ConversionResult(material="cleanMat", new_material="cleanMat_ai",
                         created=True, converted=True, wired=1, total_sgs=1),
        ConversionResult(material="issueMat", new_material="issueMat_ai",
                         created=True, converted=True, wired=1, total_sgs=1,
                         issues=["attribute issue text"]),
        ConversionResult(material="unwiredMat", new_material="unwiredMat_ai",
                         created=True, converted=False, wired=0, total_sgs=2,
                         reason="shading engine commit failed",
                         sg_failures=[{"sg": "sg2", "reason": "failed to connect locked slot"}],
                         restored=False, wired_before_rollback=1),
        ConversionResult(material="rollbackMat", new_material="rollbackMat_ai",
                         created=True, converted=False, wired=0, total_sgs=2,
                         reason="shading engine commit failed",
                         sg_failures=[{"sg": "sg2", "reason": "failed to connect"}],
                         restored=True, wired_before_rollback=1),
        ConversionResult(material="floatMat", new_material="floatMat_ai",
                         created=True, converted=True, wired=0, total_sgs=0),
    ]
    sess.record_conversion_results(results)
    snap = sess.finish()
    body = snap.body
    full = snap.full_text
    assert "# Conversion Report" in body
    headings = ["## Overview", "## Summary", "## Issues & Failures",
                "## Material Results", "## Network Changes", "## Diagnostics"]
    positions = [body.index(h) for h in headings]
    assert positions == sorted(positions)
    assert "## Detailed Log" not in body
    assert full.index("## Detailed Log") > full.index("## Diagnostics")
    # Summary counts: 5 total, 1 clean, 1 with issues, 1 floating clean success,
    # 2 failed (unwired and rolled-back SG failure)
    assert "**Denominator:** 5 submitted material(s)" in body
    assert "**Success rate:** 3 / 5 (60.0%)" in body
    assert "Converted (clean)" in body and "Converted with issues" in body
    assert "Failed (includes unwired)" in body
    assert "aiStandardSurface" in body and "RedshiftMaterial" in body
    # Failures show reason, slots, rollback state, scene impact, suggestion
    assert "failed to connect locked slot" in body
    assert "Restored to pre-conversion wiring (1/2 SG had been wired before rollback)" in body
    assert "Scene still renders the old material" in body
    assert "Suggested action:" in body
    assert "0 / 0 (floating)" in body
    assert "floating" in body
    # Warnings aggregate structured diagnostic with raw/attempted/suggestion and generic issue
    assert "algorithm_mismatch" in body
    assert "edge_redirect_failed" in body
    assert "0.7" in body and "1.5" in body
    assert "attribute issue text" in body
    # Network changes distinguish operations, dedup nodes, mark shared/unknown impact
    assert "Shading engine wiring" in body
    assert "Color correction" in body
    assert "shared node(s)" in body
    assert "impact scope not fully confirmed" in body
    assert "mat_old" in body and "mat_new" in body
    # Diagnostics aggregates log warning/error records
    assert "ordinary warning log" in body
    # Material results table includes every material and status
    assert "cleanMat_ai" in body and "issueMat_ai" in body
    assert "Failed — unwired" in body
    assert "Converted — floating" in body
    # Detailed log contains raw warn/error/debug records without parsing replacements
    assert "ordinary warning log" in full


def test_all_success_report_is_concise(tmp_path):
    log = Logger()
    sess = _session(log, tmp_path)
    _emit_source(log, "mat", "aiStandardSurface")
    log.info("Created: mat_ai", event="material_creation",
             details={"category": "material", "action": "create", "node": "mat_ai"})
    sess.record_conversion_results([
        ConversionResult(material="mat", new_material="mat_ai",
                         created=True, converted=True, wired=1, total_sgs=1)
    ])
    snap = sess.finish()
    body = snap.body
    assert "## Overview" in body and "## Summary" in body
    assert "## Material Results" in body and "## Network Changes" in body
    assert "## Issues & Failures" not in body
    assert "## Diagnostics" not in body
    assert "**Success rate:** 1 / 1 (100.0%)" in body


def test_empty_conversion_batch_report(tmp_path):
    log = Logger()
    sess = _session(log, tmp_path)
    sess.record_conversion_results([])
    snap = sess.finish()
    body = snap.body
    assert "**Denominator:** 0 submitted material(s)" in body
    assert "n/a (0 / 0; empty batch)" in body
    assert snap.status == "No materials processed"
    assert "## Issues & Failures" not in body


def test_rollback_failure_is_prominently_reported(tmp_path):
    log = Logger()
    sess = _session(log, tmp_path)
    _emit_source(log, "brokenMat", "VRayMtl")
    sess.record_conversion_results([
        ConversionResult(
            material="brokenMat", new_material="brokenMat_ai",
            created=True, converted=False, wired=0, total_sgs=1,
            reason="shading engine commit failed; CC edge rollback failed",
            sg_failures=[{"sg": "sg1", "reason": "failed to connect"}],
            restored=False, wired_before_rollback=0,
            rollback_failures=["failed to restore CC edge cc1.outColor -> mat.normalCamera"],
        )
    ])
    snap = sess.finish()
    body = snap.body
    assert "Rollback failed" in body
    assert "failed to restore CC edge" in body
    assert "Rollback failure: CC edge changes could not be fully restored" in body
    assert "CC edge rollback failed" in body


def test_all_failed_report_still_copyable(tmp_path):
    log = Logger()
    sess = _session(log, tmp_path)
    _emit_source(log, "badMat", "VRayMtl")
    log.error("Failed", event="diagnostic",
              details={"reason_code": "shading_engine_query_failed",
                       "critical": True, "material": "badMat",
                       "channel": "shading_engine"})
    sess.record_conversion_results([
        ConversionResult(material="badMat", created=False, converted=False,
                         reason="failed to enumerate shading engines",
                         total_sgs=0)
    ])
    snap = sess.finish()
    assert snap.status == "Failed"
    assert snap.body and snap.file_complete
    assert "failed to enumerate shading engines" in snap.body
    assert "shading_engine_query_failed" in snap.body


def test_large_batch_over_logger_ring_is_complete(tmp_path):
    log = Logger(max_records=100)
    sess = _session(log, tmp_path)
    count = 21000
    for index in range(count):
        log.debug("m%05d" % index, source="Bulk")
    snap = sess.finish()
    assert log.dropped > 0
    assert snap.record_count >= count
    text = snap.full_text
    assert "m00000" in text and "m20999" in text
    assert "m00000" in Path(snap.report_path).read_text(encoding="utf-8")
    # The Log Viewer drain cursor is independent from report capture.
    drained = log.drain(0)
    assert drained.records
    assert len(drained.records) <= 100


def test_nested_operations_share_one_report_and_retry_is_independent(tmp_path):
    log = Logger()
    outer = _session(log, tmp_path)
    log.info("outer-line", source="Outer")
    inner = start_operation(
        log, operation="MaterialBuild", renderer="arnold", renderer_label="Arnold",
        scene="C:/scene/LivingRoom_v003.ma", logs_root=str(tmp_path / "logs"),
        timestamp=FIXED_TS)
    assert inner is outer
    log.info("inner-line", source="Inner")
    inner_snapshot = inner.finish()
    assert inner_snapshot is None
    assert outer.finalized is False
    outer_snapshot = outer.finish()
    assert outer_snapshot is not None
    files = list((tmp_path / "logs" / "LivingRoom_v003").glob("*.md"))
    assert len(files) == 1
    text = files[0].read_text(encoding="utf-8")
    assert "outer-line" in text and "inner-line" in text
    # Retry after completion creates an independent report.
    retry_log = Logger()
    retry = _session(retry_log, tmp_path, timestamp=FIXED_TS)
    retry_snap = retry.finish()
    assert retry_snap.report_path != outer_snapshot.report_path
    files2 = list((tmp_path / "logs" / "LivingRoom_v003").glob("*.md"))
    assert len(files2) == 2


def test_build_and_validation_reports(tmp_path):
    log = Logger()
    sess = _session(log, tmp_path, operation="MaterialBuild",
                    scope="MyMat | 2 channel(s)")
    log.info("Created aiStandardSurface node M_MyMat", source="BuilderContext",
             event="node_create",
             details={"prefix_key": "material", "node": "M_MyMat",
                      "node_type": "aiStandardSurface", "as_type": "shader"})
    log.info("Created colorCorrect node cc_MyMat_color", source="BuilderContext",
             event="node_create",
             details={"prefix_key": "cc", "node": "cc_MyMat_color",
                      "node_type": "aiColorCorrect", "as_type": "utility"})
    sess.record_build_results([
        BuildResult(material="MyMat", new_material="M_MyMat", built=True,
                    issues=["baseColor: one warning"]),
        BuildResult(material="Bad", reason="Missing material config: Foo",
                    failures=["missing config"]),
    ])
    snap = sess.finish()
    body = snap.body
    assert "# Material Build Report" in body
    assert "Built (clean)" in body and "Built with issues" in body
    assert "Missing material config" in body
    assert "Material creation" in body and "Color correction" in body
    assert "baseColor: one warning" in body

    log2 = Logger()
    sess2 = _session(log2, tmp_path, operation="ConfigValidation",
                     scope="All JSON configuration files")
    log2.log("ERROR", "bad mapping", source="ConfigValidator",
             event="validation_check",
             details={"level": "ERROR", "scope": "material/Foo",
                      "detail": "bad mapping"})
    log2.log("WARN", "minor", source="ConfigValidator",
             event="validation_check",
             details={"level": "WARN", "scope": "material/Bar", "detail": "minor"})
    sess2.record_validation_summary(
        {"total": 2, "ok": 0, "error": 1, "warn": 1, "skip": 0, "info": 0})
    snap2 = sess2.finish()
    body2 = snap2.body
    assert "# Config Validation Report" in body2
    assert "Failed Checks" in body2 and "bad mapping" in body2
    assert "Minor" not in body2 and "minor" in body2
    assert snap2.status == "Completed with errors"


def test_sanitize_text_handles_paths_and_names(monkeypatch):
    monkeypatch.setattr(report_sanitize.getpass, "getuser", lambda: "BobUser")
    monkeypatch.setattr(report_sanitize.socket, "gethostname", lambda: "MACHINE-9")
    monkeypatch.setattr(report_sanitize.platform, "node", lambda: "MACHINE-9")
    monkeypatch.setenv("USERNAME", "BobUser")
    monkeypatch.setenv("USER", "BobUser")
    text = report_sanitize.sanitize_text(
        r"C:\Users\BobUser\proj\tex.png /home/BobUser/x/y.exr "
        r"\\server\share\z.exr BobUser MACHINE-9")
    assert "BobUser" not in text
    assert "MACHINE-9" not in text
    assert "C:\\Users" not in text
    assert "\\server\\share" not in text
    assert "/home/BobUser" not in text


def test_format_record_line_matches_log_viewer_shape():
    log = Logger()
    rec = log.warn("hello", source="Src", nodes=("n1",), key="value")
    line = format_record_line(rec)
    assert "[WARN] Src" in line
    assert "key=value" in line
    assert "hello" in line
    assert "Nodes: n1" in line
    assert line.startswith(time.strftime("%Y-%m-%d", time.localtime(rec.ts)))


def test_converter_engine_events_flow_into_report(tmp_path, monkeypatch):
    from material_convert.core.conversion import converter as converter_module
    from material_convert.core.conversion.converter import MaterialConverter
    from material_convert.core.config.loader import ConfigLoader

    class FakeScene:
        def __init__(self):
            self.current = {"sg1.surfaceShader": "src.outColor",
                            "sg2.surfaceShader": "src.outColor"}

        def listConnections(self, plug, source=True, destination=False, plugs=False):
            upstream = self.current.get(plug)
            return [upstream] if upstream else []

        def connectAttr(self, src, dst, force=True):
            self.current[dst] = src

        def disconnectAttr(self, src, dst):
            self.current.pop(dst, None)

    scene = FakeScene()
    monkeypatch.setattr(converter_module.cmds, "listConnections", scene.listConnections)
    monkeypatch.setattr(converter_module.cmds, "connectAttr", scene.connectAttr)
    monkeypatch.setattr(converter_module.cmds, "disconnectAttr", scene.disconnectAttr)
    log = Logger()
    conv = MaterialConverter(config=ConfigLoader(), logger=log)
    sess = _session(log, tmp_path)
    result = ConversionResult(material="src", created=True, new_material="src_ai",
                              total_sgs=2)
    conv._commit_shading_engines(result, "src", "src_ai", ["sg1", "sg2"])
    assert result.converted is True
    sess.record_conversion_results([result])
    snap = sess.finish()
    body = snap.body
    assert "Shading engine wiring" in body
    assert "commit" in body and "replace" in body
    assert "sg1" in body and "sg2" in body
    assert "src_ai" in body
