"""Read-only conversion preview panel with per-material selection."""

from ui import QtCore, QtGui, QtWidgets


class ConversionPreviewPanel(QtWidgets.QGroupBox):
    """Shows preview statuses/reasons and lets users pick Ready/Warning rows."""

    executeRequested = QtCore.Signal(list)
    viewLogRequested = QtCore.Signal(str, str)

    def __init__(self, report, parent=None):
        super().__init__("Conversion Preview", parent)
        self.report = report
        self._items = list(report.materials)
        self._invalidated = False
        self._invalid_reason = ""
        self.setObjectName("conversionPreview")
        self._build_ui()
        self._populate()

    def _build_ui(self):
        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(8)
        layout.setContentsMargins(12, 14, 12, 12)

        self.summary_label = QtWidgets.QLabel()
        self.summary_label.setObjectName("previewSummaryLabel")
        self.summary_label.setWordWrap(True)
        layout.addWidget(self.summary_label)

        self.table = QtWidgets.QTableWidget(0, 3)
        self.table.setObjectName("previewTable")
        self.table.setHorizontalHeaderLabels(["Material", "Status", "Detail"])
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table.setWordWrap(False)
        self.table.horizontalHeader().setSectionResizeMode(
            2, QtWidgets.QHeaderView.Stretch)
        self.table.setColumnWidth(0, 165)
        self.table.setColumnWidth(1, 90)
        self.table.verticalHeader().hide()
        self.table.setMinimumWidth(350)
        self.table.currentCellChanged.connect(self._on_current_changed)
        self.table.itemChanged.connect(self._on_item_changed)
        self.details = QtWidgets.QTextBrowser()
        self.details.setObjectName("previewDetails")
        self.details.setMinimumWidth(230)
        splitter = QtWidgets.QSplitter(QtCore.Qt.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.addWidget(self.table)
        splitter.addWidget(self.details)
        splitter.setSizes([530, 350])
        layout.addWidget(splitter, stretch=1)

        self.invalidation_label = QtWidgets.QLabel("")
        self.invalidation_label.setObjectName("previewInvalidationLabel")
        self.invalidation_label.setWordWrap(True)
        self.invalidation_label.hide()
        layout.addWidget(self.invalidation_label)

        button_row = QtWidgets.QHBoxLayout()
        hint = QtWidgets.QLabel("Select a row for details. Check materials to convert.")
        hint.setObjectName("debugStatus")
        button_row.addWidget(hint)
        button_row.addStretch()
        self.view_log_button = QtWidgets.QPushButton("View in Log")
        self.view_log_button.setObjectName("viewInLogBtn")
        self.view_log_button.setEnabled(False)
        self.view_log_button.clicked.connect(self._on_view_log_clicked)
        button_row.addWidget(self.view_log_button)
        self.execute_button = QtWidgets.QPushButton("Convert Selected")
        self.execute_button.setObjectName("executePreviewBtn")
        self.execute_button.clicked.connect(self._on_execute_clicked)
        button_row.addWidget(self.execute_button)
        layout.addLayout(button_row)

    def _populate(self):
        self.table.blockSignals(True)
        self.table.setRowCount(len(self._items))
        for row, item in enumerate(self._items):
            material_cell = QtWidgets.QTableWidgetItem(item.material)
            material_cell.setData(QtCore.Qt.UserRole, item.material)
            flags = material_cell.flags() | QtCore.Qt.ItemIsSelectable
            if item.status == "Ready":
                flags |= QtCore.Qt.ItemIsUserCheckable
                material_cell.setFlags(flags)
                material_cell.setCheckState(QtCore.Qt.Checked)
            elif item.status == "Warning":
                flags |= QtCore.Qt.ItemIsUserCheckable
                material_cell.setFlags(flags)
                material_cell.setCheckState(QtCore.Qt.Unchecked)
            else:
                material_cell.setFlags(
                    flags & ~QtCore.Qt.ItemIsUserCheckable & ~QtCore.Qt.ItemIsEditable)
            self.table.setItem(row, 0, material_cell)
            status = QtWidgets.QTableWidgetItem(item.status)
            color = {"Ready": "#8de8b8", "Warning": "#ffca85",
                     "Blocked": "#ff9696", "Skipped": "#aeb8c2"}.get(item.status)
            if color:
                status.setForeground(QtGui.QColor(color))
            self.table.setItem(row, 1, status)
            detail = item.summary or (
                "; ".join(reason.message for reason in item.reasons)
                if item.reasons else "No issues found")
            detail_cell = QtWidgets.QTableWidgetItem(detail)
            detail_cell.setToolTip(detail)
            self.table.setItem(row, 2, detail_cell)
        self.table.blockSignals(False)
        if self._items:
            self.table.selectRow(0)
        self._update_summary()
        self._update_details()

    def selected_materials(self):
        selected = []
        for row, item in enumerate(self._items):
            cell = self.table.item(row, 0)
            if cell is None:
                continue
            if not (cell.flags() & QtCore.Qt.ItemIsUserCheckable):
                continue
            if cell.checkState() == QtCore.Qt.Checked:
                selected.append(item.material)
        return selected

    def set_checked(self, material, checked):
        """Programmatically toggle a selectable row; returns False if disabled."""
        for row, item in enumerate(self._items):
            if item.material != material:
                continue
            cell = self.table.item(row, 0)
            if cell is None or not (cell.flags() & QtCore.Qt.ItemIsUserCheckable):
                return False
            cell.setCheckState(
                QtCore.Qt.Checked if checked else QtCore.Qt.Unchecked)
            return True
        return False

    def row_for(self, material):
        for row, item in enumerate(self._items):
            if item.material == material:
                return row
        return -1

    def is_invalidated(self):
        return self._invalidated

    def mark_invalidated(self, reason):
        self._invalidated = True
        self._invalid_reason = reason or "Preview is stale; run preview again."
        self.invalidation_label.setText(
            f"Preview is no longer valid: {self._invalid_reason}")
        self.execute_button.setEnabled(False)
        self.invalidation_label.show()
        self.table.setEnabled(False)

    def _on_item_changed(self, _item):
        self._update_summary()

    def _on_current_changed(self, *_args):
        self._update_details()

    def _update_summary(self):
        summary = self.report.summary()
        selected = self.selected_materials()
        text = (
            f"{summary['total']} material(s): {summary['ready']} Ready, "
            f"{summary['warning']} Warning, {summary['blocked']} Blocked, "
            f"{summary['skipped']} Skipped - {summary['issues']} issue(s) - "
            f"{len(selected)} selected"
        )
        self.summary_label.setText(text)
        if not self._invalidated:
            self.execute_button.setEnabled(bool(selected))

    def _current_item(self):
        row = self.table.currentRow()
        if row < 0 or row >= len(self._items):
            return None
        return self._items[row]

    def _update_details(self):
        item = self._current_item()
        has_run_id = bool(getattr(self.report, "run_id", ""))
        self.view_log_button.setEnabled(bool(item is not None and has_run_id))
        if item is None:
            self.details.setPlainText("No material selected.")
            return
        lines = [
            f"Material: {item.material}",
            f"Source type: {item.source_type or 'unknown'}",
            f"Target: {item.target}",
            f"Status: {item.status}",
        ]
        if item.sgs:
            lines.append(f"Shading engines: {', '.join(item.sgs)}")
        if item.channels:
            lines.append(f"Connected channels: {', '.join(item.channels)}")
        lines.append(f"Summary: {item.summary or 'No issues found'}")
        lines.append("")
        if item.reasons:
            lines.append("Reasons and issues:")
            for reason in item.reasons:
                lines.append(
                    f"- [{reason.severity}] {reason.code}: {reason.message}")
                if reason.channel:
                    lines.append(f"  Channel: {reason.channel}")
                if reason.nodes:
                    lines.append(
                        f"  Nodes: {', '.join(str(node) for node in reason.nodes)}")
                if reason.suggestion:
                    lines.append(f"  Suggested action: {reason.suggestion}")
        else:
            lines.append("No issues found.")
        if item.unverified:
            lines.append("")
            lines.append("Not verified by preview:")
            for note in item.unverified:
                lines.append(f"- {note}")
        if item.uuid:
            lines.extend(["", f"UUID: {item.uuid}"])
        self.details.setPlainText("\n".join(lines))

    def _on_view_log_clicked(self, checked=False):
        del checked
        item = self._current_item()
        run_id = getattr(self.report, "run_id", "")
        if item is None or not run_id:
            return
        self.viewLogRequested.emit(str(run_id), item.material)

    def _on_execute_clicked(self, checked=False):
        del checked
        if self._invalidated:
            return
        materials = self.selected_materials()
        if not materials:
            return
        self.executeRequested.emit(list(materials))
