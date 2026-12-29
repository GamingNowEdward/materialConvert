from .. import QtWidgets, cmds
from ...core.builder.context import BuilderContext, DEFAULT_MATERIALS
from ...core.config.loader import ConfigLoader
from ...core.logger import get_logger
from ...core.builder.material_builder import MaterialBuilder
from ...core.reporting.session import active_session
from ..operation_state import OperationGuard
from ..operation_report import begin_operation, finish_operation

_SOURCE = "NodeToolsTab"


class NodeToolsTab:

    def __init__(self, ctx: BuilderContext, logger=None, config=None):
        self.ctx = ctx
        self.log = logger or get_logger()
        self.config = config or ConfigLoader()
        self.guard = OperationGuard(logger=self.log, source=_SOURCE)
        self._busy_widgets = []

    @property
    def on_busy_change(self):
        return self.guard.on_change

    @on_busy_change.setter
    def on_busy_change(self, callback):
        self.guard.on_change = callback

    def _guarded(self, action):
        """Run a scene-modifying action under the busy guard."""
        if not self.guard.try_begin():
            return
        parts = [part for part in action.__name__.strip("_").split("_") if part]
        operation = "NodeTools" + "".join(part[:1].upper() + part[1:] for part in parts)
        session = begin_operation(self.log, operation, scope=action.__name__)
        try:
            try:
                result = action()
            except BaseException as exc:
                finish_operation(session, error=exc)
                raise
            else:
                finish_operation(session)
                return result
        finally:
            finish_operation(session)
            self.guard.end()

    def build_ui(self):
        widget = QtWidgets.QWidget()
        widget.setObjectName("nodeToolsTab")

        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        scroll.setObjectName("toolScrollArea")

        container = QtWidgets.QWidget()
        container.setObjectName("toolContainer")
        layout = QtWidgets.QVBoxLayout(container)
        layout.setContentsMargins(25, 25, 25, 25)
        layout.setSpacing(15)

        grp_select = QtWidgets.QGroupBox("Select Nodes")
        grp_layout = QtWidgets.QVBoxLayout(grp_select)
        grp_layout.setSpacing(8)
        grp_layout.setContentsMargins(15, 20, 15, 15)

        select_buttons = [
            ("Select All Materials (Exclude Default)", self._select_all_materials),
            ("Select All File Nodes", self._select_all_file_nodes),
            ("Select All Bump / Normal Nodes", self._select_all_bump_nodes),
            ("Select All LayeredTexture", self._select_all_layer_textures),
            ("Select All Color Correction Nodes", self._select_all_color_corrections),
        ]
        for label, handler in select_buttons:
            btn = QtWidgets.QPushButton(label)
            btn.setFixedHeight(35)
            btn.clicked.connect(lambda _=False, h=handler: self._guarded(h))
            self._busy_widgets.append(btn)
            grp_layout.addWidget(btn)

        layout.addWidget(grp_select)

        grp_sg = QtWidgets.QGroupBox("Shader Group Operations")
        sg_layout = QtWidgets.QVBoxLayout(grp_sg)
        sg_layout.setSpacing(8)
        sg_layout.setContentsMargins(15, 20, 15, 15)

        sg_buttons = [
            ("Rename Selected SG", self._rename_selected_sg),
            ("Rename All SG (Exclude Default)", self._rename_all_sg),
        ]
        for label, handler in sg_buttons:
            btn = QtWidgets.QPushButton(label)
            btn.setFixedHeight(35)
            btn.clicked.connect(lambda _=False, h=handler: self._guarded(h))
            self._busy_widgets.append(btn)
            sg_layout.addWidget(btn)

        layout.addWidget(grp_sg)

        grp_texture = QtWidgets.QGroupBox("Texture Tools")
        texture_layout = QtWidgets.QVBoxLayout(grp_texture)
        texture_layout.setSpacing(8)
        texture_layout.setContentsMargins(15, 20, 15, 15)

        btn_create_file = QtWidgets.QPushButton("Create File From P2D")
        btn_create_file.setFixedHeight(35)
        btn_create_file.setObjectName("createFileBtn")
        btn_create_file.clicked.connect(lambda: self._guarded(self._create_file_from_p2d))
        self._busy_widgets.append(btn_create_file)
        texture_layout.addWidget(btn_create_file)

        layout.addWidget(grp_texture)
        layout.addStretch()

        scroll.setWidget(container)
        tab_layout = QtWidgets.QVBoxLayout(widget)
        tab_layout.setContentsMargins(0, 0, 0, 0)
        tab_layout.addWidget(scroll)

        return widget

    def _select_all_materials(self):
        try:
            material_types = cmds.listNodeTypes('shader') or []
        except Exception as exc:
            self.log.error(f"Failed to list shader node types: {exc}", source=_SOURCE)
            return
        all_materials = []
        for mat_type in material_types:
            try:
                materials = cmds.ls(type=mat_type) or []
            except Exception as exc:
                self.log.warn(f"Failed to list nodes of type {mat_type}: {exc}", source=_SOURCE)
                continue
            if materials:
                all_materials.extend([m for m in materials if m not in DEFAULT_MATERIALS])
        session = active_session(self.log)
        if all_materials:
            cmds.select(all_materials, replace=True)
            self.log.info(f"Selected {len(all_materials)} material node(s).", source=_SOURCE)
        else:
            cmds.select(clear=True)
            self.log.warn("No material nodes found to select.", source=_SOURCE)
        if session is not None:
            session.set_summary({"Selected nodes": len(all_materials)})

    def _select_all_file_nodes(self):
        try:
            nodes = cmds.ls(type='file') or []
        except Exception as exc:
            self.log.error(f"Failed to list file nodes: {exc}", source=_SOURCE)
            return
        if nodes:
            cmds.select(nodes, replace=True)
            self.log.info(f"Selected {len(nodes)} file node(s).", source=_SOURCE)
        else:
            cmds.select(clear=True)
            self.log.warn("No file nodes found to select.", source=_SOURCE)
        session = active_session(self.log)
        if session is not None:
            session.set_summary({"Selected nodes": len(nodes)})

    def _select_all_bump_nodes(self):
        bn_types = self.config.get_all_bn_types()
        nodes = []
        for bt in bn_types:
            try:
                found = cmds.ls(type=bt) or []
            except Exception as exc:
                self.log.warn(f"Failed to list bump/normal nodes of type {bt}: {exc}", source=_SOURCE)
                continue
            if found:
                nodes.extend(found)
        if nodes:
            cmds.select(nodes, replace=True)
            self.log.info(f"Selected {len(nodes)} bump/normal node(s).", source=_SOURCE)
        else:
            cmds.select(clear=True)
            self.log.warn("No bump/normal nodes found to select.", source=_SOURCE)
        session = active_session(self.log)
        if session is not None:
            session.set_summary({"Selected nodes": len(nodes)})

    def _select_all_layer_textures(self):
        try:
            nodes = cmds.ls(type='layeredTexture') or []
        except Exception as exc:
            self.log.error(f"Failed to list layeredTexture nodes: {exc}", source=_SOURCE)
            return
        if nodes:
            cmds.select(nodes, replace=True)
            self.log.info(f"Selected {len(nodes)} layeredTexture node(s).", source=_SOURCE)
        else:
            cmds.select(clear=True)
            self.log.warn("No layeredTexture nodes found to select.", source=_SOURCE)
        session = active_session(self.log)
        if session is not None:
            session.set_summary({"Selected nodes": len(nodes)})

    def _select_all_color_corrections(self):
        cc_types = self.config.get_all_cc_types()
        nodes = []
        for ct in cc_types:
            try:
                found = cmds.ls(type=ct) or []
            except Exception as exc:
                self.log.warn(f"Failed to list CC nodes of type {ct}: {exc}", source=_SOURCE)
                continue
            if found:
                nodes.extend(found)
        if nodes:
            cmds.select(nodes, replace=True)
            self.log.info(f"Selected {len(nodes)} color correction node(s).", source=_SOURCE)
        else:
            cmds.select(clear=True)
            self.log.warn("No color correction nodes found to select.", source=_SOURCE)
        session = active_session(self.log)
        if session is not None:
            session.set_summary({"Selected nodes": len(nodes)})

    def _rename_selected_sg(self):
        mats = cmds.ls(selection=True, materials=True)
        if not mats:
            self.log.warn("Please select material nodes first.", source=_SOURCE)
            return
        for m in mats:
            self._rename_sg(m)
        self.log.info(f"Processed {len(mats)} material(s) SG rename.", source=_SOURCE)
        session = active_session(self.log)
        if session is not None:
            session.set_summary({"Materials processed": len(mats)})

    def _rename_all_sg(self):
        all_mats = cmds.ls(materials=True)
        mats = [m for m in all_mats if m not in DEFAULT_MATERIALS]
        for m in mats:
            self._rename_sg(m)
        self.log.info(f"Processed {len(mats)} material(s) SG rename.", source=_SOURCE)
        session = active_session(self.log)
        if session is not None:
            session.set_summary({"Materials processed": len(mats)})

    def _rename_sg(self, mat):
        connections = cmds.listConnections(mat, type="shadingEngine") or []
        for sg in connections:
            new_name = mat + "SG"
            if cmds.objExists(new_name):
                if sg == new_name:
                    continue
                self.log.warn(f"Name conflict: {new_name} exists, skipping {sg}", source=_SOURCE)
                continue
            try:
                cmds.rename(sg, new_name)
                self.log.info(f"{sg} renamed to {new_name}", source=_SOURCE)
            except Exception as exc:
                self.log.warn(f"Cannot rename {sg}: {exc}", source=_SOURCE)

    def _create_file_from_p2d(self):
        try:
            sel = cmds.ls(selection=True)
            is_p2d = bool(sel) and cmds.nodeType(sel[0]) == "place2dTexture"
        except Exception as exc:
            self.log.error(f"Failed to query Maya selection: {exc}", source=_SOURCE)
            return
        if not is_p2d:
            self.log.warn("Please select a place2dTexture node first.", source=_SOURCE)
            return

        p2d = sel[0]
        try:
            f_node = cmds.shadingNode('file', asTexture=True, isColorManaged=True)
            for attr in MaterialBuilder.P2D_ATTRS:
                self.ctx.connect(p2d, attr, f_node, attr)
            self.ctx.connect(p2d, "outUV", f_node, "uvCoord")
            self.ctx.connect(p2d, "outUvFilterSize", f_node, "uvFilterSize")
            cmds.select(f_node)
        except Exception as exc:
            self.log.error(
                f"Failed to create file node from {p2d}: {exc}", source=_SOURCE
            )
            return

        self.log.info(
            f"Created file node {f_node} from {p2d}",
            source=_SOURCE,
            nodes=(f_node, p2d),
        )
        session = active_session(self.log)
        if session is not None:
            session.set_summary({"Created file node": f_node, "From p2d": p2d})