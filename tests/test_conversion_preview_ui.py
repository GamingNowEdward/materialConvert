"""Offscreen Qt tests for the Converter preview panel and tab wiring."""

import pytest

from core.conversion_preview import (
    ConversionPreviewReport,
    MaterialPreview,
    PreviewFinding,
    STATUS_BLOCKED,
    STATUS_READY,
    STATUS_SKIPPED,
    STATUS_WARNING,
)
from core.logger import Logger
from core.results import ConversionResult
from ui import QtCore, QtWidgets
from ui.conversion_preview_panel import ConversionPreviewPanel
from ui.tabs import converter_tab as tab_module
from ui.tabs.converter_tab import ConverterTab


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


def _report(target="aiOpenPBRSurface"):
    wood = MaterialPreview(
        material="wood", uuid="uuid-wood", source_type="aiStandardSurface",
        target=target, status=STATUS_READY, sgs=["sg1"],
        summary="1 SG",
        reasons=[],
        unverified=["Preview is read-only."],
    )
    paint = MaterialPreview(
        material="paint", uuid="uuid-paint", source_type="VRayMtl",
        target=target, status=STATUS_WARNING, sgs=["sgPaint"],
        summary="Inversion (1 - value) will be applied to: specularRoughness",
        reasons=[
            PreviewFinding(
                code="inversion_required", severity="warning",
                message="Inversion (1 - value) will be applied to: specularRoughness",
                channel="specularRoughness", nodes=["paint"],
                suggestion="Confirm the source uses the glossiness convention.",
            ),
            PreviewFinding(
                code="alpha_luminance_shared", severity="warning",
                message="file12.outAlpha is shared by materials paint, other",
                channel="roughness", nodes=["file12", "paint", "other"],
                suggestion="Review every material using this shared texture.",
            ),
        ],
    )
    stone = MaterialPreview(
        material="stone", uuid="uuid-stone", source_type="aiStandardSurface",
        target=target, status=STATUS_BLOCKED, sgs=["stoneSG"],
        summary="Could not read stoneSG.displacementShader for the wiring snapshot",
        reasons=[
            PreviewFinding(
                code="sg_snapshot_unreadable", severity="blocked",
                message="Could not read stoneSG.displacementShader for the wiring snapshot",
                nodes=["stoneSG"],
                suggestion="Fix the shading engine read error and preview again.",
            ),
        ],
    )
    metal = MaterialPreview(
        material="metal", uuid="uuid-metal", source_type=target,
        target=target, status=STATUS_SKIPPED,
        summary="Already Arnold OpenPBR Surface",
        reasons=[
            PreviewFinding(
                code="already_target", severity="skip",
                message="Already Arnold OpenPBR Surface", nodes=["metal"],
            ),
        ],
    )
    return ConversionPreviewReport(
        target=target, materials=[wood, paint, stone, metal],
        scene_signature={"scene_name": "scene.mb"},
    )


def _tab(qapp, config=None):
    tab = ConverterTab(logger=Logger(), config=config)
    tab._widget = tab.build_ui()
    tab._widget.setParent(qapp._test_holder)
    tab.current_materials = ["wood", "paint", "stone", "metal"]
    return tab


def _select_target(tab, node_type):
    for index in range(tab.target_combo.count()):
        if tab.target_combo.itemData(index) == node_type:
            tab.target_combo.setCurrentIndex(index)
            return
    raise AssertionError(f"target {node_type} not found")


def _preview_tab(tab, monkeypatch, report=None):
    report = report or _report()
    calls = []

    def fake_preview(materials, target):
        calls.append((list(materials), target))
        return report

    monkeypatch.setattr(tab.converter_obj, "preview_conversion", fake_preview)
    tab._preview_conversion()
    return tab.preview_panel, calls


def test_panel_only_preselects_ready_and_enables_individual_warning_checks(qapp):
    panel = ConversionPreviewPanel(_report())
    panel.setParent(qapp._test_holder)
    panel.show()
    summary = panel.summary_label.text()
    assert "1 Ready" in summary
    assert "1 Warning" in summary
    assert "1 Blocked" in summary
    assert "1 Skipped" in summary
    assert "3 issue(s)" in summary

    wood_row = panel.row_for("wood")
    assert panel.table.item(wood_row, 0).checkState() == QtCore.Qt.Checked
    assert panel.table.item(wood_row, 0).flags() & QtCore.Qt.ItemIsUserCheckable

    paint_row = panel.row_for("paint")
    paint_cell = panel.table.item(paint_row, 0)
    assert paint_cell.checkState() == QtCore.Qt.Unchecked
    assert paint_cell.flags() & QtCore.Qt.ItemIsUserCheckable

    for disabled in ("stone", "metal"):
        row = panel.row_for(disabled)
        cell = panel.table.item(row, 0)
        assert not (cell.flags() & QtCore.Qt.ItemIsUserCheckable)

    assert panel.selected_materials() == ["wood"]
    assert panel.set_checked("paint", True) is True
    assert panel.selected_materials() == ["wood", "paint"]
    assert panel.set_checked("paint", False) is True
    assert panel.selected_materials() == ["wood"]
    assert panel.set_checked("stone", True) is False
    assert panel.set_checked("metal", True) is False
    assert panel.selected_materials() == ["wood"]
    panel.close()


def test_panel_shows_reasoning_issues_suggestion_and_unverified_notes(qapp):
    panel = ConversionPreviewPanel(_report())
    panel.setParent(qapp._test_holder)

    panel.table.selectRow(panel.row_for("paint"))
    text = panel.details.toPlainText()
    assert "Status: Warning" in text
    assert "inversion_required" in text
    assert "alpha_luminance_shared" in text
    assert "file12.outAlpha is shared" in text
    assert "Suggested action:" in text
    assert "Channel: roughness" in text

    panel.table.selectRow(panel.row_for("stone"))
    text = panel.details.toPlainText()
    assert "Status: Blocked" in text
    assert "sg_snapshot_unreadable" in text
    assert "stoneSG" in text

    panel.table.selectRow(panel.row_for("wood"))
    text = panel.details.toPlainText()
    assert "No issues found." in text
    assert "Not verified by preview:" in text
    panel.close()


def test_tab_preview_uses_current_queue_and_target_and_shows_panel(qapp, monkeypatch):
    tab = _tab(qapp)
    _select_target(tab, "aiOpenPBRSurface")
    panel, calls = _preview_tab(tab, monkeypatch)

    assert calls == [(["wood", "paint", "stone", "metal"], "aiOpenPBRSurface")]
    assert tab.preview_report is not None
    assert panel is not None
    assert panel.report is tab.preview_report
    assert not panel.isWindow()
    assert tab._widget.isAncestorOf(panel)
    assert tab._preview_layout.count() == 1
    tab._preview_conversion()
    assert tab._preview_layout.count() == 1
    assert tab.preview_panel is not panel
    assert panel not in tab._busy_widgets
    assert tab.guard.running is False
    panel.close()


def test_execute_selected_reuses_batch_execution_with_guard_and_only_selection(
        qapp, monkeypatch):
    tab = _tab(qapp)
    _select_target(tab, "aiOpenPBRSurface")
    panel, _calls = _preview_tab(tab, monkeypatch)
    report = tab.preview_report
    panel.set_checked("paint", True)
    panel.set_checked("wood", False)
    assert panel.selected_materials() == ["paint"]

    captured = {}

    def fake_convert_preview(preview_report, materials, target, on_progress=None):
        captured["report"] = preview_report
        captured["materials"] = list(materials)
        captured["target"] = target
        captured["guard_running"] = tab.guard.running
        return [
            ConversionResult(material=mat, new_material=mat + "_aiPBR",
                             created=True, converted=True, total_sgs=1, wired=1)
            for mat in materials
        ]

    monkeypatch.setattr(tab.converter_obj, "convert_preview", fake_convert_preview)
    monkeypatch.setattr(tab_module.cmds, "ls", lambda *a, **k: [])
    monkeypatch.setattr(tab_module, "show_result_banner", lambda *a, **k: True)

    panel._on_execute_clicked()

    assert captured["report"] is report
    assert captured["materials"] == ["paint"]
    assert captured["target"] == "aiOpenPBRSurface"
    assert captured["guard_running"] is True
    assert tab.guard.running is False
    assert tab.preview_report is None


def test_direct_conversion_path_is_preserved(qapp, monkeypatch):
    tab = _tab(qapp)
    _select_target(tab, "aiOpenPBRSurface")
    calls = []

    def fake_convert_all(materials, target, on_progress=None):
        calls.append((list(materials), target))
        return [ConversionResult(
            material=mat, created=True, converted=True, total_sgs=1, wired=1)
            for mat in materials]

    monkeypatch.setattr(tab.converter_obj, "convert_all", fake_convert_all)
    monkeypatch.setattr(tab_module.cmds, "ls", lambda *a, **k: [])
    monkeypatch.setattr(tab_module, "show_result_banner", lambda *a, **k: True)

    tab._run_conversion()

    assert calls == [(["wood", "paint", "stone", "metal"], "aiOpenPBRSurface")]
    assert tab.guard.running is False


def test_guard_prevents_reentrant_preview_execution(qapp, monkeypatch):
    tab = _tab(qapp)
    _select_target(tab, "aiOpenPBRSurface")
    panel, _calls = _preview_tab(tab, monkeypatch)
    called = []
    monkeypatch.setattr(
        tab.converter_obj, "convert_preview",
        lambda *a, **k: called.append(a) or [])
    assert tab.guard.try_begin() is True
    try:
        panel._on_execute_clicked()
    finally:
        tab.guard.end()
    assert called == []
    assert tab.guard.running is False


def test_target_change_invalidates_report_and_disables_panel(qapp, monkeypatch):
    tab = _tab(qapp)
    _select_target(tab, "aiOpenPBRSurface")
    panel, _calls = _preview_tab(tab, monkeypatch)
    assert tab.preview_report is not None

    other_index = None
    current = tab.target_combo.currentIndex()
    for index in range(tab.target_combo.count()):
        if index != current:
            other_index = index
            break
    tab.target_combo.setCurrentIndex(other_index)

    assert tab.preview_report is None
    assert panel.is_invalidated() is True
    assert panel.execute_button.isEnabled() is False
    assert "no longer valid" in panel.invalidation_label.text()
    panel.close()


def test_refresh_invalidates_report_and_disables_panel(qapp, monkeypatch):
    tab = _tab(qapp)
    _select_target(tab, "aiOpenPBRSurface")
    panel, _calls = _preview_tab(tab, monkeypatch)
    monkeypatch.setattr(tab_module.cmds, "ls", lambda *a, **k: [])

    tab.refresh_materials()

    assert tab.preview_report is None
    assert tab.current_materials == []
    assert panel.is_invalidated() is True
    assert panel.execute_button.isEnabled() is False
    panel.close()


def test_stale_preview_execution_is_rejected(qapp, monkeypatch):
    tab = _tab(qapp)
    _select_target(tab, "aiOpenPBRSurface")
    panel, _calls = _preview_tab(tab, monkeypatch)
    called = []
    monkeypatch.setattr(
        tab.converter_obj, "convert_preview",
        lambda *a, **k: called.append(a) or [])
    tab._invalidate_preview("Target material changed.")
    panel._on_execute_clicked()
    assert called == []
    panel.close()


def test_scene_change_invalidates_visible_preview(qapp, monkeypatch):
    tab = _tab(qapp)
    report = _report()
    report.scene_signature["scene_name"] = "initial.ma"
    panel, _ = _preview_tab(tab, monkeypatch, report)
    monkeypatch.setattr(tab_module.cmds, "file", lambda **kw: "next.ma", raising=False)
    tab._check_preview_scene()
    assert tab.preview_report is None
    assert not panel.execute_button.isEnabled()
    assert panel in tab._busy_widgets
    tab._close_preview_panel()
    assert panel not in tab._busy_widgets


def test_same_path_reload_invalidates_preview_and_cleans_up_listeners(qapp, monkeypatch):
    jobs = {}

    def script_job(**kwargs):
        if kwargs.get("listEvents"):
            return ["SceneOpened", "NewSceneOpened"]
        if "exists" in kwargs:
            return kwargs["exists"] in jobs
        if "kill" in kwargs:
            del jobs[kwargs["kill"]]
            return
        job = len(jobs) + 1
        jobs[job] = kwargs["event"]
        return job

    monkeypatch.setattr(tab_module.cmds, "scriptJob", script_job)
    tab = _tab(qapp)
    assert len(jobs) == 2
    for event, callback in jobs.values():
        panel, _ = _preview_tab(tab, monkeypatch)
        callback()
        assert tab.preview_report is None, event
        assert not panel.execute_button.isEnabled()
    tab._widget.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(tab._widget, QtCore.QEvent.DeferredDelete)
    assert not jobs


def test_failed_repeat_preview_disables_previous_results(qapp, monkeypatch):
    tab = _tab(qapp)
    panel, _ = _preview_tab(tab, monkeypatch)

    def fail(*args):
        raise RuntimeError("scene query failed")

    monkeypatch.setattr(tab.converter_obj, "preview_conversion", fail)
    tab.preview_btn.click()
    assert tab.preview_report is None
    assert panel.is_invalidated()
    assert not panel.execute_button.isEnabled()
    assert not tab._scene_timer.isActive()
