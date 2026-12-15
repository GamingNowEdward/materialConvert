"""Batch Builder table: status colours and the legend under the table."""

import pytest

from material_convert.core.builder.context import BuilderContext
from material_convert.core.logger import Logger
from material_convert.ui import QtCore, QtWidgets
from material_convert.ui.tabs import batch_builder_tab as tab_module
from material_convert.ui.tabs.batch_builder_tab import BatchBuilderTab


@pytest.fixture(scope="module")
def qapp():
    app = QtWidgets.QApplication.instance()
    if app is None:
        app = QtWidgets.QApplication([])
    # Qt must own every test widget: PySide6 segfaults at interpreter exit when
    # the Python GC deletes a top-level widget directly ("shared QObject was
    # deleted directly").  Parenting each UI to one holder makes C++ the owner,
    # and the holder is then deleted here in a single, ordered step.
    app._test_holder = QtWidgets.QWidget()
    yield app
    app._test_holder.deleteLater()
    app.sendPostedEvents(None, QtCore.QEvent.DeferredDelete)
    app.processEvents()


def _tab(qapp):
    ctx = BuilderContext(logger=Logger())
    tab = BatchBuilderTab(ctx, logger=Logger())
    # keep the Qt widget alive for the duration of the test
    tab._widget = tab.build_ui()
    tab._widget.setParent(qapp._test_holder)
    return tab


def _scan_result():
    return {
        "materials": [{
            "name": "rock",
            "channels": {
                "baseColor": {"channel": "BaseColor", "path": "C:/t/rock_COL.png",
                              "options": {}},
                "normal_bump": {"channel": "Normal", "path": "C:/t/rock_NRM16.png",
                                "options": {}},
            },
        }],
        "unparsed": ["C:/t/rock_Preview.png"],
        "conflicts": [{
            "material": "rock",
            "common_attr": "normal_bump",
            "existing": "C:/t/rock_NRM16.png",
            "kept": "C:/t/rock_NRM16.png",
            "candidates": ["C:/t/rock_NRM16.png", "C:/t/rock_NRM.png"],
            "dropped": ["C:/t/rock_NRM.png"],
        }],
        "conflict_materials": ["rock"],
    }


def _background(item):
    return item.background().color().name().lower()


def test_status_rows_are_coloured_by_severity(qapp):
    tab = _tab(qapp)
    tab.scan_result = _scan_result()

    tab._populate_table()

    rows = {}
    for row in range(tab.table.rowCount()):
        status = tab.table.item(row, 3).text()
        rows.setdefault(status, []).append(row)

    # an OK row is not painted at all
    ok_row = rows["OK"][0]
    assert tab.table.item(ok_row, 0).background().style() == QtCore.Qt.NoBrush

    kept_row = rows["CONFLICT (kept)"][0]
    assert _background(tab.table.item(kept_row, 0)) == tab_module._KEPT_CONFLICT_BG

    dropped_row = rows["CONFLICT"][0]
    assert _background(tab.table.item(dropped_row, 0)) == tab_module._DROPPED_CONFLICT_BG

    unparsed_row = rows["UNPARSED"][0]
    assert _background(tab.table.item(unparsed_row, 0)) == tab_module._UNPARSED_BG

    # the three problem states are visually distinct
    assert len({tab_module._KEPT_CONFLICT_BG, tab_module._DROPPED_CONFLICT_BG,
                tab_module._UNPARSED_BG}) == 3


def test_table_legend_explains_the_statuses(qapp):
    tab = _tab(qapp)

    legend = tab.table_legend.text()

    assert "CONFLICT (kept)" in legend
    assert "UNPARSED" in legend


def test_custom_editor_parses_overrides_and_ignores(qapp):
    tab = _tab(qapp)
    tab.custom_ignore.setText("Ignore = METALNESS, metalness   # trailing comment")
    tab.custom_edits["Color"].setPlainText("BaseColor =\nNope = x\n")
    tab.custom_edits["Scalar"].setPlainText("# comment\nRoughness = gloss_inv, rgh2\n")

    aliases, ignores, unknown = tab._parse_custom_text()

    assert aliases == {"Roughness": ["gloss_inv", "rgh2"]}
    assert ignores == ["metalness", "metalness"]
    assert unknown == ["Nope"]


def test_custom_editor_channel_names_are_case_insensitive(qapp):
    tab = _tab(qapp)
    tab.custom_edits["Color"].setPlainText("basecolor = skin\n")

    aliases, _ignores, unknown = tab._parse_custom_text()

    assert aliases == {"BaseColor": ["skin"]}
    assert unknown == []


def test_custom_editor_groups_channels_by_type(qapp):
    tab = _tab(qapp)

    assert set(tab.custom_edits) == {"Color", "Scalar", "Geometry"}
    assert "BaseColor = " in tab.custom_edits["Color"].toPlainText()
    assert "Roughness = " in tab.custom_edits["Scalar"].toPlainText()
    assert "Normal = " in tab.custom_edits["Geometry"].toPlainText()


def test_clear_custom_restores_the_default_skeleton(qapp):
    tab = _tab(qapp)
    tab.custom_ignore.setText("Ignore = metalness")
    tab.custom_edits["Scalar"].setPlainText("Roughness = x")
    tab._clear_custom()

    assert tab.custom_ignore.text() == "Ignore = "
    assert "Roughness = " in tab.custom_edits["Scalar"].toPlainText()
    assert "BaseColor = " in tab.custom_edits["Color"].toPlainText()
    assert tab.config.get_session_aliases() == {}
