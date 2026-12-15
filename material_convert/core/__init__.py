"""Keep configuration and rule imports usable outside Maya."""

from importlib import import_module

from .config_loader import ConfigLoader

__all__ = ["ConfigLoader", "MaterialConverter", "node_utils",
           "apply_prerequisites", "apply_attr_prerequisites"]


def __getattr__(name):
    # Preserve the shelf API without importing maya.cmds for offline tools.
    if name == "MaterialConverter":
        from .converter import MaterialConverter
        return MaterialConverter
    if name == "node_utils":
        return import_module(".node_utils", __name__)
    if name in ("apply_prerequisites", "apply_attr_prerequisites"):
        return getattr(import_module(".prerequisites", __name__), name)
    raise AttributeError(name)
