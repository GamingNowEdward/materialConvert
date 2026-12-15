from .. import QtWidgets, QtCore
import maya.cmds as cmds

from ...core.config_loader import ConfigLoader
from ...core.converter import MaterialConverter
from ...core.logger import get_logger
from ...core.results import summarize_results
from ...core import node_utils
from ..widgets import populate_material_targets
from ..feedback import show_result_banner, show_warning_banner
from ..operation_state import OperationGuard
from ..conversion_preview_panel import ConversionPreviewPanel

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
        self.preview_btn = None
        self.preview_report = None
        self.preview_panel = None
        self.on_view_in_log = None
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

        self.preview_btn = QtWidgets.QPushButton("Preview Conversion")
        self.preview_btn.setObjectName("previewBtn")
        self.preview_btn.clicked.connect(self._preview_conversion)
        self.preview_btn.setMinimumHeight(28)
        conv_layout.addLayout(conv_form)

        btn_row = QtWidgets.QHBoxLayout()
        btn_row.setSpacing(8)
        convert_btn = QtWidgets.QPushButton("Convert All Materials")
        convert_btn.setObjectName("convertBtn")
        convert_btn.setMinimumHeight(28)
        convert_btn.clicked.connect(self._on_convert_clicked)
        btn_row.addStretch()
        btn_row.addWidget(self.preview_btn)
        btn_row.addWidget(convert_btn)
        conv_layout.addLayout(btn_row)
        self._busy_widgets = [convert_btn, refresh_btn, self.target_combo, self.preview_btn]

        self.progress_bar = QtWidgets.QProgressBar()
        self.progress_bar.setVisible(False)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setFormat("%v / %m")
        conv_layout.addWidget(self.progress_bar)

        layout.addWidget(conv_group, stretch=0)
        self._preview_layout = QtWidgets.QVBoxLayout()
        layout.addLayout(self._preview_layout, stretch=3)
        self._scene_timer = QtCore.QTimer(widget)
        self._scene_timer.timeout.connect(self._check_preview_scene)

        self._populate_target_list()
        self.target_combo.currentIndexChanged.connect(self._on_target_changed)
        self._watch_scene_changes(widget)
        return widget

    def _watch_scene_changes(self, widget):
        """Catch same-path reloads and switches between two unnamed scenes."""
        jobs = []

        def scene_changed(*_args):
            if self.preview_report is not None:
                self._invalidate_preview("Scene changed. Run Preview Conversion again.")

        def disconnect(*_args):
            while jobs:
                job = jobs.pop()
                try:
                    if cmds.scriptJob(exists=job):
                        cmds.scriptJob(kill=job)
                except Exception as exc:
                    self.log.debug(f"Scene listener cleanup failed: {exc}", source=_SOURCE)

        widget.destroyed.connect(disconnect)
        try:
            events = cmds.scriptJob(listEvents=True) or ()
            for event in ("SceneOpened", "NewSceneOpened"):
                if event in events:
                    jobs.append(cmds.scriptJob(event=[event, scene_changed]))
        except Exception as exc:
            self.log.debug(f"Scene listeners unavailable: {exc}", source=_SOURCE)

    def _populate_target_list(self):
        populate_material_targets(
            self.target_combo, self.config, logger=self.log,
            source=_SOURCE, label="conversion",
        )

    def _invalidate_preview(self, reason):
        self._scene_timer.stop()
        self.preview_report = None
        panel = self.preview_panel
        if panel is not None:
            try:
                panel.mark_invalidated(reason)
            except RuntimeError as exc:
                self.log.debug(f"Preview panel already destroyed: {exc}",
                               source=_SOURCE)

    def _on_target_changed(self, *_args):
        self._invalidate_preview("Target material changed; run Preview Conversion again.")

    def _close_preview_panel(self):
        panel = self.preview_panel
        if panel is None:
            return
        try:
            if panel in self._busy_widgets:
                self._busy_widgets.remove(panel)
            self._scene_timer.stop()
            self._preview_layout.removeWidget(panel)
            panel.hide()
            panel.deleteLater()
        except RuntimeError as exc:
            self.log.debug(f"Preview panel already destroyed: {exc}",
                           source=_SOURCE)
        self.preview_panel = None
        self.preview_report = None

    def _preview_conversion(self, checked=False):
        del checked
        if self.guard.running:
            self.log.warn("Preview skipped: operation already running.",
                          source=_SOURCE)
            return
        if not self.current_materials:
            self.log.error("Preview halted: material queue is empty.",
                           source=_SOURCE)
            return
        target_node_type = self.target_combo.currentData()
        if not target_node_type:
            self.log.error("Preview halted: Target format undefined.",
                           source=_SOURCE)
            return
        materials = list(self.current_materials)
        try:
            report = self.converter_obj.preview_conversion(
                materials, target_node_type)
        except Exception as exc:
            self._invalidate_preview("Preview failed. Check the log and run it again.")
            self.log.error(f"Preview failed: {exc}", source=_SOURCE)
            return
        self._close_preview_panel()
        self.preview_report = report
        panel = ConversionPreviewPanel(report, self._preview_layout.parentWidget())
        panel.executeRequested.connect(self._execute_preview_selection)
        panel.viewLogRequested.connect(self._on_view_log_requested)
        self.preview_panel = panel
        self._preview_layout.addWidget(panel)
        self._busy_widgets.append(panel)
        if "scene_name" in report.scene_signature:
            self._scene_timer.start(1000)

    def _on_view_log_requested(self, run_id, material):
        callback = self.on_view_in_log
        if callback is None:
            self.log.debug(
                "No log navigation handler is configured for preview logs.",
                source=_SOURCE)
            return None
        try:
            return callback(run_id, material)
        except Exception as exc:
            self.log.warn(
                f"Failed to open preview run in Log: {exc}", source=_SOURCE)
            return None

    def _check_preview_scene(self):
        report = self.preview_report
        if report is None or not self.preview_btn.isEnabled():
            return
        try:
            current = cmds.file(query=True, sceneName=True) or ""
        except Exception as exc:
            self.log.warn(f"Could not query scene: {exc}", source=_SOURCE)
            self._invalidate_preview("Cannot check the current scene.")
            return
        if current != report.scene_signature.get("scene_name"):
            self._invalidate_preview("Scene changed. Run Preview Conversion again.")

    def _execute_preview_selection(self, selected_materials):
        if not self.preview_btn.isEnabled():
            return
        report = self.preview_report
        if report is None:
            self.log.warn(
                "Preview is no longer valid; run Preview Conversion again.",
                source=_SOURCE)
            return
        target_node_type = self.target_combo.currentData()
        if not target_node_type or report.target != target_node_type:
            self._invalidate_preview(
                "Target material changed; run Preview Conversion again.")
            self.log.warn(
                "Execution halted: preview target is stale.", source=_SOURCE)
            return
        materials = [mat for mat in selected_materials
                     if report.get(mat) is not None]
        if not materials:
            self.log.warn("Execution halted: no previewed materials selected.",
                          source=_SOURCE)
            return
        self._run_conversion(materials=materials, preview_report=report)

    def _on_convert_clicked(self, checked=False):
        del checked
        self._run_conversion()

    def refresh_materials(self):
        self._invalidate_preview("Material list refreshed; run Preview Conversion again.")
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

    def _run_conversion(self, materials=None, preview_report=None):
        if materials is None:
            if not self.current_materials:
                self.log.error("Execution halted: material queue is empty.", source=_SOURCE)
                return
            # Snapshot the inputs so a mid-run selection change cannot alter the batch.
            materials = list(self.current_materials)
        else:
            materials = list(materials)
            if not materials:
                self.log.error("Execution halted: material queue is empty.", source=_SOURCE)
                return

        target_node_type = self.target_combo.currentData()
        if not target_node_type:
            self.log.error("Execution halted: Target format undefined.", source=_SOURCE)
            return
        if preview_report is not None and preview_report.target != target_node_type:
            self._invalidate_preview(
                "Target material changed; run Preview Conversion again.")
            self.log.error("Execution halted: preview is stale for the current target.",
                           source=_SOURCE)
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

            if preview_report is not None:
                results = self.converter_obj.convert_preview(
                    preview_report, materials, target_node_type,
                    on_progress=_on_progress)
            else:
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
            rejected = []
            if preview_report is not None:
                rejected = [
                    r for r in results
                    if r.skipped and "preview revalidation failed" in (r.reason or "").lower()
                ]
                if rejected:
                    self.log.warn(
                        f"{len(rejected)} material(s) skipped after preview "
                        f"revalidation failed: "
                        + "; ".join(f"{r.material}: {r.reason}" for r in rejected),
                        source=_SOURCE,
                        nodes=tuple(r.material for r in rejected),
                    )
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
            if rejected and not summary["failed"]:
                show_warning_banner(
                    f"{summary['converted']} converted, {len(rejected)} skipped "
                    "after revalidation. See the log for details.")
            else:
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
