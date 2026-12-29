"""Operation-scoped report capture, incremental logging and atomic finalization."""
import os
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field

from ..logger import get_logger
from ..conversion.results import summarize_results
from ..builder.results import summarize_build_results
from . import sanitize
from .formatting import format_record_line, sanitize_text
from .report import build_full_report, build_report_body

_SOURCE = "OperationReport"
_sessions_lock = threading.RLock()
_active_sessions = {}

_NODE_PREFIX_CATEGORIES = {
    "material": "material",
    "cc": "color_correction",
    "nrm": "normal",
    "bump": "bump",
    "disp": "displacement",
}


@dataclass(frozen=True)
class ReportSnapshot:
    operation: str
    operation_label: str
    renderer: str
    scene: str
    status: str
    started_at: float
    duration: float
    body: str
    full_text: str = None
    report_path: str = None
    logs_dir: str = ""
    file_complete: bool = False
    full_available: bool = False
    write_error: str = ""
    record_count: int = 0

    @property
    def body_available(self):
        return isinstance(self.body, str) and bool(self.body)

    @property
    def report_filename(self):
        return os.path.basename(self.report_path) if self.report_path else ""


def default_logs_root():
    return sanitize.default_logs_root()


def active_session(logger=None):
    log = logger or get_logger()
    with _sessions_lock:
        session = _active_sessions.get(id(log))
    if session is not None and not session.finalized:
        return session
    return None


def _stderr(message):
    try:
        sys.stderr.write("[materialConvert] %s\n" % (message,))
    except Exception as exc:  # noqa: silent-fallback stderr is the last channel
        del exc


def _safe_int(value, default=0):
    try:
        return int(value)
    except Exception as exc:  # noqa: silent-fallback malformed result field
        del exc
        return default


def _safe_bool(value):
    try:
        return bool(value)
    except Exception as exc:  # noqa: silent-fallback malformed result field
        del exc
        return False


class OperationSession:

    def __init__(self, logger, metadata, *, logs_root=None, timestamp=None):
        self.logger = logger
        self.metadata = dict(metadata)
        self.started_at = float(timestamp if timestamp is not None else time.time())
        self.started_perf = time.perf_counter()
        self.logs_root = logs_root if logs_root is not None else default_logs_root()
        self.logs_dir = sanitize.scene_log_directory(
            self.metadata.get("scene_stem") or self.metadata.get("scene") or "",
            logs_root=self.logs_root,
        )
        self._lock = threading.RLock()
        self._records = []
        self._diagnostics = []
        self._network_ops = []
        self._source_types = {}
        self._validation_checks = []
        self._validation_summary = None
        self._conversion = None
        self._build = None
        self._generic_summary = {}
        self._extra_summary = {}
        self._finish_error = None
        self._status_override = None
        self._depth = 1
        self._finished = False
        self._finalizing = False
        self._finalized = False
        self._capture_complete = True
        self._capture_error = ""
        self._failure_warned = False
        self._write_failed = False
        self._write_error = ""
        self._file_handle = None
        self._final_path = None
        self._temp_path = None
        self._file_complete = False
        self._registered = False
        self.snapshot = None
        self._operation_component = sanitize.sanitize_filename_component(
            self.metadata.get("operation") or "Operation", "Operation", 60)
        self._renderer_component = ""
        renderer_part = (self.metadata.get("renderer_label")
                         or self.metadata.get("renderer") or "")
        if renderer_part:
            self._renderer_component = sanitize.sanitize_filename_component(
                renderer_part, "", 50)
        self._open_error = None
        self._open_incremental_file()
        self._register_sink()
        self._log_start()

    # ------------------------------------------------------------------ #
    # Public state accessors
    # ------------------------------------------------------------------ #
    @property
    def finalized(self):
        return self._finalized

    @property
    def records(self):
        with self._lock:
            return list(self._records)

    @property
    def report_path(self):
        return self._final_path

    @property
    def file_complete(self):
        return self._file_complete

    def set_status(self, status):
        self._status_override = str(status) if status else None

    def set_summary(self, summary):
        if isinstance(summary, dict):
            with self._lock:
                self._generic_summary.update(dict(summary))

    def set_extra_summary(self, summary):
        if isinstance(summary, dict):
            with self._lock:
                self._extra_summary.update(dict(summary))

    def record_conversion_results(self, results):
        results = list(results or [])
        summary = summarize_results(results)
        rows = []
        for result in results:
            material = str(getattr(result, "material", "") or "")
            sg_failures = []
            for item in getattr(result, "sg_failures", []) or []:
                if isinstance(item, dict):
                    sg_failures.append({
                        "sg": str(item.get("sg", "") or ""),
                        "reason": str(item.get("reason", "") or ""),
                    })
                else:
                    sg_failures.append({"sg": "", "reason": str(item)})
            row = {
                "material": material,
                "new_material": getattr(result, "new_material", None),
                "created": _safe_bool(getattr(result, "created", False)),
                "converted": _safe_bool(getattr(result, "converted", False)),
                "skipped": _safe_bool(getattr(result, "skipped", False)),
                "reason": str(getattr(result, "reason", "") or ""),
                "wired": _safe_int(getattr(result, "wired", 0)),
                "total_sgs": _safe_int(getattr(result, "total_sgs", 0)),
                "issues": [str(issue) for issue in (
                    getattr(result, "issues", []) or [])],
                "sg_failures": sg_failures,
                "restored": _safe_bool(getattr(result, "restored", False)),
                "wired_before_rollback": _safe_int(
                    getattr(result, "wired_before_rollback", 0)),
                "rollback_failures": [str(item) for item in (
                    getattr(result, "rollback_failures", []) or [])],
                "unwired": _safe_bool(getattr(result, "unwired", False)),
                "partially_wired": _safe_bool(
                    getattr(result, "partially_wired", False)),
                "has_issues": _safe_bool(getattr(result, "has_issues", False)),
                "source_type": self._source_types.get(
                    material, getattr(result, "source_type", "") or ""),
            }
            rows.append(row)
        with self._lock:
            self._conversion = {"summary": dict(summary), "results": rows}

    def record_build_results(self, results):
        results = list(results or [])
        summary = summarize_build_results(results)
        rows = []
        for result in results:
            rows.append({
                "material": str(getattr(result, "material", "") or ""),
                "new_material": getattr(result, "new_material", None),
                "built": _safe_bool(getattr(result, "built", False)),
                "reason": str(getattr(result, "reason", "") or ""),
                "issues": [str(issue) for issue in (
                    getattr(result, "issues", []) or [])],
                "failures": [str(item) for item in (
                    getattr(result, "failures", []) or [])],
            })
        with self._lock:
            self._build = {"summary": dict(summary), "results": rows}

    def record_validation_summary(self, summary, checks=None):
        data = {
            "total": _safe_int((summary or {}).get("total", 0)),
            "ok": _safe_int((summary or {}).get("ok", 0)),
            "error": _safe_int((summary or {}).get("error", 0)),
            "warn": _safe_int((summary or {}).get("warn", 0)),
            "skip": _safe_int((summary or {}).get("skip", 0)),
            "info": _safe_int((summary or {}).get("info", 0)),
        }
        with self._lock:
            self._validation_summary = data
            if checks is not None:
                self._validation_checks = [dict(item) for item in checks]

    def flush(self):
        handle = self._file_handle
        if handle is None:
            return
        try:
            handle.flush()
        except Exception as exc:  # noqa: silent-fallback write failure handled on record path
            self._fail_write(handle, exc)

    # ------------------------------------------------------------------ #
    # File lifecycle
    # ------------------------------------------------------------------ #
    def _timestamp_prefix(self):
        return time.strftime("%Y-%m-%d_%H-%M-%S", time.localtime(self.started_at))

    def _base_filename(self):
        name = "%s_%s" % (self._timestamp_prefix(), self._operation_component)
        if self._renderer_component:
            name += "_" + self._renderer_component
        return name + ".md"

    def _reserve_path(self):
        os.makedirs(self.logs_dir, exist_ok=True)
        base = self._base_filename()
        stem, ext = os.path.splitext(base)
        for index in range(1, 10000):
            name = base if index == 1 else "%s_%d%s" % (stem, index, ext)
            candidate = os.path.join(self.logs_dir, name)
            try:
                handle = open(candidate, "x", encoding="utf-8", newline="\n")
            except FileExistsError:  # noqa: silent-fallback filename conflict retries suffix
                continue
            return candidate, handle
        raise OSError("could not allocate a unique report filename")

    def _open_incremental_file(self):
        try:
            path, handle = self._reserve_path()
        except Exception as exc:  # noqa: silent-fallback reported once after start log
            self._write_failed = True
            self._write_error = str(exc)
            self._open_error = exc
            return
        self._final_path = path
        self._file_handle = handle
        try:
            header = self._in_progress_header()
            handle.write(header)
            handle.flush()
        except Exception as exc:  # noqa: silent-fallback reported once after start log
            self._write_failed = True
            self._write_error = str(exc)
            self._open_error = exc
            self._close_handle()
        self._flush_time = time.monotonic()

    def _in_progress_header(self):
        meta = self.metadata
        lines = [
            "# Operation Report (in progress)",
            "",
            "- Operation: %s" % sanitize_text(meta.get("operation", "")),
            "- Scene: %s" % sanitize_text(meta.get("scene", "Untitled")),
            "- Started: %s" % time.strftime(
                "%Y-%m-%d %H:%M:%S", time.localtime(self.started_at)),
            "",
            "## Detailed Log",
            "",
            "```text",
            "",
        ]
        return "\n".join(lines) + "\n"

    def _register_sink(self):
        self.logger.add_sink(self._on_record)
        self._registered = True

    def _remove_sink(self):
        if not self._registered:
            return
        self._registered = False
        try:
            self.logger.remove_sink(self._on_record)
        except Exception as exc:  # noqa: silent-fallback detaching sink is best effort
            _stderr("could not detach report sink: %r" % (exc,))

    def _close_handle(self):
        handle = self._file_handle
        self._file_handle = None
        if handle is None:
            return
        try:
            handle.flush()
        except Exception as exc:  # noqa: silent-fallback close path reports initial error
            if not self._write_error:
                self._write_error = str(exc)
        try:
            handle.close()
        except Exception as exc:  # noqa: silent-fallback handle already unusable
            if not self._write_error:
                self._write_error = str(exc)

    def _log_start(self):
        meta = self.metadata
        message = "Operation started: %s" % (meta.get("operation") or "Operation")
        if meta.get("scope"):
            message += " (%s)" % meta.get("scope")
        try:
            self.logger.info(
                message,
                source=_SOURCE,
                event="operation_start",
                details={"operation": meta.get("operation", ""),
                         "scene": meta.get("scene", "Untitled"),
                         "scope": meta.get("scope", "")},
            )
        except Exception as exc:  # noqa: silent-fallback logger failure must not alter operation
            _stderr("could not log operation start: %r" % (exc,))
        if self._open_error is not None:
            self._warn_write_failure_once(self._open_error, "create report file")

    def _warn_write_failure_once(self, exc, phase):
        with self._lock:
            if self._failure_warned:
                return
            self._failure_warned = True
            if not self._write_error:
                self._write_error = str(exc)
        message = (
            "Operation report file could not be written (%s): %s; "
            "the in-memory report and live log remain available."
            % (phase or "write", exc)
        )
        try:
            self.logger.warn(
                message,
                source=_SOURCE,
                event="report_write_failure",
                details={"phase": phase or "", "error": str(exc)},
            )
        except Exception as warn_exc:  # noqa: silent-fallback terminal fallback below
            _stderr("could not warn about report write failure: %r" % (warn_exc,))
            _stderr(message)

    def _fail_write(self, handle, exc):
        with self._lock:
            self._write_failed = True
            self._write_error = str(exc)
            if self._file_handle is handle:
                self._file_handle = None
        if handle is not None:
            try:
                handle.close()
            except Exception as close_exc:  # noqa: silent-fallback write already failed
                _stderr("report file close failed after write error: %r" % (close_exc,))
        self._warn_write_failure_once(exc, "append live log")

    # ------------------------------------------------------------------ #
    # Record capture
    # ------------------------------------------------------------------ #
    def _on_record(self, record):
        warn_exc = None
        with self._lock:
            if self._finalized:
                return
            self._records.append(record)
            try:
                self._process_record(record)
            except Exception as exc:  # noqa: silent-fallback capture marked incomplete
                self._capture_complete = False
                if not self._capture_error:
                    self._capture_error = str(exc)
            handle = self._file_handle
            if handle is not None and not self._write_failed:
                try:
                    line = format_record_line(record)
                    handle.write(line + "\n")
                    now = time.monotonic()
                    if record.level != "DEBUG" or now - self._flush_time >= 0.25:
                        handle.flush()
                        self._flush_time = now
                except Exception as exc:  # noqa: silent-fallback handled after lock
                    warn_exc = exc
                    self._write_failed = True
                    self._write_error = str(exc)
                    self._file_handle = None
                    try:
                        handle.close()
                    except Exception as close_exc:  # noqa: silent-fallback write failed
                        _stderr("report file close failed: %r" % (close_exc,))
        if warn_exc is not None:
            self._warn_write_failure_once(warn_exc, "append live log")

    def _process_record(self, record):
        event = record.event
        details = record.details or {}
        if event == "material_start":
            material = details.get("material")
            if material:
                self._source_types[str(material)] = str(
                    details.get("source_type") or "Unknown")
        elif event == "material_skipped":
            material = details.get("material")
            if material:
                self._source_types[str(material)] = str(
                    details.get("source_type") or "Unknown")
        elif event == "diagnostic":
            self._diagnostics.append({
                "level": record.level,
                "source": record.source,
                "message": record.message,
                "details": dict(details),
                "nodes": tuple(record.nodes),
                "material": (record.context or {}).get("material")
                or details.get("material") or "",
                "context": dict(record.context or {}),
            })
        elif event == "node_create":
            prefix = str(details.get("prefix_key") or "")
            category = details.get("category") or _NODE_PREFIX_CATEGORIES.get(
                prefix, "builder_support")
            action = details.get("action") or "create"
            self._add_network_op(
                category, action, details.get("node"),
                {**details, "category": category, "action": action}, record)
        elif event == "builder_invert":
            merged = dict(details)
            merged.setdefault("category", "invert")
            merged.setdefault("action", "enable")
            self._add_network_op(
                merged.get("category"), merged.get("action"),
                details.get("node"), merged, record)
        elif event == "validation_check":
            scope = details.get("scope") or record.context.get("scope") or ""
            self._validation_checks.append({
                "level": str(details.get("level") or record.level),
                "scope": str(scope),
                "detail": str(details.get("detail") or record.message),
                "nodes": tuple(record.nodes),
            })
        elif event == "validation_summary":
            if isinstance(details, dict):
                self._validation_summary = {
                    key: _safe_int(value) for key, value in details.items()
                    if isinstance(value, (int, float)) and not isinstance(value, bool)
                }
        if details.get("category") and details.get("action"):
            if event not in ("node_create", "builder_invert", "diagnostic"):
                self._add_network_op(
                    details.get("category"), details.get("action"),
                    details.get("node"), details, record)
                secondary = details.get("secondary_action")
                if secondary:
                    secondary_details = dict(details)
                    secondary_details["action"] = secondary
                    self._add_network_op(
                        details.get("category"), secondary,
                        details.get("node"), secondary_details, record)

    def _add_network_op(self, category, action, node, details, record):
        if not category or not action:
            return
        nodes = []
        for value in details.get("nodes") or ():
            if isinstance(value, str) and value:
                nodes.append(value)
        consumers = []
        for value in details.get("consumers") or ():
            if isinstance(value, str) and value and value not in consumers:
                consumers.append(value)
        self._network_ops.append({
            "category": str(category),
            "action": str(action),
            "node": node if isinstance(node, str) else "",
            "nodes": nodes,
            "material": (details.get("material")
                         or (record.context or {}).get("material") or ""),
            "shared": bool(details.get("shared", False)),
            "impact_uncertain": bool(details.get("impact_uncertain", False)),
            "impact": str(details.get("impact") or details.get("note") or ""),
            "consumers": consumers,
            "details": dict(details),
        })

    # ------------------------------------------------------------------ #
    # Finalization
    # ------------------------------------------------------------------ #
    def _write_text_atomic(self, text):
        if not self._final_path:
            return False, "no report file path was allocated"
        directory = os.path.dirname(self._final_path) or self.logs_dir
        os.makedirs(directory, exist_ok=True)
        temp_name = ".%s.%s.tmp" % (
            os.path.basename(self._final_path), uuid.uuid4().hex)
        temp_path = os.path.join(directory, temp_name)
        self._temp_path = temp_path
        try:
            with open(temp_path, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
                handle.flush()
                try:
                    os.fsync(handle.fileno())
                except OSError as exc:  # noqa: silent-fallback fsync may be unsupported
                    del exc
            os.replace(temp_path, self._final_path)
            self._temp_path = None
            return True, ""
        except Exception as exc:  # noqa: silent-fallback reported to caller
            if self._temp_path:
                try:
                    if os.path.exists(self._temp_path):
                        os.unlink(self._temp_path)
                except OSError as unlink_exc:  # noqa: silent-fallback cleanup best effort
                    _stderr("could not remove report temp file: %r" % (unlink_exc,))
                self._temp_path = None
            return False, str(exc)

    def _compute_status(self):
        if self._status_override:
            return self._status_override
        if self._finish_error:
            return "Failed"
        if self._conversion is not None:
            summary = self._conversion["summary"]
            total = len(self._conversion["results"])
            if total == 0:
                return "No materials processed"
            converted = summary["converted"]
            failed = summary["failed"]
            if failed and not converted:
                return "Failed"
            if failed:
                return "Completed with failures"
            if summary["with_issues"]:
                return "Completed with issues"
            if converted:
                return "Success"
            if summary["skipped"]:
                return "Completed (all skipped)"
            return "Success"
        if self._build is not None:
            summary = self._build["summary"]
            if summary["failed"] and not summary["built"]:
                return "Failed"
            if summary["failed"]:
                return "Completed with failures"
            if summary["with_issues"]:
                return "Completed with issues"
            if summary["built"]:
                return "Success"
            return "No materials processed"
        if self._validation_summary is not None:
            summary = self._validation_summary
            if summary.get("error", 0):
                return "Completed with errors"
            if summary.get("warn", 0):
                return "Completed with warnings"
            return "Success"
        has_error = any(record.level == "ERROR" for record in self._records)
        has_warn = any(record.level == "WARN" for record in self._records)
        if has_error:
            return "Completed with errors"
        if has_warn:
            return "Completed with issues"
        return "Success"

    def finish(self, error=None, status=None):
        with self._lock:
            if self._finalized:
                return self.snapshot
            if self._depth > 1:
                self._depth -= 1
                return self.snapshot
            if self._finalizing:
                return self.snapshot
            self._finalizing = True
        try:
            return self._finish_outer(error=error, status=status)
        except Exception as exc:  # noqa: silent-fallback finish must never mask operation
            _stderr("operation report finalization failed: %r" % (exc,))
            with self._lock:
                try:
                    self._close_handle()
                except Exception as close_exc:  # noqa: silent-fallback close best effort
                    _stderr("report handle close failed: %r" % (close_exc,))
                self._finalized = True
                self._finalizing = False
                self._depth = 0
                self._remove_sink()
                if self.snapshot is None:
                    self.snapshot = self._fallback_snapshot(str(exc))
                with _sessions_lock:
                    if _active_sessions.get(id(self.logger)) is self:
                        _active_sessions.pop(id(self.logger), None)
                return self.snapshot

    def _finish_outer(self, error=None, status=None):
        if error is not None:
            error_type = type(error).__name__
            error_message = str(error)
            self._finish_error = {
                "type": error_type,
                "message": error_message,
            }
            try:
                self.logger.error(
                    "Operation failed: %s: %s" % (error_type, error_message),
                    source=_SOURCE,
                    event="operation_error",
                    details={"error_type": error_type,
                             "message": error_message},
                )
            except Exception as exc:  # noqa: silent-fallback logger failure handled below
                _stderr("could not log operation error: %r" % (exc,))
            self._fail_cc_rollback_if_any(error_message)
        if status:
            self._status_override = str(status)
        self._duration = max(0.0, time.perf_counter() - self.started_perf)
        self._status = self._compute_status()
        try:
            self.logger.info(
                "Operation finished: %s in %.3f s" % (self._status, self._duration),
                source=_SOURCE,
                event="operation_end",
                details={"status": self._status,
                         "duration_seconds": round(self._duration, 4),
                         "records": len(self._records)},
            )
        except Exception as exc:  # noqa: silent-fallback logger failure handled below
            _stderr("could not log operation finish: %r" % (exc,))

        with self._lock:
            self._close_handle()
        body, full_text = self._render_reports(file_complete=True)
        final_error = ""
        if full_text is not None:
            if not self._final_path:
                try:
                    path, handle = self._reserve_path()
                    handle.close()
                    self._final_path = path
                except Exception as exc:  # noqa: silent-fallback reported once below
                    final_error = str(exc)
            if not final_error and self._final_path:
                ok, final_error = self._write_text_atomic(full_text)
                self._file_complete = ok
            elif not final_error:
                final_error = "no report file path was allocated"
        else:
            final_error = self._capture_error or "log capture incomplete"
        if final_error and not self._file_complete:
            if not self._write_error:
                self._write_error = final_error
            if not self._failure_warned:
                self._warn_write_failure_once(final_error, "finalize report file")
            body, full_text = self._render_reports(file_complete=False)
        full_available = full_text is not None and self._capture_complete
        with self._lock:
            self._remove_sink()
            meta = self._snapshot_metadata()
            snapshot = ReportSnapshot(
                operation=meta.get("operation", ""),
                operation_label=meta.get("operation_label")
                or meta.get("operation", ""),
                renderer=meta.get("renderer", ""),
                scene=meta.get("scene", "Untitled"),
                status=self._status,
                started_at=self.started_at,
                duration=self._duration,
                body=body,
                full_text=full_text if full_available else None,
                report_path=self._final_path,
                logs_dir=self.logs_dir,
                file_complete=bool(self._file_complete),
                full_available=full_available,
                write_error=self._write_error,
                record_count=len(self._records),
            )
            self.snapshot = snapshot
            self._finalized = True
            self._finalizing = False
            self._depth = 0
            with _sessions_lock:
                if _active_sessions.get(id(self.logger)) is self:
                    _active_sessions.pop(id(self.logger), None)
        return snapshot

    def _fail_cc_rollback_if_any(self, message):
        text = message.lower()
        if "rollback" not in text and "cc edge" not in text:
            return
        # Structured CC rollback events already carry the details; no action
        # beyond preserving the original exception is required here.

    def _snapshot_metadata(self):
        meta = dict(self.metadata)
        meta["report_filename"] = os.path.basename(self._final_path) \
            if self._final_path else ""
        return meta

    def _build_report_data(self, file_complete=False, duration=0.0):
        kind = "generic"
        if self._conversion is not None:
            kind = "conversion"
        elif self._build is not None:
            kind = "build"
        elif self._validation_summary is not None or self._validation_checks:
            kind = "validation"
        meta = self._snapshot_metadata()
        validation = None
        if kind == "validation":
            validation = {
                "summary": self._validation_summary or {
                    "total": 0, "ok": 0, "error": 0, "warn": 0,
                    "skip": 0, "info": 0,
                },
                "checks": list(self._validation_checks),
            }
        return {
            "metadata": meta,
            "started_at": self.started_at,
            "duration": duration,
            "status": getattr(self, "_status", self._compute_status()),
            "kind": kind,
            "conversion": self._conversion,
            "build": self._build,
            "validation": validation,
            "generic_summary": dict(self._generic_summary),
            "extra_summary": dict(self._extra_summary),
            "diagnostics": list(self._diagnostics),
            "network_ops": list(self._network_ops),
            "records": list(self._records),
            "finish_error": self._finish_error,
            "file_complete": bool(file_complete),
        }

    def _render_reports(self, file_complete=False):
        duration = getattr(self, "_duration", 0.0)
        try:
            data = self._build_report_data(
                file_complete=bool(file_complete), duration=duration)
            body = build_report_body(data)
        except Exception as exc:  # noqa: silent-fallback fallback body below
            self._capture_complete = False
            if not self._capture_error:
                self._capture_error = str(exc)
            body = self._fallback_body(exc)
        full_text = None
        if self._capture_complete:
            try:
                full_text = build_full_report(body, list(self._records))
            except Exception as exc:  # noqa: silent-fallback detailed log unavailable
                self._capture_complete = False
                if not self._capture_error:
                    self._capture_error = str(exc)
        return body, full_text

    def _fallback_body(self, exc):
        return (
            "# Operation Report\n\n"
            "## Overview\n\n"
            "- **Result:** %s\n"
            "- **Operation:** %s\n"
            "- **Scene:** %s\n"
            "- **Duration:** %.3f s\n\n"
            "## Diagnostics\n\n"
            "- Report rendering failed: %s\n"
            % (sanitize_text(self._compute_status()),
               sanitize_text(self.metadata.get("operation", "")),
               sanitize_text(self.metadata.get("scene", "Untitled")),
               getattr(self, "_duration", 0.0),
               sanitize_text(exc))
        )

    def _fallback_snapshot(self, error_text):
        body = self._fallback_body(error_text)
        return ReportSnapshot(
            operation=self.metadata.get("operation", ""),
            operation_label=self.metadata.get("operation_label")
            or self.metadata.get("operation", ""),
            renderer=self.metadata.get("renderer", ""),
            scene=self.metadata.get("scene", "Untitled"),
            status="Failed",
            started_at=self.started_at,
            duration=max(0.0, time.perf_counter() - self.started_perf),
            body=body,
            full_text=None,
            report_path=self._final_path,
            logs_dir=self.logs_dir,
            file_complete=False,
            full_available=False,
            write_error=error_text,
            record_count=len(self._records),
        )

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.finish(error=exc)
        return False


def start_operation(logger=None, *, operation, renderer="", renderer_label="",
                    target="", target_display="", scope="", scene="",
                    maya_version="", logs_root=None, timestamp=None,
                    extra_metadata=None):
    """Begin (or join a nested) operation report session for *logger*."""
    log = logger or get_logger()
    with _sessions_lock:
        session = _active_sessions.get(id(log))
        if session is not None and not session.finalized:
            session._depth += 1
            return session
    scene_display, scene_stem = sanitize.split_scene_identity(scene)
    operation_text = str(operation or "Operation").strip() or "Operation"
    metadata = {
        "operation": operation_text,
        "operation_label": operation_text,
        "renderer": str(renderer or ""),
        "renderer_label": str(renderer_label or ""),
        "target": str(target or ""),
        "target_display": str(target_display or ""),
        "scope": str(scope or ""),
        "scene": scene_display,
        "scene_stem": scene_stem,
        "maya_version": str(maya_version or ""),
    }
    if extra_metadata:
        metadata.update({str(k): v for k, v in extra_metadata.items()})
    session = OperationSession(
        log, metadata, logs_root=logs_root, timestamp=timestamp)
    with _sessions_lock:
        _active_sessions[id(log)] = session
    return session
