"""Public core API facade.

Only the five established public entry points are exposed here.  Each one is
imported lazily so offline tools can load pure modules without pulling in
``maya.cmds``.
"""

__all__ = ["ConfigLoader", "MaterialConverter", "node_utils",
           "apply_prerequisites", "apply_attr_prerequisites"]


def __getattr__(name):
    # Preserve the shelf API without importing maya.cmds for offline tools.
    if name == "ConfigLoader":
        from .config.loader import ConfigLoader as value
    elif name == "MaterialConverter":
        from .conversion.converter import MaterialConverter as value
    elif name == "node_utils":
        from .scene import node_utils as value
    elif name == "apply_prerequisites":
        from .scene.prerequisites import apply_prerequisites as value
    elif name == "apply_attr_prerequisites":
        from .scene.prerequisites import apply_attr_prerequisites as value
    else:
        raise AttributeError(name)
    globals()[name] = value
    return value


def __dir__():
    return sorted(set(globals()) | set(__all__))
