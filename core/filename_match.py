"""Filename -> texture-channel matching, shared by the Batch Builder scanner and
the Colorspace name driver.

Pure logic only: nothing here scans a directory or touches Maya.  The channel
definitions come from ``config/texture_channels.json`` and are handed in by the
caller (``TextureScanner`` loads them itself, ``ColorSpaceMatcher`` gets them from
``ConfigLoader``), so both consumers match names by exactly the same rules.
"""

import math
import re
from dataclasses import dataclass
from functools import lru_cache

from core.logger import get_logger

#: An alias token shared by at least this fraction of a texture set is treated as
#: a set-wide suffix (part of the material name), not as the marker of that
#: file's channel.  A set whose files all end in e.g. ``_METALNESS`` would
#: otherwise be detected as metallic maps across the board.
_COMMON_TOKEN_RATIO = 0.6
#: "Shared by most files" only means something with enough files, and the token
#: must appear in at least this many of them.
_COMMON_TOKEN_MIN_FILES = 3

#: Bit depths a channel token may carry (glued ``nrm16`` or explicit ``16bit``).
_BIT_DEPTHS = (8, 16, 32)
#: ``16``-style and ``2k``-style numbers, standalone or glued to a token.
_RESOLUTION_RE = re.compile(r"(\d+)k$")
#: A numeric suffix glued to an alias: ``nrm16`` / ``rough4k``.
_GLUED_SUFFIX_RE = re.compile(r"\d+k?")


@lru_cache(maxsize=1)
def _default_aliases():
    """Standalone quality queries use the same aliases as a default scan."""
    from core.config_loader import ConfigLoader
    return ChannelMatcher(ConfigLoader().get_texture_channels()).aliases


def normalize_stem(name):
    """Lowercase a filename stem, turning separators into underscores.

    Dashes, spaces and parentheses all become ``_``, so ``(g000)`` and
    ``s050-g025`` split into the same tokens every consumer matches against and
    short aliases never match inside unrelated words.
    """
    return re.sub(r"[- ()]", "_", name.lower())


@lru_cache(maxsize=None)
def _underscore_pattern(alias):
    """Regex matching *alias* in a normalized stem with underscores ignored.

    The alias' own underscores are dropped first, so ``base_color`` and
    ``basecolor`` are the same token, and underscores are then allowed between
    the remaining characters (``met_allic`` matches ``metallic``).  Cached: the
    alias table is fixed and this runs once per file per alias.
    """
    cleaned = alias.replace("_", "")
    if not cleaned:
        return None
    return re.compile(r"_*".join(re.escape(char) for char in cleaned))


def find_alias(normalized, alias):
    """Return ``(start, end)`` of *alias* in *normalized*, or None.

    Priority:
    1. Exact token match (safe for short aliases).
    2. Token match with a numeric suffix glued on (``nrm16`` -> ``nrm``,
       ``rough4k`` -> ``rough``): texture libraries commonly append a bit depth
       or resolution to the channel token.
    3. Substring match ignoring underscores, only for longer aliases, and only
       when the alias is bounded by non-alphanumeric characters.
    """
    for match in re.finditer(r"[^_]+", normalized):
        token = match.group()
        start, end = match.span()

        if token == alias:
            return start, end

        suffix = token[len(alias):]
        if token.startswith(alias) and _GLUED_SUFFIX_RE.fullmatch(suffix):
            # The whole token is the match: the numeric suffix is part of it.
            return start, end

    if len(alias) < 4:
        return None

    pattern = _underscore_pattern(alias)
    if pattern is None:
        return None

    for match in pattern.finditer(normalized):
        start, end = match.span()
        before = normalized[start - 1] if start > 0 else ""
        after = normalized[end] if end < len(normalized) else ""

        if (not before.isalnum()) and (not after.isalnum()):
            return start, end

    return None


@dataclass(frozen=True)
class QualityInfo:
    """Filename-declared quality markers (never measured from pixel data)."""

    bit_depth: int = 0
    resolution: int = 0
    bit_depth_declared: bool = False
    resolution_declared: bool = False


def _glued_depth(token, known_aliases=None):
    match = re.fullmatch(r"([a-z][a-z0-9]*?)(\d+)", token)
    if not match:
        return 0
    prefix, digits = match.groups()
    value = int(digits)
    if value not in _BIT_DEPTHS:
        return 0
    aliases = _default_aliases() if known_aliases is None else known_aliases
    return value if prefix in aliases else 0


def quality_info(stem, standalone_bit_depths=(), known_aliases=None):
    """Extract filename-declared bit depth and resolution markers.

    ``nrm16`` / ``disp16`` glued to a channel alias and explicit ``16bit``
    tokens are recognised by default.  A bare ``_16`` token may be an asset
    number (``wood_16``), so it only counts when declared through
    ``standalone_bit_depths``.  Asset numbers such as ``004`` or ``45`` are
    never used as quality evidence.  Only filename markers are read; no image
    pixels or file headers are inspected.
    """
    allowed = set()
    for value in standalone_bit_depths or ():
        text = str(value).strip()
        if not text.isdigit():
            continue
        number = int(text)
        if number in _BIT_DEPTHS:
            allowed.add(number)
    depth = 0
    resolution = 0
    depth_declared = False
    resolution_declared = False
    tokens = normalize_stem(stem).split("_")
    for index, token in enumerate(tokens):
        if not token:
            continue
        explicit_bit = re.fullmatch(r"(8|16|32)bit", token)
        if explicit_bit:
            depth = max(depth, int(explicit_bit.group(1)))
            depth_declared = True
        elif (token in ("8", "16", "32") and index + 1 < len(tokens)
              and tokens[index + 1] == "bit"):
            depth = max(depth, int(token))
            depth_declared = True
        elif token.isdigit():
            value = int(token)
            if value in allowed and value in _BIT_DEPTHS:
                depth = max(depth, value)
                depth_declared = True
        else:
            glued = _glued_depth(token, known_aliases)
            if glued:
                depth = max(depth, glued)
                depth_declared = True
        match = _RESOLUTION_RE.search(token)
        if match:
            resolution = max(resolution, int(match.group(1)))
            resolution_declared = True
    return QualityInfo(
        bit_depth=depth,
        resolution=resolution,
        bit_depth_declared=depth_declared,
        resolution_declared=resolution_declared,
    )


def quality_key(stem, standalone_bit_depths=(), known_aliases=None):
    """``(bit_depth, resolution)`` parsed from a file stem; higher wins.

    Used to pick between several files of the same channel, whether the value is
    glued to the channel token (``nrm16``, ``nrm4k``), written explicitly
    (``16bit``) or a resolution token (``_2k``).  Bare numbers such as
    ``wood_16`` or ``asset004`` are not quality evidence unless explicitly
    declared.  Only *relative* values matter: candidates come from the same
    set, so numbers every file shares cancel out.
    """
    info = quality_info(
        stem,
        standalone_bit_depths=standalone_bit_depths,
        known_aliases=known_aliases,
    )
    return info.bit_depth, info.resolution


def strip_bit_depth_markers(base_name, standalone_bit_depths=()):
    """Remove recognised explicit bit-depth markers from a grouping key.

    Glued depth markers (``nrm16``) are already part of the channel alias span;
    explicit ``16bit`` tokens are always markers, while bare ``_16`` tokens are
    only removed when the caller explicitly declared that bit depth (otherwise
    they may be asset numbers and stay in the material name).
    """
    allowed = set()
    for value in standalone_bit_depths or ():
        text = str(value).strip()
        if not text.isdigit():
            continue
        number = int(text)
        if number in _BIT_DEPTHS:
            allowed.add(number)
    tokens = [token for token in (base_name or "").split("_") if token]
    kept = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if re.fullmatch(r"(8|16|32)bit", token, re.IGNORECASE):
            index += 1
            continue
        if (token.isdigit() and index + 1 < len(tokens)
                and tokens[index + 1].lower() == "bit"):
            index += 2
            continue
        if token.isdigit() and int(token) in allowed:
            index += 1
            continue
        kept.append(token)
        index += 1
    cleaned = "_".join(kept).strip("_")
    return cleaned or "Material"


def strip_resolution_markers(base_name):
    """Remove recognised resolution markers from a material grouping key.

    Only used when grouping resolution variants; candidate paths and original
    filenames are preserved.  Handles standalone tokens (``rock_2K``) and a
    marker glued to the trailing token (``rock2K``).
    """
    kept = []
    for token in (base_name or "").split("_"):
        if not token:
            continue
        if re.fullmatch(r"\d+k", token, re.IGNORECASE):
            continue
        match = re.fullmatch(r"(.+?)(\d+k)", token, re.IGNORECASE)
        if match:
            token = match.group(1)
        if token:
            kept.append(token)
    cleaned = "_".join(kept).strip("_")
    return cleaned or "Material"


def token_matches(token, keyword):
    """Whether a normalized *token* is *keyword* or *keyword* plus a glued number.

    ``nrm`` matches ``nrm`` and ``nrm16``; a bare letter matches ``g`` and
    ``g025``.  Used by :func:`shared_keywords` and by the scanner's manual
    ignore list, so both apply the same "letter + strength" rule.
    """
    if token == keyword:
        return True
    if not keyword:
        return False
    suffix = token[len(keyword):]
    return (token.startswith(keyword)
            and _GLUED_SUFFIX_RE.fullmatch(suffix) is not None)


def shared_keywords(stems, keywords, ratio=_COMMON_TOKEN_RATIO,
                    min_files=_COMMON_TOKEN_MIN_FILES):
    """Keywords shared by most of *stems*: set-wide suffixes, not file evidence.

    A texture set whose files all end in e.g. ``_METALNESS`` says nothing about
    an individual file, so such a keyword must not be used to classify it.  A
    keyword counts once per stem and only the given *keywords* are considered, so
    an asset name is never treated as common.  Returns an empty set for
    directories too small for "shared by most files" to mean anything.
    """
    total = len(stems)
    if total < min_files:
        return set()

    counts = {}
    for stem in stems:
        matched = set()
        for token in set(normalize_stem(stem).split("_")):
            for keyword in keywords:
                if keyword not in matched and token_matches(token, keyword):
                    matched.add(keyword)
        for keyword in matched:
            counts[keyword] = counts.get(keyword, 0) + 1

    threshold = max(min_files, math.ceil(ratio * total))
    return {keyword for keyword, count in counts.items() if count >= threshold}


@dataclass(frozen=True)
class ChannelMatch:
    """One texture channel matched by a file name."""

    channel: str
    common_attr: str
    channel_type: str
    alias: str
    span: tuple


class ChannelMatcher:
    """Which texture channels a file name matches.

    Knows nothing about the directory or the scene: callers decide what to do
    with the matches (the scanner picks one and derives a material name, the
    Colorspace name driver maps them to colorspace roles).
    """

    def __init__(self, channels, logger=None):
        self.log = logger or get_logger()
        self.channels = channels or {}
        self._candidates = self._compile_candidates()
        #: Distinct aliases, longest first (the tie-break order for matching).
        ordered = []
        for _channel_name, _channel_data, alias in self._candidates:
            if alias not in ordered:
                ordered.append(alias)
        self._aliases_by_length = tuple(ordered)
        #: The same aliases as a set, for membership tests.
        self.aliases = frozenset(ordered)

    def _compile_candidates(self):
        candidates = []
        for channel_name, channel_data in self.channels.items():
            if not isinstance(channel_data, dict):
                self.log.error(f"Texture channel '{channel_name}' is not an object; ignored",
                               source="ChannelMatcher")
                continue
            for alias in channel_data.get("aliases", []):
                alias_norm = alias.lower().replace("-", "").replace(" ", "")
                candidates.append((channel_name, channel_data, alias_norm))
        candidates.sort(key=lambda item: len(item[2]), reverse=True)
        return candidates

    def alias_of_token(self, token):
        """Alias matched by one normalized token, or None.

        Exact token equality first, then a numeric suffix glued to the alias
        (``nrm16`` -> ``nrm``).  Only token-bounded matches are considered, so
        short aliases stay safe.
        """
        if token in self.aliases:
            return token
        for name in self._aliases_by_length:
            suffix = token[len(name):]
            if token.startswith(name) and _GLUED_SUFFIX_RE.fullmatch(suffix):
                return name
        return None

    def matches_normalized(self, normalized, ignore_aliases=()):
        """Every channel *normalized* matches, longest alias first.

        ``ignore_aliases`` are skipped: they belong to the whole set (see
        :func:`shared_keywords`) and are not evidence about one file.
        """
        matches = []
        for channel_name, channel_data, alias_norm in self._candidates:
            if alias_norm in ignore_aliases:
                continue
            found = find_alias(normalized, alias_norm)
            if not found:
                continue
            matches.append(ChannelMatch(
                channel=channel_name,
                common_attr=channel_data.get("common_attr", ""),
                channel_type=channel_data.get("type", ""),
                alias=alias_norm,
                span=found,
            ))
        return matches

    def matches(self, stem, ignore_aliases=()):
        """Every channel *stem* matches, longest alias first."""
        return self.matches_normalized(normalize_stem(stem), ignore_aliases)
