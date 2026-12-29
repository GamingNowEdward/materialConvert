import sys
import types

import pytest


def _dummy(*args, **kwargs):
    return None


def _dummy_attr(name):
    return _dummy


maya = types.ModuleType("maya")
maya.__path__ = []
maya_cmds = types.ModuleType("maya.cmds")
maya_cmds.__getattr__ = _dummy_attr
maya.cmds = maya_cmds

sys.modules.setdefault("maya", maya)
sys.modules.setdefault("maya.cmds", maya_cmds)


@pytest.fixture(autouse=True)
def isolate_operation_report_history(tmp_path_factory, monkeypatch):
    """Keep test-generated operation reports out of the repository logs/."""
    from material_convert.core.reporting import session as reporting_session
    root = tmp_path_factory.mktemp("operation_logs")
    monkeypatch.setattr(reporting_session, "default_logs_root", lambda: str(root))
    yield
