import os
import re

from .. import QtWidgets, QtCore, QtGui
from ..widgets import populate_material_targets
from ..feedback import show_result_banner, show_warning_banner
from ..operation_state import OperationGuard
from ...core.builder.context import BuilderContext
from ...core.logger import get_logger
from ...core.texture.scanner import TextureScanner
from ...core.texture.model import NEW_GROUP, TextureScanModel
from ...core.builder.batch_builder import BatchBuilder
from ...core.builder.results import summarize_build_results
from ..operation_report import begin_operation, finish_operation

_SOURCE = "BatchBuilderTab"

#: Row backgrounds by status.  ``CONFLICT (kept)`` is informational (that file is
#: the one used), a dropped duplicate and an unrecognised file need attention.
_KEPT_CONFLICT_BG = "#4a3d1f"
_DROPPED_CONFLICT_BG = "#5a2d2d"
_UNPARSED_BG = "#333a44"
_IGNORED_BG = "#3a3a3a"
_MISSING_BG = "#7a1f1f"

#: Channel groups for the side-by-side custom-name editors, keyed by the
#: ``type`` in ``texture_channels.json``.  ``Other`` catches future types.
_GROUP_LABELS = {
    "color": "Color",
    "float": "Scalar",
    "normal": "Geometry",
    "bump": "Geometry",
    "displacement": "Geometry",
}
_GROUP_ORDER = ["Color", "Scalar", "Geometry", "Other"]


class BatchBuilderTab:

    def __init__(self, ctx: BuilderContext, logger=None):
        self.ctx = ctx
        self.log = logger or get_logger()
        self.config = ctx.config
        self.scanner = TextureScanner(logger=self.log)
        self.batch_builder = BatchBuilder(ctx, logger=self.log)
        self.scan_result = {
            "materials": [],
            "unparsed": [],
            "conflicts": [],
            "conflict_materials": [],
        }
        #: Rich editable model for previews created by ``_scan_directory``.
        #: ``None`` keeps the legacy raw ``scan_result`` table path working.
        self.model = None
        self._preview_signature = None
        self._preview_stale = False
        self._active_filter = "all"
        self._file_problems = {}
        self.last_build_plan = None
        self.last_build_report = None
        self.last_file_error = ""

        self.directory_input = None
        self.cb_recursive = None
        self.cb_separate_dirs = None
        self.cb_group_resolution = None
        self.btn_custom = None
        self.custom_box = None
        self.custom_ignore = None
        self.custom_bit_depths = None
        self.custom_edits = {}
        self.custom_status = None
        self.target_combo = None
        self.cb_full_chain = None
        self.cb_qss = None
        self.cb_skip_conflicts = None
        self.table = None
        self.materials_to_build_list = None
        self.materials_to_build_label = None
        self.progress_bar = None
        self.stale_label = None
        self.summary_label = None
        self.search_input = None
        self.filter_buttons = {}
        self.filter_group = None
        self.btn_build_all = None
        self.btn_build_selected = None
        self.btn_use = None
        self.btn_assign = None
        self.btn_ignore = None
        self.btn_restore = None
        self.btn_reset_channel = None
        self.btn_rename = None
        self.btn_open_location = None
        self.btn_undo = None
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
        widget.setObjectName("batchBuilderTab")
        layout = QtWidgets.QVBoxLayout(widget)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        dir_group = QtWidgets.QGroupBox("Texture Directory")
        dir_layout = QtWidgets.QHBoxLayout(dir_group)
        dir_layout.setContentsMargins(12, 14, 12, 12)

        self.directory_input = QtWidgets.QLineEdit()
        self.directory_input.setPlaceholderText("Select a folder containing PBR textures...")
        btn_browse = QtWidgets.QPushButton("Browse...")
        btn_browse.clicked.connect(self._browse_directory)
        btn_scan = QtWidgets.QPushButton("Scan Directory")
        btn_scan.setObjectName("scanBtn")
        btn_scan.clicked.connect(self._scan_directory)

        self.cb_recursive = QtWidgets.QCheckBox("Include Subfolders")
        self.cb_recursive.setChecked(False)
        self.cb_separate_dirs = QtWidgets.QCheckBox("Separate by Directory")
        self.cb_separate_dirs.setChecked(False)
        self.cb_group_resolution = QtWidgets.QCheckBox("Group Resolution Variants")
        self.cb_group_resolution.setChecked(False)

        dir_layout.addWidget(self.directory_input, 1)
        dir_layout.addWidget(self.cb_recursive)
        dir_layout.addWidget(self.cb_separate_dirs)
        dir_layout.addWidget(self.cb_group_resolution)
        dir_layout.addWidget(btn_browse)
        dir_layout.addWidget(btn_scan)
        layout.addWidget(dir_group)

        opt_group = QtWidgets.QGroupBox("Build Options")
        opt_layout = QtWidgets.QHBoxLayout(opt_group)
        opt_layout.setContentsMargins(12, 14, 12, 12)

        opt_layout.addWidget(QtWidgets.QLabel("Target Material:"))
        self.target_combo = QtWidgets.QComboBox()
        self.target_combo.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        self._populate_target_list()
        opt_layout.addWidget(self.target_combo, 1)

        self.cb_full_chain = QtWidgets.QCheckBox("Use Full Builder Pipeline")
        self.cb_full_chain.setChecked(True)
        opt_layout.addWidget(self.cb_full_chain)

        self.cb_qss = QtWidgets.QCheckBox("Add To Quick Select Set")
        self.cb_qss.setChecked(True)
        opt_layout.addWidget(self.cb_qss)

        self.cb_skip_conflicts = QtWidgets.QCheckBox("Skip Materials With Conflicts")
        self.cb_skip_conflicts.setChecked(False)
        opt_layout.addWidget(self.cb_skip_conflicts)

        layout.addWidget(opt_group)
        layout.addWidget(self._build_custom_overrides_group())

        self.stale_label = QtWidgets.QLabel("")
        self.stale_label.setObjectName("debugStatus")
        self.stale_label.setVisible(False)
        layout.addWidget(self.stale_label)

        btn_row = QtWidgets.QHBoxLayout()
        self.btn_build_all = QtWidgets.QPushButton("Build All")
        self.btn_build_all.setObjectName("convertBtn")
        self.btn_build_all.clicked.connect(
            lambda: self._build_materials(selected_only=False))
        self.btn_build_selected = QtWidgets.QPushButton("Build Selected")
        self.btn_build_selected.setObjectName("convertBtn")
        self.btn_build_selected.clicked.connect(
            lambda: self._build_materials(selected_only=True))
        btn_row.addStretch()
        btn_row.addWidget(self.btn_build_all)
        btn_row.addWidget(self.btn_build_selected)
        layout.addLayout(btn_row)

        self.progress_bar = QtWidgets.QProgressBar()
        self.progress_bar.setVisible(False)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setFormat("%v / %m")
        layout.addWidget(self.progress_bar)

        table_group = QtWidgets.QGroupBox("Texture / Material List")
        table_layout = QtWidgets.QVBoxLayout(table_group)
        table_layout.setContentsMargins(12, 14, 12, 12)

        filter_layout = QtWidgets.QHBoxLayout()
        self.filter_group = QtWidgets.QButtonGroup(widget)
        self.filter_group.setExclusive(True)
        self.filter_buttons = {}
        for key, text in (("all", "All"),
                          ("unresolved", "Unresolved 0"),
                          ("unparsed", "Unparsed 0"),
                          ("edited", "Edited 0")):
            button = QtWidgets.QPushButton(text)
            button.setCheckable(True)
            button.setObjectName(f"filter_{key}")
            button.clicked.connect(
                lambda _checked=False, filter_key=key: self._set_filter(filter_key))
            self.filter_group.addButton(button)
            self.filter_buttons[key] = button
            filter_layout.addWidget(button)
        self.filter_buttons["all"].setChecked(True)
        filter_layout.addStretch()
        self.search_input = QtWidgets.QLineEdit()
        self.search_input.setPlaceholderText("Search...")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.textChanged.connect(self._on_search_changed)
        filter_layout.addWidget(self.search_input)
        table_layout.addLayout(filter_layout)

        self.table = QtWidgets.QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(
            ["Material", "Channel", "File", "Decision"])
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table.setSortingEnabled(True)
        self.table.setObjectName("textureCandidates")
        self.table.setWordWrap(False)
        self.table.setTextElideMode(QtCore.Qt.ElideMiddle)
        self.table.horizontalHeader().setSectionResizeMode(
            2, QtWidgets.QHeaderView.Stretch)
        self.table.setColumnWidth(0, 220)
        self.table.setColumnWidth(1, 140)
        self.table.setColumnWidth(3, 145)
        self.table.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._show_context_menu)
        self.table.itemSelectionChanged.connect(self._update_action_states)
        table_layout.addWidget(self.table)

        self.summary_label = QtWidgets.QLabel("")
        self.summary_label.setObjectName("debugStatus")
        table_layout.addWidget(self.summary_label)

        self.table_legend = QtWidgets.QLabel(
            "CONFLICT (kept): the file used for a duplicated channel. "
            "CONFLICT: duplicate dropped in favour of the kept file. "
            "UNPARSED: no channel keyword found in the file name. "
            "Recommended / Alternative: candidates for one channel. "
            "Selected / Auto: the file used for the channel. "
            "Ignored: excluded from this scan only. "
            "Missing File: the chosen texture no longer exists."
        )
        self.table_legend.setWordWrap(True)
        self.table_legend.setObjectName("debugStatus")
        self.table_legend.hide()
        table_layout.addWidget(self.table_legend)

        action_layout = QtWidgets.QHBoxLayout()
        self.btn_use = QtWidgets.QPushButton("Use This Texture")
        self.btn_use.clicked.connect(self._use_selected)
        self.btn_assign = QtWidgets.QPushButton("Assign Channel…")
        self.btn_assign.clicked.connect(self._assign_selected)
        self.btn_ignore = QtWidgets.QPushButton("Ignore")
        self.btn_ignore.clicked.connect(self._ignore_selected)
        self.btn_restore = QtWidgets.QPushButton("Restore")
        self.btn_restore.clicked.connect(self._restore_selected)
        self.btn_reset_channel = QtWidgets.QPushButton("Reset Channel")
        self.btn_reset_channel.clicked.connect(self._reset_selected_channel)
        self.btn_rename = QtWidgets.QPushButton("Rename Material")
        self.btn_rename.clicked.connect(self._rename_selected)
        self.btn_open_location = QtWidgets.QPushButton("Open File Location")
        self.btn_open_location.clicked.connect(self._open_selected_location)
        self.btn_undo = QtWidgets.QPushButton("Undo Edit")
        self.btn_undo.clicked.connect(self._undo_edit)
        for button in (self.btn_use, self.btn_assign, self.btn_ignore,
                       self.btn_restore, self.btn_reset_channel,
                       self.btn_rename, self.btn_open_location, self.btn_undo):
            action_layout.addWidget(button)
        action_layout.addStretch()
        table_layout.addLayout(action_layout)

        layout.addWidget(table_group, stretch=3)

        mtb_group = QtWidgets.QGroupBox("Materials to Build")
        mtb_layout = QtWidgets.QVBoxLayout(mtb_group)
        mtb_layout.setContentsMargins(12, 14, 12, 12)
        self.materials_to_build_label = QtWidgets.QLabel("No materials scanned yet.")
        self.materials_to_build_list = QtWidgets.QListWidget()
        mtb_layout.addWidget(self.materials_to_build_label)
        mtb_layout.addWidget(self.materials_to_build_list)
        layout.addWidget(mtb_group, stretch=1)

        self.directory_input.textChanged.connect(self._on_scan_option_changed)
        self.cb_recursive.toggled.connect(self._on_scan_option_changed)
        self.cb_separate_dirs.toggled.connect(self._on_scan_option_changed)
        self.cb_group_resolution.toggled.connect(self._on_scan_option_changed)
        self.custom_ignore.textChanged.connect(self._on_scan_option_changed)
        self.custom_bit_depths.textChanged.connect(self._on_scan_option_changed)
        for edit in self.custom_edits.values():
            edit.textChanged.connect(self._on_scan_option_changed)
        self.cb_skip_conflicts.toggled.connect(self._on_skip_conflicts_toggled)

        self._busy_widgets = [
            btn_scan, btn_browse, self.directory_input, self.cb_recursive,
            self.cb_separate_dirs, self.cb_group_resolution,
            self.btn_custom, self.custom_ignore, self.custom_bit_depths,
            self.target_combo, self.cb_full_chain, self.cb_qss,
            self.cb_skip_conflicts, self.btn_build_all, self.btn_build_selected,
            self.btn_use, self.btn_assign, self.btn_ignore, self.btn_restore,
            self.btn_reset_channel, self.btn_rename, self.btn_open_location,
            self.btn_undo, self.search_input, self.table,
        ] + list(self.filter_buttons.values()) + list(self.custom_edits.values())
        self._update_action_states()
        self._update_stale_state()
        return widget

    def _populate_target_list(self):
        populate_material_targets(
            self.target_combo, self.config, logger=self.log,
            source=_SOURCE, label="batch builder",
        )

    # ------------------------------------------------------------------ #
    # Session-only channel-name overrides (collapsed by default)
    # ------------------------------------------------------------------ #

    def _build_custom_overrides_group(self):
        self.btn_custom = QtWidgets.QToolButton()
        self.btn_custom.setText("Custom Channel Names")
        self.btn_custom.setCheckable(True)
        self.btn_custom.setChecked(False)
        self.btn_custom.setArrowType(QtCore.Qt.RightArrow)
        self.btn_custom.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
        self.btn_custom.toggled.connect(self._toggle_custom)

        self.custom_status = QtWidgets.QLabel("")
        self.custom_status.setObjectName("debugStatus")

        header = QtWidgets.QHBoxLayout()
        header.addWidget(self.btn_custom)
        header.addStretch()
        header.addWidget(self.custom_status)

        self.custom_ignore = QtWidgets.QLineEdit(self._default_ignore_text())
        self.custom_bit_depths = QtWidgets.QLineEdit("")
        self.custom_bit_depths.setPlaceholderText(
            "Declared standalone bit-depth tokens, e.g. 16, 32 (optional)")

        self.custom_edits = {}
        columns = QtWidgets.QHBoxLayout()
        columns.setSpacing(16)
        for label, channels in self._channel_groups():
            box = QtWidgets.QGroupBox(label)
            box_layout = QtWidgets.QVBoxLayout(box)
            box_layout.setContentsMargins(8, 8, 8, 8)
            edit = QtWidgets.QPlainTextEdit()
            edit.setPlainText(self._default_group_text(channels))
            edit.setMinimumWidth(220)
            box_layout.addWidget(edit)
            columns.addWidget(box, 1)
            self.custom_edits[label] = edit

        btn_clear = QtWidgets.QPushButton("Clear")
        btn_clear.clicked.connect(self._clear_custom)
        clear_row = QtWidgets.QHBoxLayout()
        clear_row.addStretch()
        clear_row.addWidget(btn_clear)

        body_layout = QtWidgets.QVBoxLayout()
        body_layout.setContentsMargins(12, 0, 12, 6)
        hint = QtWidgets.QLabel(
            "# One rule per line:  Channel = alias1, alias2   (empty = json config)\n"
            "# Ignore = tok1, tok2  ->  never read as a channel.  Every 'letter+number'\n"
            "# token (d100 / s050 / g025) needs a home: a channel line or Ignore.")
        hint.setWordWrap(True)
        body_layout.addWidget(hint)
        body_layout.addWidget(self.custom_ignore)
        bit_row = QtWidgets.QHBoxLayout()
        bit_row.addWidget(QtWidgets.QLabel("Standalone bit-depth tokens:"))
        bit_row.addWidget(self.custom_bit_depths, 1)
        body_layout.addLayout(bit_row)
        body_layout.addLayout(columns)
        body_layout.addLayout(clear_row)
        self.custom_box = QtWidgets.QWidget()
        self.custom_box.setLayout(body_layout)
        self.custom_box.setVisible(False)

        group = QtWidgets.QWidget()
        group_layout = QtWidgets.QVBoxLayout(group)
        group_layout.setContentsMargins(0, 0, 0, 0)
        group_layout.setSpacing(4)
        group_layout.addLayout(header)
        group_layout.addWidget(self.custom_box)
        self._update_custom_status({}, [], [])
        return group

    @staticmethod
    def _normalize_alias(token):
        """Match ChannelMatcher's alias normalization (lowercase, no - or space)."""
        return token.strip().lower().replace("-", "").replace(" ", "")

    def _channel_groups(self):
        """Channels grouped for the three side-by-side editors."""
        groups = {}
        for name, data in self.config.get_texture_channels().items():
            label = _GROUP_LABELS.get(data.get("type"), "Other")
            groups.setdefault(label, []).append(name)
        return [(label, groups[label]) for label in _GROUP_ORDER if label in groups]

    @staticmethod
    def _default_ignore_text():
        return "Ignore = "

    @staticmethod
    def _default_group_text(channels):
        return "\n".join(f"{name} = " for name in channels)

    def _toggle_custom(self, expanded):
        self.custom_box.setVisible(expanded)
        self.btn_custom.setArrowType(
            QtCore.Qt.DownArrow if expanded else QtCore.Qt.RightArrow)

    def _parse_custom_text(self):
        """Parse the editor into ``(aliases, ignores, unknown)``.

        ``#`` starts a comment (whole line or trailing); ``Ignore`` collects
        tokens to drop; any other key is a channel name (matched
        case-insensitively) and only non-empty values override the configured
        aliases.
        """
        aliases = {}
        ignores = []
        unknown = []
        by_lower = {name.lower(): name
                    for name in self.config.get_texture_channels()}
        lines = [self.custom_ignore.text()]
        for edit in self.custom_edits.values():
            lines.extend(edit.toPlainText().splitlines())
        for raw in lines:
            line = raw.split("#", 1)[0].strip()
            if not line or "=" not in line:
                continue
            key, _sep, value = line.partition("=")
            key = key.strip()
            tokens = [self._normalize_alias(t)
                      for t in value.split(",") if t.strip()]
            tokens = [t for t in tokens if t]
            if key.lower() == "ignore":
                ignores.extend(tokens)
                continue
            channel = by_lower.get(key.lower())
            if channel is None:
                unknown.append(key)
            elif tokens:
                aliases[channel] = tokens
        return aliases, ignores, unknown

    def _parse_declared_bit_depths(self):
        """Optional explicit rule declaring isolated bit-depth tokens."""
        widget = getattr(self, "custom_bit_depths", None)
        if widget is None:
            return ()
        values = []
        for text in re.findall(r"\d+", widget.text()):
            value = int(text)
            if value in (8, 16, 32) and value not in values:
                values.append(value)
        return tuple(sorted(values))

    def _apply_custom_overrides(self):
        """Push the editor's overrides into the config and rebuild the scanner."""
        aliases, ignores, unknown = self._parse_custom_text()
        self.config.set_session_overrides(aliases, ignores)
        self.scanner = TextureScanner(
            logger=self.log,
            extra_aliases=self.config.get_session_aliases(),
            extra_ignores=self.config.get_session_ignores(),
            standalone_bit_depths=self._parse_declared_bit_depths(),
        )
        self._update_custom_status(aliases, ignores, unknown)

    def _update_custom_status(self, aliases, ignores, unknown):
        summary = (f"{len(aliases)} override(s): {', '.join(sorted(aliases))}"
                   if aliases else "all channels follow texture_channels.json")
        parts = [summary]
        if ignores:
            parts.append(f"{len(set(ignores))} Ignore: "
                         f"{', '.join(sorted(set(ignores)))}")
        text = "  ·  ".join(parts)
        if unknown:
            text += f"   unknown channel: {', '.join(sorted(set(unknown)))}"
        self.custom_status.setText(text)

    def _clear_custom(self):
        self.custom_ignore.setText(self._default_ignore_text())
        if self.custom_bit_depths is not None:
            self.custom_bit_depths.setText("")
        for label, channels in self._channel_groups():
            self.custom_edits[label].setPlainText(self._default_group_text(channels))
        self.config.set_session_overrides({}, [])
        self._update_custom_status({}, [], [])
        self._on_scan_option_changed()

    def _browse_directory(self):
        directory = QtWidgets.QFileDialog.getExistingDirectory(None, "Select Texture Directory")
        if directory:
            self.directory_input.setText(directory)
            self.log.debug(f"Selected texture directory: {directory}", source=_SOURCE)

    # ------------------------------------------------------------------ #
    # Preview staleness and scanning
    # ------------------------------------------------------------------ #

    def _canonical_directory(self):
        widget = getattr(self, "directory_input", None)
        text = widget.text().strip() if widget is not None else ""
        if not text:
            return ""
        try:
            return os.path.normcase(os.path.abspath(text))
        except Exception as exc:
            self.log.warn(f"Failed to normalize directory path {text!r}: {exc}",
                          source=_SOURCE)
            return text

    def _current_scan_signature(self):
        aliases, ignores, _unknown = self._parse_custom_text()
        return (
            self._canonical_directory(),
            bool(self.cb_recursive.isChecked()),
            bool(self.cb_separate_dirs.isChecked()),
            bool(self.cb_group_resolution.isChecked()),
            tuple(sorted((name, tuple(values))
                         for name, values in aliases.items())),
            tuple(sorted(set(ignores))),
            self._parse_declared_bit_depths(),
        )

    def _is_stale(self):
        if self.model is None:
            return False
        try:
            return self._current_scan_signature() != self._preview_signature
        except Exception as exc:
            self.log.warn(f"Failed to determine preview freshness: {exc}",
                          source=_SOURCE)
            return True

    def _on_scan_option_changed(self, *args):
        self._update_stale_state()

    def _update_stale_state(self):
        stale = self._is_stale()
        self._preview_stale = stale
        if self.stale_label is not None:
            try:
                self.stale_label.setText(
                    "Preview is stale - rescan to refresh." if stale else "")
                self.stale_label.setVisible(stale)
            except RuntimeError as exc:
                self.log.debug(f"Stale label unavailable: {exc}", source=_SOURCE)
        for button in (self.btn_build_all, self.btn_build_selected):
            if button is None:
                continue
            try:
                button.setEnabled(not stale)
            except RuntimeError as exc:
                self.log.debug(f"Build button unavailable: {exc}", source=_SOURCE)

    def _confirm_discard_edits(self):
        box = QtWidgets.QMessageBox()
        box.setIcon(QtWidgets.QMessageBox.Warning)
        box.setWindowTitle("Rescan Texture Directory")
        box.setText(
            "Rescanning will discard manual edits from the current preview.")
        box.setInformativeText(
            "Choose Cancel to keep editing, or Discard Edits to rescan.")
        cancel = box.addButton("Cancel", QtWidgets.QMessageBox.RejectRole)
        discard = box.addButton(
            "Discard Edits", QtWidgets.QMessageBox.DestructiveRole)
        box.setDefaultButton(cancel)
        box.exec_()
        return box.clickedButton() == discard

    def _scan_directory(self):
        directory = self.directory_input.text().strip()
        if not directory or not os.path.isdir(directory):
            self.log.warn("Please select a valid directory first.", source=_SOURCE)
            return
        if self.model is not None and self.model.has_edits():
            if not self._confirm_discard_edits():
                self.log.info(
                    "Rescan cancelled; manual edits were kept.", source=_SOURCE)
                return
        if not self.guard.try_begin():
            return
        base_name = os.path.basename(os.path.normpath(directory)) or directory
        scope = (
            "Directory: %s | recursive=%s | separate_dirs=%s | "
            "group_resolution=%s" % (
                base_name,
                bool(self.cb_recursive.isChecked()),
                bool(self.cb_separate_dirs.isChecked()),
                bool(self.cb_group_resolution.isChecked()),
            )
        )
        session = begin_operation(self.log, "BatchScan", scope=scope)
        try:
            try:
                self._apply_custom_overrides()
                recursive = self.cb_recursive.isChecked()
                dataset = self.scanner.scan_candidates(
                    directory,
                    recursive=recursive,
                    separate_by_directory=self.cb_separate_dirs.isChecked(),
                    group_resolution_variants=self.cb_group_resolution.isChecked(),
                    standalone_bit_depths=self._parse_declared_bit_depths(),
                )
                self.model = TextureScanModel(dataset)
                stats = self.model.stats()
                session.set_summary({
                    "Material groups": stats.get("groups", 0),
                    "Buildable materials": stats.get("buildable", 0),
                    "Unresolved channels": stats.get("unresolved_channels", 0),
                    "Unresolved groups": stats.get("unresolved_groups", 0),
                    "Unparsed files": stats.get("unparsed", 0),
                })
                self._file_problems = {}
                self._active_filter = "all"
                if self.filter_buttons.get("all") is not None:
                    self.filter_buttons["all"].setChecked(True)
                if self.search_input is not None and self.search_input.text():
                    self.search_input.blockSignals(True)
                    self.search_input.clear()
                    self.search_input.blockSignals(False)
                self.table.clearSelection()
                self.table_legend.show()
                self.table_legend.setText(
                    "Use This Texture confirms a choice. Hover over a channel for its settings "
                    "or a recommendation for its ranking.")
                self._sync_legacy_scan_result()
                self._preview_signature = self._current_scan_signature()
                self._populate_table()
                self._populate_materials_to_build()
                self._update_summary()
                self._update_stale_state()
                self._update_action_states()
            except BaseException as exc:
                finish_operation(session, error=exc)
                raise
            else:
                finish_operation(session)
        finally:
            finish_operation(session)
            self.guard.end()

    def _sync_legacy_scan_result(self):
        """Keep a lightweight legacy-shaped view for older callers/tests."""
        if self.model is None:
            self.scan_result = {
                "materials": [],
                "unparsed": [],
                "conflicts": [],
                "conflict_materials": [],
            }
            return
        materials = []
        conflicts = []
        for state in self.model.states():
            channels = {}
            for attr, channel in state.channels.items():
                cid = channel.chosen_id
                if not cid:
                    continue
                candidate = self.model.candidate(cid)
                fields = self.model.candidate_fields(cid)
                channels[attr] = {
                    "channel": fields["channel"],
                    "path": candidate.path,
                    "options": dict(fields["options"]),
                }
            if channels:
                materials.append({
                    "name": state.target_name,
                    "channels": channels,
                })
            for attr, channel in state.channels.items():
                if len(channel.candidate_ids) <= 1:
                    continue
                paths = [self.model.candidate(cid).path
                         for cid in channel.candidate_ids]
                kept = self.model.candidate(channel.chosen_id).path
                entry = {
                    "material": state.display_name,
                    "common_attr": attr,
                    "existing": paths[0],
                    "candidates": paths,
                    "kept": kept,
                    "dropped": [path for path in paths if path != kept],
                }
                if channel.unresolved:
                    conflicts.append(entry)
        self.scan_result = {
            "materials": materials,
            "unparsed": [row.path for row in self.model.rows()
                         if row.kind == "unparsed" and not row.ignored],
            "conflicts": conflicts,
            "conflict_materials": sorted({
                item["material"] for item in conflicts}),
        }

    # ------------------------------------------------------------------ #
    # Table, summary, filters and preview lists
    # ------------------------------------------------------------------ #

    def _populate_table(self):
        if self.model is None:
            self._populate_legacy_table()
            return
        selected = set(self._selected_candidate_ids())
        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)
        rows = self.model.filtered_rows(
            self._active_filter,
            self.search_input.text() if self.search_input is not None else "",
        )
        self.table.setRowCount(len(rows))
        selection = QtCore.QItemSelection()
        for table_row, row in enumerate(rows):
            material_text = row.material if row.material else "—"
            channel_text = row.channel if row.channel else "—"
            decision_text = row.decision
            missing = row.candidate_id in self._file_problems
            if missing:
                decision_text = "Missing File"
            material_item = QtWidgets.QTableWidgetItem(material_text)
            stable = {
                "type": row.kind,
                "kind": row.kind,
                "candidate_id": row.candidate_id,
                "group_id": row.group_id or None,
                "common_attr": row.common_attr or None,
            }
            material_item.setData(QtCore.Qt.UserRole, stable)
            if row.target_name:
                material_item.setToolTip(f"Build name: {row.target_name}")
            self.table.setItem(table_row, 0, material_item)
            channel_item = QtWidgets.QTableWidgetItem(channel_text)
            candidate = self.model.candidate(row.candidate_id)
            options = self.model.candidate_fields(row.candidate_id)["options"]
            notes = []
            if options.get("invert"):
                notes.append("Invert before connecting")
            if options.get("mode"):
                notes.append(f"Mode: {options['mode']}")
            if candidate.match_basis:
                notes.append(f"Original match: {candidate.match_basis}")
            if candidate.bit_depth:
                notes.append(f"Filename: {candidate.bit_depth} bit")
            if candidate.resolution:
                notes.append(f"Filename: {candidate.resolution}K")
            channel_item.setToolTip("\n".join(notes))
            self.table.setItem(table_row, 1, channel_item)
            file_item = QtWidgets.QTableWidgetItem(row.filename)
            file_item.setData(QtCore.Qt.UserRole, row.candidate_id)
            file_item.setToolTip(row.path)
            self.table.setItem(table_row, 2, file_item)
            decision_item = QtWidgets.QTableWidgetItem(decision_text)
            if row.recommended and row.group_id and row.common_attr:
                reason = self.model.recommendation_reason(
                    row.group_id, row.common_attr)
                if reason:
                    decision_item.setToolTip(f"Recommended: {reason}")
            self.table.setItem(table_row, 3, decision_item)

            color = None
            if missing:
                color = _MISSING_BG
            elif row.ignored:
                color = _IGNORED_BG
            elif row.kind == "unparsed":
                color = _UNPARSED_BG
            elif row.decision == "Recommended":
                color = _KEPT_CONFLICT_BG
            elif row.decision == "Alternative":
                color = _DROPPED_CONFLICT_BG
            self._paint_row(table_row, color)
            if row.candidate_id in selected:
                selection.select(self.table.model().index(table_row, 0),
                                 self.table.model().index(table_row, 3))
        if selected:
            self.table.selectionModel().select(
                selection, QtCore.QItemSelectionModel.ClearAndSelect)
        self.table.setSortingEnabled(True)

    def _populate_legacy_table(self):
        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)

        conflicts = self.scan_result.get("conflicts", [])
        conflicting = {(item["material"], item["common_attr"]) for item in conflicts}

        for material in self.scan_result["materials"]:
            for common_attr, data in material["channels"].items():
                row = self.table.rowCount()
                self.table.insertRow(row)

                name_item = QtWidgets.QTableWidgetItem(material["name"])
                name_item.setData(QtCore.Qt.UserRole, {
                    "type": "parsed",
                    "material": material["name"],
                })
                self.table.setItem(row, 0, name_item)
                self.table.setItem(row, 1, QtWidgets.QTableWidgetItem(data["channel"]))
                self.table.setItem(row, 2, QtWidgets.QTableWidgetItem(data["path"]))
                status = ("CONFLICT (kept)"
                          if (material["name"], common_attr) in conflicting else "OK")
                status_item = QtWidgets.QTableWidgetItem(status)
                self.table.setItem(row, 3, status_item)
                if (material["name"], common_attr) in conflicting:
                    self._paint_row(row, _KEPT_CONFLICT_BG)

        # Every rejected candidate gets its own row so the conflict is visible
        # instead of only living in the log.
        for item in conflicts:
            for path in item.get("dropped", []):
                row = self.table.rowCount()
                self.table.insertRow(row)

                name_item = QtWidgets.QTableWidgetItem(item["material"])
                name_item.setData(QtCore.Qt.UserRole, {
                    "type": "parsed",
                    "material": item["material"],
                })
                self.table.setItem(row, 0, name_item)
                self.table.setItem(row, 1, QtWidgets.QTableWidgetItem(
                    self._channel_label(item["material"], item["common_attr"])))
                self.table.setItem(row, 2, QtWidgets.QTableWidgetItem(path))
                self.table.setItem(row, 3, QtWidgets.QTableWidgetItem("CONFLICT"))
                self._paint_row(row, _DROPPED_CONFLICT_BG)

        for path in self.scan_result["unparsed"]:
            row = self.table.rowCount()
            self.table.insertRow(row)

            name_item = QtWidgets.QTableWidgetItem("(Unparsed)")
            name_item.setData(QtCore.Qt.UserRole, {"type": "unparsed"})
            self.table.setItem(row, 0, name_item)
            self.table.setItem(row, 1, QtWidgets.QTableWidgetItem("-"))
            self.table.setItem(row, 2, QtWidgets.QTableWidgetItem(path))
            self.table.setItem(row, 3, QtWidgets.QTableWidgetItem("UNPARSED"))

            self._paint_row(row, _UNPARSED_BG)

        self.table.setSortingEnabled(True)

    def _paint_row(self, row, color):
        if color is None:
            return
        for col in range(4):
            item = self.table.item(row, col)
            if item:
                item.setBackground(QtGui.QColor(color))

    def _channel_label(self, material_name, common_attr):
        for material in self.scan_result.get("materials", []):
            if material["name"] != material_name:
                continue
            data = material["channels"].get(common_attr)
            if data:
                return data.get("channel", common_attr)
        return common_attr

    def _set_filter(self, key):
        if key not in self.filter_buttons:
            return
        self._active_filter = key
        self.filter_buttons[key].setChecked(True)
        if self.model is not None:
            self._populate_table()
            self._update_action_states()

    def _on_search_changed(self, *args):
        if self.model is not None:
            self._populate_table()
            self._update_action_states()

    def _update_summary(self):
        if self.model is None:
            if self.summary_label is not None:
                self.summary_label.setText("")
            for key, text in (("all", "All"),
                              ("unresolved", "Unresolved 0"),
                              ("unparsed", "Unparsed 0"),
                              ("edited", "Edited 0")):
                if key in self.filter_buttons:
                    self.filter_buttons[key].setText(text)
            return
        stats = self.model.stats()
        file_word = "file" if stats["unparsed"] == 1 else "files"
        if self.summary_label is not None:
            self.summary_label.setText(
                f"{stats['groups']} groups · "
                f"{stats['unresolved_channels']} unresolved channels · "
                f"{stats['unparsed']} unparsed {file_word}"
            )
        if self.filter_buttons:
            self.filter_buttons["all"].setText("All")
            self.filter_buttons["unresolved"].setText(
                f"Unresolved {stats['unresolved_channels']}")
            self.filter_buttons["unparsed"].setText(
                f"Unparsed {stats['unparsed']}")
            self.filter_buttons["edited"].setText(
                f"Edited {stats['edited']}")

    def _populate_materials_to_build(self):
        if self.model is None:
            self._populate_legacy_materials_to_build()
            return
        self.materials_to_build_list.clear()
        states = self.model.states()
        if not states:
            self.materials_to_build_label.setText("No materials scanned yet.")
            return
        skip_conflicts = self.cb_skip_conflicts.isChecked()
        buildable = []
        skipped_conflicts = 0
        skipped_empty = 0
        skipped_missing = 0
        for state in states:
            if not state.buildable:
                skipped_empty += 1
                continue
            if skip_conflicts and state.unresolved_count:
                skipped_conflicts += 1
                continue
            if any(channel.chosen_id in self._file_problems
                   for channel in state.channels.values()):
                skipped_missing += 1
                continue
            buildable.append(state)
        if not buildable:
            label = "0 material(s) will be created."
        else:
            label = f"{len(buildable)} material(s) will be created."
        extras = []
        if skipped_conflicts:
            extras.append(
                f"{skipped_conflicts} skipped for unresolved conflicts")
        if skipped_missing:
            extras.append(f"{skipped_missing} skipped for missing files")
        if skipped_empty:
            extras.append(f"{skipped_empty} empty material(s) omitted")
        if extras:
            label += " (" + ", ".join(extras) + ")"
        self.materials_to_build_label.setText(label)
        for state in buildable:
            parts = [f"{len(state.channels)} channel(s)"]
            if state.unresolved_count:
                parts.append(
                    f"{state.unresolved_count} unresolved - will use recommended")
            for channel in state.channels.values():
                if channel.chosen_id:
                    fields = self.model.candidate_fields(channel.chosen_id)
                    if fields["options"].get("invert"):
                        parts.append(f"invert {fields['channel']}")
                    if fields["options"].get("mode"):
                        parts.append(f"mode: {fields['options']['mode']}")
            for issue in self.model.group_issues(state.group_id):
                if issue.get("code") == "mixed_resolution":
                    labels = [f"{res}K" if res else "unspecified"
                              for res in issue.get("resolutions", [])]
                    parts.append("mixed resolution: " + "/".join(labels))
            self.materials_to_build_list.addItem(
                f"{state.target_name} ({', '.join(parts)})")

    def _populate_legacy_materials_to_build(self):
        self.materials_to_build_list.clear()
        materials = self.scan_result.get("materials", [])
        if not materials:
            self.materials_to_build_label.setText("No materials scanned yet.")
            return

        self.materials_to_build_label.setText(
            f"{len(materials)} material(s) will be created."
        )
        conflicts_per_material = {}
        for item in self.scan_result.get("conflicts", []):
            name = item["material"]
            conflicts_per_material[name] = conflicts_per_material.get(name, 0) + 1
        for material in materials:
            channel_count = len(material["channels"])
            conflict_count = conflicts_per_material.get(material["name"], 0)
            suffix = f", {conflict_count} conflict(s)" if conflict_count else ""
            self.materials_to_build_list.addItem(
                f"{material['name']} ({channel_count} channels{suffix})"
            )

    def _on_skip_conflicts_toggled(self, *args):
        if self.model is not None:
            self._populate_materials_to_build()

    # ------------------------------------------------------------------ #
    # Selection helpers and edit actions
    # ------------------------------------------------------------------ #

    def _selected_rows_data(self):
        if self.table is None or self.table.selectionModel() is None:
            return []
        result = []
        for index in self.table.selectionModel().selectedRows():
            row = index.row()
            item = self.table.item(row, 0)
            if not item:
                continue
            data = item.data(QtCore.Qt.UserRole)
            if isinstance(data, dict):
                result.append((row, data))
        return result

    def _selected_candidate_ids(self):
        return list(dict.fromkeys(
            data["candidate_id"] for _row, data in self._selected_rows_data()
            if data.get("candidate_id")))

    def _selected_group_ids(self):
        return list(dict.fromkeys(
            data["group_id"] for _row, data in self._selected_rows_data()
            if data.get("group_id")))

    def _selected_material_names(self):
        names = set()
        for _row, data in self._selected_rows_data():
            if data.get("type") == "parsed":
                names.add(data["material"])
        return names

    def restore_action_states(self):
        self._update_action_states()
        self._update_stale_state()

    def _after_edit(self, message=None):
        self._file_problems = {}
        self._sync_legacy_scan_result()
        if message:
            self.log.info(message, source=_SOURCE)
        self._populate_table()
        self._populate_materials_to_build()
        self._update_summary()
        self._update_action_states()
        self._update_stale_state()

    def _update_action_states(self):
        if not hasattr(self, "btn_use") or self.btn_use is None:
            return
        buttons = (self.btn_use, self.btn_assign, self.btn_ignore,
                   self.btn_restore, self.btn_reset_channel,
                   self.btn_rename, self.btn_open_location, self.btn_undo)
        if self.model is None:
            for button in buttons:
                try:
                    button.setEnabled(False)
                except RuntimeError as exc:
                    self.log.debug(f"Action button unavailable: {exc}",
                                   source=_SOURCE)
            return
        selected = [data for _row, data in self._selected_rows_data()]
        candidate_rows = [data for data in selected
                          if data.get("candidate_id")]
        candidate_ids = [data["candidate_id"] for data in candidate_rows]
        group_ids = {data["group_id"] for data in selected if data.get("group_id")}
        group_pairs = {(data["group_id"], data["common_attr"]) for data in selected
                       if data.get("group_id") and data.get("common_attr")}
        single = candidate_ids[0] if len(candidate_ids) == 1 else None
        single_data = candidate_rows[0] if len(candidate_rows) == 1 else None
        enabled_map = {
            self.btn_use: bool(
                single and single_data is not None
                and single_data.get("kind") == "candidate"
                and not self.model.is_ignored(single)),
            self.btn_assign: bool(
                single and not self.model.is_ignored(single)),
            self.btn_ignore: any(not self.model.is_ignored(cid)
                                 for cid in candidate_ids),
            self.btn_restore: any(self.model.is_ignored(cid)
                                  for cid in candidate_ids),
            self.btn_reset_channel: bool(group_pairs),
            self.btn_rename: len(group_ids) == 1,
            self.btn_open_location: bool(selected),
            self.btn_undo: self.model.can_undo(),
        }
        for button, enabled in enabled_map.items():
            try:
                button.setEnabled(bool(enabled))
            except RuntimeError as exc:
                self.log.debug(f"Action button unavailable: {exc}",
                               source=_SOURCE)

    def _warn_edit(self, message):
        self.log.warn(message, source=_SOURCE)
        show_warning_banner(message)

    def _use_selected(self):
        if self.model is None:
            return
        ids = self._selected_candidate_ids()
        if len(ids) != 1:
            self._warn_edit("Select exactly one texture row to use.")
            return
        try:
            changed = self.model.use_candidate(ids[0])
        except ValueError as exc:
            self.log.warn(str(exc), source=_SOURCE)
            show_warning_banner(str(exc))
            return
        if changed:
            self._after_edit(f"Selected texture candidate {ids[0]}")

    def _ignore_selected(self):
        if self.model is None:
            return
        ids = self._selected_candidate_ids()
        if not ids:
            self._warn_edit("Select a texture row to ignore.")
            return
        changed = False
        for cid in ids:
            if self.model.ignore_candidate(cid):
                changed = True
        if changed:
            self._after_edit("Ignored selected texture candidate(s)")

    def _restore_selected(self):
        if self.model is None:
            return
        ids = self._selected_candidate_ids()
        if not ids:
            self._warn_edit("Select an ignored row to restore.")
            return
        changed = False
        for cid in ids:
            if self.model.restore_candidate(cid):
                changed = True
        if changed:
            self._after_edit("Restored selected texture candidate(s)")

    def _reset_selected_channel(self):
        if self.model is None:
            return
        pairs = []
        for _row, data in self._selected_rows_data():
            gid = data.get("group_id")
            attr = data.get("common_attr")
            if gid and attr and (gid, attr) not in pairs:
                pairs.append((gid, attr))
        if not pairs:
            self._warn_edit("Select a parsed channel row to reset.")
            return
        changed = False
        for gid, attr in pairs:
            if self.model.reset_channel(gid, attr):
                changed = True
        if changed:
            self._after_edit("Reset channel selection to automatic")

    def _undo_edit(self):
        if self.model is None:
            return
        label = self.model.undo()
        if label is None:
            self._warn_edit("Nothing to undo.")
            return
        self._after_edit(f"Undid edit: {label}")

    def _prompt_rename(self, current_name):
        text, ok = QtWidgets.QInputDialog.getText(
            None, "Rename Material", "Build name:", text=current_name)
        if not ok:
            return None
        return text

    def _rename_selected(self):
        if self.model is None:
            return
        group_ids = self._selected_group_ids()
        if len(group_ids) != 1:
            self._warn_edit("Select one material row to rename.")
            return
        group_id = group_ids[0]
        state = self.model.group_state(group_id)
        if state is None:
            return
        new_name = self._prompt_rename(state.target_name)
        if new_name is None:
            return
        try:
            changed = self.model.rename_material(group_id, new_name)
        except ValueError as exc:
            self.log.warn(str(exc), source=_SOURCE)
            show_warning_banner(str(exc))
            return
        if changed:
            self._after_edit(f"Renamed material {group_id} -> {new_name.strip()}")

    def _prompt_assign_channel(self, candidate_id):
        model = self.model
        fields = model.candidate_fields(candidate_id)
        dialog = QtWidgets.QDialog(self.table)
        dialog.setWindowTitle("Assign Channel")
        layout = QtWidgets.QVBoxLayout(dialog)
        form = QtWidgets.QFormLayout()
        group_combo = QtWidgets.QComboBox()
        for group_id in model.group_ids():
            state = model.group_state(group_id)
            group_combo.addItem(
                f"{state.display_name} -> {state.target_name}", group_id)
        group_combo.addItem("(New Group)", NEW_GROUP)
        current_group = fields.get("group_id")
        if current_group:
            index = group_combo.findData(current_group)
            if index >= 0:
                group_combo.setCurrentIndex(index)
        channel_combo = QtWidgets.QComboBox()
        for name in model.channel_names():
            definition = model.channel_definition(name)
            if not definition.get("common_attr"):
                continue
            channel_combo.addItem(
                f"{name} ({definition.get('common_attr')})", name)
        current_channel = fields.get("channel")
        if current_channel:
            index = channel_combo.findData(current_channel)
            if index >= 0:
                channel_combo.setCurrentIndex(index)
        form.addRow("Material:", group_combo)
        form.addRow("Channel:", channel_combo)
        layout.addLayout(form)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec_() != QtWidgets.QDialog.Accepted:
            return None
        return channel_combo.currentData(), group_combo.currentData()

    def _assign_selected(self):
        if self.model is None:
            return
        ids = self._selected_candidate_ids()
        if len(ids) != 1:
            self._warn_edit("Select exactly one file row to assign a channel.")
            return
        result = self._prompt_assign_channel(ids[0])
        if result is None:
            return
        channel, group_id = result
        try:
            changed = self.model.assign_channel(
                ids[0], channel, group_id=group_id)
        except ValueError as exc:
            self.log.warn(str(exc), source=_SOURCE)
            show_warning_banner(str(exc))
            return
        if changed:
            self._after_edit(
                f"Assigned {ids[0]} to {channel} / {group_id}")

    def _open_directory(self, directory):
        url = QtCore.QUrl.fromLocalFile(directory)
        return QtGui.QDesktopServices.openUrl(url)

    def open_file_location(self, path):
        if not path or not os.path.isfile(path):
            message = f"File not found: {path}"
            self.last_file_error = message
            self.log.error(message, source=_SOURCE)
            show_warning_banner(message)
            return False
        directory = os.path.dirname(os.path.abspath(path))
        try:
            opened = self._open_directory(directory)
        except Exception as exc:
            self.log.error(
                f"Failed to open file location for {path}: {exc}",
                source=_SOURCE,
            )
            return False
        if opened is False:
            self.log.warn(
                f"Could not open file location for {path}: {directory}",
                source=_SOURCE,
            )
            return False
        return True

    def _open_selected_location(self):
        rows = self._selected_rows_data()
        if not rows:
            self._warn_edit("Select a file row to open its location.")
            return
        row_index, _data = rows[0]
        item = self.table.item(row_index, 2)
        path = item.text() if item else ""
        self.open_file_location(path)

    def _build_context_menu(self):
        menu = QtWidgets.QMenu(self.table)
        menu.addAction("Use This Texture", self._use_selected)
        menu.addAction("Assign Channel…", self._assign_selected)
        menu.addAction("Ignore", self._ignore_selected)
        menu.addAction("Restore", self._restore_selected)
        menu.addSeparator()
        menu.addAction("Reset Channel", self._reset_selected_channel)
        menu.addAction("Rename Material", self._rename_selected)
        menu.addSeparator()
        menu.addAction("Open File Location", self._open_selected_location)
        return menu

    def _show_context_menu(self, pos):
        if self.table.rowAt(pos.y()) < 0:
            return
        menu = self._build_context_menu()
        menu.exec_(self.table.viewport().mapToGlobal(pos))

    # ------------------------------------------------------------------ #
    # Building
    # ------------------------------------------------------------------ #

    def _build_materials(self, selected_only=False):
        if self.model is not None:
            return self._build_model_materials(selected_only)
        if not self.scan_result or not self.scan_result.get("materials"):
            self.log.error("No scanned materials to build.", source=_SOURCE)
            return None

        target_node_type = self.target_combo.currentData()
        if not target_node_type:
            self.log.error("Target material type is not selected.", source=_SOURCE)
            return None

        use_full_chain = self.cb_full_chain.isChecked()
        use_qss = self.cb_qss.isChecked()

        if selected_only:
            selected_names = self._selected_material_names()
            materials = [
                m for m in self.scan_result["materials"] if m["name"] in selected_names
            ]
            if not materials:
                self.log.error("No materials selected in the table.", source=_SOURCE)
                return None
        else:
            materials = self.scan_result["materials"]

        # Snapshot the list: a re-scan while the batch runs must not alter it.
        materials = list(materials)
        conflict_names = set(self.scan_result.get("conflict_materials", []))
        if conflict_names and self.cb_skip_conflicts.isChecked():
            kept = [m for m in materials if m["name"] not in conflict_names]
            skipped = len(materials) - len(kept)
            if skipped:
                self.log.warn(
                    f"Skipping {skipped} material(s) with unresolved texture conflicts: "
                    f"{', '.join(sorted(conflict_names))}",
                    source=_SOURCE,
                )
            materials = kept
            if not materials:
                self.log.error(
                    "Every selected material has unresolved texture conflicts; nothing built.",
                    source=_SOURCE,
                )
                return None
        return self._run_batch(
            materials, target_node_type, use_full_chain, use_qss,
            selection_label="Build Selected" if selected_only else "Build All")

    def _build_model_materials(self, selected_only):
        if self._is_stale():
            self.log.error(
                "Preview is stale; rescan the directory before building.",
                source=_SOURCE,
            )
            return None
        if not self.model or not self.model.group_ids():
            self.log.error("No scanned materials to build.", source=_SOURCE)
            return None
        target_node_type = self.target_combo.currentData()
        if not target_node_type:
            self.log.error("Target material type is not selected.", source=_SOURCE)
            return None
        use_full_chain = self.cb_full_chain.isChecked()
        use_qss = self.cb_qss.isChecked()

        group_ids = None
        if selected_only:
            group_ids = self._selected_group_ids()
            if not group_ids:
                self.log.error("No materials selected in the table.", source=_SOURCE)
                return None

        plan = self.model.build_plan(
            group_ids=group_ids,
            skip_conflicts=self.cb_skip_conflicts.isChecked(),
        )
        self.last_build_plan = plan

        if plan.skipped_conflicts:
            names = [
                self.model.group_state(gid).target_name
                for gid in plan.skipped_conflicts
                if self.model.group_state(gid) is not None
            ]
            self.log.warn(
                f"Skipping {len(plan.skipped_conflicts)} material(s) with "
                f"unresolved texture conflicts: {', '.join(sorted(names))}",
                source=_SOURCE,
            )
        if plan.skipped_empty:
            self.log.info(
                f"Skipping {len(plan.skipped_empty)} empty material group(s).",
                source=_SOURCE,
            )
        # Keep known failures for groups not included in Build Selected.
        problems = {}
        if selected_only and self._file_problems:
            checked = set(group_ids)
            problems = {row.candidate_id: row.path for row in self.model.rows()
                        if row.group_id not in checked
                        and row.candidate_id in self._file_problems}
        problems.update((item.candidate_id, item.path) for item in plan.missing_files)
        if problems != self._file_problems:
            self._file_problems = problems
            self._populate_table()
            self._populate_materials_to_build()
            self._update_action_states()
        if plan.missing_files:
            for item in plan.missing_files:
                self.log.error(
                    f"Texture file missing for {item.material}/"
                    f"{item.common_attr}: {item.path}",
                    source=_SOURCE,
                )
            affected = [
                self.model.group_state(gid).target_name
                for gid in plan.skipped_missing
                if self.model.group_state(gid) is not None
            ]
            self.log.warn(
                f"Skipping {len(plan.skipped_missing)} affected material(s) "
                f"with missing textures: {', '.join(sorted(affected))}",
                source=_SOURCE,
            )
        for group_id, issues in plan.issues.items():
            state = self.model.group_state(group_id)
            name = state.target_name if state is not None else group_id
            for issue in issues:
                if issue.get("code") == "mixed_resolution":
                    labels = [f"{res}K" if res else "unspecified"
                              for res in issue.get("resolutions", [])]
                    self.log.warn(
                        f"Material {name} mixes declared resolutions: "
                        f"{'/'.join(labels)}",
                        source=_SOURCE,
                    )
        if plan.adopted_recommended:
            self.log.info(
                f"Using recommended textures for "
                f"{plan.adopted_recommended_count} unresolved channel(s).",
                source=_SOURCE,
            )
        if not plan.materials:
            if (plan.skipped_conflicts and not plan.skipped_missing
                    and not plan.skipped_empty):
                self.log.error(
                    "Every selected material has unresolved texture conflicts; "
                    "nothing built.",
                    source=_SOURCE,
                )
            else:
                self.log.error(
                    "Nothing to build after validating the current selection.",
                    source=_SOURCE,
                )
            self.last_build_report = {
                "built": 0,
                "failed": 0,
                "with_issues": 0,
                "adopted_recommended": plan.adopted_recommended_count,
                "skipped_conflicts": list(plan.skipped_conflicts),
                "skipped_missing": list(plan.skipped_missing),
                "skipped_empty": list(plan.skipped_empty),
                "missing_files": [item.path for item in plan.missing_files],
            }
            return []
        return self._run_batch(
            plan.materials, target_node_type, use_full_chain, use_qss,
            adopted_count=plan.adopted_recommended_count, plan=plan,
            selection_label="Build Selected" if selected_only else "Build All")

    def _run_batch(self, materials, target_node_type, use_full_chain,
                   use_qss, adopted_count=0, plan=None,
                   selection_label="Batch Build"):
        materials = list(materials)
        total = len(materials)
        if not self.guard.try_begin():
            return []
        session = begin_operation(
            self.log,
            "BatchBuild",
            config=self.config,
            target_node_type=target_node_type,
            scope="%s: %d material(s)" % (selection_label, total),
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
                            self.log.debug(f"Progress UI unavailable: {exc}", source=_SOURCE)

                results = self.batch_builder.build_all(
                    materials,
                    target_node_type,
                    use_full_chain=use_full_chain,
                    use_qss=use_qss,
                    on_progress=_on_progress,
                )
                session.record_build_results(results)
                extra = {"Adopted recommended textures": adopted_count}
                if plan is not None:
                    extra.update({
                        "Skipped conflicts": len(plan.skipped_conflicts),
                        "Skipped missing files": len(plan.skipped_missing),
                        "Skipped empty groups": len(plan.skipped_empty),
                    })
                session.set_extra_summary(extra)

                self.progress_bar.setValue(total)
                self.progress_bar.setVisible(False)

                summary = summarize_build_results(results)
                issue_results = [r for r in results if r.has_issues]
                if issue_results:
                    self.log.warn(
                        f"{summary['with_issues']} material(s) built with channel issue(s); "
                        f"see the log for details",
                        source=_SOURCE,
                        nodes=tuple(r.new_material or r.material for r in issue_results),
                    )
                failed_results = [r for r in results if not r.built]
                if failed_results:
                    self.log.error(
                        f"{summary['failed']} material(s) failed to build; see the log for details",
                        source=_SOURCE,
                        nodes=tuple(r.new_material or r.material for r in failed_results),
                    )
                ok_message = f"{summary['built']} material(s) built"
                if adopted_count:
                    ok_message += f" ({adopted_count} recommended texture(s) adopted)"
                    self.log.info(
                        f"Execution summary: {adopted_count} recommended texture(s) "
                        f"adopted for unresolved channels.",
                        source=_SOURCE,
                    )
                show_result_banner(
                    summary["failed"], summary["with_issues"],
                    ok_message=ok_message,
                )
                self.last_build_report = {
                    "built": summary["built"],
                    "failed": summary["failed"],
                    "with_issues": summary["with_issues"],
                    "adopted_recommended": adopted_count,
                    "skipped_conflicts": (list(plan.skipped_conflicts)
                                          if plan is not None else []),
                    "skipped_missing": (list(plan.skipped_missing)
                                        if plan is not None else []),
                    "skipped_empty": (list(plan.skipped_empty)
                                      if plan is not None else []),
                    "missing_files": ([item.path for item in plan.missing_files]
                                      if plan is not None else []),
                }
            except BaseException as exc:
                finish_operation(session, error=exc)
                raise
            else:
                finish_operation(session)
            return results
        finally:
            finish_operation(session)
            self.guard.end()
            try:
                self.progress_bar.setVisible(False)
            except RuntimeError as exc:
                self.log.debug(f"Progress bar already destroyed: {exc}", source=_SOURCE)
