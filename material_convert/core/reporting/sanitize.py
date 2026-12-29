"""Privacy sanitizing and path helpers for operation reports."""
import getpass
import os
import platform
import re
import socket

_WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
    "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
}
_INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

_WIN_DRIVE_PATH = re.compile(r'(?i)(?<![A-Za-z0-9_])[A-Za-z]:[\\/][^\s"\'<>|]*')
_UNC_PATH = re.compile(r'\\\\[^\s"\'<>|]+')
_FILE_URI = re.compile(r'(?i)file:/{2,}[^\s"\'<>|]*')
_POSIX_PATH = re.compile(
    r'(?<![A-Za-z0-9._%:/\\-])/(?:[^\s"\'<>|:()\[\]{}]+/)+[^\s"\'<>|:()\[\]{}]*'
)
_TRAILING_PUNCTUATION = ".,;:)]}"


def project_root():
    return os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__)))))


def default_logs_root():
    return os.path.join(project_root(), "logs")


def sanitize_filename_component(name, fallback="Untitled", max_length=120):
    """Make one safe Windows/POSIX filename component without path separators."""
    text = "" if name is None else str(name)
    text = _INVALID_FILENAME_CHARS.sub("_", text)
    text = text.strip(" .")
    if not text:
        text = fallback
    stem = text.split(".", 1)[0].upper()
    if stem in _WINDOWS_RESERVED:
        text = "_" + text
    if len(text) > max_length:
        text = text[:max_length].rstrip(" .")
    if not text:
        text = fallback
    return text


def split_scene_identity(scene_value):
    """Return ``(display_name, scene_stem)`` without directory components."""
    raw = "" if scene_value is None else str(scene_value).strip()
    if not raw:
        return "Untitled", "Untitled"
    normalized = raw.replace("\\", "/").rstrip("/")
    base = normalized.split("/")[-1] if normalized else ""
    if not base:
        return "Untitled", "Untitled"
    stem = os.path.splitext(base)[0] or base
    display = sanitize_filename_component(base, "Untitled")
    safe_stem = sanitize_filename_component(stem, "Untitled")
    return display, safe_stem


def scene_log_directory(scene_value, logs_root=None):
    root = logs_root if logs_root is not None else default_logs_root()
    _display, stem = split_scene_identity(scene_value)
    return os.path.join(root, stem)


def _replace_path(match):
    token = match.group(0)
    suffix = ""
    while token and token[-1] in _TRAILING_PUNCTUATION:
        suffix = token[-1] + suffix
        token = token[:-1]
    slash = token.replace("\\", "/").rstrip("/")
    basename = slash.split("/")[-1] if slash else ""
    replacement = ".../" + basename if basename else "..."
    return replacement + suffix


def _user_tokens():
    tokens = []
    for value in (
        os.environ.get("USERNAME"),
        os.environ.get("USER"),
    ):
        if isinstance(value, str) and len(value.strip()) >= 2:
            tokens.append(value.strip())
    try:
        name = getpass.getuser()
    except Exception as exc:  # noqa: silent-fallback user lookup is best effort
        del exc
        name = ""
    if isinstance(name, str) and len(name.strip()) >= 2:
        tokens.append(name.strip())
    return list(dict.fromkeys(tokens))


def _host_tokens():
    values = []
    try:
        host = socket.gethostname()
    except Exception as exc:  # noqa: silent-fallback host lookup is best effort
        del exc
        host = ""
    if isinstance(host, str):
        for item in (host, host.split(".", 1)[0]):
            if len(item.strip()) >= 3:
                values.append(item.strip())
    try:
        node = platform.node()
    except Exception as exc:  # noqa: silent-fallback node lookup is best effort
        del exc
        node = ""
    if isinstance(node, str):
        for item in (node, node.split(".", 1)[0]):
            if len(item.strip()) >= 3:
                values.append(item.strip())
    return list(dict.fromkeys(values))


def _home_paths():
    values = []
    for key in ("USERPROFILE", "HOME"):
        value = os.environ.get(key)
        if isinstance(value, str) and len(value.strip()) >= 4:
            values.append(value.strip())
    try:
        home = os.path.expanduser("~")
    except Exception as exc:  # noqa: silent-fallback home lookup is best effort
        del exc
        home = ""
    if isinstance(home, str) and len(home.strip()) >= 4:
        values.append(home.strip())
    return list(dict.fromkeys(values))


def sanitize_text(value):
    """Redact absolute paths, local usernames and machine names from text."""
    if value is None:
        return ""
    text = str(value)
    if not text:
        return text

    for home in sorted(_home_paths(), key=len, reverse=True):
        variants = {home, home.replace("\\", "/")}
        for variant in variants:
            if variant and variant in text:
                text = text.replace(variant, "...")
            upper = variant.upper()
            if upper and upper in text.upper():
                # Case-insensitive literal replacement without regex escaping.
                pattern = re.compile(re.escape(variant), re.IGNORECASE)
                text = pattern.sub("...", text)

    text = _FILE_URI.sub(lambda m: _replace_path(m), text)
    text = _WIN_DRIVE_PATH.sub(lambda m: _replace_path(m), text)
    text = _UNC_PATH.sub(lambda m: _replace_path(m), text)
    text = _POSIX_PATH.sub(lambda m: _replace_path(m), text)

    users = _user_tokens()
    if users:
        users.sort(key=len, reverse=True)
        user_re = re.compile(
            r"(?<![A-Za-z0-9_])(?:" + "|".join(re.escape(t) for t in users)
            + r")(?![A-Za-z0-9_])",
            re.IGNORECASE,
        )
        text = user_re.sub("<user>", text)
    hosts = _host_tokens()
    if hosts:
        hosts.sort(key=len, reverse=True)
        host_re = re.compile(
            r"(?<![A-Za-z0-9_])(?:" + "|".join(re.escape(t) for t in hosts)
            + r")(?![A-Za-z0-9_])",
            re.IGNORECASE,
        )
        text = host_re.sub("<host>", text)
    return text
