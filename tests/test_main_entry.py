"""Exercise the real launcher against an isolated package and foreign tools."""

import runpy
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest


ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "material_convert"


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = tmp_path / "artist's tools" / "renamed converter"
    package = root / PACKAGE
    (package / "ui").mkdir(parents=True)
    (package / "core" / "config").mkdir(parents=True)
    (root / "config" / "material").mkdir(parents=True)
    (root / "config" / "material" / "common.json").write_text("{}")
    (root / "config" / "renderers.json").write_text("{}")
    shutil.copyfile(ROOT / "main.py", root / "main.py")
    (package / "__init__.py").write_text("")
    (package / "core" / "__init__.py").write_text("")
    (package / "core" / "config" / "__init__.py").write_text("")
    (package / "ui" / "__init__.py").write_text("")
    (package / "ui" / "main_window.py").write_text(
        "events = []\n"
        "def show(): events.append('show')\n"
        "def close_previous(): events.append('close')\n"
        "def lazy():\n"
        "    from .. import helper\n"
        "    return helper.value\n")
    (package / "helper.py").write_text("value = 42")
    for key in list(sys.modules):
        if key == PACKAGE or key.startswith(PACKAGE + "."):
            monkeypatch.delitem(sys.modules, key)
    try:
        yield root
    finally:
        for key in list(sys.modules):
            if key == PACKAGE or key.startswith(PACKAGE + "."):
                sys.modules.pop(key)


def launch(root):
    return runpy.run_path(str(root / "main.py"), run_name="__main__")


def test_isolation_and_hot_reload(project, monkeypatch):
    names = ("main", "core", "core.results", "ui", "ui.main_window",
             "utils", "bootstrap", "material_convert_extra")
    foreign = {name: ModuleType(name) for name in names}
    for name, module in foreign.items():
        monkeypatch.setitem(sys.modules, name, module)
    before = sys.path[:]
    launch(project)
    old = sys.modules["material_convert.ui.main_window"]
    assert old.events == ["show"]
    assert old.lazy() == 42
    helper = sys.modules["material_convert.helper"]
    launch(project)
    new = sys.modules["material_convert.ui.main_window"]
    assert old.events == ["show", "close"]
    assert new is not old and new.events == ["show"]
    assert new.lazy() == 42 and sys.modules["material_convert.helper"] is not helper
    assert sys.path == before
    assert all(sys.modules.get(k) is v for k, v in foreign.items())


@pytest.mark.parametrize("stale", [None, "main.py", "launch.py"])
def test_legacy_shelf(project, tmp_path, monkeypatch, stale):
    foreign = tmp_path / "other"
    (foreign / "core").mkdir(parents=True)
    (foreign / "core" / "__init__.py").touch()
    (foreign / "main.py").touch()
    (foreign / "launch.py").touch()
    monkeypatch.syspath_prepend(str(project))
    monkeypatch.syspath_prepend(str(foreign))
    before = sys.path[:]
    scope = {"__name__": "__main__"}
    if stale:
        scope["__file__"] = str(foreign / stale)
    exec((project / "main.py").read_text(encoding="utf-8"), scope)
    assert sys.modules["material_convert.ui.main_window"].events == ["show"]
    assert sys.path == before


def test_import_exposes_show_without_opening_window(project):
    scope = runpy.run_path(str(project / "main.py"), run_name="main")
    window = sys.modules["material_convert.ui.main_window"]
    assert not window.events
    scope["show"]()
    assert window.events == ["show"]


def test_unresolvable_root(project, monkeypatch, capsys):
    monkeypatch.setattr(sys, "path", [])
    exec((project / "main.py").read_text(encoding="utf-8"), {"__name__": "__main__"})
    assert PACKAGE not in sys.modules
    assert "project root not found" in capsys.readouterr().err


@pytest.mark.parametrize("name", ["material_convert", "material_convert.core.logger"])
def test_foreign_package_collision_is_not_evicted(project, monkeypatch, name):
    foreign = ModuleType(name)
    foreign.__file__ = str(project.parent / "other" / "logger.py")
    monkeypatch.setitem(sys.modules, name, foreign)
    with pytest.raises(RuntimeError, match="collision"):
        launch(project)
    assert sys.modules[name] is foreign
    assert "material_convert.ui.main_window" not in sys.modules


def test_reload_from_another_project_copy_closes_previous(project, tmp_path, monkeypatch):
    second = tmp_path / "installed copy" / "materialConvert"
    shutil.copytree(project, second)
    unrelated = ModuleType("mc_unrelated_module_keep")
    unrelated.__file__ = str(tmp_path / "other" / "logger.py")
    monkeypatch.setitem(sys.modules, "mc_unrelated_module_keep", unrelated)
    before = sys.path[:]
    launch(project)
    old_ui = sys.modules["material_convert.ui.main_window"]
    assert old_ui.lazy() == 42
    old_helper = sys.modules["material_convert.helper"]
    launch(second)
    new_ui = sys.modules["material_convert.ui.main_window"]
    assert new_ui is not old_ui
    assert old_ui.events == ["show", "close"]
    assert new_ui.events == ["show"]
    assert new_ui.lazy() == 42
    assert sys.modules["material_convert.helper"] is not old_helper
    assert not str(old_helper.__file__).startswith(str(second))
    assert str(sys.modules["material_convert.helper"].__file__).startswith(str(second))
    assert sys.path == before
    assert sys.modules["mc_unrelated_module_keep"] is unrelated


def test_real_window_reloads_in_isolation():
    # Keep the suite's existing QApplication and imported classes intact.
    pytest.importorskip("PySide6")
    subprocess.run([sys.executable, str(ROOT / "tests" / "launcher_smoke.py")],
                   cwd=ROOT, check=True, timeout=90)
