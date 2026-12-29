"""UI helpers that bind explicit tab actions to operation report sessions."""
import os

from . import cmds
from ..core.reporting import session as reporting_session
from ..core.reporting import sanitize
from ..core.reporting.session import start_operation
from .feedback import report_terminal


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def scene_details(logger=None):
    scene_path = ""
    maya_version = ""
    try:
        scene_path = _text(cmds.file(query=True, sceneName=True))
    except Exception as exc:  # noqa: silent-fallback scene query failures use defaults
        if logger is not None:
            try:
                logger.debug(f"Failed to query scene name: {exc}",
                             source="OperationReport")
            except Exception as log_exc:  # noqa: silent-fallback logging failure ignored
                report_terminal(f"scene query logging failed: {log_exc!r}")
        scene_path = ""
    try:
        maya_version = _text(cmds.about(version=True))
    except Exception as exc:  # noqa: silent-fallback version query failures use defaults
        if logger is not None:
            try:
                logger.debug(f"Failed to query Maya version: {exc}",
                             source="OperationReport")
            except Exception as log_exc:  # noqa: silent-fallback logging failure ignored
                report_terminal(f"Maya version logging failed: {log_exc!r}")
        maya_version = ""
    return scene_path, maya_version


def target_metadata(config, target_node_type):
    renderer = ""
    target_display = ""
    renderer_label = ""
    if config is not None and target_node_type:
        try:
            renderer = _text(config.get_renderer_name(target_node_type))
        except Exception as exc:  # noqa: silent-fallback target metadata is best effort
            renderer = ""
            del exc
        try:
            target_display = _text(config.get_display_name(target_node_type))
        except Exception as exc:  # noqa: silent-fallback target metadata is best effort
            target_display = ""
            del exc
    if target_display:
        first_word = target_display.split()[0]
        renderer_label = first_word
    elif renderer:
        renderer_label = renderer[:1].upper() + renderer[1:]
    return {
        "renderer": renderer,
        "renderer_label": renderer_label,
        "target": target_node_type or "",
        "target_display": target_display or target_node_type or "",
    }


class _NullSession:
    finalized = True
    snapshot = None
    report_path = None
    file_complete = False

    def set_status(self, status):
        return None

    def set_summary(self, summary):
        return None

    def set_extra_summary(self, summary):
        return None

    def record_conversion_results(self, results):
        return None

    def record_build_results(self, results):
        return None

    def record_validation_summary(self, summary, checks=None):
        return None

    def finish(self, error=None, status=None):
        return None


def begin_operation(logger, operation, *, config=None, target_node_type="",
                    renderer="", renderer_label="", target="", scope="",
                    logs_root=None, extra_metadata=None):
    try:
        scene_path, maya_version = scene_details(logger)
        target_info = (
            target_metadata(config, target_node_type)
            if config is not None and target_node_type else {}
        )
        if renderer and not target_info:
            target_info["renderer"] = renderer
            target_info["renderer_label"] = renderer_label or (
                renderer[:1].upper() + renderer[1:] if renderer else "")
        if target and not target_info:
            target_info["target"] = target
        return start_operation(
            logger,
            operation=operation,
            renderer=target_info.get("renderer", renderer),
            renderer_label=target_info.get("renderer_label", renderer_label),
            target=target_info.get("target", target),
            target_display=target_info.get("target_display", ""),
            scope=scope,
            scene=scene_path,
            maya_version=maya_version,
            logs_root=logs_root,
            extra_metadata=extra_metadata,
        )
    except Exception as exc:  # noqa: silent-fallback report failure must not break action
        try:
            if logger is not None:
                logger.warn(
                    f"Could not start operation report: {exc}",
                    source="OperationReport",
                )
        except Exception as log_exc:  # noqa: silent-fallback terminal fallback below
            report_terminal(f"report start warning failed: {log_exc!r}")
        return _NullSession()


def finish_operation(session, error=None, status=None):
    if session is None:
        return None
    try:
        return session.finish(error=error, status=status)
    except Exception as exc:  # noqa: silent-fallback report finish must not mask action
        try:
            report_terminal(f"operation report finish failed: {exc!r}")
        except Exception as terminal_exc:  # noqa: silent-fallback terminal fallback failed
            del terminal_exc
        return None


def current_log_directory(logger=None, logs_root=None):
    scene_path, _version = scene_details(logger)
    root = logs_root if logs_root is not None else reporting_session.default_logs_root()
    return sanitize.scene_log_directory(scene_path, logs_root=root)
