"""Read source bump/normal attributes without creating or modifying Maya nodes."""


class BumpReader:
    """One read pass over a material, shared by preview and conversion.

    The caller decides how to surface a failed read. Cache only for this
    pass, since material-based modes can share their input and switch.
    """

    def __init__(self, cmds_module, warn, switches=None):
        self.cmds = cmds_module
        self.warn = warn
        self.switches = switches
        self._values = {}

    def _read(self, node, attr, kind):
        if not attr:
            return None
        plug = f"{node}.{attr}"
        key = (kind, plug)
        if key in self._values:
            return self._values[key]
        try:
            if kind == "input":
                sources = self.cmds.listConnections(
                    plug, plugs=True, source=True, destination=False) or []
                value = sources[0] if sources else None
            else:
                value = self.cmds.getAttr(plug)
                if value is None:
                    raise ValueError("attribute returned no value")
        except Exception as exc:
            self.warn(node, plug, kind, exc)
            value = None
        if kind == "mode" and self.switches is not None:
            self.switches[plug] = value if value is not None else "unreadable"
        self._values[key] = value
        return value

    def scale(self, node, mapping):
        return self._read(node, mapping.scale, "scale")

    def material_input(self, material, mapping, mode):
        """Read an active material-level input, ignoring unused strength controls."""
        source = self._read(material, mapping.input, "input")
        if not source:
            return None
        space = None
        if mapping.is_normal:
            actual = self._read(material, mapping.is_normal, "mode")
            if actual is not None:
                if not mapping.matches_mode_value(actual):
                    return None
                space = mapping.space_for_value(actual)
        return {
            "scale": self.scale(material, mapping),
            "input_plug": source,
            "is_normal": mode == "normal",
            "normal_space": space,
        }

    def node_input(self, node, node_type, config, default_mode):
        """Resolve distinct node types first, then switches on shared types."""
        bump = config.bump
        normal = config.normal
        is_bump_type = bump is not None and bump.node_type == node_type
        is_normal_type = normal is not None and normal.node_type == node_type
        is_normal = is_normal_type
        space = None
        if is_bump_type and is_normal_type:
            is_normal = default_mode == "normal"
            actual = self._read(node, bump.is_normal or normal.is_normal, "mode")
            if actual is not None:
                if normal.matches_mode_value(actual):
                    is_normal = True
                    space = normal.space_for_value(actual)
                elif bump.matches_mode_value(actual):
                    is_normal = False
        mapping = normal if is_normal else bump
        return {
            "scale": self.scale(node, mapping),
            "input_plug": self._read(node, mapping.input, "input"),
            "is_normal": is_normal,
            "normal_space": space,
        }
