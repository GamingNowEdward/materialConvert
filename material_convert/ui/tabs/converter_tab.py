from .. import QtWidgets, QtCore
import maya.cmds as cmds

from ...core.config.loader import ConfigLoader
from ...core.conversion.converter import MaterialConverter
from ...core.logger import get_logger
from ...core.conversion.results import summarize_results
from ...core.scene import node_utils
from ..widgets import populate_material_targets
from ..feedback import show_result_banner
from ..operation_state import OperationGuard

_SOURCE = "ConverterTab"


class ConverterTab:

    def __init__(self, logger=None, config=None):
        self.log = logger or get_logger()
        self.config = config or ConfigLoader()
        self.converter_obj = MaterialConverter(logger=self.log, config=self.config)
        self.current_materials = []
        self.selection_display = None
        self.mat_list = None
        self.target_combo = None
        self.progress_bar = None
        self.guard = OperationGuard(logger=self.log, source=_SOURCE)
        self._busy_widgets = []

    @property
    def on_busy_change(self):
        return self.guard.on_change

    @on_busy_change.setter
    def on_busy_change(self, callback):
        self.guard.on_change = callback

    def build_ui(self):
        widget = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(widget)
        layout.setSpacing(10)
        layout.setContentsMargins(12, 12, 12, 12)

        sel_group = QtWidgets.QGroupBox("Selection Source")
        sel_layout = QtWidgets.QVBoxLayout(sel_group)
        sel_layout.setSpacing(8)
        sel_layout.setContentsMargins(12, 14, 12, 12)

        sel_form = QtWidgets.QFormLayout()
        sel_form.setLabelAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
        sel_form.setFormAlignment(QtCore.Qt.AlignLeft | QtCore.Qt.AlignTop)
        sel_form.setSpacing(8)

        obj_row = QtWidgets.QHBoxLayout()
        obj_row.setSpacing(6)
        self.selection_display = QtWidgets.QLineEdit()
        self.selection_display.setReadOnly(True)
        refresh_btn = QtWidgets.QPushButton("Refresh")
        refresh_btn.setObjectName("refreshBtn")
        refresh_btn.clicked.connect(self.refresh_materials)
        obj_row.addWidget(self.selection_display)
        obj_row.addWidget(refresh_btn)

        sel_form.addRow("Selected Objects:", obj_row)

        self.mat_list = QtWidgets.QListWidget()
        sel_form.addRow("Found Materials:", self.mat_list)

        sel_layout.addLayout(sel_form)
        layout.addWidget(sel_group, stretch=2)

        conv_group = QtWidgets.QGroupBox("Conversion Settings")
        conv_layout = QtWidgets.QVBoxLayout(conv_group)
        conv_layout.setSpacing(10)
        conv_layout.setContentsMargins(12, 14, 12, 12)

        conv_form = QtWidgets.QFormLayout()
        conv_form.setLabelAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
        conv_form.setSpacing(8)

        self.target_combo = QtWidgets.QComboBox()
        self.target_combo.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        conv_form.addRow("Target Engine/Shader:", self.target_combo)
        conv_layout.addLayout(conv_form)

        btn_row = QtWidgets.QHBoxLayout()
        btn_row.setSpacing(8)
        convert_btn = QtWidgets.QPushButton("Convert All Materials")
        convert_btn.setObjectName("convertBtn")
        convert_btn.setMinimumHeight(28)
        convert_btn.clicked.connect(self._on_convert_clicked)
        btn_row.addStretch()
        btn_row.addWidget(convert_btn)
        conv_layout.addLayout(btn_row)
        self._busy_widgets = [convert_btn, refresh_btn, self.target_combo]

        self.progress_bar = QtWidgets.QProgressBar()
        self.progress_bar.setVisible(False)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setFormat("%v / %m")
        conv_layout.addWidget(self.progress_bar)

        layout.addWidget(conv_group, stretch=0)
        layout.addStretch(3)

        self._populate_target_list()
        return widget

    def _populate_target_list(self):
        populate_material_targets(
            self.target_combo, self.config, logger=self.log,
            source=_SOURCE, label="conversion",
        )

    def _on_convert_clicked(self, checked=False):
        del checked
        self._run_conversion()

    def refresh_materials(self):
        self.mat_list.clear()
        self.current_materials = []

        try:
            selection = cmds.ls(sl=True)
        except Exception as exc:
            self.log.warn(f"Failed to query Maya selection: {exc}", source=_SOURCE)
            selection = []

        if not selection:
            self.selection_display.setText("(Nothing Selected)")
            self.log.warn("No Maya objects currently selected.", source=_SOURCE)
            return

        names = selection[:5]
        display = ", ".join(names)
        if len(selection) > 5:
            display += f" (+{len(selection) - 5} more)"
        self.selection_display.setText(display)

        try:
            materials = node_utils.get_materials_from_selection(logger=self.log)
        except Exception as exc:
            self.log.error(f"Failed to collect materials from selection: {exc}", source=_SOURCE)
            materials = []

        self.current_materials = materials

        if not materials:
            self.log.warn("No PBR shader nodes found on selection.", source=_SOURCE)
            return

        for mat in materials:
            try:
                node_type = node_utils.identify_node_type(mat)
            except Exception as exc:
                self.log.warn(f"Failed to identify material {mat}: {exc}", source=_SOURCE)
                node_type = ""
            display_name = self.config.get_display_name(node_type)
            item_text = f" {mat}   ({display_name})"
            item = QtWidgets.QListWidgetItem(item_text)
            item.setData(256, mat)
            self.mat_list.addItem(item)

        self.log.info(f"Successfully tracked {len(materials)} material(s).", source=_SOURCE)

    def _run_conversion(self):
        if not self.current_materials:
            self.log.error("Execution halted: material queue is empty.", source=_SOURCE)
            return
        # Snapshot the inputs so a mid-run selection change cannot alter the batch.
        materials = list(self.current_materials)

        target_node_type = self.target_combo.currentData()
        if not target_node_type:
            self.log.error("Execution halted: Target format undefined.", source=_SOURCE)
            return

        total = len(materials)
        if not self.guard.try_begin():
            return
        try:
            self.progress_bar.setMaximum(total)
            self.progress_bar.setValue(0)
            self.progress_bar.setVisible(True)
            QtWidgets.QApplication.processEvents()

            def _on_progress(done, total_count, result):
                # Throttle repaints: roughly every 5 materials and always the last one.
                if done == total_count or done % 5 == 0:
                    try:
                        self.progress_bar.setValue(done)
                        QtWidgets.QApplication.processEvents()
                    except RuntimeError as exc:
                        # The window was closed while the batch was running.
                        self.log.debug(f"Progress UI unavailable: {exc}", source=_SOURCE)

            results = self.converter_obj.convert_all(
                materials, target_node_type, on_progress=_on_progress
            )

            self.progress_bar.setValue(total)
            self.progress_bar.setVisible(False)

            new_mats = [r.new_material for r in results if r.converted and r.new_material]
            if new_mats:
                try:
                    cmds.select(new_mats)
                except Exception as exc:
                    self.log.warn(f"Failed to select converted materials: {exc}", source=_SOURCE)

            summary = summarize_results(results)
            issue_results = [r for r in results if r.has_issues]
            if issue_results:
                self.log.warn(
                    f"{summary['with_issues']} material(s) converted with channel issue(s); "
                    f"see the log for details",
                    source=_SOURCE,
                    nodes=tuple(r.new_material or r.material for r in issue_results),
                )
            failed_results = [
                r for r in results
                if not r.skipped and (r.unwired or not (r.created and r.converted))
            ]
            if failed_results:
                self.log.error(
                    f"{summary['failed']} material(s) failed to convert; see the log for details",
                    source=_SOURCE,
                    nodes=tuple(r.new_material or r.material for r in failed_results),
                )
            rolled_back = [r for r in failed_results if r.wired_before_rollback]
            if rolled_back:
                # Surface the "k of N SGs had been wired before the rollback"
                # diagnostic instead of collapsing it into a plain failure.
                self.log.warn(
                    f"{len(rolled_back)} material(s) had shading engine(s) wired and "
                    f"then rolled back after a later SG failed: "
                    f"{', '.join(f'{r.material} ({r.wired_before_rollback}/{r.total_sgs})' for r in rolled_back)}",
                    source=_SOURCE,
                    nodes=tuple(r.new_material or r.material for r in rolled_back),
                )
            show_result_banner(
                summary["failed"], summary["with_issues"],
                ok_message=f"{summary['converted']} material(s) converted",
                partial=summary["partial_wired"],
            )

            self.refresh_materials()
        finally:
            self.guard.end()
            try:
                self.progress_bar.setVisible(False)
            except RuntimeError as exc:
                self.log.debug(f"Progress bar already destroyed: {exc}", source=_SOURCE)
