#!/usr/bin/env python
"""Isolated render thread-limit tool for this project.

This script is deliberately standalone: it only uses the Python standard
library and, when preparing or launching a scene, Maya's own modules.  The
RenderMan pre-render hook is embedded as self-contained Python source so an
isolated Render.exe process never imports another project or modifies
``sys.path``.

Responsibilities
----------------
* Prepare a byte-for-byte copy of a source scene under a new work directory,
  configure the CPU worker thread limit only on that isolated copy, and record
  readback evidence.  The source scene is never opened for writing and its
  SHA-256 is checked before and after.
* Generate the RenderMan for Maya pre-render MEL hook.  The hook wraps
  ``rfm2.render.rman_cmd`` once in the isolated render process, appends
  ``-numThreads <limit>`` to ``render`` commands, and refuses conflicting or
  unverifiable existing ``-numThreads`` / ``-t`` flags.
* Resolve RenderMan for Maya's ``etc/rendermanRenderer.xml`` from the current
  ``RMANTREE`` / ``RFMTREE`` environment or Maya plug-in paths and add that
  directory to the child process's ``MAYA_RENDER_DESC_PATH``.  Launching is
  refused with a diagnostic when no renderer description can be located;
  no machine-specific install path is hard-coded.
* Parse and validate actual renderer thread evidence from logs and renderer
  metadata (RenderMan log, Redshift log, Arnold/V-Ray EXR metadata).  Readback
  alone is never accepted as proof.
* Optionally launch Render.exe for a prepared isolated scene with live log
  monitoring; missing or over-limit evidence fails the run.

The command line has subcommands ``mel``, ``prepare``, ``verify``, ``check-exr``
and ``run``.  ``prepare`` must run under Maya's mayapy; pure helpers can be
imported by regular Python for offline tests.
"""

from __future__ import annotations

import argparse
import base64
import datetime
import glob
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
import uuid

MAX_RENDER_THREADS = 20
REPORT_SCHEMA = "materialconvert_isolated_render_threads_v1"

RENDERMAN_LOG_PATTERN = r"Rendering with [^\r\n]*?(\d+)\s+render threads"
REDSHIFT_LOG_PATTERN = r"Various systems will use up to\s+(\d+)\s+threads"
ARNOLD_EXR_PATTERN = r"^\s*arnold/threads:\s*\"?(\d+)\"?\s*$"
VRAY_EXR_PATTERN = r"^\s*vrayInfo/threads:\s*\"?(\d+)\"?\s*$"

RENDERMAN_INSTALLED_MARKER_PREFIX = "MATERIALCONVERT_RMAN_THREAD_HOOK_INSTALLED="
RENDERMAN_COMMAND_MARKER_PREFIX = "MATERIALCONVERT_RMAN_THREAD_LIMIT_COMMAND="

RENDERMAN_DESCRIPTION_FILENAME = "rendermanRenderer.xml"
RENDERMAN_DESCRIPTION_ENV = "MAYA_RENDER_DESC_PATH"
RENDERMAN_DESCRIPTION_RELATIVE = os.path.join("etc", RENDERMAN_DESCRIPTION_FILENAME)

RENDERER_PLUGINS = {
    "renderman": "RenderMan_for_Maya",
    "arnold": "mtoa",
    "vray": "vrayformaya",
    "redshift": "redshift4maya",
}
RENDERER_CLI = {
    "renderman": ("-r", "renderman"),
    "arnold": ("-r", "arnold"),
    "vray": ("-r", "vray"),
    "redshift": ("-r", "redshift"),
}
EVIDENCE_KIND = {
    "renderman": "log",
    "redshift": "log",
    "arnold": "exr_metadata",
    "vray": "exr_metadata",
}


def validate_thread_limit(limit):
    """Return a positive integer CPU thread limit no greater than 20."""
    if isinstance(limit, bool) or not isinstance(limit, int):
        raise ValueError(
            "render thread limit must be a positive integer, got %r" % (limit,))
    if limit <= 0 or limit > MAX_RENDER_THREADS:
        raise ValueError(
            "render thread limit must be between 1 and %d, got %d"
            % (MAX_RENDER_THREADS, limit))
    return limit


def _parse_thread_option_value(option, raw):
    if not isinstance(raw, str) or not re.match(r"^\d+$", raw):
        raise RuntimeError(
            "cannot confirm value %r for render thread option %s"
            % (raw, option))
    value = int(raw)
    if value <= 0:
        raise RuntimeError(
            "render thread option %s has non-positive value %r"
            % (option, raw))
    return value


def render_command_with_thread_limit(command, limit):
    """Return *command* with an explicit RenderMan thread limit verified.

    Non-render commands are returned unchanged.  For a render command every
    existing ``-numThreads`` / ``-t`` flag is checked: matching values are kept
    without appending a duplicate, while conflicts or values that cannot be
    parsed raise :class:`RuntimeError` so the caller stops.
    """
    limit = validate_thread_limit(limit)
    if not isinstance(command, str):
        raise TypeError("render command must be a string, got %r" % (type(command).__name__,))
    if not re.match(r"^\s*render(?=\s|$)", command):
        return command
    try:
        tokens = shlex.split(command, posix=False, comments=False)
    except ValueError as exc:
        raise RuntimeError(
            "cannot tokenize render command to verify thread options: %s" % exc
        ) from exc
    if not tokens or tokens[0] != "render":
        raise RuntimeError(
            "cannot confirm render command prefix in %r" % (command[:80],))

    found = []
    index = 1
    while index < len(tokens):
        token = tokens[index]
        if token in ("-numThreads", "-t"):
            if index + 1 >= len(tokens):
                raise RuntimeError(
                    "cannot confirm missing value for %s in render command" % token)
            value = _parse_thread_option_value(token, tokens[index + 1])
            found.append((token, value))
            index += 2
            continue
        if token.startswith("-numThreads="):
            value = _parse_thread_option_value(
                "-numThreads", token.split("=", 1)[1])
            found.append(("-numThreads", value))
            index += 1
            continue
        if token.startswith("-t="):
            value = _parse_thread_option_value("-t", token.split("=", 1)[1])
            found.append(("-t", value))
            index += 1
            continue
        attached_t = re.match(r"^-t(\d+)$", token)
        if attached_t:
            found.append(("-t", _parse_thread_option_value("-t", attached_t.group(1))))
            index += 1
            continue
        if token.startswith("-t") and len(token) > 2 and (
                token[2].isdigit() or token[2] in "-+="):
            raise RuntimeError(
                "cannot confirm attached render thread option %r" % token)
        index += 1

    conflicts = ["%s=%d" % item for item in found if item[1] != limit]
    if conflicts:
        raise RuntimeError(
            "existing RenderMan render thread option(s) %s conflict with limit %d"
            % (", ".join(conflicts), limit))
    if found:
        return command
    return "%s -numThreads %d" % (command.rstrip(), limit)


def install_thread_limit(limit=20, rfm_render=None):
    """Wrap ``rfm2.render.rman_cmd`` once for the current isolated process.

    Returns the validated limit.  Repeating the install with the same limit is
    an idempotent no-op; a different limit stops with an error instead of
    nesting wrappers or silently changing policy.
    """
    limit = validate_thread_limit(limit)
    if rfm_render is None:
        try:
            import rfm2.render as rfm_render
        except Exception as exc:
            raise RuntimeError(
                "RenderMan for Maya runtime is unavailable: %s" % exc) from exc
    current = getattr(rfm_render, "rman_cmd", None)
    if not callable(current):
        raise RuntimeError("rfm2.render.rman_cmd is missing or not callable")
    existing_limit = getattr(current, "_materialconvert_thread_limit", None)
    if existing_limit is not None:
        if existing_limit == limit:
            return limit
        raise RuntimeError(
            "RenderMan thread hook is already installed with limit %r, "
            "refusing to change it to %d" % (existing_limit, limit))
    original = current

    def _patched_rman_cmd(val, _original=original, _limit=limit):
        command = val
        if isinstance(val, str):
            command = render_command_with_thread_limit(val, _limit)
            if command != val:
                print("%s%d %s" % (
                    "MATERIALCONVERT_RMAN_THREAD_LIMIT_COMMAND=",
                    _limit, command))
        return _original(command)

    _patched_rman_cmd._materialconvert_thread_limit = limit
    _patched_rman_cmd._materialconvert_original_rman_cmd = original
    rfm_render.rman_cmd = _patched_rman_cmd
    print("%s%d" % ("MATERIALCONVERT_RMAN_THREAD_HOOK_INSTALLED=", limit))
    return limit


def _embedded_hook_source(limit):
    """Self-contained runtime source for the MEL pre-render hook."""
    pieces = [
        "import re\nimport shlex\nMAX_RENDER_THREADS = 20\n",
        _source_of(validate_thread_limit),
        _source_of(_parse_thread_option_value),
        _source_of(render_command_with_thread_limit),
        _source_of(install_thread_limit),
        "install_thread_limit(%d)\n" % int(limit),
    ]
    return "\n".join(piece for piece in pieces if piece)


def _source_of(function):
    """Small inspect wrapper kept outside the embedded source itself."""
    import inspect

    return inspect.getsource(function)


def thread_hook_mel(limit=20):
    """Return a self-contained MEL ``python(...)`` pre-render hook command."""
    limit = validate_thread_limit(limit)
    source = _embedded_hook_source(limit)
    encoded = base64.b64encode(source.encode("utf-8")).decode("ascii")
    bootstrap = (
        "import base64; exec(compile(base64.b64decode('%s'), "
        "'<materialconvert_renderman_thread_hook>', 'exec'))" % encoded)
    return 'python("%s")' % bootstrap


def apply_renderman_hook(globals_node="defaultRenderGlobals", limit=20, cmds=None):
    """Write and read back the hook on every existing pre-render MEL attribute.

    Only the current scene is touched; callers must have opened an isolated
    copy.  Raises when neither ``preRenderMel`` nor ``preMel`` exists or when
    any readback differs from the generated MEL command.
    """
    if cmds is None:
        import maya.cmds as cmds
    hook = thread_hook_mel(limit)
    attributes = []
    for attr in ("preRenderMel", "preMel"):
        plug = "%s.%s" % (globals_node, attr)
        if cmds.objExists(plug):
            attributes.append(attr)
    if not attributes:
        raise RuntimeError(
            "%s has neither preRenderMel nor preMel; cannot install the "
            "RenderMan thread hook" % globals_node)
    readback = {}
    for attr in attributes:
        plug = "%s.%s" % (globals_node, attr)
        try:
            cmds.setAttr(plug, hook, type="string")
        except Exception as exc:
            raise RuntimeError(
                "failed to write RenderMan thread hook to %s: %s" % (plug, exc)
            ) from exc
        try:
            value = cmds.getAttr(plug)
        except Exception as exc:
            raise RuntimeError(
                "failed to read back RenderMan thread hook from %s: %s"
                % (plug, exc)) from exc
        if value != hook:
            raise RuntimeError(
                "RenderMan thread hook readback mismatch on %s" % plug)
        readback[attr] = value
    return {
        "limit": validate_thread_limit(limit),
        "hook_mel": hook,
        "attributes": attributes,
        "readback": readback,
    }


def _marker_values(text, prefix):
    return [int(match.group(1)) for match in re.finditer(
        r"%s(\d+)" % re.escape(prefix), text or "")]


def parse_renderman_thread_evidence(text, limit):
    """Validate all actual RenderMan thread-count log lines against *limit*."""
    limit = validate_thread_limit(limit)
    text = text or ""
    counts = [int(match.group(1)) for match in re.finditer(
        RENDERMAN_LOG_PATTERN, text)]
    command_markers = _marker_values(text, RENDERMAN_COMMAND_MARKER_PREFIX)
    installed_markers = _marker_values(text, RENDERMAN_INSTALLED_MARKER_PREFIX)
    ok = bool(counts) and all(count <= limit for count in counts)
    ok = ok and all(value <= limit for value in command_markers)
    ok = ok and all(value <= limit for value in installed_markers)
    if not counts:
        reason = "no RenderMan render-thread line ('Rendering with ... N render threads') found in log"
    elif any(count > limit for count in counts):
        reason = "observed RenderMan render threads %r exceed limit %d" % (counts, limit)
    elif any(value > limit for value in command_markers + installed_markers):
        reason = "RenderMan hook marker exceeds limit %d" % limit
    else:
        reason = None
    return {
        "renderer": "renderman",
        "limit": limit,
        "observed_render_threads": counts,
        "requested_num_threads_markers": command_markers,
        "installed_limit_markers": installed_markers,
        "ok": ok,
        "reason": reason,
    }


def parse_redshift_thread_evidence(text, limit):
    """Validate Redshift log affinity lines against *limit*."""
    limit = validate_thread_limit(limit)
    text = text or ""
    counts = [int(match.group(1)) for match in re.finditer(
        REDSHIFT_LOG_PATTERN, text)]
    ok = bool(counts) and all(count <= limit for count in counts)
    if not counts:
        reason = "no Redshift thread line ('Various systems will use up to N threads') found in log"
    elif any(count > limit for count in counts):
        reason = "observed Redshift threads %r exceed limit %d" % (counts, limit)
    else:
        reason = None
    return {
        "renderer": "redshift",
        "limit": limit,
        "observed_render_threads": counts,
        "ok": ok,
        "reason": reason,
    }


def parse_exr_thread_evidence(renderer, text, limit):
    """Parse Arnold/V-Ray EXR metadata text produced by ``oiiotool --info -v``."""
    limit = validate_thread_limit(limit)
    if renderer == "arnold":
        pattern = ARNOLD_EXR_PATTERN
    elif renderer == "vray":
        pattern = VRAY_EXR_PATTERN
    else:
        raise ValueError("EXR thread metadata is only defined for arnold/vray, got %r" % (renderer,))
    counts = [int(match.group(1)) for match in re.finditer(
        pattern, text or "", re.MULTILINE)]
    ok = bool(counts) and all(count <= limit for count in counts)
    if not counts:
        reason = "no %s thread metadata field found in oiiotool output" % renderer
    elif any(count > limit for count in counts):
        reason = "observed %s threads %r exceed limit %d" % (renderer, counts, limit)
    else:
        reason = None
    return {
        "renderer": renderer,
        "limit": limit,
        "observed_render_threads": counts,
        "ok": ok,
        "reason": reason,
    }


def validate_render_thread_evidence(renderer, text, limit):
    """Dispatch evidence validation for the renderer's required proof."""
    if renderer == "renderman":
        return parse_renderman_thread_evidence(text, limit)
    if renderer == "redshift":
        return parse_redshift_thread_evidence(text, limit)
    if renderer in ("arnold", "vray"):
        return parse_exr_thread_evidence(renderer, text, limit)
    raise ValueError("unsupported renderer %r" % (renderer,))


def query_exr_thread_evidence(exr_path, renderer, limit, oiiotool="oiiotool"):
    """Read EXR metadata with oiiotool (read-only) and validate thread fields."""
    if renderer not in ("arnold", "vray"):
        raise ValueError("EXR thread metadata is only defined for arnold/vray")
    validate_thread_limit(limit)
    exr_path = os.path.abspath(exr_path)
    if not os.path.isfile(exr_path):
        raise RuntimeError("rendered EXR not found: %s" % exr_path)
    try:
        proc = subprocess.run(
            [oiiotool, "--info", "-v", exr_path],
            capture_output=True, text=True, timeout=120)
    except Exception as exc:
        raise RuntimeError("failed to run oiiotool on %s: %s" % (exr_path, exc)) from exc
    if proc.returncode != 0:
        raise RuntimeError(
            "oiiotool failed for %s (rc=%r): %s"
            % (exr_path, proc.returncode, (proc.stderr or proc.stdout)[-500:]))
    evidence = parse_exr_thread_evidence(renderer, proc.stdout, limit)
    evidence["exr_path"] = exr_path
    return evidence


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def now_utc():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def copy_scene_for_isolation(source_scene, work_dir, run_name=None):
    """Copy *source_scene* into a new run directory without modifying it."""
    source = os.path.abspath(source_scene)
    if not os.path.isfile(source):
        raise RuntimeError("source scene does not exist: %s" % source)
    root = os.path.abspath(work_dir)
    os.makedirs(root, exist_ok=True)
    stem = os.path.splitext(os.path.basename(source))[0]
    suffix = os.path.splitext(source)[1].lower()
    if suffix not in (".ma", ".mb"):
        raise RuntimeError("source scene must be .ma or .mb: %s" % source)
    if run_name:
        safe_name = re.sub(r"[^A-Za-z0-9_.-]+", "_", run_name).strip("._") or "isolated"
        run_dir = os.path.join(root, safe_name)
        if os.path.exists(run_dir):
            raise RuntimeError("run directory already exists: %s" % run_dir)
        os.makedirs(run_dir)
    else:
        run_dir = os.path.join(
            root, "%s_%s_%s" % (
                re.sub(r"[^A-Za-z0-9_.-]+", "_", stem) or "scene",
                datetime.datetime.now().strftime("%Y%m%d_%H%M%S"),
                uuid.uuid4().hex[:8]))
        os.makedirs(run_dir)
    input_dir = os.path.join(run_dir, "input")
    scenes_dir = os.path.join(run_dir, "scenes")
    os.makedirs(input_dir)
    os.makedirs(scenes_dir)
    source_sha_before = sha256_file(source)
    copy_path = os.path.join(input_dir, os.path.basename(source))
    shutil.copyfile(source, copy_path)
    copy_sha = sha256_file(copy_path)
    source_sha_after_copy = sha256_file(source)
    if copy_sha != source_sha_before or source_sha_after_copy != source_sha_before:
        raise RuntimeError("isolated scene copy changed the source or copy bytes")
    isolated_scene = os.path.join(scenes_dir, "%s_isolated.ma" % (stem or "scene"))
    return {
        "source_scene": source,
        "source_sha256": source_sha_before,
        "copy_scene": copy_path,
        "copy_sha256": copy_sha,
        "run_dir": run_dir,
        "isolated_scene": isolated_scene,
    }


def _split_path_list(value):
    if not value or not isinstance(value, str):
        return []
    parts = []
    for part in value.split(os.pathsep):
        part = part.strip().strip('"')
        if part:
            parts.append(part)
    return parts


def _valid_description_dir(path):
    if not path:
        return None
    candidate = os.path.abspath(os.path.expandvars(os.path.expanduser(str(path))))
    if os.path.isfile(os.path.join(candidate, RENDERMAN_DESCRIPTION_FILENAME)):
        return os.path.normpath(candidate)
    return None


def _description_from_anchor(anchor):
    """Find ``etc/rendermanRenderer.xml`` near a file or directory anchor."""
    if not anchor:
        return None
    start = os.path.abspath(os.path.expandvars(os.path.expanduser(str(anchor))))
    if os.path.isfile(start):
        start = os.path.dirname(start)
    current = start
    for _ in range(5):
        found = _valid_description_dir(os.path.join(current, "etc"))
        if found:
            return found
        found = _valid_description_dir(current)
        if found:
            return found
        parent = os.path.dirname(current)
        if parent == current:
            break
        current = parent
    return None


def _description_from_rmantree(root):
    found = _description_from_anchor(root)
    if found:
        return found
    parent = os.path.dirname(os.path.abspath(root))
    if not os.path.isdir(parent):
        return None
    basename = os.path.basename(os.path.normpath(root))
    candidates = []
    if "-" in basename:
        version = basename.split("-", 1)[1]
        exact = os.path.join(parent, "RenderManForMaya-%s" % version)
        if os.path.isdir(exact):
            candidates.append(exact)
    candidates.extend(sorted(glob.glob(os.path.join(parent, "RenderManForMaya-*")),
                             reverse=True))
    seen = set()
    for candidate in candidates:
        key = os.path.normcase(os.path.abspath(candidate))
        if key in seen:
            continue
        seen.add(key)
        found = _description_from_anchor(candidate)
        if found:
            return found
    return None


def _resolve_renderman_description(env=None, plugin_paths=None, cmds=None,
                                   plugin_name=None):
    """Return ``(description_dir, source, searched)`` for RenderMan for Maya."""
    env = os.environ if env is None else env
    searched = []
    paths = []
    if isinstance(plugin_paths, str):
        paths = [plugin_paths]
    elif plugin_paths:
        paths = [str(item) for item in plugin_paths if item]
    if cmds is not None:
        name = plugin_name or RENDERER_PLUGINS["renderman"]
        try:
            plugin_path = cmds.pluginInfo(name, query=True, path=True)
        except Exception as exc:
            searched.append("pluginInfo(%s, path) failed: %s" % (name, exc))
            plugin_path = None
        if isinstance(plugin_path, (list, tuple)):
            paths.extend(str(item) for item in plugin_path if item)
        elif plugin_path:
            paths.append(str(plugin_path))
    for path in paths:
        searched.append(path)
        found = _description_from_anchor(path)
        if found:
            return found, "plugin_path", searched
    for entry in _split_path_list(env.get("MAYA_PLUG_IN_PATH", "")):
        searched.append("MAYA_PLUG_IN_PATH:%s" % entry)
        found = _description_from_anchor(entry)
        if found:
            return found, "MAYA_PLUG_IN_PATH", searched
    rfmtree = env.get("RFMTREE", "")
    if rfmtree:
        searched.append("RFMTREE:%s" % rfmtree)
        found = _description_from_anchor(rfmtree)
        if found:
            return found, "RFMTREE", searched
    rmantree = env.get("RMANTREE", "")
    if rmantree:
        searched.append("RMANTREE:%s" % rmantree)
        found = _description_from_rmantree(rmantree)
        if found:
            return found, "RMANTREE", searched
    for entry in _split_path_list(env.get(RENDERMAN_DESCRIPTION_ENV, "")):
        searched.append("%s:%s" % (RENDERMAN_DESCRIPTION_ENV, entry))
        found = _valid_description_dir(entry)
        if found:
            return found, RENDERMAN_DESCRIPTION_ENV, searched
    return None, None, searched


def find_renderman_description_dir(env=None, plugin_paths=None, cmds=None,
                                   plugin_name=None):
    """Return the directory containing ``rendermanRenderer.xml`` or None.

    Resolution uses only the current process environment (``RMANTREE``,
    ``RFMTREE``, ``MAYA_PLUG_IN_PATH``, existing ``MAYA_RENDER_DESC_PATH``),
    explicit plug-in paths, and optionally Maya's loaded plug-in path.  No
    machine-specific installation path is hard-coded.
    """
    found, _source, _searched = _resolve_renderman_description(
        env=env, plugin_paths=plugin_paths, cmds=cmds,
        plugin_name=plugin_name)
    return found


def require_renderman_description_dir(env=None, plugin_paths=None, cmds=None,
                                      plugin_name=None):
    """Return the RenderMan description directory or stop with a diagnostic."""
    found, source, searched = _resolve_renderman_description(
        env=env, plugin_paths=plugin_paths, cmds=cmds,
        plugin_name=plugin_name)
    if not found:
        details = "; ".join(searched[:12]) if searched else "(none)"
        raise RuntimeError(
            "cannot locate RenderMan for Maya renderer description "
            "'etc/%s' from RMANTREE/RFMTREE or Maya plug-in paths "
            "(MAYA_PLUG_IN_PATH/pluginInfo). Set RFMTREE or put the "
            "RenderMan plug-in directory on MAYA_PLUG_IN_PATH before "
            "launching Render.exe; searched: %s"
            % (RENDERMAN_DESCRIPTION_FILENAME, details))
    return found


def _append_path_entry(existing, addition):
    entries = _split_path_list(existing)
    key = os.path.normcase(os.path.abspath(addition)).rstrip(os.sep)
    seen = {
        os.path.normcase(os.path.abspath(entry)).rstrip(os.sep)
        for entry in entries
    }
    if key not in seen:
        entries.append(os.path.abspath(addition))
    return os.pathsep.join(entries)


def render_environment(renderer, limit, base_env=None, description_dir=None,
                       plugin_paths=None):
    """Return a copy of the render process environment with thread settings.

    RenderMan for Maya requires ``MAYA_RENDER_DESC_PATH`` to contain the
    directory of ``etc/rendermanRenderer.xml``.  The directory is resolved from
    the supplied environment/plug-in paths (or ``description_dir``), and a
    missing description stops before any render process can be launched.
    """
    limit = validate_thread_limit(limit)
    env = dict(os.environ if base_env is None else base_env)
    if renderer == "redshift":
        env["REDSHIFT_CPUAFFINITY"] = str(limit)
    elif renderer == "renderman":
        resolved = _valid_description_dir(description_dir) if description_dir else None
        if description_dir and not resolved:
            raise RuntimeError(
                "RenderMan renderer description directory is invalid or missing "
                "'%s': %s" % (RENDERMAN_DESCRIPTION_FILENAME, description_dir))
        if not resolved:
            resolved = require_renderman_description_dir(
                env=env, plugin_paths=plugin_paths)
        env[RENDERMAN_DESCRIPTION_ENV] = _append_path_entry(
            env.get(RENDERMAN_DESCRIPTION_ENV), resolved)
    elif renderer not in RENDERER_CLI:
        raise ValueError("unsupported renderer %r" % (renderer,))
    return env


def renderer_arguments(renderer, limit, extra_args=None):
    """Return Render.exe arguments after the executable, *without* scene path."""
    limit = validate_thread_limit(limit)
    if renderer not in RENDERER_CLI:
        raise ValueError("unsupported renderer %r" % (renderer,))
    extra = [str(arg) for arg in (extra_args or [])]
    args = list(RENDERER_CLI[renderer])
    if renderer == "arnold":
        args.extend(["-ai:threads", str(limit)])
    elif renderer == "vray":
        args.extend(["-threads", str(limit)])
    args.extend(extra)
    return args


def build_render_command(renderer, render_exe, scene_path, limit, extra_args=None):
    """Build the complete Render.exe command with the isolated scene last."""
    return [str(render_exe)] + renderer_arguments(
        renderer, limit, extra_args) + [str(scene_path)]


def _require_plugin(cmds, plugin):
    if not plugin:
        return
    try:
        if cmds.pluginInfo(plugin, query=True, loaded=True):
            return
    except Exception as exc:
        raise RuntimeError(
            "failed to query plugin %s: %s" % (plugin, exc)) from exc
    try:
        cmds.loadPlugin(plugin)
    except Exception as exc:
        raise RuntimeError(
            "required plugin %s is unavailable: %s" % (plugin, exc)) from exc
    try:
        loaded = bool(cmds.pluginInfo(plugin, query=True, loaded=True))
    except Exception as exc:
        raise RuntimeError(
            "failed to verify plugin %s after loading: %s" % (plugin, exc)
        ) from exc
    if not loaded:
        raise RuntimeError("plugin %s did not load" % plugin)


def _set_scene_attr(cmds, node, attr, value, expected_type=None):
    plug = "%s.%s" % (node, attr)
    if not cmds.objExists(plug):
        raise RuntimeError("required thread-limit attribute is missing: %s" % plug)
    try:
        if expected_type == "bool":
            cmds.setAttr(plug, bool(value))
        elif expected_type == "string":
            cmds.setAttr(plug, value, type="string")
        else:
            cmds.setAttr(plug, value)
    except Exception as exc:
        raise RuntimeError("failed to set %s: %s" % (plug, exc)) from exc
    try:
        actual = cmds.getAttr(plug)
    except Exception as exc:
        raise RuntimeError("failed to read back %s: %s" % (plug, exc)) from exc
    want = bool(value) if expected_type == "bool" else value
    if actual != want:
        raise RuntimeError(
            "thread-limit readback mismatch on %s: got %r want %r"
            % (plug, actual, want))
    return actual


def _configure_isolated_scene(cmds, renderer, limit, plugin=None):
    if renderer == "renderman":
        plugin_name = plugin or RENDERER_PLUGINS["renderman"]
        _require_plugin(cmds, plugin_name)
        plugin_path = None
        plugin_path_error = None
        try:
            plugin_path = cmds.pluginInfo(plugin_name, query=True, path=True)
        except Exception as exc:
            plugin_path_error = str(exc)
        description_dir, description_source, searched = (
            _resolve_renderman_description(
                env=os.environ, plugin_paths=[plugin_path] if plugin_path else None,
                cmds=cmds, plugin_name=plugin_name))
        hook = apply_renderman_hook(limit=limit, cmds=cmds)
        return {
            "hook": hook,
            "scene_readback": dict(hook["readback"]),
            "preflight_ok": True,
            "plugin_path": plugin_path,
            "plugin_path_error": plugin_path_error,
            "renderer_description_dir": description_dir,
            "renderer_description_source": description_source,
            "renderer_description_searched": searched,
        }
    if renderer == "arnold":
        _require_plugin(cmds, plugin or RENDERER_PLUGINS["arnold"])
        autodetect = _set_scene_attr(
            cmds, "defaultArnoldRenderOptions", "threads_autodetect", 0, "bool")
        threads = _set_scene_attr(
            cmds, "defaultArnoldRenderOptions", "threads", limit)
        return {
            "hook": None,
            "scene_readback": {
                "defaultArnoldRenderOptions.threads_autodetect": autodetect,
                "defaultArnoldRenderOptions.threads": threads,
            },
            "preflight_ok": True,
        }
    if renderer == "vray":
        _require_plugin(cmds, plugin or RENDERER_PLUGINS["vray"])
        threads = _set_scene_attr(cmds, "vraySettings", "sys_max_threads", limit)
        return {
            "hook": None,
            "scene_readback": {"vraySettings.sys_max_threads": threads},
            "preflight_ok": True,
        }
    if renderer == "redshift":
        return {
            "hook": None,
            "scene_readback": {},
            "preflight_ok": True,
            "environment_note": "REDSHIFT_CPUAFFINITY is applied to the render subprocess environment",
        }
    raise ValueError("unsupported renderer %r" % (renderer,))


def prepare_isolated_scene(source_scene, work_dir, limit=20,
                           renderer="renderman", plugin=None, cmds=None,
                           run_name=None):
    """Prepare and save an isolated scene copy with the thread limit applied.

    The source scene is copied without opening it for writing.  All attribute
    changes happen on the copy, which is saved as an isolated Maya ASCII scene
    under the new run directory.  Returns a JSON-serializable report.
    """
    limit = validate_thread_limit(limit)
    if renderer not in RENDERER_CLI:
        raise ValueError("unsupported renderer %r" % (renderer,))
    if cmds is None:
        import maya.cmds as cmds
    info = copy_scene_for_isolation(source_scene, work_dir, run_name=run_name)
    source = info["source_scene"]
    copy_path = info["copy_scene"]
    isolated_scene = info["isolated_scene"]
    if renderer in ("renderman", "arnold", "vray"):
        _require_plugin(cmds, plugin or RENDERER_PLUGINS[renderer])
    try:
        cmds.file(
            copy_path, open=True, force=True, executeScriptNodes=False,
            ignoreVersion=True)
    except Exception as exc:
        raise RuntimeError(
            "failed to open isolated scene copy %s: %s" % (copy_path, exc)) from exc
    settings = _configure_isolated_scene(cmds, renderer, limit, plugin=plugin)
    try:
        cmds.file(rename=isolated_scene)
        cmds.file(save=True, type="mayaAscii", force=True)
    except Exception as exc:
        raise RuntimeError(
            "failed to save isolated scene %s: %s" % (isolated_scene, exc)) from exc
    source_sha_after = sha256_file(source)
    if source_sha_after != info["source_sha256"]:
        raise RuntimeError("source scene changed while preparing isolated copy")
    renderer_cli = renderer_arguments(renderer, limit)
    return {
        "schema": REPORT_SCHEMA,
        "status": "prepared",
        "prepared_utc": now_utc(),
        "renderer": renderer,
        "plugin": plugin or RENDERER_PLUGINS.get(renderer),
        "plugin_path": settings.get("plugin_path"),
        "limit": limit,
        "source_scene": source,
        "source_sha256_before": info["source_sha256"],
        "source_sha256_after": source_sha_after,
        "source_scene_unchanged": source_sha_after == info["source_sha256"],
        "copy_scene": copy_path,
        "run_dir": info["run_dir"],
        "isolated_scene": isolated_scene,
        "isolated_sha256": sha256_file(isolated_scene),
        "hook": settings.get("hook"),
        "scene_readback": settings.get("scene_readback") or {},
        "preflight_ok": bool(settings.get("preflight_ok")),
        "renderer_description_dir": settings.get("renderer_description_dir"),
        "renderer_description_source": settings.get("renderer_description_source"),
        "environment": (
            {"REDSHIFT_CPUAFFINITY": str(limit)}
            if renderer == "redshift" else {}),
        "renderer_arguments": renderer_cli,
        "evidence_requirement": EVIDENCE_KIND[renderer],
        "note": (
            "Renderer readback and hook presence are preflight checks only; "
            "the actual render log/EXR thread evidence must also pass."),
    }


def read_json(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def write_json(path, payload):
    path = os.path.abspath(path)
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    temp = path + ".tmp"
    with open(temp, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=True)
        handle.write("\n")
    os.replace(temp, path)


def _is_within(path, root):
    path = os.path.normcase(os.path.realpath(os.path.abspath(path)))
    root = os.path.normcase(os.path.realpath(os.path.abspath(root)))
    try:
        return os.path.commonpath([path, root]) == root
    except ValueError:
        return False


def _preflight_prepared_report(report, renderer, limit):
    if not isinstance(report, dict) or report.get("schema") != REPORT_SCHEMA:
        raise RuntimeError("invalid isolated render report schema")
    if report.get("status") != "prepared":
        raise RuntimeError("isolated render report is not prepared")
    if report.get("renderer") != renderer:
        raise RuntimeError(
            "report renderer %r does not match %r" % (report.get("renderer"), renderer))
    if report.get("limit") != limit:
        raise RuntimeError(
            "report limit %r does not match %r" % (report.get("limit"), limit))
    if not report.get("source_scene_unchanged"):
        raise RuntimeError("report does not confirm the source scene was unchanged")
    isolated = report.get("isolated_scene")
    if not isolated or not os.path.isfile(isolated):
        raise RuntimeError("isolated scene is missing: %r" % (isolated,))
    if sha256_file(isolated) != report.get("isolated_sha256"):
        raise RuntimeError("isolated scene hash does not match the prepared report")
    run_dir = report.get("run_dir")
    if not run_dir or not _is_within(isolated, run_dir):
        raise RuntimeError("isolated scene is not inside its prepared run directory")
    source = report.get("source_scene")
    if source and os.path.isfile(source):
        if sha256_file(source) != report.get("source_sha256_before"):
            raise RuntimeError("source scene changed after isolation")
    if renderer == "renderman":
        hook = report.get("hook") or {}
        if hook.get("limit") != limit or not hook.get("hook_mel"):
            raise RuntimeError("RenderMan hook preflight data is missing")
        attrs = hook.get("attributes") or []
        readback = hook.get("readback") or {}
        if not attrs or any(readback.get(attr) != hook.get("hook_mel") for attr in attrs):
            raise RuntimeError("RenderMan hook readback is incomplete")
    elif renderer in ("arnold", "vray"):
        readback = report.get("scene_readback") or {}
        if not readback:
            raise RuntimeError("%s scene readback is missing" % renderer)
        if renderer == "arnold":
            if readback.get("defaultArnoldRenderOptions.threads_autodetect") not in (False, 0):
                raise RuntimeError("Arnold threads_autodetect readback is not disabled")
            if readback.get("defaultArnoldRenderOptions.threads") != limit:
                raise RuntimeError("Arnold threads readback does not match limit")
        else:
            if readback.get("vraySettings.sys_max_threads") != limit:
                raise RuntimeError("V-Ray sys_max_threads readback does not match limit")
    return isolated


def _kill_process_tree(pid):
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(int(pid)), "/T", "/F"],
                capture_output=True, text=True, timeout=30)
            return
        os.kill(int(pid), 9)
    except Exception:  # noqa: silent-fallback process cleanup is best effort after a violation
        return


def _log_text(path):
    if not os.path.isfile(path):
        return ""
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        return handle.read()


def render_log_counts(renderer, text):
    if renderer == "renderman":
        return [int(m.group(1)) for m in re.finditer(RENDERMAN_LOG_PATTERN, text or "")]
    if renderer == "redshift":
        return [int(m.group(1)) for m in re.finditer(REDSHIFT_LOG_PATTERN, text or "")]
    return []


def run_isolated_render(report_path, render_exe, log_path, exr_path=None,
                        oiiotool="oiiotool", extra_args=None, timeout=600.0,
                        base_env=None):
    """Launch Render.exe for a prepared isolated scene with thread checking.

    Only a prepared report whose isolated scene hash, source hash, and preflight
    readback still validate is accepted.  RenderMan/Redshift logs and
    Arnold/V-Ray EXR metadata must provide actual thread evidence; missing or
    over-limit evidence fails the run.  For RenderMan, the renderer description
    directory is resolved and placed on the child process's
    ``MAYA_RENDER_DESC_PATH`` before spawning; failure to resolve it refuses the
    launch before any process starts.
    """
    report = read_json(report_path)
    renderer = report.get("renderer")
    limit = validate_thread_limit(report.get("limit"))
    isolated_scene = _preflight_prepared_report(report, renderer, limit)
    if renderer in ("arnold", "vray") and not exr_path:
        raise RuntimeError(
            "%s requires --exr so rendered EXR thread metadata can be verified"
            % renderer)
    description_dir = None
    if renderer == "renderman":
        report_description = report.get("renderer_description_dir")
        if report_description:
            description_dir = _valid_description_dir(report_description)
        if not description_dir:
            env_for_lookup = os.environ if base_env is None else base_env
            plugin_paths = []
            if isinstance(report.get("plugin_path"), str) and report.get("plugin_path"):
                plugin_paths.append(report["plugin_path"])
            description_dir = require_renderman_description_dir(
                env=env_for_lookup, plugin_paths=plugin_paths or None)
        env = render_environment(
            renderer, limit, base_env=base_env, description_dir=description_dir)
    else:
        env = render_environment(renderer, limit, base_env=base_env)
    command = build_render_command(
        renderer, render_exe, isolated_scene, limit, extra_args=extra_args)
    log_path = os.path.abspath(log_path)
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    started = time.perf_counter()
    started_utc = now_utc()
    violation = None
    timed_out = False
    spawn_error = None
    returncode = None
    with open(log_path, "w", encoding="utf-8", errors="replace") as log_handle:
        log_handle.write(
            "COMMAND: %r\nCWD: %s\nSTARTED_UTC: %s\nLIMIT: %d\n\n"
            % (command, report.get("run_dir"), started_utc, limit))
        log_handle.flush()
        try:
            proc = subprocess.Popen(
                command, cwd=report.get("run_dir"), env=env,
                stdout=log_handle, stderr=subprocess.STDOUT)
        except Exception as exc:
            spawn_error = repr(exc)
            proc = None
        if proc is not None:
            while True:
                code = proc.poll()
                if code is not None:
                    returncode = code
                    break
                elapsed = time.perf_counter() - started
                if elapsed > timeout:
                    timed_out = True
                    _kill_process_tree(proc.pid)
                    try:
                        proc.wait(timeout=10)
                    except Exception:  # noqa: silent-fallback timed-out process is already terminated
                        returncode = None
                    break
                counts = render_log_counts(renderer, _log_text(log_path))
                if counts and any(count > limit for count in counts):
                    violation = (
                        "%s observed render threads %r exceeding limit %d; "
                        "terminating process tree" % (renderer, counts, limit))
                    _kill_process_tree(proc.pid)
                    try:
                        proc.wait(timeout=10)
                    except Exception:  # noqa: silent-fallback violated process is already terminated
                        returncode = proc.poll()
                    break
                time.sleep(0.25)
    elapsed = time.perf_counter() - started
    with open(log_path, "a", encoding="utf-8", errors="replace") as log_handle:
        log_handle.write(
            "\nFINISHED_UTC: %s ELAPSED_SEC: %.3f RC: %r TIMED_OUT: %s SPAWN_ERROR: %r\n"
            % (now_utc(), elapsed, returncode, timed_out, spawn_error))
        if violation:
            log_handle.write("THREAD_LIMIT_VIOLATION: %s\n" % violation)
    if renderer in ("renderman", "redshift"):
        evidence = validate_render_thread_evidence(
            renderer, _log_text(log_path), limit)
    else:
        evidence = query_exr_thread_evidence(
            exr_path, renderer, limit, oiiotool=oiiotool)
    if violation:
        evidence["ok"] = False
        evidence["reason"] = violation
    ok = (
        not spawn_error and not timed_out and returncode == 0
        and evidence.get("ok") and report.get("source_scene_unchanged")
    )
    return {
        "renderer": renderer,
        "limit": limit,
        "command": command,
        "run_dir": report.get("run_dir"),
        "isolated_scene": isolated_scene,
        "log_path": log_path,
        "exr_path": os.path.abspath(exr_path) if exr_path else None,
        "returncode": returncode,
        "timed_out": timed_out,
        "spawn_error": spawn_error,
        "elapsed_sec": round(elapsed, 3),
        "thread_limit_violation": violation,
        "thread_evidence": evidence,
        "ok": bool(ok),
    }


def _cli_prepare(args):
    import maya.standalone
    maya.standalone.initialize(name="python")
    report = prepare_isolated_scene(
        args.source_scene, args.work_dir, limit=args.limit,
        renderer=args.renderer, plugin=args.plugin, run_name=args.run_name)
    report_path = os.path.abspath(args.report)
    write_json(report_path, report)
    print("ISOLATED_SCENE_PREPARED %s" % report_path)
    return 0


def _cli_verify(args):
    with open(args.file, "r", encoding="utf-8", errors="replace") as handle:
        text = handle.read()
    evidence = validate_render_thread_evidence(args.renderer, text, args.limit)
    print(json.dumps(evidence, indent=2, ensure_ascii=True))
    return 0 if evidence.get("ok") else 1


def _cli_check_exr(args):
    evidence = query_exr_thread_evidence(
        args.exr, args.renderer, args.limit, oiiotool=args.oiiotool)
    print(json.dumps(evidence, indent=2, ensure_ascii=True))
    return 0 if evidence.get("ok") else 1


def _cli_run(args):
    report = read_json(args.report)
    result = run_isolated_render(
        args.report, args.render_exe, args.log, exr_path=args.exr,
        oiiotool=args.oiiotool, extra_args=args.extra_arg, timeout=args.timeout)
    print(json.dumps(result, indent=2, ensure_ascii=True))
    return 0 if result.get("ok") else 1


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    p_mel = subparsers.add_parser(
        "mel", help="print the self-contained RenderMan pre-render hook MEL")
    p_mel.add_argument("--limit", type=int, default=20)

    p_prepare = subparsers.add_parser(
        "prepare", help="copy a scene and configure the thread limit on the copy (mayapy)")
    p_prepare.add_argument("--source-scene", required=True)
    p_prepare.add_argument("--work-dir", required=True)
    p_prepare.add_argument("--limit", type=int, default=20)
    p_prepare.add_argument("--renderer", default="renderman", choices=sorted(RENDERER_CLI))
    p_prepare.add_argument("--plugin", default=None)
    p_prepare.add_argument("--run-name", default=None)
    p_prepare.add_argument("--report", required=True)

    p_verify = subparsers.add_parser(
        "verify", help="validate render thread evidence in a captured log")
    p_verify.add_argument("--renderer", required=True, choices=["renderman", "redshift"])
    p_verify.add_argument("--limit", type=int, default=20)
    p_verify.add_argument("--file", required=True)

    p_exr = subparsers.add_parser(
        "check-exr", help="validate Arnold/V-Ray EXR thread metadata")
    p_exr.add_argument("--renderer", required=True, choices=["arnold", "vray"])
    p_exr.add_argument("--limit", type=int, default=20)
    p_exr.add_argument("--exr", required=True)
    p_exr.add_argument("--oiiotool", default="oiiotool")

    p_run = subparsers.add_parser(
        "run", help="launch Render.exe for a prepared isolated scene with guards")
    p_run.add_argument("--report", required=True)
    p_run.add_argument("--render-exe", required=True)
    p_run.add_argument("--log", required=True)
    p_run.add_argument("--exr", default=None)
    p_run.add_argument("--oiiotool", default="oiiotool")
    p_run.add_argument("--timeout", type=float, default=600.0)
    p_run.add_argument("--extra-arg", action="append", default=[])
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "mel":
        print(thread_hook_mel(args.limit))
        return 0
    if args.command == "prepare":
        return _cli_prepare(args)
    if args.command == "verify":
        return _cli_verify(args)
    if args.command == "check-exr":
        return _cli_check_exr(args)
    if args.command == "run":
        return _cli_run(args)
    raise RuntimeError("unknown command %r" % (args.command,))


if __name__ == "__main__":
    sys.exit(main())
