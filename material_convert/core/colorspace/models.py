"""Pure-Python colorspace match result models and state enums.

This module imports only the standard library so the models and the
filename-based NameDriver remain usable outside Maya.
"""

from dataclasses import dataclass, field
from enum import Enum


class DriverStatus(Enum):
    MATCH = "MATCH"
    NO_MATCH = "NO_MATCH"
    AMBIGUOUS = "AMBIGUOUS"


class MatchState(Enum):
    MATCHED = "MATCHED"
    CONFLICT = "CONFLICT"
    AMBIGUOUS = "AMBIGUOUS"
    UNMATCHED = "UNMATCHED"
    INVALID = "INVALID"


@dataclass
class TraceResult:
    """Outcome of a downstream channel trace.

    ``complete`` False means the search hit its depth or node budget and the
    target set may be partial: "no conflicting channel found" must never be
    presented as "there is no conflicting channel".
    """

    targets: list = field(default_factory=list)
    complete: bool = True
    truncated: bool = False
    depth_limited: bool = False
    errors: list = field(default_factory=list)

    def __iter__(self):
        return iter(self.targets)

    def __len__(self):
        return len(self.targets)

    def __contains__(self, item):
        return item in self.targets

    def __eq__(self, other):
        # Keep list-style comparisons readable in tests and callers.
        if isinstance(other, (list, tuple)):
            return self.targets == list(other)
        return NotImplemented

    def __bool__(self):
        return bool(self.targets)


@dataclass
class NameDriverResult:
    status: DriverStatus = DriverStatus.NO_MATCH
    roles: list = field(default_factory=list)
    reason: str = ""
    evidence_complete: bool = True


@dataclass
class ChannelDriverResult:
    status: DriverStatus = DriverStatus.NO_MATCH
    roles: list = field(default_factory=list)
    reason: str = ""
    evidence_complete: bool = True
    truncated: bool = False
    depth_limited: bool = False
    errors: list = field(default_factory=list)


@dataclass
class MatchResult:
    file_node: str
    file_path: str
    actual_colorspace: str
    name_driver_result: NameDriverResult
    channel_driver_result: ChannelDriverResult
    prematch_colorspace: str
    state: MatchState
    diagnostic: str
    evidence_complete: bool = True


def _role_for_channel_type(channel_type):
    """Colorspace role of a texture channel, from ``texture_channels.json``.

    Color channels carry colour data (srgb); every data channel (float / normal /
    bump / displacement) is raw.
    """
    return "srgb" if channel_type == "color" else "raw"


def _result_from_roles(roles, no_match_reason, ambiguous_reason):
    """Reduce a collected role list to a driver result.

    0 roles -> NO_MATCH, 1 role -> MATCH, more -> AMBIGUOUS.
    """
    roles = list(roles)
    if not roles:
        return DriverStatus.NO_MATCH, roles, no_match_reason
    if len(roles) == 1:
        return DriverStatus.MATCH, roles, ""
    return DriverStatus.AMBIGUOUS, roles, ambiguous_reason
