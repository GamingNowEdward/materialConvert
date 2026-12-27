"""Read-only statistics for simple, static file textures.

Only the verified PNG subset participates. In particular, an RGB mask or an
independent alpha channel must never be mistaken for inverse metalness.
"""
from contextvars import ContextVar
from functools import wraps
import os
import struct
import zlib

import maya.cmds as cmds


_cache = ContextVar("texture_statistics", default=None)
_MAX_BYTES = 64 * 1024 * 1024


def texture_stats_scope(function):
    """Cache numeric summaries, never Maya plugs or pixel buffers, for one batch."""
    @wraps(function)
    def scoped(*args, **kwargs):
        token = _cache.set({})
        try:
            return function(*args, **kwargs)
        finally:
            _cache.reset(token)
    return scoped


def _unfilter(row, prev, stride, method):
    if method == 0:
        return
    if method not in (1, 2, 3, 4):
        raise ValueError("Invalid PNG filter")
    for i, byte in enumerate(row):
        left = row[i - stride] if i >= stride else 0
        up = prev[i]
        if method == 1:
            predict = left
        elif method == 2:
            predict = up
        elif method == 3:
            predict = (left + up) // 2
        else:
            corner = prev[i - stride] if i >= stride else 0
            a, b = abs(up - corner), abs(left - corner)
            c = abs(left + up - 2 * corner)
            predict = left if a <= b and a <= c else up if b <= c else corner
        row[i] = (byte + predict) & 255


def _png_mean(path, srgb):
    """Decode non-interlaced 8-bit RGB or 1/8-bit gray PNG, excluding alpha."""
    with open(path, "rb") as stream:
        if stream.read(8) != b"\x89PNG\r\n\x1a\n":
            raise ValueError("Expected a PNG image")
        compressed = bytearray()
        header = None
        while True:
            size, tag = struct.unpack(">I4s", stream.read(8))
            if stream.tell() + size + 4 > _MAX_BYTES:
                raise ValueError("PNG exceeds the statistics budget")
            data = stream.read(size)
            if len(data) != size or zlib.crc32(data, zlib.crc32(tag)) != struct.unpack(">I", stream.read(4))[0]:
                raise ValueError("Invalid PNG chunk")
            if tag == b"IHDR" and header is None:
                header = struct.unpack(">IIBBBBB", data)
            elif tag == b"IDAT":
                compressed.extend(data)
            elif tag == b"IEND":
                break
            elif tag in (b"tRNS", b"acTL", b"IHDR"):
                raise ValueError("Unsupported transparency, animation or duplicate header")
    if not header:
        raise ValueError("Missing PNG header")
    width, height, depth, kind, compression, filters, interlace = header
    if ((kind, depth) not in ((0, 1), (0, 8), (2, 8))
            or compression or filters or interlace or not width or not height):
        raise ValueError("Unsupported PNG format for metallic approximation")
    channels = 1 if kind == 0 else 3
    pitch = (width * channels * depth + 7) // 8
    size = (pitch + 1) * height
    if size > _MAX_BYTES or width * height > 4096 ** 2:
        raise ValueError("Decoded PNG exceeds the statistics budget")
    dec = zlib.decompressobj()
    raw = dec.decompress(compressed, size + 1)
    if not dec.eof or len(raw) != size:
        raise ValueError("Unexpected PNG payload length")
    previous = bytearray(pitch)
    totals = [0.] * channels
    lut = [x / 255 for x in range(256)]
    if srgb:
        lut = [x / 12.92 if x <= 0.04045 else ((x + .055) / 1.055) ** 2.4 for x in lut]
    for start in range(0, size, pitch + 1):
        row = bytearray(raw[start + 1:start + pitch + 1])
        _unfilter(row, previous, channels, raw[start])
        previous = row
        if depth == 1:
            totals[0] += bin(int.from_bytes(row, "big") >> (pitch * 8 - width)).count("1")
        else:
            for i in range(channels):
                totals[i] += sum(map(lut.__getitem__, row[i::channels]))
    means = tuple(x / (width * height) for x in totals)
    return (means * 3 if channels == 1 else means), channels


def _file_stats(plug):
    node, output = plug.split(".", 1)
    if cmds.nodeType(node) != "file" or output not in (
            "outColor", "outColorR", "outColorG", "outColorB", "outAlpha"):
        raise ValueError("Expected a direct file texture output")
    for attr, neutral in (("invert", False), ("useFrameExtension", False),
                          ("uvTilingMode", 0), ("alphaGain", 1), ("alphaOffset", 0),
                          ("colorGain", (1, 1, 1)), ("colorOffset", (0, 0, 0))):
        key = f"{node}.{attr}"
        value = cmds.getAttr(key)
        if isinstance(value, list) and value:
            value = value[0]
        if value != neutral or cmds.listConnections(key, source=True, destination=False):
            raise ValueError(f"Unsupported texture adjustment: {key}")
    for attr in ("fileTextureName", "colorSpace", "alphaIsLuminance"):
        if cmds.listConnections(f"{node}.{attr}", source=True, destination=False):
            raise ValueError(f"Driven texture setting: {node}.{attr}")
    path = cmds.getAttr(node + ".fileTextureName")
    if not path or not os.path.isabs(path):
        raise ValueError("Expected an absolute static texture path")
    space = cmds.getAttr(node + ".colorSpace").lower()
    srgb = space in ("srgb", "utility - srgb - texture", "srgb encoded rec.709 (srgb)")
    raw = space in ("raw", "utility - raw")
    if not (srgb or raw or space in ("acescg", "scene-linear rec.709-srgb")):
        raise ValueError(f"Unsupported texture color space: {space}")
    cache = _cache.get()
    key = (path, srgb)
    if cache is not None and key in cache:
        mean, channels = cache[key]
    else:
        mean, channels = _png_mean(path, srgb)
        if cache is not None:
            cache[key] = (mean, channels)
    if output == "outAlpha" and channels != 1:
        raise ValueError("Cannot infer alpha from RGB")
    scalar = mean[{"outColorG": 1, "outColorB": 2}.get(output, 0)]
    inverse = None
    if raw and channels == 1 and output == "outColorR":
        inverse = node + ".outTransparencyR"
    return {"mean": mean, "scalar": scalar, "inverse": inverse}


def read_texture_stats(plug):
    try:
        return _file_stats(plug)
    except (RuntimeError, OSError, struct.error, zlib.error, TypeError, AttributeError) as exc:
        raise ValueError(f"Could not inspect {plug}: {exc}") from exc
