import os
import time
from collections import deque

from . import QtCore, QtGui, QtWidgets, cmds

from ..core.logger import DEFAULT_MAX_RECORDS, LogLevel, get_logger
from ..core.reporting.formatting import format_record_line
from .operation_report import current_log_directory

_LEVEL_UI = {
    LogLevel.ERROR: {"label": "Error", "color": "#E06C75", "default_checked": True},
    LogLevel.WARN: {"label": "Warn", "color": "#E5C07B", "default_checked": True},
    LogLevel.SKIP: {"label": "Skip", "color": "#6A737D", "default_checked": True},
    LogLevel.INFO: {"label": "Info", "color": "#61AFEF", "default_checked": True},
    LogLevel.OK: {"label": "Ok", "color": "#98C379", "default_checked": False},
    LogLevel.DEBUG: {"label": "Debug", "color": "#8A9199", "default_checked": False},
}

_LEVEL_COLORS = {level: cfg["color"] for level, cfg in _LEVEL_UI.items()}
_FILTER_ORDER = tuple(_LEVEL_UI)
_DEFAULT_CHECKED = {level for level, cfg in _LEVEL_UI.items() if cfg["default_checked"]}
_VALIDATION_LEVELS = {LogLevel.ERROR, LogLevel.WARN, LogLevel.SKIP, LogLevel.INFO}
_ERRORS_ONLY_LEVELS = {LogLevel.ERROR, LogLevel.WARN}


class LogModel(QtCore.QAbstractTableModel):
    """Bounded UI-side record store mirroring ``Logger`` retention."""

    _HEADERS = ("Time", "Level", "Source", "Context", "Message")

    def __init__(self, parent=None, max_records=DEFAULT_MAX_RECORDS):
        super().__init__(parent)
        self._max_records = max(1, int(max_records))
        self._records = deque()

    @property
    def max_records(self):
        return self._max_records

    def clear(self):
        self.beginResetModel()
        self._records.clear()
        self.endResetModel()

    def replace_records(self, records):
        """Replace the model contents with *records*."""
        self.beginResetModel()
        self._records = deque(records[-self._max_records:])
        self.endResetModel()

    def remove_by_seqs(self, seqs):
        """Remove rows whose record seq is in *seqs*.

        Removal is grouped into contiguous row ranges and performed from the
        end backwards so earlier row indices remain valid.
        """
        if not seqs:
            return
        remove = set(seqs)
        rows = [idx for idx, record in enumerate(self._records) if record.seq in remove]
        if not rows:
            return

        groups = []
        start = prev = rows[0]
        for row in rows[1:]:
            if row == prev + 1:
                prev = row
            else:
                groups.append((start, prev))
                start = prev = row
        groups.append((start, prev))

        for start, end in reversed(groups):
            self.beginRemoveRows(QtCore.QModelIndex(), start, end)
            for _ in range(end - start + 1):
                del self._records[start]
            self.endRemoveRows()

    def append_records(self, records):
        if not records:
            return

        # A single batch can exceed the model limit if the caller passes a
        # record collection larger than max_records.  A reset is the only sane
        # model operation in that case; normal polling batches are smaller.
        if len(records) >= self._max_records:
            self.beginResetModel()
            self._records = deque(records[-self._max_records:])
            self.endResetModel()
            return

        start = len(self._records)
        end = start + len(records) - 1
        self.beginInsertRows(QtCore.QModelIndex(), start, end)
        self._records.extend(records)
        self.endInsertRows()

        overflow = len(self._records) - self._max_records
        if overflow > 0:
            self.beginRemoveRows(QtCore.QModelIndex(), 0, overflow - 1)
            for _ in range(overflow):
                self._records.popleft()
            self.endRemoveRows()

    def rowCount(self, parent=QtCore.QModelIndex()):
        if parent.isValid():
            return 0
        return len(self._records)

    def columnCount(self, parent=QtCore.QModelIndex()):
        if parent.isValid():
            return 0
        return len(self._HEADERS)

    def data(self, index, role=QtCore.Qt.DisplayRole):
        if not index.isValid():
            return None
        record = self._records[index.row()]
        col = index.column()

        if role == QtCore.Qt.DisplayRole:
            if col == 0:
                local = time.localtime(record.ts)
                return time.strftime("%H:%M:%S", local) + f".{int(record.ts % 1 * 1000):03d}"
            if col == 1:
                return record.level
            if col == 2:
                return record.source
            if col == 3:
                if not record.context:
                    return ""
                return " ".join(f"{k}={v}" for k, v in record.context.items())
            if col == 4:
                return record.message
        elif role == QtCore.Qt.ToolTipRole:
            local = time.localtime(record.ts)
            ts = time.strftime("%Y-%m-%d %H:%M:%S", local) + f".{int(record.ts % 1 * 1000):03d}"
            context = " ".join(f"{k}={v}" for k, v in record.context.items())
            nodes = " | Nodes: " + ", ".join(record.nodes) if record.nodes else ""
            return f"{ts} [{record.level}] {record.source} {context}{nodes}\n{record.message}"
        elif role == QtCore.Qt.ForegroundRole:
            return QtGui.QColor(_LEVEL_COLORS.get(record.level, "#ABB2BF"))
        elif role == QtCore.Qt.FontRole:
            if record.level in (LogLevel.ERROR, LogLevel.WARN, LogLevel.OK):
                font = QtGui.QFont()
                font.setBold(True)
                return font
        return None

    def headerData(self, section, orientation, role=QtCore.Qt.DisplayRole):
        if orientation == QtCore.Qt.Horizontal and role == QtCore.Qt.DisplayRole:
            return self._HEADERS[section]
        return None

    def record_at(self, row):
        if 0 <= row < len(self._records):
            return self._records[row]
        return None


class LogFilterProxy(QtCore.QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._levels = set(_DEFAULT_CHECKED)
        self._source = ""
        self._text = ""

    def _invalidate_filter(self):
        begin_filter_change = getattr(self, "beginFilterChange", None)
        end_filter_change = getattr(self, "endFilterChange", None)
        if begin_filter_change is not None and end_filter_change is not None:
            begin_filter_change()
            direction = getattr(QtCore.QSortFilterProxyModel, "Direction", None)
            if direction is not None:
                end_filter_change(direction.Rows)
            else:
                end_filter_change()
            return

        invalidate_rows_filter = getattr(self, "invalidateRowsFilter", None)
        if invalidate_rows_filter is not None:
            invalidate_rows_filter()
            return
        self.invalidateFilter()

    def set_levels(self, levels):
        self._levels = set(levels)
        self._invalidate_filter()

    def set_source(self, source):
        self._source = source or ""
        self._invalidate_filter()

    def set_text(self, text):
        self._text = (text or "").lower()
        self._invalidate_filter()

    def filterAcceptsRow(self, source_row, source_parent):
        model = self.sourceModel()
        record = model.record_at(source_row)
        if record is None:
            return False
        if record.level not in self._levels:
            return False
        if self._source and record.source != self._source:
            return False
        if self._text:
            if self._text not in record.message.lower():
                if self._text not in record.source.lower():
                    context = " ".join(str(v) for v in record.context.values()).lower()
                    if self._text not in context:
                        return False
        return True


class LogViewer(QtWidgets.QWidget):
    """Embedded global log viewer used by the Log tab.

    The viewer drains ``Logger.drain(after_seq)`` with a QTimer.  While the
    parent tab is hidden, polling can be paused with ``set_active(False)`` so
    large batch conversions never update a hidden table.
    """

    POLL_INTERVAL_MS = 150

    def __init__(self, logger=None, parent=None):
        super().__init__(parent)
        self.logger = logger or get_logger()
        self._last_seq = 0
        self._active = False
        self._pending_sources = set()
        self._focused_seq = None

        self.setObjectName("logViewer")
        self._build_ui()
        self.proxy.rowsInserted.connect(self._update_status)
        self.proxy.rowsRemoved.connect(self._update_status)
        self.proxy.modelReset.connect(self._update_status)

        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(self.POLL_INTERVAL_MS)
        self._timer.timeout.connect(self._drain_logs)

    def _build_ui(self):
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        # Row 1: level filters
        level_row = QtWidgets.QHBoxLayout()
        level_row.setSpacing(8)
        level_row.addWidget(QtWidgets.QLabel("Filter:"))
        self._filters = {}
        for level in _FILTER_ORDER:
            cb = QtWidgets.QCheckBox(_LEVEL_UI[level]["label"])
            cb.setChecked(level in _DEFAULT_CHECKED)
            cb.setStyleSheet(f"QCheckBox {{ color: {_LEVEL_UI[level]['color']}; }}")
            cb.stateChanged.connect(self._refresh_filters)
            self._filters[level] = cb
            level_row.addWidget(cb)
        level_row.addStretch()
        root.addLayout(level_row)

        # Row 2: presets / search / source / actions
        tool_row = QtWidgets.QHBoxLayout()
        tool_row.setSpacing(6)

        tool_row.addWidget(QtWidgets.QLabel("View:"))
        self.preset_combo = QtWidgets.QComboBox()
        self.preset_combo.addItem("All", "all")
        self.preset_combo.addItem("Validation", "validation")
        self.preset_combo.addItem("Errors Only", "errors")
        self.preset_combo.currentIndexChanged.connect(self._on_preset_changed)
        tool_row.addWidget(self.preset_combo)

        tool_row.addWidget(QtWidgets.QLabel("Text:"))
        self.search_edit = QtWidgets.QLineEdit()
        self.search_edit.setPlaceholderText("Filter message / source / context")
        self.search_edit.textChanged.connect(self._on_search_changed)
        tool_row.addWidget(self.search_edit, 1)

        tool_row.addWidget(QtWidgets.QLabel("Source:"))
        self.source_combo = QtWidgets.QComboBox()
        self.source_combo.addItem("All Sources", "")
        self.source_combo.currentIndexChanged.connect(self._on_source_changed)
        tool_row.addWidget(self.source_combo, 1)

        self.auto_scroll = QtWidgets.QCheckBox("Auto scroll")
        self.auto_scroll.setChecked(True)
        tool_row.addWidget(self.auto_scroll)

        self.clear_btn = QtWidgets.QPushButton("Clear Log")
        self.clear_btn.setObjectName("closeBtn")
        self.clear_btn.clicked.connect(self.clear_logs)
        tool_row.addWidget(self.clear_btn)

        self.copy_btn = QtWidgets.QPushButton("Copy")
        self.copy_btn.clicked.connect(self.copy_visible_logs)
        tool_row.addWidget(self.copy_btn)

        self.open_folder_btn = QtWidgets.QPushButton("Open Log Folder")
        self.open_folder_btn.clicked.connect(self.open_log_folder)
        tool_row.addWidget(self.open_folder_btn)
        root.addLayout(tool_row)

        self.model = LogModel(self)
        self.proxy = LogFilterProxy(self)
        self.proxy.setSourceModel(self.model)

        self.table = QtWidgets.QTableView()
        self.table.setObjectName("logTable")
        self.table.setModel(self.proxy)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        self.table.setWordWrap(False)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setColumnWidth(0, 104)
        self.table.setColumnWidth(1, 58)
        self.table.setColumnWidth(2, 110)
        self.table.setColumnWidth(3, 130)
        self.table.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._on_table_context_menu)
        root.addWidget(self.table, 1)

        self.status_label = QtWidgets.QLabel("")
        self.status_label.setObjectName("logStatus")
        root.addWidget(self.status_label)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def set_active(self, active):
        self._active = bool(active)
        if self._active:
            self._drain_logs()
            self._timer.start()
        else:
            self._timer.stop()

    def apply_preset(self, preset_name):
        idx = self.preset_combo.findData(preset_name)
        if idx >= 0 and idx != self.preset_combo.currentIndex():
            self.preset_combo.setCurrentIndex(idx)
        else:
            self._on_preset_changed()
        self._drain_logs()

    def refresh(self):
        self._drain_logs()

    # ------------------------------------------------------------------
    # Filtering
    # ------------------------------------------------------------------
    def _refresh_filters(self):
        self._focused_seq = None
        self.proxy.set_levels(
            level for level, cb in self._filters.items() if cb.isChecked()
        )

    def _on_search_changed(self, text):
        self._focused_seq = None
        self.proxy.set_text(text)

    def _on_source_changed(self):
        self._focused_seq = None
        self.proxy.set_source(self.source_combo.currentData() or "")

    def _on_preset_changed(self):
        self._focused_seq = None
        preset = self.preset_combo.currentData()
        if preset == "validation":
            self._set_levels(_VALIDATION_LEVELS)
            self._select_source("ConfigValidator")
        elif preset == "errors":
            self._set_levels(_ERRORS_ONLY_LEVELS)
            self._select_source("")
        else:
            self._set_levels(set(_FILTER_ORDER))
            self._select_source("")
        self._refresh_filters()

    def _set_levels(self, levels):
        for level, cb in self._filters.items():
            cb.blockSignals(True)
            cb.setChecked(level in levels)
            cb.blockSignals(False)

    def _ensure_source(self, source):
        idx = self.source_combo.findData(source)
        if idx < 0:
            self.source_combo.addItem(source, source)
            idx = self.source_combo.findData(source)
        if source:
            self._pending_sources.add(source)
        return idx

    def _select_source(self, source):
        if not source:
            self.source_combo.setCurrentIndex(0)
            return
        idx = self._ensure_source(source)
        self.source_combo.setCurrentIndex(idx)

    # ------------------------------------------------------------------
    # Data polling
    # ------------------------------------------------------------------
    def _drain_logs(self):
        result = self.logger.drain(self._last_seq)
        changed = False
        if result.reset:
            self._last_seq = self.logger.last_seq
            self.model.replace_records(result.records)
            self._update_source_combo(result.records)
            changed = True
        else:
            if result.evicted_seqs:
                self.model.remove_by_seqs(result.evicted_seqs)
            if result.records:
                self._last_seq = result.records[-1].seq
                self.model.append_records(result.records)
                self._update_source_combo(result.records)
                changed = True
        if changed or result.evicted_seqs:
            self._update_status()
        if changed and self.auto_scroll.isChecked():
            current = self._record_at_table_index(self.table.currentIndex())
            if not current or current.seq != self._focused_seq:
                self._focused_seq = None
                self._scroll_to_bottom()

    def _update_source_combo(self, records):
        current = self.source_combo.currentData() or ""
        changed = False
        for record in records:
            if record.source and record.source not in self._pending_sources:
                self._pending_sources.add(record.source)
                if self.source_combo.findData(record.source) < 0:
                    self.source_combo.addItem(record.source, record.source)
                changed = True
        if changed and current:
            idx = self.source_combo.findData(current)
            if idx >= 0 and self.source_combo.currentIndex() != idx:
                self.source_combo.setCurrentIndex(idx)

    def _scroll_to_bottom(self):
        if self.proxy.rowCount():
            self.table.scrollToBottom()

    def _update_status(self):
        total = self.model.rowCount(QtCore.QModelIndex())
        shown = self.proxy.rowCount()
        drop = self.logger.dropped
        critical = self.logger.dropped_critical
        text = f"{shown}/{total} shown"
        if drop:
            text += f" | dropped {drop}"
        if critical:
            text += f" (critical {critical})"
        text += f" | buffer {self.model.max_records}"
        self.status_label.setText(text)

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def clear_logs(self):
        self._focused_seq = None
        self.logger.clear()
        self.model.clear()
        self._last_seq = self.logger.last_seq
        self._update_status()

    def _record_at_table_index(self, index):
        """Return the LogRecord for a QTableView proxy index."""
        if not index.isValid():
            return None
        src = self.proxy.mapToSource(index)
        return self.model.record_at(src.row())

    def _on_table_context_menu(self, pos):
        index = self.table.indexAt(pos)
        record = self._record_at_table_index(index)
        if not record or not record.nodes:
            return

        menu = QtWidgets.QMenu(self.table)
        if len(record.nodes) == 1:
            label = f"Select Node: {record.nodes[0]}"
        else:
            label = f"Select {len(record.nodes)} Node(s)"
        act = menu.addAction(label)
        act.triggered.connect(
            lambda checked=False, nodes=list(record.nodes): self._select_record_nodes(nodes)
        )
        menu.exec_(self.table.viewport().mapToGlobal(pos))

    def _select_record_nodes(self, nodes):
        cmds.select(nodes, replace=True, noExpand=True)

    def copy_visible_logs(self):
        records = []
        for row in range(self.proxy.rowCount()):
            src = self.proxy.mapToSource(self.proxy.index(row, 0))
            record = self.model.record_at(src.row())
            if record:
                records.append(format_record_line(record))
        try:
            clipboard = QtWidgets.QApplication.clipboard()
            if clipboard is None:
                raise RuntimeError("Clipboard is unavailable.")
            clipboard.setText("\n".join(records))
        except Exception as exc:  # noqa: silent-fallback clipboard failure is logged
            self.logger.warn(f"Copy log rows failed: {exc}", source="LogViewer")
            try:
                QtWidgets.QMessageBox.warning(
                    self, "Copy Log", "Could not copy the visible log rows:\n%s" % (exc,))
            except Exception as dialog_exc:  # noqa: silent-fallback warning dialog failure logged
                self.logger.warn(
                    f"Copy Log warning dialog failed: {dialog_exc}",
                    source="LogViewer")

    def open_log_folder(self):
        directory = current_log_directory(self.logger)
        try:
            os.makedirs(directory, exist_ok=True)
            opened = QtGui.QDesktopServices.openUrl(
                QtCore.QUrl.fromLocalFile(directory))
        except Exception as exc:  # noqa: silent-fallback open failure is reported
            self.logger.warn(
                f"Could not open log folder: {exc}", source="LogViewer")
            try:
                QtWidgets.QMessageBox.warning(
                    self, "Open Log Folder",
                    "Could not open the log folder:\n%s" % (exc,))
            except Exception as dialog_exc:  # noqa: silent-fallback warning dialog failure logged
                self.logger.warn(
                    f"Open Log Folder dialog failed: {dialog_exc}",
                    source="LogViewer")
            return False
        if not opened:
            self.logger.warn(
                "The system could not open the log folder.", source="LogViewer")
            try:
                QtWidgets.QMessageBox.warning(
                    self, "Open Log Folder",
                    "The system could not open the log folder.")
            except Exception as dialog_exc:  # noqa: silent-fallback warning dialog failure logged
                self.logger.warn(
                    f"Open Log Folder dialog failed: {dialog_exc}",
                    source="LogViewer")
            return False
        return True

    def showEvent(self, event):
        super().showEvent(event)
        if self._active:
            self._drain_logs()
