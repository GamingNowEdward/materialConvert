"""Resolve internal colorspace roles to available Maya colorspace names."""

import maya.cmds as cmds

from ..config.loader import ConfigLoader
from ..logger import get_logger

_SOURCE = "ColorSpaceCore"


class ColorSpaceResolver:

    def __init__(self, config_loader=None, logger=None):
        self.config = config_loader or ConfigLoader()
        self.log = logger or get_logger()
        self.cs_config = self.config.get_color_space_config()
        self._available = None

    def reset(self):
        self._available = None
        self.cs_config = self.config.get_color_space_config()

    def available_spaces(self):
        if self._available is None:
            try:
                result = cmds.colorManagementPrefs(q=True, inputSpaceNames=True) or []
            except Exception as exc:
                self.log.warn(f"Failed to query available color spaces: {exc}", source=_SOURCE)
                result = []
            self._available = set(result)
        return set(self._available)

    def resolve(self, role):
        """Resolve an internal role to an actual Maya colorspace name.

        Returns the first alias present in the current Maya color management
        working spaces, or ``None`` when the role cannot be resolved. Never
        silently falls back to another colorspace.
        """
        cs_data = self.cs_config.get("colorSpaces", {}).get(role, {})
        available = self.available_spaces()
        for cs_name in cs_data.get("aliases", []):
            if cs_name in available:
                return cs_name
        return None
