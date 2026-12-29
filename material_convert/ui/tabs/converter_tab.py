import os

from .. import QtWidgets, QtCore, QtGui
import maya.cmds as cmds

from ...core.config.loader import ConfigLoader
from ...core.conversion.converter import MaterialConverter
from ...core.logger import get_logger
from ...core.conversion.results import summarize_results
from ...core.scene import node_utils
from ..widgets import populate_material_targets
from ..feedback import show_result_banner
from ..operation_state import OperationGuard
from ..operation_report import begin_operation, finish_operation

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
        self.copy_report_btn = None
        self.copy_report_menu = None
        self.copy_report_actions = {}
        self.last_report = None
        self._widget = None
        self._copied_token = 0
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
        self._widget = widget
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
        self._build_copy_report_button()
        btn_row.addStretch()
        btn_row.addWidget(self.copy_report_btn)
        btn_row.addWidget(convert_btn)
        conv_layout.addLayout(btn_row)
        self._busy_widgets = [convert_btn, self.copy_report_btn, refresh_btn,
                              self.target_combo]

        self.progress_bar = QtWidgets.QProgressBar()
        self.progress_bar.setVisible(False)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setFormat("%v / %m")
        conv_layout.addWidget(self.progress_bar)

        layout.addWidget(conv_group, stretch=0)
        layout.addStretch(3)

        self._populate_target_list()
        self._update_copy_report_state()
        return widget

    def _build_copy_report_button(self):
        button = QtWidgets.QToolButton()
        button.setObjectName("copyReportBtn")
        button.setText("Copy Report")
        button.setMinimumHeight(28)
        button.setPopupMode(QtWidgets.QToolButton.MenuButtonPopup)
        menu = QtWidgets.QMenu(button)
        actions = {}
        for key, label in (
            ("copy", "Copy Report"),
            ("full", "Copy Full Report"),
            ("open", "Open Report"),
            ("folder", "Open Log Folder"),
        ):
            action = menu.addAction(label)
            if key == "copy":
                action.triggered.connect(
                    lambda checked=False: self._copy_report(full=False))
            elif key == "full":
                action.triggered.connect(
                    lambda checked=False: self._copy_report(full=True))
            elif key == "open":
                action.triggered.connect(
                    lambda checked=False: self._open_report())
            else:
                action.triggered.connect(
                    lambda checked=False: self._open_report_folder())
            actions[key] = action
        menu.aboutToShow.connect(self._update_copy_report_state)
        button.setMenu(menu)
        button.clicked.connect(
            lambda checked=False: self._copy_report(full=False))
        self.copy_report_btn = button
        self.copy_report_menu = menu
        self.copy_report_actions = actions

    def restore_action_states(self):
        self._update_copy_report_state()

    def _update_copy_report_state(self):
        snapshot = self.last_report
        busy = getattr(self.guard, "running", False)
        has_snapshot = snapshot is not None
        if self.copy_report_btn is not None:
            try:
                self.copy_report_btn.setEnabled(has_snapshot and not busy)
            except RuntimeError as exc:
                self.log.debug(f"Copy Report button unavailable: {exc}", source=_SOURCE)
        actions = self.copy_report_actions
        if actions:
            available = has_snapshot and not busy
            report_path = getattr(snapshot, "report_path", None) if snapshot else None
            file_complete = bool(getattr(snapshot, "file_complete", False)) if snapshot else False
            states = {
                "copy": available,
                "full": available and bool(
                    getattr(snapshot, "full_available", False)
                    and getattr(snapshot, "full_text", None) is not None),
                "open": available and file_complete and bool(report_path)
                and os.path.isfile(report_path),
                "folder": available and bool(
                    getattr(snapshot, "logs_dir", "")),
            }
            for key, action in actions.items():
                try:
                    action.setEnabled(states.get(key, False))
                except RuntimeError as exc:
                    self.log.debug(f"Copy Report action unavailable: {exc}",
                                   source=_SOURCE)

    def _show_copy_warning(self, title, message):
        try:
            QtWidgets.QMessageBox.warning(self._widget, title, message)
        except Exception as exc:  # noqa: silent-fallback feedback never changes flow
            self.log.warn(f"Report warning dialog failed: {exc}", source=_SOURCE)

    def _show_copied_feedback(self):
        button = self.copy_report_btn
        if button is None:
            return
        self._copied_token += 1
        token = self._copied_token
        try:
            button.setText("Copied!")
        except RuntimeError as exc:
            self.log.debug(f"Copy Report button unavailable: {exc}", source=_SOURCE)
            return

        def restore():
            if token != self._copied_token:
                return
            try:
                if self.copy_report_btn is not None:
                    self.copy_report_btn.setText("Copy Report")
            except RuntimeError as exc:
                self.log.debug(f"Copy Report button already destroyed: {exc}",
                               source=_SOURCE)

        QtCore.QTimer.singleShot(1500, restore)

    def _copy_report(self, full=False):
        snapshot = self.last_report
        if snapshot is None:
            self._show_copy_warning(
                "Copy Report", "No conversion report is available yet.")
            return False
        if full:
            if not getattr(snapshot, "full_available", False) or \
                    getattr(snapshot, "full_text", None) is None:
                self._show_copy_warning(
                    "Copy Full Report",
                    "The complete report with the detailed raw log is not "
                    "available. The structured report body can still be copied "
                    "with Copy Report.")
                return False
            text = snapshot.full_text
        else:
            if not getattr(snapshot, "body_available", False):
                self._show_copy_warning(
                    "Copy Report", "The structured report body is unavailable.")
                return False
            text = snapshot.body
        try:
            clipboard = QtWidgets.QApplication.clipboard()
            if clipboard is None:
                raise RuntimeError("clipboard is unavailable")
            clipboard.setText(text)
            reader = getattr(clipboard, "text", None)
            if callable(reader):
                actual = reader()
                if isinstance(actual, str) and \
                        actual.replace("\r\n", "\n") != text.replace("\r\n", "\n"):
                    raise RuntimeError("clipboard did not retain the report text")
        except Exception as exc:  # noqa: silent-fallback clipboard failure is reported
            self.log.warn(f"Copy Report failed: {exc}", source=_SOURCE)
            self._copied_token += 1
            if self.copy_report_btn is not None:
                try:
                    self.copy_report_btn.setText("Copy Report")
                except RuntimeError as button_exc:
                    self.log.debug(f"Copy Report button unavailable: {button_exc}",
                                   source=_SOURCE)
            self._show_copy_warning(
                "Copy Report",
                "Could not copy the report to the clipboard:\n%s\n\n"
                "The report is unchanged; you can retry." % (exc,))
            return False
        self._show_copied_feedback()
        return True

    def _open_report(self):
        snapshot = self.last_report
        if snapshot is None:
            self._show_copy_warning(
                "Open Report", "No conversion report is available yet.")
            return False
        path = getattr(snapshot, "report_path", None)
        if not path or not getattr(snapshot, "file_complete", False):
            message = (
                "The report file is not complete or was not written. "
                "The structured report body is still available with Copy Report.")
            self.log.warn(message, source=_SOURCE)
            self._show_copy_warning("Open Report", message)
            return False
        if not os.path.isfile(path):
            message = (
                "The report file was moved or deleted. The structured report "
                "body is still available with Copy Report.")
            self.log.warn(message, source=_SOURCE)
            self._show_copy_warning("Open Report", message)
            return False
        try:
            opened = QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(path))
        except Exception as exc:  # noqa: silent-fallback open failure is reported
            message = f"Could not open the report file: {exc}"
            self.log.warn(message, source=_SOURCE)
            self._show_copy_warning("Open Report", message)
            return False
        if not opened:
            message = "The system could not open the report file."
            self.log.warn(message, source=_SOURCE)
            self._show_copy_warning("Open Report", message)
            return False
        return True

    def _open_report_folder(self):
        snapshot = self.last_report
        if snapshot is None:
            self._show_copy_warning(
                "Open Log Folder", "No conversion report is available yet.")
            return False
        directory = getattr(snapshot, "logs_dir", "")
        if not directory:
            message = "The report log folder is unavailable."
            self.log.warn(message, source=_SOURCE)
            self._show_copy_warning("Open Log Folder", message)
            return False
        try:
            os.makedirs(directory, exist_ok=True)
            opened = QtGui.QDesktopServices.openUrl(
                QtCore.QUrl.fromLocalFile(directory))
        except Exception as exc:  # noqa: silent-fallback open failure is reported
            message = f"Could not open the report log folder: {exc}"
            self.log.warn(message, source=_SOURCE)
            self._show_copy_warning("Open Log Folder", message)
            return False
        if not opened:
            message = "The system could not open the report log folder."
            self.log.warn(message, source=_SOURCE)
            self._show_copy_warning("Open Log Folder", message)
            return False
        return True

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
        self._update_copy_report_state()
        session = begin_operation(
            self.log,
            "Conversion",
            config=self.config,
            target_node_type=target_node_type,
            scope=f"{total} material(s) selected for conversion",
        )
        try:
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
                session.record_conversion_results(results)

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
            except BaseException as exc:
                finish_operation(session, error=exc)
                raise
            else:
                finish_operation(session)
        finally:
            finish_operation(session)
            if getattr(session, "finalized", False) and session.snapshot is not None:
                self.last_report = session.snapshot
                self._copied_token += 1
                if self.copy_report_btn is not None:
                    try:
                        self.copy_report_btn.setText("Copy Report")
                    except RuntimeError as exc:
                        self.log.debug(
                            f"Copy Report button unavailable: {exc}",
                            source=_SOURCE)
            self.guard.end()
            self._update_copy_report_state()
            try:
                self.progress_bar.setVisible(False)
            except RuntimeError as exc:
                self.log.debug(f"Progress bar already destroyed: {exc}", source=_SOURCE)
