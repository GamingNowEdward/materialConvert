import maya.cmds as cmds

from ..config.loader import ConfigLoader
from ..logger import get_logger

_SOURCE = "BuilderContext"


DEFAULT_MATERIALS = ["lambert1", "standardSurface1", "particleCloud1"]


class BuilderContext:
    def __init__(self, logger=None, config_loader=None):
        self.log = logger or get_logger()
        self.config = config_loader or ConfigLoader()
        self._naming = self.config.get_builder_naming()

        self._current_build_nodes = []

    def get_naming(self):
        return self._naming

    def connect(self, src_node, src_attr, dest_node, dest_attr, quiet=False):
        src = f"{src_node}.{src_attr}"
        dest = f"{dest_node}.{dest_attr}"
        try:
            if cmds.isConnected(src, dest):
                if not quiet:
                    self.log.debug(f"Already connected: {src} -> {dest}", source=_SOURCE, nodes=(src_node, dest_node))
                return
            cmds.connectAttr(src, dest, force=True)
            if not quiet:
                self.log.debug(f"Connected: {src} -> {dest}", source=_SOURCE, nodes=(src_node, dest_node))
        except Exception as exc:
            self.log.error(f"Failed to connect {src} -> {dest}: {exc}", source=_SOURCE, nodes=(src_node, dest_node))
            raise

    def create_node(self, node_type, prefix_key, base_name, suffix_key=None, as_type='utility'):
        p, s = self._naming["prefix"][prefix_key], self._naming["suffix"].get(suffix_key, "")
        full_name = f"{p}{base_name}{s}"
        create_modes = {'shader': {'asShader': True}, 'texture': {'asTexture': True}, 'utility': {'asUtility': True}}
        node = cmds.shadingNode(node_type, name=full_name, **create_modes.get(as_type, {'asUtility': True}))
        if hasattr(self, '_current_build_nodes'):
            self._current_build_nodes.append(node)
        self.log.debug(
            f"Created {node_type} node {node} ({as_type})",
            source=_SOURCE, nodes=(node,),
            event="node_create",
            details={
                "prefix_key": prefix_key,
                "node": node,
                "node_type": node_type,
                "as_type": as_type,
            },
        )
        return node

    def build_layered_node(self, base_name, suffix_key, layers=3):
        lyr = self.create_node('layeredTexture', 'layered', base_name, suffix_key, 'texture')
        for i in range(layers):
            if i < len(self._naming["layered_colors"]):
                cmds.setAttr(f"{lyr}.inputs[{i}].color", *self._naming["layered_colors"][i], type="double3")
                cmds.setAttr(f"{lyr}.inputs[{i}].blendMode", self._naming["layered_blend_modes"][i])
        self.log.debug(f"Built layeredTexture {lyr} with {layers} layer(s)", source=_SOURCE, nodes=(lyr,))
        return lyr

    @staticmethod
    def clean_path(path_str):
        path_str = path_str.strip()
        if path_str.startswith("file:///"):
            path_str = path_str.replace("file:///", "")
        return path_str
