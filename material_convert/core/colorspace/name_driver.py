"""Filename-based colorspace role matching.

Pure Python: this module never imports maya.cmds, so the NameDriver can run
in offline tools alongside the models.
"""

import os

from ..config.loader import ConfigLoader
from ..logger import get_logger
from ..texture.filename_match import ChannelMatcher, normalize_stem, token_matches
from .models import (
    DriverStatus,
    NameDriverResult,
    _result_from_roles,
    _role_for_channel_type,
)


class NameDriver:

    def __init__(self, config_loader=None, logger=None):
        self.config = config_loader or ConfigLoader()
        self.log = logger or get_logger()
        # Filename matching is shared with the Batch Builder scanner, so short
        # aliases (col/sss/nrm/...) count too — only as complete tokens.
        self._matcher = ChannelMatcher(self.config.get_texture_channels(),
                                       logger=self.log)
        #: Every alias, for callers that need to detect the ones a whole texture
        #: set shares (see ``core.texture.filename_match.shared_keywords``).
        self.aliases = self._matcher.aliases

    def match(self, file_path, ignore_aliases=()):
        """Match a file path to one or more colorspace roles from its basename.

        The matched texture channels are mapped to roles by their configured
        ``type`` (color -> srgb, data -> raw) and deduplicated, so two channels of
        the same role are one conclusion while different roles stay ambiguous.

        ``ignore_aliases`` are skipped: an alias shared by every file of a set
        (e.g. a ``_METALNESS`` suffix) is a property of the set, not evidence
        about this file.
        """
        if not file_path:
            return NameDriverResult(DriverStatus.NO_MATCH, [], "file path is empty",
                                    evidence_complete=False)
        filename = os.path.basename(file_path)
        if not filename:
            return NameDriverResult(DriverStatus.NO_MATCH, [], "no filename",
                                    evidence_complete=False)

        # Match the stem: a short alias (col/nrm/sss) at the very end would
        # otherwise be glued to the extension ("col.jpg") and never match.
        normalized = normalize_stem(os.path.splitext(filename)[0])
        ignore = set(ignore_aliases or ())
        roles = []
        for match in self._matcher.matches_normalized(normalized, ignore):
            token = normalized[match.span[0]:match.span[1]]
            if any(token_matches(token, ignored) for ignored in ignore):
                continue
            role = _role_for_channel_type(match.channel_type)
            if role not in roles:
                roles.append(role)

        status, roles, reason = _result_from_roles(
            roles,
            "no filename keyword matched",
            f"multiple roles matched: {', '.join(roles)}",
        )
        return NameDriverResult(status, roles, reason)
