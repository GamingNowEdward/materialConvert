from .. import __version__
from . import QtWidgets, shiboken
from ..core.builder.context import BuilderContext
from ..core.config.loader import ConfigLoader
from ..core.logger import get_logger
from .feedback import show_error_dialog, report_terminal
from .styles import FULL_STYLESHEET
from .widgets import set_enabled
from .tabs import (ConverterTab, BuilderTab, NodeToolsTab, ColorspaceTab, BatchBuilderTab, LogTab)


def _maya_main_window(logger=None):
    log = logger or get_logger()
    for widget in QtWidgets.QApplication.topLevelWidgets():
        try:
            if widget.objectName() == "MayaWindow":
                return widget
        except Exception as exc:
            log.debug(f"Failed to inspect top-level widget {widget}: {exc}", source="MainWindow")
    return None


class MainWindow(QtWidgets.QMainWindow):

    WINDOW_NAME = "materialConvertWindow"
    WINDOW_TITLE = "Material Builder & Converter %s" % __version__

    def __init__(self, parent=None):
        if parent is None:
            parent = _maya_main_window()
        super().__init__(parent)

        self.logger = get_logger()
        self.config = ConfigLoader()
        self.ctx = BuilderContext(logger=self.logger, config_loader=self.config)
        self._busy = False

        self.converter_tab = ConverterTab(logger=self.logger, config=self.config)
        self.builder_tab = BuilderTab(self.ctx, logger=self.logger)
        self.node_tools_tab = NodeToolsTab(self.ctx, logger=self.logger, config=self.config)
        self.colorspace_tab = ColorspaceTab(logger=self.logger, config=self.config)
        self.batch_builder_tab = BatchBuilderTab(self.ctx, logger=self.logger)
        self.log_tab = LogTab(logger=self.logger)

        # Every tab that runs a scene-modifying operation reports its busy state
        # here, so a second submission from another tab is impossible while one
        # operation is already running on the main thread.
        for _tab in (self.converter_tab, self.builder_tab, self.batch_builder_tab,
                     self.colorspace_tab, self.node_tools_tab, self.log_tab):
            _tab.on_busy_change = self._set_busy

        self.setObjectName(self.WINDOW_NAME)
        self.setWindowTitle(self.WINDOW_TITLE)
        self.setMinimumSize(960, 800)

        self._build_ui()
        self._apply_style()
        self.logger.debug("Main window initialized", source="MainWindow")

    def _apply_style(self):
        self.setStyleSheet(FULL_STYLESHEET)

    def _set_busy(self, active):
        """Disable every operation entry point while a batch run is in progress."""
        active = bool(active)
        if active == self._busy:
            return
        self._busy = active
        widgets = []
        for tab in (self.converter_tab, self.builder_tab, self.batch_builder_tab,
                    self.colorspace_tab, self.node_tools_tab, self.log_tab):
            widgets.extend(getattr(tab, "_busy_widgets", []))
        set_enabled(widgets, not active)
        if active:
            self.logger.debug("Operation in progress: cross-tab actions locked",
                              source="MainWindow")
        else:
            for tab in (self.converter_tab, self.builder_tab,
                        self.batch_builder_tab, self.colorspace_tab,
                        self.node_tools_tab, self.log_tab):
                restore = getattr(tab, "restore_action_states", None)
                if callable(restore):
                    try:
                        restore()
                    except Exception as exc:
                        self.logger.warn(
                            f"Failed to restore tab action state: {exc}",
                            source="MainWindow")
            self.logger.debug("Operation finished: cross-tab actions unlocked",
                              source="MainWindow")

    def _build_ui(self):
        central = QtWidgets.QWidget()
        main_layout = QtWidgets.QVBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        self.tab_widget = QtWidgets.QTabWidget()
        self.tab_widget.setObjectName("mainTabs")
        main_layout.addWidget(self.tab_widget)

        self.tab_widget.addTab(self.converter_tab.build_ui(), "  Converter  ")
        self.tab_widget.addTab(self.builder_tab.build_ui(), "  Material Builder  ")
        self.tab_widget.addTab(self.batch_builder_tab.build_ui(), "  Batch Builder  ")
        self.tab_widget.addTab(self.colorspace_tab.build_ui(), "  Colorspace  ")
        self.tab_widget.addTab(self.node_tools_tab.build_ui(), "  Node Tools  ")

        self.log_tab_widget = self.log_tab.build_ui()
        self.tab_widget.addTab(self.log_tab_widget, "  Log  ")

        self.tab_widget.currentChanged.connect(self._on_tab_changed)
        self._on_tab_changed(self.tab_widget.currentIndex())

        self.setCentralWidget(central)

    def _on_tab_changed(self, index):
        active = self.tab_widget.widget(index) is self.log_tab_widget
        self.log_tab.set_active(active)


#: Attribute name used to stash the live window on the QApplication instance so
#: it survives a module reload (``globals()`` is reset when main.py re-execs).
_APP_WINDOW_ATTR = "_materialConvertWindow"


def _existing_window(logger=None):
    """Return the live converter window from a previous run, or None.

    Looks at the QApplication instance first (survives a module reload) and
    falls back to this module's global.  ``shiboken.isValid`` filters out a
    wrapper whose C++ object was already deleted, so no NameError/exception is
    used as control flow.
    """
    log = logger or get_logger()
    candidates = []
    app = QtWidgets.QApplication.instance()
    if app is not None:
        candidates.append(getattr(app, _APP_WINDOW_ATTR, None))
    candidates.append(globals().get("_main_window"))

    for window in candidates:
        if window is None:
            continue
        try:
            if shiboken is not None and not shiboken.isValid(window):
                continue
        except Exception as exc:
            log.debug(f"Failed to validate previous window: {exc}", source="MainWindow")
            continue
        return window
    return None


def close_previous():
    """Release only this tool's window before replacing the package."""
    logger = get_logger()
    previous = _existing_window(logger)
    if previous is not None and getattr(previous, "_busy", False):
        raise RuntimeError("Material Converter is busy. Wait for the current operation to finish.")

    if shiboken is not None:
        try:
            maya_win = _maya_main_window(logger)
            if maya_win:
                for child in maya_win.children():
                    try:
                        if (child is not previous and isinstance(child, QtWidgets.QWidget) and
                                child.objectName() == MainWindow.WINDOW_NAME):
                            child.close()
                            child.deleteLater()
                    except Exception as exc:
                        logger.debug(f"Failed to clean up old converter window child: {exc}", source="MainWindow")
        except Exception as exc:
            logger.warn(f"Failed to locate Maya main window during cleanup: {exc}", source="MainWindow")

    if previous is not None:
        try:
            previous.close()
            previous.deleteLater()
        except Exception as exc:
            logger.debug(f"Failed to close previous converter window: {exc}", source="MainWindow")

        globals()["_main_window"] = None
        app = QtWidgets.QApplication.instance()
        if app is not None:
            setattr(app, _APP_WINDOW_ATTR, None)


def show():
    logger = get_logger()
    close_previous()
    try:
        window = MainWindow()
    except Exception as exc:
        try:
            logger.error(f"Failed to start Material Converter: {exc}", source="MainWindow")
        except Exception as log_exc:
            report_terminal(f"Failed to report startup error: {log_exc!r}")
        try:
            show_error_dialog(f"Material Converter failed to start:\n{exc}")
        except Exception as dialog_exc:
            try:
                logger.warn(f"Startup error dialog failed: {dialog_exc}", source="MainWindow")
            except Exception as log_exc2:
                report_terminal(f"Failed to report dialog error: {log_exc2!r}")
        raise

    globals()["_main_window"] = window
    app = QtWidgets.QApplication.instance()
    if app is not None:
        try:
            setattr(app, _APP_WINDOW_ATTR, window)
        except Exception as exc:
            logger.debug(f"Failed to stash window on QApplication: {exc}", source="MainWindow")

    window.show()
    return window
