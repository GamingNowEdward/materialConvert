"""Editable Batch Builder state over an immutable texture scan result.

Only this module owns manual decisions (selection, ignore, channel/group
assignment, rename) and undo history.  The original scan data is never edited;
each decision is a small overlay so undo entries stay compact.  Derived group
states are cached and invalidated per affected group, and a single reselect
never rescans the directory or rebuilds unrelated groups.
"""

import os
from dataclasses import dataclass, field

from core.texture_candidates import channel_options

NEW_GROUP = "__new_group__"


@dataclass
class ChannelState:
    common_attr: str
    candidate_ids: list
    recommended_id: str = None
    chosen_id: str = None
    explicit_id: str = None
    unresolved: bool = False

    @property
    def resolved(self):
        return not self.unresolved

    @property
    def candidate_count(self):
        return len(self.candidate_ids)


@dataclass
class GroupState:
    group_id: str
    base_name: str
    display_name: str
    target_name: str
    relative_dir: str = ""
    channels: dict = field(default_factory=dict)
    ignored_ids: list = field(default_factory=list)
    member_ids: list = field(default_factory=list)

    @property
    def unresolved_count(self):
        return sum(1 for state in self.channels.values() if state.unresolved)

    @property
    def unresolved_channels(self):
        return [attr for attr, state in self.channels.items()
                if state.unresolved]

    @property
    def has_channels(self):
        return bool(self.channels)

    @property
    def buildable(self):
        return bool(self.channels)

    def adopted_recommended(self):
        return [attr for attr, state in self.channels.items()
                if state.unresolved and state.chosen_id]


@dataclass(frozen=True)
class ScanRow:
    kind: str
    group_id: str
    common_attr: str
    candidate_id: str
    material: str
    target_name: str
    channel: str
    path: str
    filename: str
    decision: str
    unresolved: bool = False
    ignored: bool = False
    edited: bool = False
    selected: bool = False
    recommended: bool = False

    def search_text(self):
        return " ".join((
            self.material, self.target_name, self.channel,
            self.path, self.filename, self.decision,
        )).lower()


@dataclass(frozen=True)
class MissingFile:
    group_id: str
    material: str
    common_attr: str
    channel: str
    candidate_id: str
    path: str


@dataclass
class BuildPlan:
    materials: list = field(default_factory=list)
    group_ids: list = field(default_factory=list)
    skipped_conflicts: list = field(default_factory=list)
    skipped_missing: list = field(default_factory=list)
    skipped_empty: list = field(default_factory=list)
    adopted_recommended: list = field(default_factory=list)
    missing_files: list = field(default_factory=list)
    issues: dict = field(default_factory=dict)
    frozen_selections: list = field(default_factory=list)

    @property
    def adopted_recommended_count(self):
        return len(self.adopted_recommended)

    @property
    def missing_group_ids(self):
        return list(dict.fromkeys(item.group_id for item in self.missing_files))


@dataclass
class _UndoEntry:
    label: str
    changes: tuple


class TextureScanModel:
    """Mutable decisions layered over a :class:`TextureScanResult`."""

    def __init__(self, dataset):
        self.dataset = dataset
        self._channels = dict(getattr(dataset, "channels", {}) or {})
        self._candidates = dict(getattr(dataset, "candidates", {}) or {})
        self._ignored = set()
        self._selections = {}
        self._assignments = {}
        self._renames = {}
        self._group_info = {}
        self._group_members = {}
        self._group_order = []
        self._current_group = {cid: None for cid in self._candidates}
        for group in getattr(dataset, "groups", []) or []:
            self._group_info[group.id] = {
                "base_name": group.base_name,
                "display_name": group.display_name,
                "target_name": group.target_name,
                "relative_dir": group.relative_dir,
                "is_original": True,
            }
            self._group_members[group.id] = list(group.candidate_ids)
            self._group_order.append(group.id)
            for cid in group.candidate_ids:
                if cid in self._candidates:
                    self._current_group[cid] = group.id
        self._group_cache = {}
        self._undo_stack = []

    # ------------------------------------------------------------------ #
    # Queries
    # ------------------------------------------------------------------ #

    def channel_names(self):
        return list(self._channels.keys())

    def channel_definition(self, channel_name):
        return dict(self._channels.get(channel_name, {}))

    def candidate(self, candidate_id):
        return self._candidates.get(candidate_id)

    def is_ignored(self, candidate_id):
        return candidate_id in self._ignored

    def candidate_fields(self, candidate_id):
        if candidate_id not in self._candidates:
            raise ValueError(f"Unknown texture candidate: {candidate_id}")
        return self._fields(candidate_id)

    def _fields(self, candidate_id):
        candidate = self._candidates[candidate_id]
        override = self._assignments.get(candidate_id) or {}
        channel = override.get("channel", candidate.channel)
        common_attr = override.get("common_attr", candidate.common_attr)
        options = (override["options"] if "options" in override
                   else candidate.options)
        priority = override.get("priority", candidate.priority)
        channel_type = override.get("channel_type", candidate.channel_type)
        group_id = override.get("group_id", candidate.group_id) or None
        return {
            "channel": channel,
            "common_attr": common_attr,
            "options": dict(options or {}),
            "priority": priority,
            "channel_type": channel_type,
            "group_id": group_id,
        }

    def _group_for_override(self, candidate_id, override):
        if override and override.get("group_id"):
            return override["group_id"]
        return self._candidates[candidate_id].group_id or None

    def group_ids(self):
        return [gid for gid in self._group_order
                if gid in self._group_info
                and self._group_members.get(gid)]

    def group_state(self, group_id):
        cached = self._group_cache.get(group_id)
        if cached is not None:
            return cached
        info = self._group_info.get(group_id)
        if info is None:
            return None
        members = sorted(
            (cid for cid in self._group_members.get(group_id, [])
             if cid in self._candidates),
            key=lambda cid: self._candidates[cid].order,
        )
        ignored_ids = [cid for cid in members if cid in self._ignored]
        active_by_attr = {}
        for cid in members:
            if cid in self._ignored:
                continue
            fields = self._fields(cid)
            attr = fields["common_attr"]
            if not attr:
                continue
            active_by_attr.setdefault(attr, []).append(cid)

        channels = {}
        for attr, ids in active_by_attr.items():
            best = ids[0]
            for cid in ids[1:]:
                if self._candidate_better(cid, best):
                    best = cid
            explicit = self._selections.get((group_id, attr))
            if explicit not in ids:
                explicit = None
            if len(ids) == 1:
                chosen = ids[0]
                unresolved = False
            elif explicit is not None:
                chosen = explicit
                unresolved = False
            else:
                chosen = best
                unresolved = True
            channels[attr] = ChannelState(
                common_attr=attr,
                candidate_ids=list(ids),
                recommended_id=best,
                chosen_id=chosen,
                explicit_id=explicit,
                unresolved=unresolved,
            )

        target_name = self._renames.get(group_id, info["target_name"])
        state = GroupState(
            group_id=group_id,
            base_name=info["base_name"],
            display_name=info["display_name"],
            target_name=target_name,
            relative_dir=info.get("relative_dir", ""),
            channels=channels,
            ignored_ids=ignored_ids,
            member_ids=members,
        )
        self._group_cache[group_id] = state
        return state

    def states(self):
        result = []
        for group_id in self.group_ids():
            state = self.group_state(group_id)
            if state is not None:
                result.append(state)
        return result

    def _candidate_better(self, candidate_id, other_id):
        candidate = self._candidates[candidate_id]
        other = self._candidates[other_id]
        a_fields = self._fields(candidate_id)
        b_fields = self._fields(other_id)
        key_a = (candidate.bit_depth, candidate.resolution,
                 a_fields["priority"])
        key_b = (other.bit_depth, other.resolution, b_fields["priority"])
        if key_a != key_b:
            return key_a > key_b
        return candidate.order < other.order

    def recommendation_reason(self, group_id, common_attr):
        """Human-readable reason for the automatic recommendation in a channel."""
        state = self.group_state(group_id)
        if state is None:
            return ""
        channel = state.channels.get(common_attr)
        if channel is None or len(channel.candidate_ids) < 2:
            return "Only available candidate"
        best_id = channel.recommended_id
        best = self._candidates[best_id]
        best_fields = self._fields(best_id)
        others = [cid for cid in channel.candidate_ids if cid != best_id]
        other_id = others[0]
        for cid in others[1:]:
            if self._candidate_better(cid, other_id):
                other_id = cid
        other = self._candidates[other_id]
        other_fields = self._fields(other_id)
        if best.bit_depth != other.bit_depth:
            return (f"Higher declared bit depth "
                    f"({best.bit_depth}-bit vs {other.bit_depth}-bit)")
        if best.resolution != other.resolution:
            def _res(value):
                return f"{value}K" if value else "unspecified"
            return (f"Higher declared resolution "
                    f"({_res(best.resolution)} vs {_res(other.resolution)})")
        if best_fields["priority"] != other_fields["priority"]:
            return (f"Channel priority "
                    f"({best_fields['channel']} over {other_fields['channel']})")
        return "Deterministic filename order"

    def group_issues(self, group_id):
        state = self.group_state(group_id)
        if state is None:
            return []
        by_resolution = {}
        for attr, channel in state.channels.items():
            cid = channel.chosen_id
            if not cid:
                continue
            candidate = self._candidates[cid]
            fields = self._fields(cid)
            resolution = candidate.resolution
            by_resolution.setdefault(resolution, []).append({
                "common_attr": attr,
                "channel": fields["channel"],
                "candidate_id": cid,
                "path": candidate.path,
                "resolution": resolution,
            })
        issues = []
        if len(by_resolution) > 1:
            issues.append({
                "code": "mixed_resolution",
                "resolutions": sorted(by_resolution.keys()),
                "by_resolution": {
                    (f"{res}K" if res else "unspecified"): entries
                    for res, entries in by_resolution.items()
                },
            })
        return issues

    def rows(self):
        rows = []
        for state in self.states():
            group_id = state.group_id
            renamed = group_id in self._renames
            for cid in state.member_ids:
                candidate = self._candidates[cid]
                fields = self._fields(cid)
                attr = fields["common_attr"]
                channel_name = fields["channel"] or attr or "—"
                if cid in self._ignored:
                    rows.append(ScanRow(
                        kind="candidate",
                        group_id=group_id,
                        common_attr=attr,
                        candidate_id=cid,
                        material=state.display_name,
                        target_name=state.target_name,
                        channel=channel_name,
                        path=candidate.path,
                        filename=candidate.filename,
                        decision="Ignored",
                        ignored=True,
                        edited=True,
                    ))
                    continue
                channel = state.channels.get(attr)
                if channel is None:
                    continue
                if channel.unresolved:
                    decision = ("Recommended"
                                if cid == channel.recommended_id
                                else "Alternative")
                elif channel.explicit_id == cid:
                    decision = "Selected"
                elif len(channel.candidate_ids) == 1:
                    decision = "Auto"
                else:
                    decision = "Alternative"
                edited = (
                    cid in self._assignments
                    or channel.explicit_id == cid
                    or renamed
                )
                rows.append(ScanRow(
                    kind="candidate",
                    group_id=group_id,
                    common_attr=attr,
                    candidate_id=cid,
                    material=state.display_name,
                    target_name=state.target_name,
                    channel=channel_name,
                    path=candidate.path,
                    filename=candidate.filename,
                    decision=decision,
                    unresolved=channel.unresolved,
                    ignored=False,
                    edited=edited,
                    selected=(cid == channel.chosen_id),
                    recommended=(cid == channel.recommended_id),
                ))

        for cid in getattr(self.dataset, "unparsed_ids", []) or []:
            if self._current_group.get(cid) is not None:
                continue
            candidate = self._candidates.get(cid)
            if candidate is None:
                continue
            ignored = cid in self._ignored
            rows.append(ScanRow(
                kind="unparsed",
                group_id="",
                common_attr="",
                candidate_id=cid,
                material="—",
                target_name="",
                channel="—",
                path=candidate.path,
                filename=candidate.filename,
                decision="Ignored" if ignored else "Unparsed",
                ignored=ignored,
                edited=ignored,
            ))
        return rows

    def filtered_rows(self, filter_name="all", search=""):
        rows = self.rows()
        if filter_name == "unresolved":
            rows = [row for row in rows if row.unresolved]
        elif filter_name == "unparsed":
            rows = [row for row in rows if row.kind == "unparsed" and not row.ignored]
        elif filter_name == "edited":
            rows = [row for row in rows if row.edited]
        query = (search or "").strip().lower()
        if query:
            rows = [row for row in rows if query in row.search_text()]
        return rows

    def stats(self):
        states = self.states()
        rows = self.rows()
        unparsed = 0
        for cid in getattr(self.dataset, "unparsed_ids", []) or []:
            if (self._current_group.get(cid) is None
                    and cid not in self._ignored):
                unparsed += 1
        return {
            "groups": len(states),
            "unresolved_channels": sum(s.unresolved_count for s in states),
            "unresolved_groups": sum(1 for s in states if s.unresolved_count),
            "unparsed": unparsed,
            "edited": sum(1 for row in rows if row.edited),
            "buildable": sum(1 for s in states if s.buildable),
            "buildable_skip_conflicts": sum(
                1 for s in states if s.buildable and not s.unresolved_count),
        }

    # ------------------------------------------------------------------ #
    # Edits (all recorded as compact deltas)
    # ------------------------------------------------------------------ #

    @staticmethod
    def _clone(value):
        if isinstance(value, dict):
            return {key: (dict(item) if isinstance(item, dict) else item)
                    for key, item in value.items()}
        return value

    def _change(self, kind, key, before, after):
        return (kind, key, self._clone(before), self._clone(after))

    def _invalidate(self, group_id):
        if group_id:
            self._group_cache.pop(group_id, None)

    def _apply_single(self, kind, key, value):
        if kind == "ignored":
            if value:
                self._ignored.add(key)
            else:
                self._ignored.discard(key)
            self._invalidate(self._current_group.get(key))
            return
        if kind == "selection":
            group_id = key[0]
            if value is None:
                self._selections.pop(key, None)
            else:
                self._selections[key] = value
            self._invalidate(group_id)
            return
        if kind == "assignment":
            candidate_id = key
            old_group = self._current_group.get(candidate_id)
            if value is None:
                self._assignments.pop(candidate_id, None)
            else:
                self._assignments[candidate_id] = self._clone(value)
            new_group = self._group_for_override(
                candidate_id, self._assignments.get(candidate_id))
            self._current_group[candidate_id] = new_group
            if old_group != new_group:
                if old_group in self._group_members:
                    members = self._group_members[old_group]
                    if candidate_id in members:
                        members.remove(candidate_id)
                if new_group:
                    members = self._group_members.setdefault(new_group, [])
                    if candidate_id not in members:
                        members.append(candidate_id)
            self._invalidate(old_group)
            self._invalidate(new_group)
            return
        if kind == "rename":
            if value is None:
                self._renames.pop(key, None)
            else:
                self._renames[key] = value
            self._invalidate(key)
            return
        if kind == "group_info":
            if value is None:
                self._group_info.pop(key, None)
                self._group_members.pop(key, None)
                if key in self._group_order:
                    self._group_order.remove(key)
            else:
                self._group_info[key] = self._clone(value)
                self._group_members.setdefault(key, [])
                if key not in self._group_order:
                    self._group_order.append(key)
            self._invalidate(key)
            return
        raise ValueError(f"Unknown model change: {kind}")

    def _push_operation(self, label, changes):
        if not changes:
            return False
        changes = [self._change(kind, key, before, after)
                   for kind, key, before, after in changes]
        for kind, key, _before, after in changes:
            self._apply_single(kind, key, after)
        self._undo_stack.append(_UndoEntry(label, tuple(changes)))
        return True

    def _group_change_for_new(self, candidate_id):
        group_id = f"new:{candidate_id}"
        index = 2
        while group_id in self._group_info:
            group_id = f"new:{candidate_id}:{index}"
            index += 1
        candidate = self._candidates[candidate_id]
        base_name = ""
        original = candidate.group_id
        if original and original in self._group_info:
            base_name = self._group_info[original]["base_name"]
        if not base_name:
            base_name = candidate.base_name_hint or candidate.stem or "Material"
        relative_dir = (candidate.relative_dir
                        if getattr(self.dataset, "separate_by_directory", False)
                        else "")
        display_name = (f"{relative_dir}/{base_name}"
                        if relative_dir else base_name)
        used = {
            (self._renames.get(gid, info["target_name"]) or "").lower()
            for gid, info in self._group_info.items()
            if self._group_members.get(gid)
        }
        target_name = base_name
        suffix = 2
        while target_name.lower() in used:
            target_name = f"{base_name}_{suffix}"
            suffix += 1
        info = {
            "base_name": base_name,
            "display_name": display_name,
            "target_name": target_name,
            "relative_dir": relative_dir,
            "is_original": False,
        }
        change = self._change("group_info", group_id, None, info)
        return group_id, [change]

    def use_candidate(self, candidate_id):
        if candidate_id not in self._candidates:
            raise ValueError(f"Unknown texture candidate: {candidate_id}")
        if candidate_id in self._ignored:
            raise ValueError("Cannot use an ignored file; restore it first.")
        fields = self._fields(candidate_id)
        group_id = self._current_group.get(candidate_id)
        attr = fields["common_attr"]
        if not group_id or not attr:
            raise ValueError(
                "Assign a channel to an unparsed file before using it.")
        key = (group_id, attr)
        before = self._selections.get(key)
        if before == candidate_id:
            return False
        changes = [("selection", key, before, candidate_id)]
        return self._push_operation("Use texture", changes)

    def ignore_candidate(self, candidate_id):
        if candidate_id not in self._candidates:
            raise ValueError(f"Unknown texture candidate: {candidate_id}")
        if candidate_id in self._ignored:
            return False
        changes = []
        group_id = self._current_group.get(candidate_id)
        attr = self._fields(candidate_id)["common_attr"]
        if group_id and attr:
            key = (group_id, attr)
            if self._selections.get(key) == candidate_id:
                changes.append(("selection", key, candidate_id, None))
        changes.append(("ignored", candidate_id, False, True))
        return self._push_operation("Ignore candidate", changes)

    def restore_candidate(self, candidate_id):
        if candidate_id not in self._candidates:
            raise ValueError(f"Unknown texture candidate: {candidate_id}")
        if candidate_id not in self._ignored:
            return False
        changes = [("ignored", candidate_id, True, False)]
        return self._push_operation("Restore candidate", changes)

    def reset_channel(self, group_id, common_attr):
        key = (group_id, common_attr)
        before = self._selections.get(key)
        if before is None:
            return False
        changes = [("selection", key, before, None)]
        return self._push_operation("Reset channel", changes)

    def rename_material(self, group_id, new_name):
        info = self._group_info.get(group_id)
        if info is None:
            raise ValueError(f"Unknown material group: {group_id}")
        name = (new_name or "").strip()
        if not name:
            raise ValueError("Material name cannot be empty.")
        current = self._renames.get(group_id, info["target_name"])
        if name == current:
            return False
        for other_id, other_info in self._group_info.items():
            if other_id == group_id or not self._group_members.get(other_id):
                continue
            other_name = self._renames.get(other_id, other_info["target_name"])
            if other_name.lower() == name.lower():
                raise ValueError(
                    f"Material name '{name}' already exists; "
                    "rename cannot merge materials.")
        before = self._renames.get(group_id)
        after = None if name == info["target_name"] else name
        changes = [("rename", group_id, before, after)]
        return self._push_operation("Rename material", changes)

    def assign_channel(self, candidate_id, channel, group_id=None,
                       create_new=False):
        if candidate_id not in self._candidates:
            raise ValueError(f"Unknown texture candidate: {candidate_id}")
        if candidate_id in self._ignored:
            raise ValueError("Cannot assign an ignored file; restore it first.")
        if channel not in self._channels:
            raise ValueError(f"Unknown texture channel: {channel}")
        channel_info = self._channels[channel]
        common_attr = channel_info.get("common_attr", "")
        if not common_attr:
            raise ValueError(f"Texture channel {channel} has no common_attr")

        candidate = self._candidates[candidate_id]
        current_group = self._current_group.get(candidate_id)
        changes = []
        target_group = group_id
        created_group = False
        if (create_new or target_group == NEW_GROUP
                or (target_group is None and current_group is None)):
            new_group, group_changes = self._group_change_for_new(candidate_id)
            changes.extend(group_changes)
            created_group = bool(group_changes)
            target_group = new_group
        elif target_group is None:
            target_group = current_group
        if (target_group is None
                or (target_group not in self._group_info and not created_group)):
            raise ValueError(f"Unknown material group: {target_group}")

        old_override = self._assignments.get(candidate_id)
        old_fields = self._fields(candidate_id)
        new_override = {}
        if (channel != candidate.channel
                or common_attr != candidate.common_attr):
            new_override.update({
                "channel": channel,
                "common_attr": common_attr,
                "options": channel_options(channel_info),
                "priority": channel_info.get("priority", 0),
                "channel_type": channel_info.get("type", ""),
                "alias": "",
            })
        if target_group != candidate.group_id:
            new_override["group_id"] = target_group

        old_norm = self._clone(old_override) if old_override else None
        new_norm = self._clone(new_override) if new_override else None
        if old_norm == new_norm:
            return False

        old_group = current_group
        old_attr = old_fields["common_attr"]
        if old_group and old_attr:
            key = (old_group, old_attr)
            if (self._selections.get(key) == candidate_id
                    and (old_group != target_group
                         or old_attr != common_attr)):
                changes.append(("selection", key, candidate_id, None))
        # A previous confirmation did not cover this newly assigned alternative.
        target_key = (target_group, common_attr)
        confirmed = self._selections.get(target_key)
        if confirmed and target_key != (old_group, old_attr):
            changes.append(("selection", target_key, confirmed, None))
        changes.append(("assignment", candidate_id, old_override, new_override))
        return self._push_operation("Assign channel", changes)

    def assign_group(self, candidate_id, group_id=None, create_new=False):
        if candidate_id not in self._candidates:
            raise ValueError(f"Unknown texture candidate: {candidate_id}")
        fields = self._fields(candidate_id)
        channel = fields["channel"]
        if not channel:
            raise ValueError("Assign a channel before moving this file.")
        return self.assign_channel(
            candidate_id, channel, group_id=group_id, create_new=create_new)

    def can_undo(self):
        return bool(self._undo_stack)

    def undo_label(self):
        return self._undo_stack[-1].label if self._undo_stack else ""

    def undo(self):
        if not self._undo_stack:
            return None
        entry = self._undo_stack.pop()
        for kind, key, before, _after in reversed(entry.changes):
            self._apply_single(kind, key, before)
        return entry.label

    def has_edits(self):
        return bool(self._ignored or self._selections
                    or self._assignments or self._renames)

    # ------------------------------------------------------------------ #
    # Frozen build input
    # ------------------------------------------------------------------ #

    def build_plan(self, group_ids=None, skip_conflicts=False,
                   check_files=True):
        if group_ids is None:
            requested = self.group_ids()
        else:
            wanted = set(group_ids)
            requested = [gid for gid in self.group_ids() if gid in wanted]

        plan = BuildPlan()
        for group_id in requested:
            state = self.group_state(group_id)
            if state is None:
                continue
            if not state.channels:
                plan.skipped_empty.append(group_id)
                continue
            unresolved = [attr for attr, channel in state.channels.items()
                          if channel.unresolved]
            if skip_conflicts and unresolved:
                plan.skipped_conflicts.append(group_id)
                continue

            channels = {}
            missing = []
            adopted = []
            selections = []
            order = []
            for attr, channel in state.channels.items():
                cid = channel.chosen_id
                if not cid:
                    continue
                candidate = self._candidates[cid]
                fields = self._fields(cid)
                path = candidate.path
                if check_files and not os.path.isfile(path):
                    missing.append(MissingFile(
                        group_id=group_id,
                        material=state.target_name,
                        common_attr=attr,
                        channel=fields["channel"],
                        candidate_id=cid,
                        path=path,
                    ))
                    continue
                if channel.unresolved:
                    adopted.append({
                        "group_id": group_id,
                        "material": state.target_name,
                        "common_attr": attr,
                        "channel": fields["channel"],
                        "candidate_id": cid,
                        "path": path,
                    })
                channels[attr] = {
                    "channel": fields["channel"],
                    "path": path,
                    "options": dict(fields["options"]),
                }
                selections.append({
                    "group_id": group_id,
                    "common_attr": attr,
                    "candidate_id": cid,
                    "channel": fields["channel"],
                    "path": path,
                    "options": dict(fields["options"]),
                })
                order.append((attr, cid))

            if missing:
                plan.missing_files.extend(missing)
                plan.skipped_missing.append(group_id)
                continue
            if not channels:
                plan.skipped_empty.append(group_id)
                continue

            by_resolution = {}
            for attr, cid in order:
                resolution = self._candidates[cid].resolution
                fields = self._fields(cid)
                by_resolution.setdefault(resolution, []).append({
                    "common_attr": attr,
                    "channel": fields["channel"],
                    "candidate_id": cid,
                    "resolution": resolution,
                })
            if len(by_resolution) > 1:
                plan.issues.setdefault(group_id, []).append({
                    "code": "mixed_resolution",
                    "resolutions": sorted(by_resolution.keys()),
                    "by_resolution": {
                        (f"{res}K" if res else "unspecified"): entries
                        for res, entries in by_resolution.items()
                    },
                })
            plan.materials.append({
                "name": state.target_name,
                "channels": channels,
            })
            plan.group_ids.append(group_id)
            plan.adopted_recommended.extend(adopted)
            plan.frozen_selections.extend(selections)
        return plan
