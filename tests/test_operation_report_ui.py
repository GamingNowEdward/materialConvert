"""Offscreen Qt tests for operation reports, Copy Report and log history."""
import os
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

import maya.cmds as cmds
from material_convert.core.builder.context import BuilderContext
from material_convert.core.builder.results import BuildResult
from material_convert.core.config.loader import ConfigLoader
from material_convert.core.conversion.results import ConversionResult
from material_convert.core.logger import Logger
from material_convert.core.reporting import session as report_session
from material_convert.core.reporting.session import start_operation
from material_convert.ui import QtCore, QtGui, QtWidgets
from material_convert.ui.log_panel import LogViewer
from material_convert.ui.tabs import converter_tab as converter_module
from material_convert.ui.tabs.batch_builder_tab import BatchBuilderTab
from material_convert.ui.tabs.builder_tab import BuilderTab
from material_convert.ui.tabs.colorspace_tab import ColorspaceTab
from material_convert.ui.tabs.converter_tab import ConverterTab
from material_convert.ui.tabs import log_tab as log_tab_module
from material_convert.ui import log_panel


@pytest.fixture(scope="module")
def qapp():
    app = QtWidgets.QApplication.instance()
    if app is None:
        app = QtWidgets.QApplication([])
    app._test_holder = QtWidgets.QWidget()
    yield app
    app._test_holder.deleteLater()
    app.sendPostedEvents(None, QtCore.QEvent.DeferredDelete)
    app.processEvents()


def _build(qapp, tab):
    widget = tab.build_ui()
    widget.setParent(qapp._test_holder)
    return widget


def _converter_tab(qapp, monkeypatch, tmp_path, logger=None):
    monkeypatch.setattr(
        report_session, "default_logs_root",
        lambda: str(tmp_path / "logs"))
    log = logger or Logger()
    tab = ConverterTab(logger=log, config=ConfigLoader())
    _build(qapp, tab)
    tab.refresh_materials = lambda: None
    tab.current_materials = ["matA", "matB"]
    index = tab.target_combo.findData("aiStandardSurface")
    assert index >= 0
    tab.target_combo.setCurrentIndex(index)
    return tab, log


def _mock_scene(monkeypatch, scene_path="C:/projects/LivingRoom_v003.ma",
                version="2027"):
    monkeypatch.setattr(cmds, "file", lambda *a, **k: scene_path)
    monkeypatch.setattr(cmds, "about", lambda *a, **k: version)
    monkeypatch.setattr(cmds, "select", lambda *a, **k: None)


def _fake_convert_all(log, results, events=True, callbacks=None):
    def fake_convert_all(materials, target_node_type, on_progress=None):
        log.debug("hidden-debug-line", source="FakeConverter")
        if events:
            source_types = {
                "matA": "aiStandardSurface",
                "matB": "VRayMtl",
            }
            for material in materials:
                log.info(
                    "Converting: %s" % material, source="MaterialConverter",
                    event="material_start",
                    details={"material": material,
                             "source_type": source_types.get(material, "Unknown")})
        if callbacks is not None:
            callbacks.append(True)
        if on_progress is not None:
            on_progress(len(results), len(results), results[-1] if results else None)
        return list(results)
    return fake_convert_all


def _conversion_results():
    return [
        ConversionResult(material="matA", new_material="matA_ai",
                         created=True, converted=True, wired=1, total_sgs=1),
        ConversionResult(material="matB", new_material="matB_ai",
                         created=True, converted=True, wired=1, total_sgs=1,
                         issues=["some channel issue"]),
    ]


def test_converter_report_creation_copy_and_menu(qapp, monkeypatch, tmp_path):
    tab, log = _converter_tab(qapp, monkeypatch, tmp_path)
    _mock_scene(monkeypatch)
    assert not (tmp_path / "logs").exists()
    assert tab.copy_report_btn is not None
    assert tab.copy_report_btn.text() == "Copy Report"
    assert tab.copy_report_btn.isEnabled() is False
    labels = [action.text() for action in tab.copy_report_menu.actions()]
    assert labels == ["Copy Report", "Copy Full Report", "Open Report",
                      "Open Log Folder"]
    assert not any(action.isEnabled()
                   for action in tab.copy_report_actions.values())

    observed_enabled = []
    original_convert = _fake_convert_all(log, _conversion_results())

    def checking_convert(materials, target_node_type, on_progress=None):
        observed_enabled.append(tab.copy_report_btn.isEnabled())
        # Re-entrant submit during the busy window is rejected, no second report.
        tab._run_conversion()
        return original_convert(materials, target_node_type, on_progress)

    monkeypatch.setattr(tab.converter_obj, "convert_all", checking_convert)
    tab._run_conversion()
    assert observed_enabled == [False]
    snap = tab.last_report
    assert snap is not None
    assert snap.operation == "Conversion"
    assert snap.renderer == "arnold"
    assert snap.scene == "LivingRoom_v003.ma"
    assert snap.file_complete is True
    assert snap.full_available is True
    assert snap.status == "Completed with issues"
    logs_dir = tmp_path / "logs" / "LivingRoom_v003"
    files = list(logs_dir.glob("*_Conversion_Arnold.md"))
    assert len(files) == 1
    assert snap.report_path == str(files[0])
    file_text = files[0].read_text(encoding="utf-8")
    assert file_text == snap.full_text
    assert file_text.startswith(snap.body)
    assert "## Detailed Log" not in snap.body
    assert "hidden-debug-line" in snap.full_text
    assert "hidden-debug-line" not in snap.body
    assert "aiStandardSurface" in snap.body
    assert "VRayMtl" in snap.body
    assert "some channel issue" in snap.body
    assert tab.copy_report_btn.isEnabled() is True
    for key in ("copy", "full", "open", "folder"):
        assert tab.copy_report_actions[key].isEnabled() is True

    callbacks = []
    monkeypatch.setattr(
        QtCore.QTimer, "singleShot",
        staticmethod(lambda ms, cb: callbacks.append(cb)))
    assert tab._copy_report(full=False) is True
    clipboard = QtWidgets.QApplication.clipboard()
    assert clipboard.text() == snap.body
    assert tab.copy_report_btn.text() == "Copied!"
    assert callbacks
    callbacks[-1]()
    assert tab.copy_report_btn.text() == "Copy Report"

    # Copy Full Report menu action copies body + complete DEBUG raw log.
    tab.copy_report_actions["full"].trigger()
    assert clipboard.text() == snap.full_text
    assert "hidden-debug-line" in clipboard.text()
    assert "[DEBUG]" in clipboard.text()

    # Open Report / Open Log Folder use system opener URLs.
    opened = []

    class FakeServices:
        @staticmethod
        def openUrl(url):
            opened.append(url.toLocalFile())
            return True

    fake_qtgui = SimpleNamespace(QDesktopServices=FakeServices)
    monkeypatch.setattr(converter_module, "QtGui", fake_qtgui)
    tab.copy_report_actions["open"].trigger()
    tab.copy_report_actions["folder"].trigger()
    assert [os.path.normpath(p) for p in opened] == [
        os.path.normpath(snap.report_path), os.path.normpath(snap.logs_dir)]

    # Target changes, clearing live log and scene changes keep latest snapshot.
    if tab.target_combo.count() > 1:
        tab.target_combo.setCurrentIndex(
            (tab.target_combo.currentIndex() + 1) % tab.target_combo.count())
    tab.log.clear()
    monkeypatch.setattr(cmds, "file", lambda *a, **k: "D:/other/NewScene.ma")
    assert tab._copy_report(full=False) is True
    assert clipboard.text() == snap.body
    assert tab.last_report is snap
    assert tab._open_report() is True
    assert os.path.normpath(opened[-1]) == os.path.normpath(snap.report_path)

    # Another operation does not overwrite the Converter snapshot.
    other = start_operation(
        tab.log, operation="MaterialBuild", renderer="arnold",
        renderer_label="Arnold", scene="D:/other/NewScene.ma",
        logs_root=str(tmp_path / "logs"), timestamp=time.time(),
    )
    tab.log.info("other-operation-line", source="Other")
    other.finish()
    assert tab.last_report is snap
    assert tab._copy_report(full=False) is True
    assert clipboard.text() == snap.body

    # File deleted: Open Report warns, body copy still works from memory.
    os.remove(snap.report_path)
    warnings = []
    monkeypatch.setattr(tab, "_show_copy_warning",
                        lambda title, message: warnings.append((title, message)))
    opened_before = list(opened)
    assert tab._open_report() is False
    assert opened == opened_before
    assert warnings and "deleted" in warnings[-1][1]
    assert tab._copy_report(full=False) is True
    assert clipboard.text() == snap.body


def test_clipboard_failure_prompts_and_allows_retry(qapp, monkeypatch, tmp_path):
    tab, log = _converter_tab(qapp, monkeypatch, tmp_path)
    _mock_scene(monkeypatch)
    monkeypatch.setattr(
        tab.converter_obj, "convert_all",
        _fake_convert_all(log, _conversion_results()))
    tab._run_conversion()
    snap = tab.last_report
    warnings = []
    monkeypatch.setattr(tab, "_show_copy_warning",
                        lambda title, message: warnings.append((title, message)))

    class BrokenClipboard:
        def setText(self, text):
            raise RuntimeError("clipboard locked")

    real_widgets = converter_module.QtWidgets
    monkeypatch.setattr(
        converter_module, "QtWidgets",
        SimpleNamespace(
            QApplication=SimpleNamespace(
                clipboard=lambda: BrokenClipboard())))
    assert tab._copy_report(full=False) is False
    assert warnings and "clipboard locked" in warnings[-1][1]
    assert tab.copy_report_btn.text() != "Copied!"

    # Restore real clipboard and retry succeeds.
    monkeypatch.setattr(converter_module, "QtWidgets", real_widgets)
    callbacks = []
    monkeypatch.setattr(
        QtCore.QTimer, "singleShot",
        staticmethod(lambda ms, cb: callbacks.append(cb)))
    assert tab._copy_report(full=False) is True
    assert tab.copy_report_btn.text() == "Copied!"
    assert QtWidgets.QApplication.clipboard().text() == snap.body


def test_converter_write_failure_falls_back_to_memory(qapp, monkeypatch, tmp_path):
    blocking = tmp_path / "blocked"
    blocking.write_text("not a directory", encoding="utf-8")
    monkeypatch.setattr(report_session, "default_logs_root", lambda: str(blocking))
    log = Logger()
    tab = ConverterTab(logger=log, config=ConfigLoader())
    _build(qapp, tab)
    tab.refresh_materials = lambda: None
    tab.current_materials = ["matA"]
    index = tab.target_combo.findData("aiStandardSurface")
    tab.target_combo.setCurrentIndex(index)
    _mock_scene(monkeypatch)
    monkeypatch.setattr(
        tab.converter_obj, "convert_all",
        _fake_convert_all(log, _conversion_results()[:1]))
    tab._run_conversion()
    snap = tab.last_report
    assert snap is not None
    assert snap.file_complete is False
    assert snap.report_path is None
    assert snap.full_available is True
    assert snap.body and "hidden-debug-line" in snap.full_text
    assert tab.copy_report_btn.isEnabled() is True
    assert tab.copy_report_actions["full"].isEnabled() is True
    assert tab.copy_report_actions["open"].isEnabled() is False
    assert tab._copy_report(full=False) is True
    assert QtWidgets.QApplication.clipboard().text() == snap.body
    write_warnings = [r for r in log.poll(0) if r.event == "report_write_failure"]
    assert len(write_warnings) == 1
    warnings = []
    monkeypatch.setattr(tab, "_show_copy_warning",
                        lambda title, message: warnings.append((title, message)))
    assert tab._open_report() is False
    assert warnings


def test_converter_exception_still_enables_copy(qapp, monkeypatch, tmp_path):
    tab, log = _converter_tab(qapp, monkeypatch, tmp_path)
    _mock_scene(monkeypatch)

    def boom(materials, target_node_type, on_progress=None):
        raise RuntimeError("conversion exploded")

    monkeypatch.setattr(tab.converter_obj, "convert_all", boom)
    with pytest.raises(RuntimeError, match="conversion exploded"):
        tab._run_conversion()
    assert tab.guard.running is False
    assert tab.copy_report_btn.isEnabled() is True
    snap = tab.last_report
    assert snap is not None and snap.status == "Failed"
    assert "conversion exploded" in snap.body
    assert tab._copy_report(full=False) is True
    assert "conversion exploded" in QtWidgets.QApplication.clipboard().text()


def test_builder_and_batch_builder_reports(qapp, monkeypatch, tmp_path):
    monkeypatch.setattr(
        report_session, "default_logs_root",
        lambda: str(tmp_path / "logs"))
    _mock_scene(monkeypatch, scene_path="")

    log = Logger()
    ctx = BuilderContext(logger=log)
    builder_tab = BuilderTab(ctx, logger=log)
    _build(qapp, builder_tab)
    index = builder_tab.mat_combo.findData("aiStandardSurface")
    builder_tab.mat_combo.setCurrentIndex(index)
    builder_tab.name_input.setText("MyMat")
    builder_tab.builder.build = lambda *a, **k: "M_MyMat"
    builder_tab.builder.last_build_issues = ["baseColor: demo warning"]
    assert builder_tab._create_material_logic() == "M_MyMat"
    files = list((tmp_path / "logs" / "Untitled").glob("*_MaterialBuild_Arnold.md"))
    assert len(files) == 1
    body = files[0].read_text(encoding="utf-8")
    assert "# Material Build Report" in body
    assert "M_MyMat" in body
    assert "baseColor: demo warning" in body

    log2 = Logger()
    ctx2 = BuilderContext(logger=log2)
    batch_tab = BatchBuilderTab(ctx2, logger=log2)
    _build(qapp, batch_tab)
    index = batch_tab.target_combo.findData("aiStandardSurface")
    batch_tab.target_combo.setCurrentIndex(index)

    def fake_build_all(materials, target_node_type, use_full_chain=True,
                       use_qss=True, on_progress=None):
        log2.info("fake batch line", source="BatchBuilder")
        result = BuildResult(material="rock", new_material="M_rock", built=True)
        if on_progress:
            on_progress(1, 1, result)
        return [result]

    batch_tab.batch_builder.build_all = fake_build_all
    results = batch_tab._run_batch(
        [{"name": "rock"}], "aiStandardSurface", True, True,
        selection_label="Build All")
    assert len(results) == 1
    files2 = list((tmp_path / "logs" / "Untitled").glob("*_BatchBuild_Arnold.md"))
    assert len(files2) == 1
    body2 = files2[0].read_text(encoding="utf-8")
    assert "# Batch Build Report" in body2
    assert "M_rock" in body2
    assert "fake batch line" in body2


def test_batch_scan_report(qapp, monkeypatch, tmp_path):
    monkeypatch.setattr(
        report_session, "default_logs_root",
        lambda: str(tmp_path / "logs"))
    _mock_scene(monkeypatch, scene_path="")
    texture_dir = tmp_path / "textures"
    texture_dir.mkdir()
    (texture_dir / "rock_BaseColor.png").write_bytes(b"")
    log = Logger()
    ctx = BuilderContext(logger=log)
    tab = BatchBuilderTab(ctx, logger=log)
    _build(qapp, tab)
    tab.directory_input.setText(str(texture_dir))
    tab._scan_directory()
    files = list((tmp_path / "logs" / "Untitled").glob("*_BatchScan.md"))
    assert len(files) == 1
    body = files[0].read_text(encoding="utf-8")
    assert "# Batch Scan Report" in body
    assert "Material groups" in body
    assert "str(texture_dir)" not in body


def test_colorspace_and_validation_reports(qapp, monkeypatch, tmp_path):
    monkeypatch.setattr(
        report_session, "default_logs_root",
        lambda: str(tmp_path / "logs"))
    _mock_scene(monkeypatch, scene_path="")
    set_attr_calls = []

    def get_attr(plug, **kwargs):
        if plug.endswith(".fileTextureName"):
            return "C:/tex/rock_BaseColor.png"
        if plug.endswith(".colorSpace"):
            return "Raw"
        return ""

    monkeypatch.setattr(cmds, "ls", lambda **kwargs: ["file1"])
    monkeypatch.setattr(cmds, "getAttr", get_attr)
    monkeypatch.setattr(cmds, "setAttr",
                        lambda *a, **k: set_attr_calls.append(a))
    monkeypatch.setattr(
        cmds, "colorManagementPrefs",
        lambda q=False, **kwargs: ["Utility - sRGB - Texture", "Utility - Raw"])
    monkeypatch.setattr(cmds, "listNodeTypes", lambda *a, **k: ["aiStandardSurface"])
    monkeypatch.setattr(cmds, "nodeType", lambda node: "transform")
    monkeypatch.setattr(cmds, "listConnections", lambda node, **k: [])
    monkeypatch.setattr(cmds, "listHistory", lambda *a, **k: [])
    monkeypatch.setattr(cmds, "undoInfo", lambda *a, **k: None)

    log = Logger()
    cs_tab = ColorspaceTab(logger=log, config=ConfigLoader())
    _build(qapp, cs_tab)
    cs_tab._guarded(cs_tab._refresh, "ColorspaceRefresh", "scan")
    files = list((tmp_path / "logs" / "Untitled").glob("*_ColorspaceRefresh.md"))
    assert len(files) == 1
    body = files[0].read_text(encoding="utf-8")
    assert "# Colorspace Refresh Report" in body
    assert "MATCHED" in body

    log2 = Logger()
    log_tab = log_tab_module.LogTab(logger=log2)
    _build(qapp, log_tab)

    class FakeValidator:
        def __init__(self, logger=None):
            self.log = logger

        def validate_all(self):
            self.log.log(
                "WARN", "minor warning", source="ConfigValidator",
                event="validation_check",
                details={"level": "WARN", "scope": "material/Foo",
                         "detail": "minor warning"})
            return [], {"total": 2, "ok": 1, "error": 0, "warn": 1,
                        "skip": 0, "info": 0}

    monkeypatch.setattr(log_tab_module, "ConfigValidator", FakeValidator)
    log_tab._run_validation()
    files2 = list((tmp_path / "logs" / "Untitled").glob("*_ConfigValidation.md"))
    assert len(files2) == 1
    body2 = files2[0].read_text(encoding="utf-8")
    assert "# Config Validation Report" in body2
    assert "minor warning" in body2
    assert log_tab.status_label.text().startswith("Last run: 1 OK")


def test_log_viewer_clear_keeps_history_and_open_folder(qapp, monkeypatch, tmp_path):
    monkeypatch.setattr(
        report_session, "default_logs_root",
        lambda: str(tmp_path / "logs"))
    _mock_scene(monkeypatch, scene_path="C:/scenes/HistScene.ma")
    log = Logger()
    viewer = LogViewer(log)
    viewer.setParent(qapp._test_holder)
    assert viewer.clear_btn.text() == "Clear Log"
    assert viewer.open_folder_btn.text() == "Open Log Folder"
    history_dir = tmp_path / "logs" / "HistScene"
    history_dir.mkdir(parents=True)
    history_file = history_dir / "old-report.md"
    history_file.write_text("# old\n", encoding="utf-8")
    log.info("live line", source="Test")
    viewer._drain_logs()
    assert viewer.model.rowCount() == 1
    viewer.clear_logs()
    assert viewer.model.rowCount() == 0
    assert log.poll(0) == []
    assert history_file.is_file()

    opened = []

    class FakeServices:
        @staticmethod
        def openUrl(url):
            opened.append(url.toLocalFile())
            return True

    monkeypatch.setattr(
        log_panel, "QtGui", SimpleNamespace(QDesktopServices=FakeServices))
    monkeypatch.setattr(
        log_panel, "current_log_directory",
        lambda logger: str(tmp_path / "logs" / "MissingScene"))
    assert viewer.open_log_folder() is True
    assert [os.path.normpath(p) for p in opened] == [
        os.path.normpath(str(tmp_path / "logs" / "MissingScene"))]
    assert os.path.isdir(tmp_path / "logs" / "MissingScene")


def test_full_report_unavailable_prompts_instead_of_truncated_copy(
        qapp, monkeypatch, tmp_path):
    import dataclasses
    tab, log = _converter_tab(qapp, monkeypatch, tmp_path)
    _mock_scene(monkeypatch)
    monkeypatch.setattr(
        tab.converter_obj, "convert_all",
        _fake_convert_all(log, _conversion_results()))
    tab._run_conversion()
    snap = tab.last_report
    assert snap is not None and snap.full_available
    tab.last_report = dataclasses.replace(
        snap, full_available=False, full_text=None)
    tab._update_copy_report_state()
    assert tab.copy_report_actions["copy"].isEnabled() is True
    assert tab.copy_report_actions["full"].isEnabled() is False
    warnings = []
    monkeypatch.setattr(tab, "_show_copy_warning",
                        lambda title, message: warnings.append((title, message)))
    QtWidgets.QApplication.clipboard().setText("sentinel")
    assert tab._copy_report(full=True) is False
    assert warnings and "not available" in warnings[-1][1]
    assert QtWidgets.QApplication.clipboard().text() == "sentinel"
    assert tab._copy_report(full=False) is True
    assert QtWidgets.QApplication.clipboard().text() == snap.body


def test_window_open_and_tab_switch_create_no_files(qapp, monkeypatch, tmp_path):
    monkeypatch.setattr(
        report_session, "default_logs_root",
        lambda: str(tmp_path / "logs"))
    from material_convert.ui.main_window import MainWindow
    window = MainWindow()
    try:
        assert window.tab_widget.count() == 6
        for index in range(window.tab_widget.count()):
            window.tab_widget.setCurrentIndex(index)
            qapp.processEvents()
        assert not (tmp_path / "logs").exists()
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()


def test_display_filter_does_not_affect_report_capture(qapp, monkeypatch, tmp_path):
    tab, log = _converter_tab(qapp, monkeypatch, tmp_path)
    _mock_scene(monkeypatch)
    monkeypatch.setattr(
        tab.converter_obj, "convert_all",
        _fake_convert_all(log, _conversion_results()))
    tab._run_conversion()
    snap = tab.last_report
    assert "hidden-debug-line" in snap.full_text
    viewer = LogViewer(log)
    viewer.setParent(qapp._test_holder)
    viewer._drain_logs()
    # Hide DEBUG rows in the viewer proxy.
    viewer._filters["DEBUG"].setChecked(False)
    viewer._refresh_filters()
    visible_messages = []
    for row in range(viewer.proxy.rowCount()):
        src = viewer.proxy.mapToSource(viewer.proxy.index(row, 0))
        visible_messages.append(viewer.model.record_at(src.row()).message)
    assert not any("hidden-debug-line" in msg for msg in visible_messages)
    assert "hidden-debug-line" in snap.full_text
    assert tab._copy_report(full=True) is True
    assert "hidden-debug-line" in QtWidgets.QApplication.clipboard().text()
