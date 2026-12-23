#!/usr/bin/env python3
"""Validate, build and document the standalone materialConvert release package.

The release ZIP uses a strict whitelist and contains one top-level folder,
``materialConvert/``.  This script uses only the Python standard library and does
not import Maya, Qt, or development-only delivery tools.
"""
from __future__ import annotations

import argparse
import getpass
import hashlib
import io
import json
import os
import re
import socket
import stat
import struct
import sys
import tempfile
import unicodedata
import zipfile
import zlib
from pathlib import Path, PurePosixPath
from urllib.parse import unquote

REPO_ROOT = Path(__file__).resolve().parents[1]
RELEASE_NAME = "materialConvert"
FIXED_ZIP_DATE_TIME = (2000, 1, 1, 0, 0, 0)
FIXED_ZIP_FILE_MODE = 0o100644
VERSION_RE = re.compile(r"^v[0-9]+\.[0-9]+\.[0-9]+$")
SEMVER_TAG_RE = VERSION_RE

ROOT_FILES = ("install.py", "main.py", "VERSION", "README.md", "LICENSE")
CACHE_DIR_NAMES = {
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".cache",
    ".git",
}
CACHE_FILE_RE = re.compile(r"(?i)\.(?:pyc|pyo|pyd|class|o)$")
ICON_FILES = (
    "icons/materialConvert.svg",
    "icons/materialConvert-32.png",
    "icons/materialConvert-48.png",
)
REQUIRED_MEMBERS = tuple(
    sorted(
        set(ROOT_FILES)
        | set(ICON_FILES)
        | {
            "LICENSE",
            "material_convert/__init__.py",
            "material_convert/ui/main_window.py",
            "material_convert/ui/styles.py",
            "config/renderers.json",
            "config/material/common.json",
            "docs/README_zh.md",
            "docs/INSTALL.md",
            "docs/INSTALL_zh.md",
            "docs/CHANGELOG.md",
            "docs/CHANGELOG_zh.md",
        }
    )
)
DOC_MD_RE = re.compile(r"^docs/(?:[A-Za-z0-9._-]+/)*[A-Za-z0-9._-]+\.md$")
DOC_IMAGE_RE = re.compile(r"^docs/(?:[A-Za-z0-9._-]+/)*images/[A-Za-z0-9._-]+\.(?:png|webp)$")
LICENSE_NAME_RE = re.compile(r"(?i)(?:^|[._-])licen[cs]e(?:[._-]|$)|\.licx?$|^lic\.dat$")
CREDENTIAL_NAME_RE = re.compile(
    r"(?i)^(?:maya\.env|\.env(?:\..*)?|.*\.env|\.netrc|_netrc|\.npmrc|\.pypirc|"
    r"\.git-credentials|\.htpasswd|id_rsa.*|id_dsa.*|id_ecdsa.*|id_ed25519.*|"
    r".*\.pem|.*\.key|.*\.p12|.*\.pfx|.*\.jks|.*\.keystore|.*\.kdbx|"
    r".*\.token|.*\.secret|.*credential.*|.*secret.*)$"
)
RECURSIVE_ARCHIVE_RE = re.compile(
    r"(?i)\.(?:zipx?|7z|rar|tar|tgz|tbz2?|txz|gz|bz2|xz|zst|zstd|cab|iso|jar|whl|egg)$"
)
_WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
    "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
}
KNOWN_PNG_CHUNKS = {
    b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"gAMA", b"cHRM", b"sRGB",
    b"iCCP", b"bKGD", b"pHYs", b"sBIT", b"hIST", b"sPLT", b"tIME", b"tEXt",
    b"zTXt", b"iTXt", b"eXIf",
}
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

SENSITIVE_RULES = [
    ("absolute_windows_path", re.compile(r"(?<![A-Za-z0-9_])[A-Za-z]:[\\/]"), "Windows drive absolute path"),
    (
        "unc_path",
        re.compile(r"(?<![A-Za-z0-9_.\\/-])\\{2,8}[A-Za-z0-9._$-]{2,}(?:\\{1,8}[A-Za-z0-9._$-]{1,})+"),
        "UNC path",
    ),
    (
        "unc_path",
        re.compile(r"(?<![A-Za-z0-9_:./\\-])/{2,4}[A-Za-z0-9._$-]{2,}(?:/{1,4}[A-Za-z0-9._$-]{1,})+"),
        "UNC-style path",
    ),
    ("file_uri", re.compile(r"(?i)\bfile:/{2,}[A-Za-z0-9._-]"), "file URI"),
    ("user_directory_reference", re.compile(r"(?i)(?<![A-Za-z0-9])(?:[A-Za-z]:[\\/]{1,4})?Users[\\/]{1,8}[A-Za-z0-9._-]+"), "user directory path"),
    ("user_directory_reference", re.compile(r"(?i)(?<![A-Za-z0-9._-])/(?:home|Users)/[A-Za-z0-9._-]+"), "POSIX user directory path"),
    ("user_directory_reference", re.compile(r"(?i)Documents and Settings[\\/]"), "legacy user directory path"),
    ("user_directory_reference", re.compile(r"(?i)%(?:USERPROFILE|APPDATA|LOCALAPPDATA)%|\$env:(?:USERPROFILE|APPDATA|LOCALAPPDATA)\b"), "user profile environment reference"),
    ("user_directory_reference", re.compile(r"(?i)(?:^|[^A-Za-z0-9_])\$HOME[\\/]|(?:^|[^A-Za-z0-9_])~/[A-Za-z0-9._-]"), "home directory reference"),
    ("temporary_reference", re.compile(r"(?i)%(?:TEMP|TMP)%|\$env:(?:TEMP|TMP)\b|\$\{?(?:TEMP|TMP|TMPDIR)\}?\b|\$TMPDIR\b"), "temporary-directory environment reference"),
    ("temporary_reference", re.compile(r"(?i)AppData[\\/](?:Local[\\/])?Temp(?![A-Za-z0-9_])|(?<![A-Za-z0-9._:/\\-])/(?:tmp|temp)/[A-Za-z0-9._-]+"), "concrete temporary path"),
    ("posix_absolute_path", re.compile(r"(?<![A-Za-z0-9._%:/\\>})\]-])/(?:[A-Za-z0-9._-]+/){1,}[A-Za-z0-9._-]+"), "POSIX-style absolute path"),
    ("private_key_material", re.compile(r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----|PuTTY-User-Key-File-\d+:"), "private key header"),
    (
        "credential_material",
        re.compile(
            r"AKIA[0-9A-Z]{16}|ASIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{20,}|"
            r"github_pat_[A-Za-z0-9_]{20,}|xox[baprs]-[A-Za-z0-9-]{10,}|"
            r"AIza[0-9A-Za-z_-]{35}|(?i:sk-(?:ant-)?[A-Za-z0-9_-]{20,})|"
            r"(?i:Bearer\s+[A-Za-z0-9._~+/-]{20,}=*)|"
            r"(?i:[a-z][a-z0-9+.-]*://[^/\s:@]+:[^/\s@]+@[^/\s]+)"
        ),
        "credential material",
    ),
    (
        "credential_material",
        re.compile(
            r"(?i)(?:api[_-]?key|secret|password|passwd|access[_-]?token|"
            r"auth[_-]?token|client[_-]?secret|private[_-]?key)\s*[:=]\s*"
            r"[\"'][^\"'\s]{8,}[\"']"
        ),
        "hard-coded secret assignment",
    ),
]
HIGH_CONFIDENCE_ONLY = {"private_key_material", "credential_material"}

_FENCE_RE = re.compile(r"^\s*(```+|~~~+)")
_INLINE_CODE_RE = re.compile(r"`+[^`]*`+")
_INLINE_LINK_RE = re.compile(
    r"(!?)\[([^\]]*)\]\(\s*(<[^>]*>|[^)\s]+)(?:\s+[\"'][^)\n]*[\"'])?\s*\)"
)
_REF_DEF_RE = re.compile(r"^\s*\[([^\]]+)\]:\s*(\S+)")
_HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
_HTML_ANCHOR_RE = re.compile(r"<a\b[^>]*\b(?:id|name)\s*=\s*[\"']([^\"']+)[\"']", re.I)


class ReleaseError(Exception):
    """Fail-closed release validation or build error."""


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def path_is_symlink_or_reparse(path: Path) -> bool:
    try:
        info = os.lstat(path)
    except OSError:
        return True
    if stat.S_ISLNK(info.st_mode):
        return True
    attributes = getattr(info, "st_file_attributes", 0)
    flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    return bool(flag and attributes & flag)


def validate_member_path(path: str) -> list:
    errors = []
    if not isinstance(path, str) or not path:
        return ["empty member path"]
    if len(path) > 240:
        errors.append("member path is too long")
    if path.startswith("/") or path.startswith("\\"):
        errors.append("absolute or rooted member path")
    if "\\" in path:
        errors.append("backslash in member path")
    if ":" in path:
        errors.append("colon in member path")
    if "\x00" in path or any(ord(ch) < 32 or ord(ch) == 127 for ch in path):
        errors.append("control character in member path")
    if path.endswith("/") or path.endswith(".") or path.endswith(" "):
        errors.append("invalid trailing character in member path")
    for part in path.split("/"):
        if not part:
            errors.append("empty path segment")
        elif part in (".", ".."):
            errors.append("relative traversal segment")
        if part.endswith(".") or part.endswith(" "):
            errors.append("segment ends with dot or space")
        if part.split(".")[0].upper() in _WINDOWS_RESERVED:
            errors.append("Windows reserved device name")
        if any(ch in part for ch in '<>"|?*'):
            errors.append("Windows-invalid character in member path")
    return errors


def _local_markers(repo_root: Path) -> list:
    candidates = []
    try:
        resolved = str(repo_root.resolve())
        if len(resolved) >= 4:
            candidates.append(resolved)
    except OSError:
        pass
    try:
        candidates.append(str(Path.home()))
    except RuntimeError:
        pass
    for env_name in ("USERNAME", "USER"):
        value = os.environ.get(env_name, "")
        if value:
            candidates.append(value)
    try:
        candidates.append(getpass.getuser())
    except Exception:
        pass
    try:
        candidates.append(socket.gethostname())
    except Exception:
        pass
    generic = {
        "user", "users", "admin", "administrator", "root", "home", "runner",
        "test", "tester", "build", "builduser", "host", "localhost",
        "windows", "pc", "client", "machine",
    }
    result = []
    seen = set()
    for value in candidates:
        cleaned = value.strip().strip("\\/")
        if len(cleaned) < 4 or cleaned.casefold() in generic:
            continue
        if cleaned.casefold() not in seen:
            seen.add(cleaned.casefold())
            result.append(cleaned)
    return result


def _line_col(text: str, position: int):
    line = text.count("\n", 0, position) + 1
    last = text.rfind("\n", 0, position)
    col = position + 1 if last < 0 else position - last
    return line, col


def scan_sensitive_text(text: str, local_markers, high_confidence_only=False) -> list:
    findings = []
    seen = set()
    for code, regex, message in SENSITIVE_RULES:
        if high_confidence_only and code not in HIGH_CONFIDENCE_ONLY:
            continue
        for match in regex.finditer(text):
            line, col = _line_col(text, match.start())
            detail = "<redacted>" if code in ("credential_material", "private_key_material") else match.group(0)[:120]
            key = (code, line, col, detail)
            if key in seen:
                continue
            seen.add(key)
            findings.append({"code": code, "line": line, "column": col, "message": message, "match": detail})
    for marker in local_markers or ():
        if not marker:
            continue
        pattern = re.compile(r"(?<![A-Za-z0-9])" + re.escape(marker) + r"(?![A-Za-z0-9])", re.IGNORECASE)
        for match in pattern.finditer(text):
            line, col = _line_col(text, match.start())
            detail = "<redacted-local-marker>"
            key = ("local_machine_marker", line, col, detail)
            if key in seen:
                continue
            seen.add(key)
            findings.append({
                "code": "local_machine_marker",
                "line": line,
                "column": col,
                "message": "literal from the build machine identity or repository path",
                "match": detail,
            })
    findings.sort(key=lambda item: (item["line"], item["column"], item["code"]))
    return findings


def parse_webp(data: bytes):
    if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise ReleaseError("missing WebP RIFF header")
    declared = struct.unpack("<I", data[4:8])[0]
    if declared + 8 != len(data):
        raise ReleaseError("WebP RIFF length mismatch")
    position = 12
    chunks = []
    has_image = False
    has_extended_header = False
    while position < len(data):
        if position + 8 > len(data):
            raise ReleaseError("truncated WebP chunk header")
        fourcc = data[position : position + 4]
        if not all(65 <= byte <= 90 or 97 <= byte <= 122 or 48 <= byte <= 57 or byte == 32 for byte in fourcc):
            raise ReleaseError("invalid WebP chunk type bytes")
        length = struct.unpack("<I", data[position + 4 : position + 8])[0]
        payload_end = position + 8 + length
        if payload_end > len(data):
            raise ReleaseError("truncated WebP chunk payload")
        if fourcc == b"VP8X":
            if has_extended_header or chunks:
                raise ReleaseError("invalid WebP VP8X chunk placement")
            if length < 10:
                raise ReleaseError("short WebP VP8X chunk")
            has_extended_header = True
            flags = data[position + 8]
            if flags & 0x0C:
                raise ReleaseError("WebP EXIF/XMP metadata chunk is not allowed")
        elif fourcc in (b"VP8 ", b"VP8L"):
            has_image = True
        elif fourcc in (b"EXIF", b"XMP "):
            raise ReleaseError("WebP metadata chunk is not allowed")
        elif fourcc not in (b"ALPH", b"ANIM", b"ANMF", b"ICCP"):
            raise ReleaseError("unexpected WebP chunk type %s" % fourcc.decode("latin1"))
        chunks.append(fourcc.decode("latin1").strip())
        position = payload_end + (length & 1)
        if position > len(data):
            raise ReleaseError("truncated WebP chunk padding")
    if not has_image:
        raise ReleaseError("WebP has no VP8/VP8L image chunk")
    return {"chunks": chunks}


def parse_png(data: bytes):
    if len(data) < 8 or data[:8] != PNG_SIGNATURE:
        raise ReleaseError("missing PNG signature")
    position = 8
    seen_ihdr = False
    seen_iend = False
    idat_count = 0
    metadata_texts = []
    width = height = 0
    while position < len(data):
        if position + 12 > len(data):
            raise ReleaseError("truncated PNG chunk header")
        length = struct.unpack(">I", data[position : position + 4])[0]
        chunk_type = data[position + 4 : position + 8]
        end = position + 12 + length
        if end > len(data):
            raise ReleaseError("truncated PNG chunk payload")
        payload = data[position + 8 : position + 8 + length]
        stored_crc = struct.unpack(">I", data[position + 8 + length : end])[0]
        actual_crc = zlib.crc32(chunk_type + payload) & 0xFFFFFFFF
        if stored_crc != actual_crc:
            raise ReleaseError("PNG CRC mismatch in chunk %r" % (chunk_type,))
        if not all(65 <= byte <= 90 or 97 <= byte <= 122 for byte in chunk_type):
            raise ReleaseError("invalid PNG chunk type bytes")
        if chunk_type not in KNOWN_PNG_CHUNKS:
            raise ReleaseError("unexpected PNG chunk type %s" % chunk_type.decode("latin1"))
        if chunk_type == b"IHDR":
            if seen_ihdr or length != 13:
                raise ReleaseError("invalid PNG IHDR chunk")
            seen_ihdr = True
            width, height = struct.unpack(">II", payload[:8])
            if width == 0 or height == 0:
                raise ReleaseError("zero PNG dimensions")
        elif chunk_type == b"IDAT":
            idat_count += 1
        elif chunk_type == b"IEND":
            if length != 0 or seen_iend:
                raise ReleaseError("invalid PNG IEND chunk")
            seen_iend = True
        elif chunk_type == b"tEXt":
            if b"\x00" in payload:
                keyword, text = payload.split(b"\x00", 1)
                metadata_texts.append(("tEXt", keyword.decode("latin-1", errors="ignore")))
                metadata_texts.append(("tEXt", text.decode("latin-1", errors="ignore")))
        elif chunk_type == b"zTXt":
            if b"\x00" in payload:
                keyword, rest = payload.split(b"\x00", 1)
                if len(rest) >= 1 and rest[0] == 0:
                    try:
                        decompressed = zlib.decompress(rest[1:])
                    except zlib.error as exc:
                        raise ReleaseError("invalid PNG zTXt payload: %s" % exc)
                    metadata_texts.append(("zTXt", keyword.decode("latin-1", errors="ignore")))
                    metadata_texts.append(("zTXt", decompressed.decode("latin-1", errors="ignore")))
        elif chunk_type == b"iTXt":
            if b"\x00" in payload:
                keyword, rest = payload.split(b"\x00", 1)
                if len(rest) >= 2:
                    comp_flag, comp_method = rest[0], rest[1]
                    parts = rest[2:].split(b"\x00", 2)
                    if len(parts) == 3:
                        language, translated, raw_text = parts
                        if comp_flag == 1:
                            if comp_method != 0:
                                raise ReleaseError("unsupported PNG iTXt compression")
                            try:
                                raw_text = zlib.decompress(raw_text)
                            except zlib.error as exc:
                                raise ReleaseError("invalid PNG iTXt payload: %s" % exc)
                        elif comp_flag != 0:
                            raise ReleaseError("invalid PNG iTXt compression flag")
                        metadata_texts.append(("iTXt", keyword.decode("latin-1", errors="ignore")))
                        metadata_texts.append(("iTXt", language.decode("latin-1", errors="ignore")))
                        metadata_texts.append(("iTXt", translated.decode("utf-8", errors="ignore")))
                        metadata_texts.append(("iTXt", raw_text.decode("utf-8", errors="ignore")))
        position = end
        if seen_iend:
            if position != len(data):
                raise ReleaseError("trailing data after PNG IEND")
            break
    if not seen_ihdr or not seen_iend or idat_count == 0:
        raise ReleaseError("PNG is missing IHDR, IDAT or IEND")
    return {"width": width, "height": height, "metadata_texts": metadata_texts}


def strip_markdown_fences(text: str) -> str:
    lines = text.splitlines()
    output = []
    in_fence = False
    fence_token = ""
    for line in lines:
        match = _FENCE_RE.match(line)
        if match:
            token = match.group(1)[0] * 3
            if not in_fence:
                in_fence = True
                fence_token = token
                output.append("")
                continue
            if line.strip().startswith(fence_token):
                in_fence = False
                fence_token = ""
                output.append("")
                continue
        output.append("") if in_fence else output.append(line)
    return "\n".join(output)


def strip_markdown_code(text: str) -> str:
    lines = []
    for line in strip_markdown_fences(text).splitlines():
        lines.append(_INLINE_CODE_RE.sub("", line))
    return "\n".join(lines)


def extract_markdown_links(text: str) -> list:
    cleaned = strip_markdown_code(text)
    links = []
    for line_no, line in enumerate(cleaned.splitlines(), 1):
        for match in _INLINE_LINK_RE.finditer(line):
            target = match.group(3)
            if target.startswith("<") and target.endswith(">"):
                target = target[1:-1]
            links.append({"target": target, "line": line_no, "is_image": bool(match.group(1))})
        ref = _REF_DEF_RE.match(line)
        if ref:
            links.append({"target": ref.group(2), "line": line_no, "is_image": False})
    return links


def _heading_text(raw: str) -> str:
    text = raw.strip()
    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = text.replace("`", "")
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"[*_~]", "", text)
    return text.strip()


def github_heading_slug(raw: str) -> str:
    text = _heading_text(raw).lower()
    kept = []
    for ch in text:
        if ch in (" ", "-", "_"):
            kept.append(ch)
        else:
            category = unicodedata.category(ch)
            if category and category[0] in ("L", "N", "M"):
                kept.append(ch)
    return "".join(kept).replace(" ", "-")


def markdown_anchors(text: str) -> set:
    cleaned = strip_markdown_fences(text)
    anchors = set()
    counts = {}
    for line in cleaned.splitlines():
        match = _HEADING_RE.match(line)
        if match:
            base = github_heading_slug(match.group(2)).strip("-")
            count = counts.get(base, 0)
            anchors.add(base if count == 0 else "%s-%d" % (base, count))
            counts[base] = count + 1
    for match in _HTML_ANCHOR_RE.finditer(cleaned):
        anchors.add(match.group(1))
    return anchors


def check_markdown_links(markdown_texts: dict, all_members: set):
    violations = []
    anchors_cache = {}
    local_links = external_links = anchor_checks = 0
    for path_text, text in markdown_texts.items():
        if text is not None and path_text.lower().endswith(".md"):
            anchors_cache[path_text] = markdown_anchors(text)
    for path_text in sorted(markdown_texts):
        text = markdown_texts[path_text]
        if text is None or not path_text.lower().endswith(".md"):
            continue
        base_dir = PurePosixPath(path_text).parent
        for link in extract_markdown_links(text):
            target = link["target"].strip()
            if not target:
                continue
            if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", target) or target.startswith("//"):
                external_links += 1
                continue
            if target.startswith("/") or target.startswith("\\"):
                violations.append({"code": "absolute_document_link", "path": path_text, "line": link["line"], "message": "document link uses absolute path: %s" % target})
                continue
            if "\\" in target:
                violations.append({"code": "backslash_document_link", "path": path_text, "line": link["line"], "message": "document link uses backslash: %s" % target})
                continue
            if "#" in target:
                link_path, fragment = target.split("#", 1)
            else:
                link_path, fragment = target, ""
            link_path = unquote(link_path)
            fragment = unquote(fragment)
            local_links += 1
            if not link_path:
                resolved = path_text
            else:
                raw_parts = []
                if str(base_dir) not in ("", "."):
                    raw_parts.extend(base_dir.parts)
                raw_parts.extend(PurePosixPath(link_path).parts)
                normalized = []
                escaped = False
                for part in raw_parts:
                    if part in ("", "."):
                        continue
                    if part == "..":
                        if not normalized:
                            escaped = True
                            break
                        normalized.pop()
                    else:
                        normalized.append(part)
                resolved = "/".join(normalized)
                if escaped or not resolved:
                    violations.append({"code": "link_escapes_package", "path": path_text, "line": link["line"], "message": "document link escapes package root: %s" % target})
                    continue
            if resolved not in all_members:
                violations.append({"code": "broken_document_link", "path": path_text, "line": link["line"], "message": "link target is not in the package: %s" % target})
                continue
            if fragment:
                if resolved not in anchors_cache:
                    violations.append({"code": "anchor_target_is_not_markdown", "path": path_text, "line": link["line"], "message": "fragment used with non-markdown target: %s" % target})
                    continue
                anchor_checks += 1
                if fragment not in anchors_cache[resolved]:
                    violations.append({"code": "unresolved_document_anchor", "path": path_text, "line": link["line"], "message": "anchor not found in %s: #%s" % (resolved, fragment)})
    stats = {
        "markdown_files": sum(1 for path in markdown_texts if path.lower().endswith(".md")),
        "local_links_checked": local_links,
        "external_links_skipped": external_links,
        "anchor_checks": anchor_checks,
        "violations": len(violations),
    }
    return stats, violations


def check_bilingual_pairs(member_paths):
    violations = []
    path_set = set(member_paths)
    docs_md = sorted(path for path in member_paths if path.startswith("docs/") and path.endswith(".md"))
    pair_map = {}
    for path in docs_md:
        base_name = PurePosixPath(path).name
        if path == "docs/README_zh.md":
            pair_map[path] = ("README.md", path)
        elif base_name.endswith("_zh.md"):
            base = path[: -len("_zh.md")] + ".md"
            pair_map[path] = (base, path)
        else:
            zh = path[:-3] + "_zh.md"
            pair_map[path] = (path, zh)
            pair_map.setdefault(zh, (path, zh))
    if "README.md" in path_set and "docs/README_zh.md" not in path_set:
        pair_map["docs/README_zh.md"] = ("README.md", "docs/README_zh.md")
    if "docs/README_zh.md" not in path_set and "README.md" in path_set:
        pair_map["docs/README_zh.md"] = ("README.md", "docs/README_zh.md")
    reported = set()
    for key in sorted(pair_map):
        base, zh = pair_map[key]
        for candidate, expected in ((base, zh), (zh, base)):
            if candidate not in path_set:
                marker = (candidate, expected)
                if marker in reported:
                    continue
                reported.add(marker)
                violations.append({
                    "code": "unpaired_document",
                    "path": candidate,
                    "line": 0,
                    "message": "missing bilingual pair: %s <-> %s" % (base, zh),
                })
    pairs = sorted(set(pair_map.values()), key=lambda item: (item[0], item[1]))
    return violations, {"pairs": [{"english": base, "chinese": zh} for base, zh in pairs], "pair_count": len(pairs)}


def _discover(repo_root: Path):
    errors = []
    files = []

    def add_regular(rel: str, abs_path: Path):
        if path_is_symlink_or_reparse(abs_path):
            errors.append("symlink or reparse point in release source: %s" % rel)
            return
        try:
            info = os.lstat(abs_path)
        except OSError as exc:
            errors.append("cannot stat release source %s: %s" % (rel, exc))
            return
        if not stat.S_ISREG(info.st_mode):
            errors.append("release source is not a regular file: %s" % rel)
            return
        files.append(rel)

    def walk(rel_dir: str, accept):
        abs_dir = repo_root / rel_dir
        if path_is_symlink_or_reparse(abs_dir) or not abs_dir.is_dir():
            errors.append("required release directory is missing, a link or not a directory: %s" % rel_dir)
            return
        try:
            entries = sorted(os.scandir(abs_dir), key=lambda item: item.name)
        except OSError as exc:
            errors.append("cannot scan release directory %s: %s" % (rel_dir, exc))
            return
        for entry in entries:
            rel = rel_dir + "/" + entry.name
            if entry.name in CACHE_DIR_NAMES and entry.is_dir(follow_symlinks=False):
                continue
            if entry.is_symlink():
                errors.append("symlink or reparse point in release source: %s" % rel)
                continue
            try:
                st = entry.stat(follow_symlinks=False)
            except OSError as exc:
                errors.append("cannot stat release source %s: %s" % (rel, exc))
                continue
            attributes = getattr(st, "st_file_attributes", 0)
            flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
            if flag and attributes & flag:
                errors.append("symlink or reparse point in release source: %s" % rel)
                continue
            if stat.S_ISDIR(st.st_mode):
                walk(rel, accept)
            elif stat.S_ISREG(st.st_mode):
                if accept(rel, entry.name):
                    add_regular(rel, Path(entry.path))
            else:
                errors.append("unsupported release source entry: %s" % rel)

    for name in ROOT_FILES:
        abs_path = repo_root / name
        if not os.path.lexists(abs_path):
            errors.append("required root file is missing: %s" % name)
            continue
        add_regular(name, abs_path)

    walk(
        "material_convert",
        lambda rel, name: name.endswith(".py") and not CACHE_FILE_RE.search(name),
    )
    walk(
        "config",
        lambda rel, name: name.endswith(".json"),
    )
    walk(
        "docs",
        lambda rel, name: name.endswith(".md") or (bool(DOC_IMAGE_RE.match(rel))),
    )
    walk(
        "icons",
        lambda rel, name: name.endswith((".svg", ".png")),
    )
    return sorted(set(files)), errors


def read_version(repo_root: Path) -> str:
    version_path = repo_root / "VERSION"
    try:
        version = version_path.read_text(encoding="utf-8-sig").strip()
    except OSError as exc:
        raise ReleaseError("cannot read VERSION: %s" % exc)
    if not VERSION_RE.match(version):
        raise ReleaseError("VERSION must look like vMAJOR.MINOR.PATCH, got %r" % (version,))
    init_text = (repo_root / "material_convert" / "__init__.py").read_text(encoding="utf-8-sig")
    match = re.search(r'^__version__\s*=\s*["\']([^"\']+)["\']', init_text, re.MULTILINE)
    if not match:
        raise ReleaseError("material_convert/__init__.py does not declare __version__")
    if match.group(1) != version:
        raise ReleaseError(
            "material_convert.__version__ %r does not match VERSION %r" % (match.group(1), version)
        )
    return version


def extract_release_notes(changelog_text: str, version: str) -> str:
    heading_re = re.compile(r"^##\s+\[?" + re.escape(version) + r"\]?(?:\s|$|[-:(])")
    lines = changelog_text.splitlines()
    start = None
    for index, line in enumerate(lines):
        if heading_re.match(line):
            start = index
            break
    if start is None:
        raise ReleaseError("CHANGELOG has no section for %s" % version)
    end = len(lines)
    for index in range(start + 1, len(lines)):
        if lines[index].startswith("## "):
            end = index
            break
    section = "\n".join(lines[start:end]).strip()
    body_lines = [line for line in lines[start + 1 : end] if line.strip()]
    if not body_lines:
        raise ReleaseError("CHANGELOG section for %s is empty" % version)
    return section + "\n"


def collect_release(repo_root: Path, tag=None):
    """Discover whitelisted files, audit them and return member bytes metadata."""
    repo_root = Path(repo_root).resolve()
    version = read_version(repo_root)
    if tag is not None:
        if not SEMVER_TAG_RE.match(tag):
            raise ReleaseError("release tag must look like vMAJOR.MINOR.PATCH, got %r" % (tag,))
        if tag != version:
            raise ReleaseError("release tag %r does not match VERSION %r" % (tag, version))
    relative_paths, discovery_errors = _discover(repo_root)
    violations = []
    for message in discovery_errors:
        violations.append({"code": "discovery", "path": "", "line": 0, "message": message})
    for rel in relative_paths:
        for reason in validate_member_path(rel):
            violations.append({"code": "unsafe_member_path", "path": rel, "line": 0, "message": reason})
        name = PurePosixPath(rel).name
        parts = [part.lower() for part in PurePosixPath(rel).parts]
        if any(part in CACHE_DIR_NAMES for part in parts[:-1]):
            violations.append({"code": "cache_directory", "path": rel, "line": 0, "message": "cache directory in release member path"})
        if LICENSE_NAME_RE.search(name) and rel != "LICENSE":
            violations.append({"code": "license_file", "path": rel, "line": 0, "message": "license file names are not allowed outside the root LICENSE"})
        if CREDENTIAL_NAME_RE.search(name):
            violations.append({"code": "credential_file", "path": rel, "line": 0, "message": "credential or environment file name is not allowed"})
        if RECURSIVE_ARCHIVE_RE.search(name):
            violations.append({"code": "nested_archive", "path": rel, "line": 0, "message": "nested archives are not allowed"})
        if CACHE_FILE_RE.search(name):
            violations.append({"code": "cache_binary", "path": rel, "line": 0, "message": "compiled cache members are not allowed"})
    casefold_seen = {}
    for rel in relative_paths:
        key = rel.casefold()
        if key in casefold_seen:
            violations.append({"code": "duplicate_case_insensitive_member", "path": rel, "line": 0, "message": "duplicates %s" % casefold_seen[key]})
        else:
            casefold_seen[key] = rel
    relative_set = set(relative_paths)
    for required in REQUIRED_MEMBERS:
        if required not in relative_set:
            violations.append({"code": "missing_required_member", "path": required, "line": 0, "message": "required release member is missing"})
    if "README.md" not in relative_set:
        violations.append({"code": "missing_required_member", "path": "README.md", "line": 0, "message": "README.md is required"})
    if "install.py" not in relative_set:
        violations.append({"code": "missing_required_member", "path": "install.py", "line": 0, "message": "install.py is required"})
    if not any(rel.startswith("material_convert/") and rel.endswith(".py") for rel in relative_paths):
        violations.append({"code": "missing_category", "path": "material_convert/", "line": 0, "message": "material_convert Python files are missing"})
    if not any(rel.startswith("config/") and rel.endswith(".json") for rel in relative_paths):
        violations.append({"code": "missing_category", "path": "config/", "line": 0, "message": "config JSON files are missing"})

    local_markers = _local_markers(repo_root)
    members = {}
    markdown_texts = {rel: None for rel in relative_paths}
    text_scanned = 0
    png_count = 0
    webp_count = 0
    for rel in relative_paths:
        abs_path = repo_root / rel
        try:
            before = os.lstat(abs_path)
            data = abs_path.read_bytes()
            after = os.lstat(abs_path)
        except OSError as exc:
            violations.append({"code": "source_read_error", "path": rel, "line": 0, "message": str(exc)})
            continue
        if before.st_size != len(data) or before.st_size != after.st_size or getattr(before, "st_mtime_ns", None) != getattr(after, "st_mtime_ns", None):
            violations.append({"code": "source_changed_during_read", "path": rel, "line": 0, "message": "source changed while reading"})
            continue
        members[rel] = data
        suffix = PurePosixPath(rel).suffix.lower()
        if suffix == ".png":
            try:
                parsed = parse_png(data)
                png_count += 1
            except ReleaseError as exc:
                violations.append({"code": "invalid_png", "path": rel, "line": 0, "message": str(exc)})
                continue
            for chunk_kind, text in parsed["metadata_texts"]:
                if not text:
                    continue
                for finding in scan_sensitive_text(text, local_markers):
                    item = dict(finding)
                    item["code"] = "png_metadata:" + item["code"]
                    item["path"] = rel
                    item["line"] = 0
                    item["message"] = "PNG %s metadata: %s" % (chunk_kind, item["message"])
                    violations.append(item)
            if rel == "icons/materialConvert-32.png" and (parsed["width"], parsed["height"]) != (32, 32):
                violations.append({"code": "unexpected_icon_size", "path": rel, "line": 0, "message": "expected 32x32 PNG"})
            if rel == "icons/materialConvert-48.png" and (parsed["width"], parsed["height"]) != (48, 48):
                violations.append({"code": "unexpected_icon_size", "path": rel, "line": 0, "message": "expected 48x48 PNG"})
            continue
        if suffix == ".webp":
            try:
                parse_webp(data)
                webp_count += 1
            except ReleaseError as exc:
                violations.append({"code": "invalid_webp", "path": rel, "line": 0, "message": str(exc)})
            continue
        if b"\x00" in data:
            violations.append({"code": "binary_nul_in_text_file", "path": rel, "line": 0, "message": "text file contains NUL byte"})
            continue
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            violations.append({"code": "invalid_utf8_text", "path": rel, "line": 0, "message": str(exc)})
            continue
        text_scanned += 1
        if suffix == ".md":
            markdown_texts[rel] = text
        if suffix == ".json":
            try:
                def reject_duplicates(pairs):
                    result = {}
                    for key, value in pairs:
                        if key in result:
                            raise ValueError("duplicate JSON key %r" % (key,))
                        result[key] = value
                    return result
                json.loads(text, object_pairs_hook=reject_duplicates)
            except ValueError as exc:
                violations.append({"code": "invalid_json", "path": rel, "line": 0, "message": str(exc)})
        for finding in scan_sensitive_text(text, local_markers):
            item = {
                "code": finding["code"],
                "path": rel,
                "line": finding["line"],
                "column": finding["column"],
                "message": finding["message"],
                "match": finding["match"],
            }
            violations.append(item)

    pair_violations, pair_stats = check_bilingual_pairs(relative_paths)
    violations.extend(pair_violations)
    if not pair_stats["pair_count"]:
        violations.append({"code": "missing_bilingual_documents", "path": "docs/", "line": 0, "message": "no bilingual document pair is present"})
    link_stats, link_violations = check_markdown_links(markdown_texts, relative_set)
    violations.extend(link_violations)

    for changelog_path in ("docs/CHANGELOG.md", "docs/CHANGELOG_zh.md"):
        if changelog_path in members:
            try:
                extract_release_notes(members[changelog_path].decode("utf-8-sig"), version)
            except ReleaseError as exc:
                violations.append({"code": "missing_changelog_section", "path": changelog_path, "line": 0, "message": str(exc)})

    unique = []
    seen = set()
    for item in violations:
        key = (
            str(item.get("path", "")),
            int(item.get("line", 0) or 0),
            str(item.get("code", "")),
            str(item.get("message", "")),
        )
        if key in seen:
            continue
        seen.add(key)
        normalized = {
            "code": item.get("code", ""),
            "path": item.get("path", ""),
            "line": int(item.get("line", 0) or 0),
            "message": item.get("message", ""),
        }
        if item.get("column"):
            normalized["column"] = int(item["column"])
        if item.get("match"):
            normalized["match"] = item["match"]
        unique.append(normalized)
    unique.sort(key=lambda item: (item["path"], item["line"], item["code"], item["message"]))
    if unique:
        lines = ["release validation failed with %d issue(s):" % (len(unique),)]
        for item in unique:
            location = item["path"] + (":%s" % item["line"] if item["line"] else "")
            lines.append("  [%s] %s - %s" % (item["code"], location, item["message"]))
        raise ReleaseError("\n".join(lines))
    notes = extract_release_notes(members["docs/CHANGELOG.md"].decode("utf-8-sig"), version)
    return {
        "version": version,
        "tag": tag or version,
        "members": members,
        "member_count": len(members),
        "notes": notes,
        "stats": {
            "text_files_scanned": text_scanned,
            "png_files_validated": png_count,
            "webp_files_validated": webp_count,
            "document_links": link_stats,
            "bilingual_documents": pair_stats,
        },
    }


def build_zip_bytes(members: dict) -> bytes:
    names = sorted(members)
    seen = set()
    for rel in names:
        reasons = validate_member_path(rel)
        if reasons:
            raise ReleaseError("unsafe member path %s: %s" % (rel, "; ".join(reasons)))
        key = rel.casefold()
        if key in seen:
            raise ReleaseError("duplicate case-insensitive member: %s" % rel)
        seen.add(key)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as archive:
        for rel in names:
            data = members[rel]
            info = zipfile.ZipInfo(RELEASE_NAME + "/" + rel, date_time=FIXED_ZIP_DATE_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = FIXED_ZIP_FILE_MODE << 16
            info.flag_bits |= 0x800
            archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)
    return buffer.getvalue()


def verify_zip_bytes(data: bytes, expected_members: dict) -> dict:
    with zipfile.ZipFile(io.BytesIO(data), "r") as archive:
        bad = archive.testzip()
        if bad is not None:
            raise ReleaseError("release ZIP CRC check failed for %s" % bad)
        infos = archive.infolist()
        names = [info.filename for info in infos]
        if len(names) != len(set(names)):
            raise ReleaseError("release ZIP contains duplicate names")
        expected_names = {RELEASE_NAME + "/" + rel for rel in expected_members}
        if set(names) != expected_names:
            missing = sorted(expected_names - set(names))
            extra = sorted(set(names) - expected_names)
            raise ReleaseError("release ZIP membership differs: missing=%r extra=%r" % (missing[:5], extra[:5]))
        if len({name.casefold() for name in names}) != len(names):
            raise ReleaseError("release ZIP has duplicate case-insensitive paths")
        for info in infos:
            if info.is_dir():
                raise ReleaseError("release ZIP must contain files only: %s" % info.filename)
            if info.flag_bits & 0x1:
                raise ReleaseError("release ZIP member is encrypted: %s" % info.filename)
            if info.compress_type not in (zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED):
                raise ReleaseError("unsupported compression in release ZIP: %s" % info.filename)
            member_rel = info.filename[len(RELEASE_NAME) + 1 :]
            content = archive.read(info)
            if content != expected_members[member_rel]:
                raise ReleaseError("release ZIP member hash/content differs: %s" % info.filename)
    return {"member_count": len(expected_names), "size_bytes": len(data), "sha256": sha256_bytes(data)}


def build_release(repo_root: Path, output_dir: Path, tag=None, force=False) -> dict:
    collected = collect_release(repo_root, tag=tag)
    version = collected["version"]
    zip_bytes = build_zip_bytes(collected["members"])
    archive_info = verify_zip_bytes(zip_bytes, collected["members"])
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    archive_name = "materialConvert_%s.zip" % version
    archive_path = output_dir / archive_name
    sidecar_path = output_dir / (archive_name + ".sha256")
    if not force:
        for path in (archive_path, sidecar_path):
            if path.exists() or path.is_symlink():
                raise ReleaseError("refusing to overwrite existing output: %s" % path)
    temp_path = None
    temp_sidecar = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", prefix=".materialConvert-release-", suffix=".tmp", dir=str(output_dir), delete=False
        ) as handle:
            temp_path = Path(handle.name)
            handle.write(zip_bytes)
            handle.flush()
            os.fsync(handle.fileno())
        if archive_path.is_symlink():
            raise ReleaseError("refusing to replace a symlinked output: %s" % archive_path)
        if force and archive_path.exists():
            os.replace(str(temp_path), str(archive_path))
            temp_path = None
        else:
            os.rename(str(temp_path), str(archive_path))
            temp_path = None
        digest = sha256_file(archive_path)
        if digest != archive_info["sha256"]:
            raise ReleaseError("written release ZIP hash differs after write")
        sidecar_text = "%s  %s\n" % (digest, archive_name)
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", prefix=".materialConvert-sha-", suffix=".tmp", dir=str(output_dir), delete=False
        ) as handle:
            temp_sidecar = Path(handle.name)
            handle.write(sidecar_text)
        if force and sidecar_path.exists():
            os.replace(str(temp_sidecar), str(sidecar_path))
            temp_sidecar = None
        else:
            os.rename(str(temp_sidecar), str(sidecar_path))
            temp_sidecar = None
    except Exception:
        for path in (temp_path, temp_sidecar):
            try:
                if path is not None and path.exists():
                    os.unlink(str(path))
            except OSError:
                pass
        raise
    return {
        "version": version,
        "tag": collected["tag"],
        "archive_path": str(archive_path),
        "sidecar_path": str(sidecar_path),
        "archive_name": archive_name,
        "size_bytes": archive_info["size_bytes"],
        "sha256": archive_info["sha256"],
        "member_count": archive_info["member_count"],
        "notes": collected["notes"],
        "stats": collected["stats"],
    }


def write_release_notes(repo_root: Path, tag, output_path=None) -> tuple:
    collected = collect_release(repo_root, tag=tag)
    notes = collected["notes"]
    if output_path:
        target = Path(output_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(notes, encoding="utf-8", newline="\n")
    return collected["version"], notes


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Validate and build the materialConvert release ZIP.")
    parser.add_argument("--output", default=str(REPO_ROOT / "dist"), help="output directory (default: dist)")
    parser.add_argument("--tag", default=None, help="expected release tag, for example v1.0.0")
    parser.add_argument("--force", action="store_true", help="replace existing build outputs atomically")
    parser.add_argument("--validate-only", action="store_true", help="audit the source tree without writing files")
    parser.add_argument("--release-notes", action="store_true", help="extract CHANGELOG release notes for --tag/VERSION")
    parser.add_argument("--notes-output", default=None, help="write extracted release notes to this file")
    parser.add_argument("--root", default=str(REPO_ROOT), help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        if args.release_notes:
            version, notes = write_release_notes(Path(args.root), tag=args.tag, output_path=args.notes_output)
            if not args.notes_output:
                sys.stdout.write(notes)
            else:
                print("Release notes for %s written to %s" % (version, args.notes_output))
            return 0
        if args.validate_only:
            collected = collect_release(Path(args.root), tag=args.tag)
            print(
                "Validated materialConvert %s: %d members, %d local links checked, %d bilingual pairs"
                % (
                    collected["version"],
                    collected["member_count"],
                    collected["stats"]["document_links"]["local_links_checked"],
                    collected["stats"]["bilingual_documents"]["pair_count"],
                )
            )
            return 0
        result = build_release(Path(args.root), Path(args.output), tag=args.tag, force=args.force)
        print("Built: %s" % result["archive_path"])
        print("SHA256: %s" % result["sha256"])
        print("Sidecar: %s" % result["sidecar_path"])
        print("Members: %d" % result["member_count"])
        print("Size: %d bytes" % result["size_bytes"])
        return 0
    except ReleaseError as exc:
        sys.stderr.write("FAIL: %s\n" % exc)
        return 1
    except Exception as exc:
        sys.stderr.write("FAIL: unexpected error: %s\n" % exc)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
