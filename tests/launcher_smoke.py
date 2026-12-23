"""Run in a separate interpreter so no existing tools or windows are touched."""

import itertools
import os
from pathlib import Path
import runpy
import sys
from types import ModuleType


ROOT = Path(__file__).resolve().parents[1]
FOREIGN = ("core", "ui", "core.config.loader", "ui.main_window", "main", "bootstrap")
MAYA = "mayapy" in Path(sys.executable).stem.lower()
os.environ["QT_QPA_PLATFORM"] = "offscreen"

if MAYA:
    try:
        from PySide2 import QtCore, QtWidgets
    except ImportError:
        from PySide6 import QtCore, QtWidgets
else:
    runpy.run_path(str(ROOT / "tests" / "conftest.py"))
    from PySide6 import QtCore, QtWidgets


def launch(app):
    old = getattr(app, "_materialConvertWindow", None)
    frozen = {key: sys.modules.get(key) for key in FOREIGN}
    before = sys.path[:]
    runpy.run_path(str(ROOT / "main.py"), run_name="__main__")
    window = app._materialConvertWindow
    assert window is not old and window.isVisible()
    assert window.windowTitle() == "Material Builder & Converter v1.0.0"
    assert window.tab_widget.count() == 6
    assert old is None or not old.isVisible()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.DeferredDelete)
    assert sys.path == before
    assert all(sys.modules.get(k) is v for k, v in frozen.items())
    visible = [w for w in app.topLevelWidgets()
               if w.objectName() == "materialConvertWindow" and w.isVisible()]
    assert visible == [window]
    return window


def exercise(app):
    # The new Shelf command must work even with no project on sys.path.
    sys.path[:] = [p for p in sys.path if Path(p or ".").resolve() != ROOT]
    for order in itertools.permutations(("am", "bae", "mc")):
        for tool in order:
            if tool == "mc":
                window = launch(app)
            else:
                for key in FOREIGN:
                    sys.modules[key] = ModuleType(key)
        from material_convert.core.texture.filename_match import _default_aliases
        assert _default_aliases()
        assert window.config.get_all_material_configs()
        window = launch(app)

    window._busy = True
    try:
        launch(app)
    except RuntimeError as exc:
        assert "busy" in str(exc)
    else:
        raise AssertionError("Reload accepted during a busy operation")
    assert app._materialConvertWindow is window and window.isVisible()
    window._busy = False
    window.close()
    window.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.DeferredDelete)


if __name__ == "__main__":
    # Create a GUI application before standalone can create a QCoreApplication.
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    QtWidgets.QMessageBox.critical = lambda *args: None  # Never block CI on a dialog.
    if MAYA:
        import maya.standalone
        maya.standalone.initialize(name="python")
    try:
        exercise(app)
        print("Passed six simulated launch orders and busy-window protection.")
    finally:
        if MAYA:
            maya.standalone.uninitialize()
