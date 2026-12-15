"""Offscreen Qt tests for the editable A1/A2/A3 Batch Builder flow."""

from pathlib import Path

import pytest

from material_convert.core.builder.context import BuilderContext
from material_convert.core.logger import LogLevel, Logger
from material_convert.core.builder.results import BuildResult
from material_convert.core.texture.filename_match import ChannelMatcher
from material_convert.core.config.loader import ConfigLoader
from material_convert.ui import QtCore, QtWidgets
from material_convert.ui.tabs.batch_builder_tab import BatchBuilderTab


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


def _tab(qapp):
    ctx = BuilderContext(logger=Logger())
    tab = BatchBuilderTab(ctx, logger=Logger())
    tab._widget = tab.build_ui()
    tab._widget.setParent(qapp._test_holder)
    return tab


def _write(root, relative):
    path = Path(root) / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("", encoding="utf-8")
    return path


def _scan(tab, directory, **options):
    tab.directory_input.setText(str(directory))
    if options.get("recursive"):
        tab.cb_recursive.setChecked(True)
    if options.get("separate"):
        tab.cb_separate_dirs.setChecked(True)
    if options.get("group_resolution"):
        tab.cb_group_resolution.setChecked(True)
    tab._scan_directory()


def _row_for_candidate(tab, candidate_id):
    for row in range(tab.table.rowCount()):
        item = tab.table.item(row, 0)
        data = item.data(QtCore.Qt.UserRole) if item else None
        if isinstance(data, dict) and data.get("candidate_id") == candidate_id:
            return row
    raise AssertionError(f"row not found for {candidate_id}")


def _row_for_filename(tab, filename):
    for row in range(tab.table.rowCount()):
        item = tab.table.item(row, 2)
        if item and item.text().endswith(filename):
            return row
    raise AssertionError(f"row not found for {filename}")


def _select(tab, row):
    tab.table.clearSelection()
    tab.table.selectRow(row)
    tab._update_action_states()


def _select_filename(tab, filename):
    _select(tab, _row_for_filename(tab, filename))


def _candidate_id(tab, filename):
    for candidate in tab.model.dataset.candidates.values():
        if candidate.filename == filename:
            return candidate.id
    raise AssertionError(f"candidate not found for {filename}")


class FakeBatchBuilder:
    def __init__(self):
        self.calls = []

    def build_all(self, materials, node_type, use_full_chain=True,
                  use_qss=True, on_progress=None):
        self.calls.append({
            "materials": materials,
            "node_type": node_type,
            "use_full_chain": use_full_chain,
            "use_qss": use_qss,
        })
        results = []
        for material in materials:
            result = BuildResult(
                material=material["name"],
                new_material=f"M_{material['name']}",
                built=True,
            )
            results.append(result)
        if on_progress:
            for index, result in enumerate(results, start=1):
                on_progress(index, len(results), result)
        return results


def _sample_dir(tmp_path):
    _write(tmp_path, "Cliff/rock_BaseColor_2K.png")
    _write(tmp_path, "Cliff/rock_BaseColor_4K.png")
    _write(tmp_path, "Cliff/rock_Roughness.png")
    _write(tmp_path, "Cliff/rock_Glossiness.png")
    _write(tmp_path, "Cliff/rock_x17.png")
    _write(tmp_path, "Pebble/rock_BaseColor.png")
    _write(tmp_path, "Pebble/rock_Normal.png")
    _write(tmp_path, "Pebble/rock_Roughness.png")


def test_ui_scan_filters_search_user_roles_and_summary(tmp_path, qapp):
    _sample_dir(tmp_path)
    tab = _tab(qapp)
    _scan(tab, tmp_path, recursive=True, separate=True, group_resolution=True)

    assert tab.model is not None
    assert tab.stale_label.isVisible() is False
    assert tab.summary_label.text() == (
        "2 groups · 2 unresolved channels · 1 unparsed file")
    assert tab.filter_buttons["unresolved"].text() == "Unresolved 2"
    assert tab.filter_buttons["unparsed"].text() == "Unparsed 1"
    assert tab.filter_buttons["edited"].text() == "Edited 0"
    assert "Cliff_rock" in [
        tab.materials_to_build_list.item(i).text()
        for i in range(tab.materials_to_build_list.count())
    ] or any("Cliff_rock" in tab.materials_to_build_list.item(i).text()
             for i in range(tab.materials_to_build_list.count()))
    assert any("Pebble_rock" in tab.materials_to_build_list.item(i).text()
               for i in range(tab.materials_to_build_list.count()))

    # Filter to unresolved conflicts shows recommended + alternative rows.
    tab.filter_buttons["unresolved"].click()
    decisions = {
        tab.model.candidate(
            tab.table.item(row, 0).data(QtCore.Qt.UserRole)["candidate_id"]
        ).filename: tab.table.item(row, 3).text()
        for row in range(tab.table.rowCount())
    }
    assert decisions["rock_BaseColor_4K.png"] == "Recommended"
    assert decisions["rock_BaseColor_2K.png"] == "Alternative"
    assert decisions["rock_Roughness.png"] == "Recommended"
    assert decisions["rock_Glossiness.png"] == "Alternative"
    assert "rock_x17.png" not in decisions

    # Unparsed filter shows only the unparsed file.
    tab.filter_buttons["unparsed"].click()
    assert tab.table.rowCount() == 1
    assert tab.table.item(0, 3).text() == "Unparsed"
    data = tab.table.item(0, 0).data(QtCore.Qt.UserRole)
    assert data["candidate_id"].startswith("Cliff/rock_x17.png#")
    assert data["kind"] == "unparsed"

    # Search narrows the all view across material/channel/file text.
    tab.filter_buttons["all"].click()
    tab.search_input.setText("Glossiness")
    assert tab.table.rowCount() == 1
    assert tab.table.item(0, 2).text().endswith("rock_Glossiness.png")
    tab.search_input.setText("Pebble")
    assert tab.table.rowCount() == 3
    tab.search_input.clear()

    # Sorting must not break stable UserRole candidate identifiers.
    tab.table.sortItems(2, QtCore.Qt.DescendingOrder)
    row = _row_for_filename(tab, "rock_Glossiness.png")
    data = tab.table.item(row, 0).data(QtCore.Qt.UserRole)
    assert tab.model.candidate(data["candidate_id"]).filename == "rock_Glossiness.png"


def test_ui_use_texture_builds_inverted_glossiness_and_undo(tmp_path, qapp):
    _sample_dir(tmp_path)
    tab = _tab(qapp)
    fake = FakeBatchBuilder()
    tab.batch_builder = fake
    _scan(tab, tmp_path, recursive=True, separate=True, group_resolution=True)

    # Filtering/sorting/search then choosing a row still targets the right file.
    tab.filter_buttons["unresolved"].click()
    tab.table.sortItems(2, QtCore.Qt.AscendingOrder)
    _select_filename(tab, "rock_Glossiness.png")
    assert tab.btn_use.isEnabled()
    tab.btn_use.click()
    assert tab.model.stats()["unresolved_channels"] == 1
    assert tab.filter_buttons["edited"].text() == "Edited 1"

    cliff_id = next(s.group_id for s in tab.model.states()
                    if s.relative_dir == "Cliff")
    plan = tab.model.build_plan(group_ids=[cliff_id])
    assert plan.materials[0]["channels"]["specularRoughness"]["options"] == {
        "invert": True}
    assert plan.materials[0]["name"] == "Cliff_rock"

    tab.btn_undo.click()
    assert tab.model.stats()["unresolved_channels"] == 2
    assert "invert" not in str(tab.model.build_plan(group_ids=[cliff_id]).materials)

    # Build with explicit choice -> UI passes the frozen inverted input.
    tab.filter_buttons["all"].click()
    _select_filename(tab, "rock_Glossiness.png")
    tab.btn_use.click()
    assert tab._selected_candidate_ids() == [
        next(c.id for c in tab.model.dataset.candidates.values()
             if c.filename == "rock_Glossiness.png")]
    assert any("invert Glossiness" in tab.materials_to_build_list.item(i).text()
               for i in range(tab.materials_to_build_list.count()))
    _select_filename(tab, "rock_BaseColor_4K.png")
    tab.btn_use.click()
    cliff_id = next(s.group_id for s in tab.model.states()
                    if s.relative_dir == "Cliff")
    cliff_base = next(c.id for c in tab.model.dataset.candidates.values()
                      if c.filename == "rock_BaseColor_4K.png")
    _select(tab, _row_for_candidate(tab, cliff_base))
    tab.btn_build_selected.click()
    assert len(fake.calls) == 1
    built = {m["name"]: m for m in fake.calls[0]["materials"]}
    assert "Cliff_rock" in built
    assert built["Cliff_rock"]["channels"]["specularRoughness"]["options"] == {
        "invert": True}
    assert tab.last_build_report["adopted_recommended"] == 0


def test_ui_assign_ignore_restore_reset_rename_open_and_context_menu(
        tmp_path, qapp, monkeypatch):
    _sample_dir(tmp_path)
    tab = _tab(qapp)
    _scan(tab, tmp_path, recursive=True, separate=True, group_resolution=True)
    cliff_id = next(s.group_id for s in tab.model.states()
                    if s.relative_dir == "Cliff")
    ids = {c.filename: c.id for c in tab.model.dataset.candidates.values()}

    # Assign unparsed rock_x17.png to Cliff's Metallic.
    _select_filename(tab, "rock_x17.png")
    assert tab.btn_assign.isEnabled()
    monkeypatch.setattr(
        tab, "_prompt_assign_channel",
        lambda candidate_id: ("Metallic", cliff_id))
    tab.btn_assign.click()
    assert tab.model.stats()["unparsed"] == 0
    cliff_state = tab.model.group_state(cliff_id)
    assert cliff_state.channels["metallic"].chosen_id == ids["rock_x17.png"]
    assert tab.model.candidate_fields(ids["rock_x17.png"])["options"] == {}

    # Ignore / restore through the buttons and keep the id stable.
    _select_filename(tab, "rock_Roughness.png")
    assert tab.btn_ignore.isEnabled()
    tab.btn_ignore.click()
    assert tab.model.is_ignored(ids["rock_Roughness.png"])
    assert tab.filter_buttons["edited"].text() == "Edited 2"
    # The ignored row is visible in the all view and can be restored.
    _select_filename(tab, "rock_Roughness.png")
    assert tab.btn_restore.isEnabled()
    tab.btn_restore.click()
    assert not tab.model.is_ignored(ids["rock_Roughness.png"])

    # Reset Channel clears a manual selection.
    _select_filename(tab, "rock_Glossiness.png")
    tab.btn_use.click()
    assert tab.model.stats()["unresolved_channels"] == 1
    _select_filename(tab, "rock_Glossiness.png")
    assert tab.btn_reset_channel.isEnabled()
    tab.btn_reset_channel.click()
    assert tab.model.stats()["unresolved_channels"] == 2

    # Rename material changes only the build name; duplicate names are rejected.
    _select_filename(tab, "rock_BaseColor_4K.png")
    monkeypatch.setattr(tab, "_prompt_rename", lambda current: "CliffRock")
    tab.btn_rename.click()
    assert tab.model.group_state(cliff_id).target_name == "CliffRock"
    _select_filename(tab, "rock_BaseColor_4K.png")
    monkeypatch.setattr(tab, "_prompt_rename", lambda current: "Pebble_rock")
    tab.btn_rename.click()
    assert tab.model.group_state(cliff_id).target_name == "CliffRock"
    assert any("already exists" in r.message
               for r in tab.log.poll(0) if r.level == LogLevel.WARN)

    # Context menu includes every edit action.
    _select_filename(tab, "rock_Roughness.png")
    labels = [action.text() for action in tab._build_context_menu().actions()
              if action.text()]
    for expected in ("Use This Texture", "Assign Channel…", "Ignore",
                     "Restore", "Reset Channel", "Rename Material",
                     "Open File Location"):
        assert expected in labels

    # Open File Location reports the specific missing file and opens valid ones.
    missing = str(tmp_path / "does_not_exist.png")
    assert tab.open_file_location(missing) is False
    assert missing in tab.last_file_error
    opened = []
    monkeypatch.setattr(tab, "_open_directory", lambda directory: opened.append(directory))
    valid = str(tmp_path / "Cliff" / "rock_Roughness.png")
    assert tab.open_file_location(valid) is True
    assert opened and opened[0] == str(tmp_path / "Cliff")


def test_ui_stale_handling_and_rescan_edit_prompt(tmp_path, qapp, monkeypatch):
    _sample_dir(tmp_path)
    tab = _tab(qapp)
    fake = FakeBatchBuilder()
    tab.batch_builder = fake
    _scan(tab, tmp_path, recursive=True, separate=True, group_resolution=True)
    assert not tab._is_stale()

    # Change a grouping option -> stale; build is blocked and buttons disabled.
    tab.cb_group_resolution.setChecked(False)
    assert tab._is_stale()
    assert "stale" in tab.stale_label.text().lower()
    assert tab.btn_build_all.isEnabled() is False
    assert tab._build_materials() is None
    assert fake.calls == []
    tab.cb_group_resolution.setChecked(True)
    assert not tab._is_stale()
    assert tab.btn_build_all.isEnabled() is True

    # Change rules/custom text -> stale too.
    tab.custom_ignore.setText("Ignore = METALNESS")
    assert tab._is_stale()
    tab._clear_custom()
    assert not tab._is_stale()
    tab.custom_bit_depths.setText("16")
    assert tab._is_stale()
    tab.custom_bit_depths.setText("")
    assert not tab._is_stale()

    # Change directory text -> stale.
    tab.directory_input.setText(str(tmp_path / "elsewhere"))
    assert tab._is_stale()
    tab.directory_input.setText(str(tmp_path))
    assert not tab._is_stale()

    # A manual edit triggers the cancel/discard prompt on rescan.
    _select_filename(tab, "rock_Glossiness.png")
    tab.btn_use.click()
    assert tab.model.has_edits()
    prompts = []

    def cancel_prompt():
        prompts.append("cancel")
        return False

    monkeypatch.setattr(tab, "_confirm_discard_edits", cancel_prompt)
    tab._scan_directory()
    assert prompts == ["cancel"]
    assert tab.model.stats()["unresolved_channels"] == 1  # edit kept

    monkeypatch.setattr(tab, "_confirm_discard_edits", lambda: True)
    tab._scan_directory()
    assert tab.model.has_edits() is False
    assert tab.model.stats()["unresolved_channels"] == 2


def test_ui_skip_conflicts_build_all_selected_and_summary(tmp_path, qapp):
    _sample_dir(tmp_path)
    tab = _tab(qapp)
    fake = FakeBatchBuilder()
    tab.batch_builder = fake
    _scan(tab, tmp_path, recursive=True, separate=True, group_resolution=True)
    pebble_id = next(s.group_id for s in tab.model.states()
                     if s.relative_dir == "Pebble")

    # Skip conflicts on: Cliff is skipped, Pebble builds.
    tab.cb_skip_conflicts.setChecked(True)
    tab.btn_build_all.click()
    assert len(fake.calls) == 1
    assert [m["name"] for m in fake.calls[0]["materials"]] == ["Pebble_rock"]
    assert tab.last_build_report["skipped_conflicts"]
    assert tab.last_build_report["adopted_recommended"] == 0

    # Skip conflicts off: both build and recommended channels are counted.
    fake.calls.clear()
    tab.cb_skip_conflicts.setChecked(False)
    tab.btn_build_all.click()
    assert sorted(m["name"] for m in fake.calls[0]["materials"]) == [
        "Cliff_rock", "Pebble_rock"]
    assert tab.last_build_report["adopted_recommended"] == 2
    assert any("recommended" in r.message.lower()
               for r in tab.log.poll(0) if r.level == LogLevel.INFO)

    # Selecting several rows of the same group builds it exactly once, and
    # Build Selected/All give the same frozen material input for that group.
    fake.calls.clear()
    _select(tab, _row_for_filename(tab, "rock_BaseColor_4K.png"))
    selection = tab.table.selectionModel()
    row2 = _row_for_filename(tab, "rock_Glossiness.png")
    from material_convert.ui import QtCore as QtCoreModule
    index = tab.table.model().index(row2, 0)
    selection.select(index, QtCoreModule.QItemSelectionModel.Select |
                     QtCoreModule.QItemSelectionModel.Rows)
    tab._update_action_states()
    tab.btn_build_selected.click()
    assert len(fake.calls) == 1
    selected_materials = [m for m in fake.calls[0]["materials"]
                          if m["name"] == "Cliff_rock"]
    assert len(selected_materials) == 1
    selected_material = selected_materials[0]

    all_plan = tab.model.build_plan()
    all_material = next(m for m in all_plan.materials
                        if m["name"] == "Cliff_rock")
    assert selected_material == all_material

    # Pebble-only selected build never includes Cliff textures.
    fake.calls.clear()
    tab.cb_skip_conflicts.setChecked(True)
    _select_filename(tab, "rock_BaseColor.png")
    # The selected row is Pebble because both directories have that filename;
    # target the Pebble row explicitly by candidate id.
    pebble_base = next(c.id for c in tab.model.dataset.candidates.values()
                       if c.filename == "rock_BaseColor.png"
                       and c.relative_dir == "Pebble")
    _select(tab, _row_for_candidate(tab, pebble_base))
    tab.btn_build_selected.click()
    assert len(fake.calls) == 1
    assert [m["name"] for m in fake.calls[0]["materials"]] == ["Pebble_rock"]
    assert all("Cliff" not in str(m) for m in fake.calls[0]["materials"])


def test_ui_missing_file_marks_group_and_keeps_other_valid_groups(tmp_path, qapp):
    _sample_dir(tmp_path)
    tab = _tab(qapp)
    fake = FakeBatchBuilder()
    tab.batch_builder = fake
    _scan(tab, tmp_path, recursive=True, separate=True, group_resolution=True)

    missing = tmp_path / "Cliff" / "rock_BaseColor_4K.png"
    missing.unlink()
    tab.btn_build_all.click()
    assert len(fake.calls) == 1
    assert [m["name"] for m in fake.calls[0]["materials"]] == ["Pebble_rock"]
    assert tab.last_build_report["skipped_missing"]
    assert str(missing) in tab.last_build_report["missing_files"]
    assert any(str(missing) in r.message
               for r in tab.log.poll(0) if r.level == LogLevel.ERROR)
    # The affected group is visibly marked, not silently swapped to 2K.
    decisions = [tab.table.item(row, 3).text()
                 for row in range(tab.table.rowCount())]
    assert "Missing File" in decisions
    assert not any("rock_BaseColor_2K.png" in str(m)
                   for m in fake.calls[0]["materials"])
    assert tab.materials_to_build_list.count() == 1
    missing.touch()
    tab.btn_build_all.click()
    assert tab.materials_to_build_list.count() == 2
    assert all(tab.table.item(i, 3).text() != "Missing File"
               for i in range(tab.table.rowCount()))


def test_ui_options_persist_and_declared_bit_depth_rule(tmp_path, qapp):
    _write(tmp_path, "stone_Roughness_16.png")
    _write(tmp_path, "stone_Roughness_8.png")
    tab = _tab(qapp)
    _scan(tab, tmp_path)
    assert len(tab.model.states()) == 2
    tab._clear_custom()
    tab.custom_bit_depths.setText("8, 16")
    tab._scan_directory()
    assert len(tab.model.states()) == 1
    state = tab.model.states()[0]
    channel = state.channels["specularRoughness"]
    assert tab.model.candidate(channel.recommended_id).filename == (
        "stone_Roughness_16.png")
    assert "options" not in tab.model.candidate(channel.recommended_id).options
