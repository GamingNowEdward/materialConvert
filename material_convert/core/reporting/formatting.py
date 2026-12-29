"""Shared Markdown and raw-log formatting for operation reports."""
import re
import time

from .sanitize import sanitize_text


def format_timestamp(ts):
    local = time.localtime(ts)
    return time.strftime("%Y-%m-%d %H:%M:%S", local) + ".%03d" % (
        int((ts % 1) * 1000))


def format_record_line(record, sanitize=True):
    ts = format_timestamp(record.ts)
    context = " ".join(
        "%s=%s" % (key, value) for key, value in record.context.items())
    parts = [ts, "[%s]" % record.level, str(record.source)]
    if context:
        parts.append(context)
    parts.append(str(record.message))
    line = " ".join(parts)
    if record.nodes:
        line += " | Nodes: " + ", ".join(str(node) for node in record.nodes)
    if sanitize:
        line = sanitize_text(line)
    return line


def render_raw_log(records):
    return "\n".join(format_record_line(record) for record in records)


def escape_inline(value):
    text = sanitize_text("" if value is None else str(value))
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\n", "<br>")
    text = text.replace("|", "\\|")
    return text


def escape_cell(value):
    return escape_inline(value)


def code_span(value):
    text = sanitize_text("" if value is None else str(value))
    text = text.replace("\r\n", " ").replace("\r", " ").replace("\n", " ")
    text = text.replace("|", "\\|")
    runs = re.findall(r"`+", text)
    fence = "`" * (max((len(run) for run in runs), default=0) + 1)
    if text.startswith("`") or text.endswith("`") or text.startswith(" ") \
            or text.endswith(" "):
        text = " " + text + " "
    return fence + text + fence


def code_cell(value):
    return code_span(value)


def table(headers, rows):
    lines = [
        "| " + " | ".join(str(header) for header in headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        lines.append("| " + " | ".join(str(cell) for cell in row) + " |")
    return "\n".join(lines)


def fenced_block(text, language="text"):
    text = "" if text is None else str(text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    runs = re.findall(r"`+", text)
    fence = "`" * max(3, max((len(run) for run in runs), default=0) + 1)
    body = text if not text or text.endswith("\n") else text + "\n"
    return "%s%s\n%s%s\n" % (fence, language, body, fence)


def one_line(value):
    text = sanitize_text("" if value is None else str(value))
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return text.replace("\n", "<br>")


def value_repr(value):
    if value is None:
        return "—"
    text = repr(value)
    return sanitize_text(text)
