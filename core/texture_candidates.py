"""Pure-Python data structures for the rich texture scan and editing model.

The legacy ``TextureScanner.scan`` output is kept unchanged; this module holds
the richer, stable-identifier representation used by the editable Batch
Builder preview.  Nothing here imports Maya or Qt.
"""

from dataclasses import dataclass, field


@dataclass
class TextureCandidate:
    """One source texture file (one component; future packed maps can expand)."""

    id: str
    path: str
    source_dir: str
    relative_dir: str
    relative_path: str
    filename: str
    stem: str
    channel: str = ""
    common_attr: str = ""
    options: dict = field(default_factory=dict)
    match_alias: str = ""
    match_basis: str = ""
    channel_type: str = ""
    bit_depth: int = 0
    resolution: int = 0
    bit_depth_declared: bool = False
    resolution_declared: bool = False
    priority: int = 0
    order: int = 0
    source_component: str = "0"
    group_id: str = ""
    base_name_hint: str = ""
    quality_source: str = "filename"


@dataclass
class TextureMaterialGroup:
    """A material grouping key and its original candidate membership."""

    id: str
    base_name: str
    display_name: str
    target_name: str
    relative_dir: str = ""
    candidate_ids: tuple = ()
    is_original: bool = True


@dataclass
class TextureScanResult:
    """Immutable result of :meth:`TextureScanner.scan_candidates`."""

    root: str = ""
    recursive: bool = False
    separate_by_directory: bool = False
    group_resolution_variants: bool = False
    standalone_bit_depths: tuple = ()
    candidates: dict = field(default_factory=dict)
    groups: list = field(default_factory=list)
    unparsed_ids: list = field(default_factory=list)
    channels: dict = field(default_factory=dict)

    @property
    def unparsed_paths(self):
        return [self.candidates[cid].path for cid in self.unparsed_ids
                if cid in self.candidates]


def channel_config_snapshot(channels):
    """Copy the channel fields the editing model needs from scanner config."""
    snapshot = {}
    for name, data in (channels or {}).items():
        if not isinstance(data, dict):
            continue
        snapshot[name] = {
            "common_attr": data.get("common_attr", ""),
            "type": data.get("type", ""),
            "invert": bool(data.get("invert")),
            "priority": data.get("priority", 0),
        }
    return snapshot


def channel_options(channel_data):
    """Derive texture options from a channel definition."""
    data = channel_data or {}
    options = {}
    if data.get("invert"):
        options["invert"] = True
    if data.get("type") in ("normal", "bump"):
        options["mode"] = data.get("type")
    return options
