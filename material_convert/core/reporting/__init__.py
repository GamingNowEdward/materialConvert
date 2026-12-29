"""Operation report collection, persistence and Markdown rendering."""
from .sanitize import (
    default_logs_root,
    sanitize_filename_component,
    sanitize_text,
    scene_log_directory,
    split_scene_identity,
)
from .session import (
    OperationSession,
    ReportSnapshot,
    active_session,
    start_operation,
)
from .formatting import (
    fenced_block,
    format_record_line,
    render_raw_log,
)

__all__ = [
    "OperationSession",
    "ReportSnapshot",
    "active_session",
    "start_operation",
    "default_logs_root",
    "sanitize_filename_component",
    "sanitize_text",
    "scene_log_directory",
    "split_scene_identity",
    "fenced_block",
    "format_record_line",
    "render_raw_log",
]
