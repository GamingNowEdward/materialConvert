"""Colorspace matching package (models, drivers, resolver, matcher).

Names are resolved lazily so importing the pure models or ``NameDriver`` never
loads ``maya.cmds`` through the scene-aware modules.
"""

from .models import (
    ChannelDriverResult, DriverStatus, MatchResult, MatchState, NameDriverResult,
    TraceResult,
)
from .name_driver import NameDriver

__all__ = [
    "ChannelDriver", "ChannelDriverResult", "ColorSpaceMatcher", "ColorSpaceResolver",
    "DriverStatus", "MatchResult", "MatchState", "NameDriver", "NameDriverResult",
    "TraceResult",
]


def __getattr__(name):
    if name == "ChannelDriver":
        from .channel_driver import ChannelDriver as value
    elif name == "ColorSpaceResolver":
        from .resolver import ColorSpaceResolver as value
    elif name == "ColorSpaceMatcher":
        from .matcher import ColorSpaceMatcher as value
    else:
        raise AttributeError(name)
    globals()[name] = value
    return value


def __dir__():
    return sorted(set(globals()) | set(__all__))
