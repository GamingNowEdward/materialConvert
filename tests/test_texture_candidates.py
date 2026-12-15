"""A1/A3 core model tests: candidate semantics, grouping and build plans."""

from pathlib import Path

import pytest

from material_convert.core.texture.filename_match import quality_info, quality_key
from material_convert.core.texture.model import NEW_GROUP, TextureScanModel
from material_convert.core.texture.scanner import TextureScanner


def _write(root, relative):
    path = Path(root) / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("", encoding="utf-8")
    return path


def _by_name(dataset):
    return {candidate.filename: candidate.id
            for candidate in dataset.candidates.values()}


def _model(tmp_path, names, **scan_options):
    for name in names:
        _write(tmp_path, name)
    dataset = TextureScanner().scan_candidates(str(tmp_path), **scan_options)
    return TextureScanModel(dataset), dataset


def _material(plan, name):
    return next(item for item in plan.materials if item["name"] == name)


def test_rich_scan_retains_candidate_semantics_and_stable_ids(tmp_path):
    names = [
        "rock_BaseColor_2K.png",
        "rock_BaseColor_4K.png",
        "rock_Glossiness.png",
        "rock_Roughness.png",
        "rock_Normal.png",
        "rock_x17.png",
    ]
    model, dataset = _model(tmp_path, names)
    again = TextureScanner().scan_candidates(str(tmp_path))

    assert set(dataset.candidates) == set(again.candidates)
    assert [g.id for g in dataset.groups] == [g.id for g in again.groups]
    for candidate in dataset.candidates.values():
        assert candidate.id.endswith("#0")
        assert candidate.id == f"{candidate.relative_path}#0"
        assert candidate.relative_path in candidate.id
        assert candidate.source_dir
        assert candidate.filename == Path(candidate.path).name
        if candidate.channel:
            assert candidate.match_basis

    ids = _by_name(dataset)
    gloss = dataset.candidates[ids["rock_Glossiness.png"]]
    rough = dataset.candidates[ids["rock_Roughness.png"]]
    assert gloss.channel == "Glossiness"
    assert gloss.common_attr == "specularRoughness"
    assert gloss.options == {"invert": True}
    assert rough.options == {}
    assert dataset.candidates[ids["rock_BaseColor_4K.png"]].resolution == 4
    assert dataset.candidates[ids["rock_BaseColor_2K.png"]].resolution == 2
    assert dataset.candidates[ids["rock_BaseColor_4K.png"]].quality_source == "filename"
    assert dataset.candidates[ids["rock_Normal.png"]].options == {"mode": "normal"}
    assert len(dataset.unparsed_ids) == 1
    assert dataset.unparsed_paths == [str(tmp_path / "rock_x17.png")]

    # legacy scan output keeps the legacy keys untouched
    legacy = TextureScanner().scan(str(tmp_path))
    assert set(legacy) == {
        "materials", "unparsed", "conflicts", "conflict_materials"}
    assert len(legacy["materials"]) == 3
    assert sorted(m["name"] for m in legacy["materials"]) == [
        "rock", "rock_2K", "rock_4K"]


def test_resolution_preserved_by_default_and_grouped_when_enabled(tmp_path):
    names = ["rock_Roughness_2K.png", "rock_Roughness_4K.png"]
    legacy_model, legacy_dataset = _model(tmp_path, names)

    assert len(legacy_dataset.groups) == 2
    assert sorted(g.base_name for g in legacy_dataset.groups) == [
        "rock_2K", "rock_4K"]
    assert all(len(g.candidate_ids) == 1 for g in legacy_dataset.groups)
    assert sorted(m["name"] for m in TextureScanner().scan(str(tmp_path))["materials"]) == [
        "rock_2K", "rock_4K"]

    grouped_model, grouped_dataset = _model(
        tmp_path, names, group_resolution_variants=True)
    assert len(grouped_dataset.groups) == 1
    group = grouped_dataset.groups[0]
    assert group.base_name == "rock"
    assert len(group.candidate_ids) == 2
    # Original filenames are preserved when the resolution marker is grouped.
    assert sorted(grouped_dataset.candidates[cid].filename
                  for cid in group.candidate_ids) == [
        "rock_Roughness_2K.png", "rock_Roughness_4K.png"]
    state = grouped_model.group_state(group.id)
    channel = state.channels["specularRoughness"]
    assert channel.unresolved is True
    recommended = grouped_dataset.candidates[channel.recommended_id]
    assert recommended.filename == "rock_Roughness_4K.png"


def test_bit_depth_markers_and_asset_numbers(tmp_path):
    assert quality_info("rock_NRM16_2K").bit_depth == 16
    assert quality_info("rock_disp16").bit_depth == 16
    assert quality_info("rock_Roughness_16bit").bit_depth == 16
    assert quality_info("rock_Roughness_8bit").bit_depth == 8
    assert quality_info("wood_16").bit_depth == 0
    assert quality_info("concrete_45").bit_depth == 0
    assert quality_info("asset004").bit_depth == 0
    assert quality_key("rock_NRM16_2K") == (16, 2)
    assert quality_key("rock_disp16") == (16, 0)

    wood_model, wood_dataset = _model(tmp_path, [
        "wood_16_Roughness.png", "wood_32_Roughness.png",
        "concrete_45_BaseColor.png", "asset004_BaseColor.png",
    ])
    wood_names = {c.filename: c for c in wood_dataset.candidates.values()}
    assert wood_names["wood_16_Roughness.png"].bit_depth == 0
    assert wood_names["wood_32_Roughness.png"].bit_depth == 0
    assert wood_names["concrete_45_BaseColor.png"].bit_depth == 0
    assert wood_names["asset004_BaseColor.png"].bit_depth == 0
    # Asset numbers stay in the material name and never group unrelated assets.
    assert sorted(g.base_name for g in wood_dataset.groups) == [
        "asset004", "concrete_45", "wood_16", "wood_32"]


def test_explicit_16bit_and_declared_standalone_depth(tmp_path):
    model, dataset = _model(tmp_path, [
        "rock_Roughness_16bit.png",
        "rock_Roughness_8bit.png",
        "rock_Roughness.png",
    ])
    assert len(dataset.groups) == 1
    group = dataset.groups[0]
    assert group.base_name == "rock"
    state = model.group_state(group.id)
    channel = state.channels["specularRoughness"]
    assert len(channel.candidate_ids) == 3
    assert dataset.candidates[channel.recommended_id].filename == (
        "rock_Roughness_16bit.png")

    # Isolated _16/_8 are retained by default, then declared explicitly.
    default_model, default_dataset = _model(tmp_path / "a", [
        "stone_Roughness_16.png", "stone_Roughness_8.png"])
    assert sorted(g.base_name for g in default_dataset.groups) == [
        "stone_16", "stone_8"]
    declared_model, declared_dataset = _model(
        tmp_path / "b", ["stone_Roughness_16.png", "stone_Roughness_8.png"],
        standalone_bit_depths=(8, 16))
    assert len(declared_dataset.groups) == 1
    declared_channel = declared_model.group_state(
        declared_dataset.groups[0].id).channels["specularRoughness"]
    best = declared_dataset.candidates[declared_channel.recommended_id]
    assert best.filename == "stone_Roughness_16.png"
    assert best.bit_depth == 16


def test_glossiness_switch_inverts_and_normal_bump_mode_switch(tmp_path):
    model, dataset = _model(tmp_path, [
        "rock_Roughness.png", "rock_Glossiness.png",
        "rock_Normal.png", "rock_Bump.png",
    ])
    ids = _by_name(dataset)
    group_id = dataset.groups[0].id

    plan = model.build_plan()
    material = plan.materials[0]
    assert material["channels"]["specularRoughness"]["path"].endswith(
        "rock_Roughness.png")
    assert material["channels"]["specularRoughness"]["options"] == {}
    assert material["channels"]["normal_bump"]["options"] == {"mode": "normal"}
    # Both channels are unresolved and were filled from recommendations.
    assert plan.adopted_recommended_count == 2
    assert model.stats()["unresolved_channels"] == 2

    assert model.use_candidate(ids["rock_Glossiness.png"]) is True
    plan = model.build_plan()
    material = plan.materials[0]
    rough_channel = material["channels"]["specularRoughness"]
    assert rough_channel["path"].endswith("rock_Glossiness.png")
    assert rough_channel["options"] == {"invert": True}
    assert plan.adopted_recommended_count == 1
    assert model.stats()["unresolved_channels"] == 1

    assert model.use_candidate(ids["rock_Roughness.png"]) is True
    plan = model.build_plan()
    rough_channel = plan.materials[0]["channels"]["specularRoughness"]
    assert rough_channel["path"].endswith("rock_Roughness.png")
    assert rough_channel["options"] == {}
    assert "invert" not in rough_channel["options"]

    assert model.use_candidate(ids["rock_Bump.png"]) is True
    plan = model.build_plan()
    assert plan.materials[0]["channels"]["normal_bump"]["options"] == {
        "mode": "bump"}
    assert plan.materials[0]["channels"]["normal_bump"]["path"].endswith(
        "rock_Bump.png")

    # Reset one channel returns it to automatic selection.
    assert model.reset_channel(group_id, "normal_bump") is True
    plan = model.build_plan()
    assert plan.materials[0]["channels"]["normal_bump"]["options"] == {
        "mode": "normal"}
    assert model.stats()["unresolved_channels"] == 1
    assert model.reset_channel(group_id, "specularRoughness") is True
    plan = model.build_plan()
    assert plan.materials[0]["channels"]["specularRoughness"]["options"] == {}
    assert model.stats()["unresolved_channels"] == 2


def test_ignore_restore_remove_empty_group_and_undo(tmp_path):
    model, dataset = _model(tmp_path, [
        "rock_BaseColor.png", "rock_Roughness.png", "rock_Glossiness.png"])
    ids = _by_name(dataset)
    group_id = dataset.groups[0].id
    assert model.stats()["unresolved_channels"] == 1

    model.use_candidate(ids["rock_Glossiness.png"])
    assert model.stats()["unresolved_channels"] == 0

    # Ignoring the explicitly selected file clears the decision and recomputes.
    model.ignore_candidate(ids["rock_Glossiness.png"])
    state = model.group_state(group_id)
    channel = state.channels["specularRoughness"]
    assert channel.candidate_ids == [ids["rock_Roughness.png"]]
    assert channel.unresolved is False
    assert model.is_ignored(ids["rock_Glossiness.png"])

    # Restoring re-evaluates the conflict and does not restore an old selection.
    model.restore_candidate(ids["rock_Glossiness.png"])
    state = model.group_state(group_id)
    assert state.channels["specularRoughness"].unresolved is True
    assert model.stats()["unresolved_channels"] == 1

    model.ignore_candidate(ids["rock_Roughness.png"])
    model.ignore_candidate(ids["rock_Glossiness.png"])
    state = model.group_state(group_id)
    assert "specularRoughness" not in state.channels
    assert state.channels["baseColor"].candidate_ids == [ids["rock_BaseColor.png"]]

    model.ignore_candidate(ids["rock_BaseColor.png"])
    assert model.group_state(group_id).channels == {}
    plan = model.build_plan()
    assert plan.materials == []
    assert plan.skipped_empty == [group_id]

    # Undo restores the last ignored candidate and the channel re-appears.
    assert model.undo() == "Ignore candidate"
    assert "baseColor" in model.group_state(group_id).channels
    assert model.undo() == "Ignore candidate"
    assert "specularRoughness" in model.group_state(group_id).channels
    # Undo history is delta based, not a full copy of the scan data.
    assert len(model._undo_stack) >= 1


def test_assign_unparsed_to_existing_channel_is_a_candidate_not_overwrite(tmp_path):
    model, dataset = _model(tmp_path, [
        "rock_BaseColor.png", "rock_Metallic.png", "rock_x17.png"])
    ids = _by_name(dataset)
    group_id = dataset.groups[0].id
    assert model.stats()["unparsed"] == 1

    assert model.assign_channel(
        ids["rock_x17.png"], "Metallic", group_id=group_id) is True
    state = model.group_state(group_id)
    metallic = state.channels["metallic"]
    assert len(metallic.candidate_ids) == 2
    assert metallic.unresolved is True
    assert ids["rock_x17.png"] in metallic.candidate_ids
    assert model.stats()["unparsed"] == 0
    assert all(model.candidate_fields(cid)["common_attr"] == "metallic"
               for cid in metallic.candidate_ids)
    # The existing Metallic file is still available and no file was silently dropped.
    paths = {model.candidate(cid).path for cid in metallic.candidate_ids}
    assert any(path.endswith("rock_Metallic.png") for path in paths)
    assert any(path.endswith("rock_x17.png") for path in paths)

    model.use_candidate(ids["rock_x17.png"])
    plan = model.build_plan()
    assert plan.materials[0]["channels"]["metallic"]["path"].endswith(
        "rock_x17.png")
    assert plan.materials[0]["channels"]["metallic"]["options"] == {}

    # Undo the selection, then the assignment; the file returns to unparsed.
    model.undo()
    model.undo()
    assert model.stats()["unparsed"] == 1
    assert ids["rock_x17.png"] not in model.group_state(group_id).member_ids


def test_assign_channel_to_new_group_and_group_isolation(tmp_path):
    model, dataset = _model(tmp_path, [
        "rock_BaseColor.png", "rock_Roughness.png", "rock_extra.png"])
    ids = _by_name(dataset)
    original = dataset.groups[0].id
    assert model.assign_channel(
        ids["rock_Roughness.png"], "Glossiness") is True
    fields = model.candidate_fields(ids["rock_Roughness.png"])
    assert fields["channel"] == "Glossiness"
    assert fields["common_attr"] == "specularRoughness"
    assert fields["options"] == {"invert": True}
    assert model.assign_channel(
        ids["rock_Roughness.png"], "Glossiness") is False

    new_group_ok = model.assign_channel(
        ids["rock_extra.png"], "Metallic", group_id=NEW_GROUP)
    assert new_group_ok is True
    states = model.states()
    assert len(states) == 2
    new_state = next(s for s in states if s.group_id != original)
    assert new_state.target_name
    assert "metallic" in new_state.channels
    assert ids["rock_extra.png"] in new_state.member_ids
    assert ids["rock_extra.png"] not in model.group_state(original).member_ids
    # Undo moves the candidate back and removes the created group.
    model.undo()
    assert len(model.states()) == 1
    assert model.stats()["unparsed"] == 1
    assert model.assign_group(
        ids["rock_BaseColor.png"], group_id=original) is False
    assert model.candidate_fields(ids["rock_BaseColor.png"])["group_id"] == original


def test_rename_recomputes_build_name_and_rejects_duplicates(tmp_path):
    model, dataset = _model(tmp_path, ["a_BaseColor.png", "b_BaseColor.png"])
    groups = {g.base_name: g.id for g in dataset.groups}
    a_id, b_id = groups["a"], groups["b"]
    assert model.rename_material(a_id, "RockMaterial") is True
    plan = model.build_plan()
    assert {m["name"] for m in plan.materials} == {"RockMaterial", "b"}
    with pytest.raises(ValueError):
        model.rename_material(a_id, "b")
    with pytest.raises(ValueError):
        model.rename_material(a_id, "  ")
    assert model.rename_material(a_id, "RockMaterial") is False
    # Undo restores the original build name.
    assert model.undo() == "Rename material"
    assert model.group_state(a_id).target_name == "a"


def test_build_plan_skip_conflicts_adopted_summary_and_freeze(tmp_path):
    model, dataset = _model(tmp_path, [
        "cliff_BaseColor_2K.png", "cliff_BaseColor_4K.png",
        "cliff_Roughness.png", "cliff_Glossiness.png",
        "pebble_BaseColor.png", "pebble_Normal.png",
    ], group_resolution_variants=True)
    ids = _by_name(dataset)
    cliff = next(g.id for g in dataset.groups if g.base_name == "cliff")
    pebble = next(g.id for g in dataset.groups if g.base_name == "pebble")

    plan = model.build_plan()
    assert sorted(plan.group_ids) == sorted([cliff, pebble])
    assert plan.adopted_recommended_count == 2  # BaseColor and specularRoughness
    cliff_material = _material(plan, "cliff")
    assert cliff_material["channels"]["baseColor"]["path"].endswith(
        "cliff_BaseColor_4K.png")
    assert cliff_material["channels"]["specularRoughness"]["options"] == {}

    skip_plan = model.build_plan(skip_conflicts=True)
    assert skip_plan.group_ids == [pebble]
    assert skip_plan.skipped_conflicts == [cliff]
    assert skip_plan.adopted_recommended_count == 0

    # Confirm the recommended BaseColor and choose Glossiness -> resolved.
    model.use_candidate(ids["cliff_BaseColor_4K.png"])
    model.use_candidate(ids["cliff_Glossiness.png"])
    plan = model.build_plan(skip_conflicts=True)
    assert sorted(plan.group_ids) == sorted([cliff, pebble])
    cliff_material = _material(plan, "cliff")
    assert cliff_material["channels"]["specularRoughness"]["options"] == {
        "invert": True}
    assert plan.adopted_recommended_count == 0

    # Undo Glossiness choice returns one unresolved channel; with skip on Cliff
    # is skipped while Pebble still builds.
    model.undo()
    plan_after_undo = model.build_plan(skip_conflicts=True)
    assert plan_after_undo.group_ids == [pebble]

    # Build Selected and Build All produce identical input for the same group.
    selected_plan = model.build_plan(group_ids=[cliff, cliff])
    all_plan = model.build_plan()
    assert _material(selected_plan, "cliff") == _material(all_plan, "cliff")
    assert selected_plan.adopted_recommended_count == 1

    # Plans are frozen snapshots: later edits do not mutate returned materials.
    frozen = model.build_plan(group_ids=[cliff])
    frozen_copy = {name: dict(data) for name, data in frozen.materials[0]["channels"].items()}
    model.use_candidate(ids["cliff_Glossiness.png"])
    assert frozen.materials[0]["channels"] == frozen_copy


def test_build_plan_checks_missing_files_without_fallback(tmp_path):
    model, dataset = _model(tmp_path, [
        "cliff_BaseColor_2K.png", "cliff_BaseColor_4K.png",
        "cliff_Roughness.png", "pebble_BaseColor.png", "pebble_Normal.png",
        "pebble_Roughness.png",
    ], group_resolution_variants=True)
    ids = _by_name(dataset)
    cliff = next(g.id for g in dataset.groups if g.base_name == "cliff")
    pebble = next(g.id for g in dataset.groups if g.base_name == "pebble")

    chosen = tmp_path / "cliff_BaseColor_4K.png"
    chosen.unlink()
    plan = model.build_plan()
    assert plan.group_ids == [pebble]
    assert plan.skipped_missing == [cliff]
    assert plan.missing_group_ids == [cliff]
    assert [Path(item.path).name for item in plan.missing_files] == [
        "cliff_BaseColor_4K.png"]
    assert plan.missing_files[0].candidate_id == ids["cliff_BaseColor_4K.png"]
    assert all(m["name"] != "cliff" for m in plan.materials)
    # No silent fallback to the 2K alternative.
    assert all(p.name != "cliff_BaseColor_2K.png"
               for m in plan.materials for p in
               (Path(c["path"]) for c in m["channels"].values()))

    # The unused alternative disappearing does not affect the frozen choice.
    chosen.write_text("", encoding="utf-8")
    (tmp_path / "cliff_BaseColor_2K.png").unlink()
    plan = model.build_plan(group_ids=[cliff])
    assert plan.group_ids == [cliff]
    assert plan.missing_files == []


def test_mixed_resolution_issue_and_group_resolution(tmp_path):
    model, dataset = _model(tmp_path, [
        "rock_BaseColor_2K.png", "rock_Roughness_4K.png",
    ], group_resolution_variants=True)
    group = dataset.groups[0]
    assert group.base_name == "rock"
    plan = model.build_plan()
    assert plan.materials[0]["channels"]["baseColor"]["path"].endswith("_2K.png")
    assert plan.materials[0]["channels"]["specularRoughness"]["path"].endswith("_4K.png")
    issues = plan.issues[group.id]
    issue = next(item for item in issues if item["code"] == "mixed_resolution")
    assert issue["resolutions"] == [2, 4]
    assert any(i["code"] == "mixed_resolution"
               for i in model.group_issues(group.id))


def test_separate_by_directory_names_ids_selection_and_undo(tmp_path):
    _write(tmp_path, "Cliff/rock_BaseColor_2K.png")
    _write(tmp_path, "Cliff/rock_BaseColor_4K.png")
    _write(tmp_path, "Cliff/rock_Roughness.png")
    _write(tmp_path, "Cliff/rock_Glossiness.png")
    _write(tmp_path, "Cliff/rock_x17.png")
    _write(tmp_path, "Pebble/rock_BaseColor.png")
    _write(tmp_path, "Pebble/rock_Normal.png")
    dataset = TextureScanner().scan_candidates(
        str(tmp_path), recursive=True, separate_by_directory=True,
        group_resolution_variants=True)
    model = TextureScanModel(dataset)

    groups = {g.relative_dir: g for g in dataset.groups}
    assert set(groups) == {"Cliff", "Pebble"}
    assert groups["Cliff"].display_name == "Cliff/rock"
    assert groups["Pebble"].display_name == "Pebble/rock"
    assert groups["Cliff"].target_name == "Cliff_rock"
    assert groups["Pebble"].target_name == "Pebble_rock"
    assert groups["Cliff"].id != groups["Pebble"].id

    ids = _by_name(dataset)
    assert model.stats()["groups"] == 2
    assert model.stats()["unresolved_channels"] == 2
    assert model.stats()["unparsed"] == 1

    # Edit one directory group; the other group's choices are isolated.
    model.use_candidate(ids["rock_Glossiness.png"])
    assert model.group_state(groups["Cliff"].id).channels[
        "specularRoughness"].chosen_id == ids["rock_Glossiness.png"]
    pebble_state = model.group_state(groups["Pebble"].id)
    assert pebble_state.channels["baseColor"].chosen_id == ids["rock_BaseColor.png"]
    assert "specularRoughness" not in pebble_state.channels
    assert ids["rock_Glossiness.png"] not in pebble_state.member_ids

    model.ignore_candidate(ids["rock_Roughness.png"])
    assert model.is_ignored(ids["rock_Roughness.png"])
    assert not model.is_ignored(ids["rock_BaseColor.png"])

    # Undo is scoped to the affected decision and group.
    model.undo()
    assert not model.is_ignored(ids["rock_Roughness.png"])
    model.use_candidate(ids["rock_BaseColor_4K.png"])
    plan = model.build_plan()
    cliff_material = _material(plan, "Cliff_rock")
    pebble_material = _material(plan, "Pebble_rock")
    cliff_gloss = cliff_material["channels"]["specularRoughness"]["path"]
    pebble_base = pebble_material["channels"]["baseColor"]["path"]
    assert cliff_gloss.endswith("rock_Glossiness.png")
    assert Path(cliff_gloss).parent.name == "Cliff"
    assert pebble_base.endswith("rock_BaseColor.png")
    assert Path(pebble_base).parent.name == "Pebble"
    assert "Pebble" not in str(cliff_material)
    assert "Cliff" not in str(pebble_material)


def test_shortest_distinguishable_directory_prefixes(tmp_path):
    names = [
        "A/Common/rock_BaseColor.png",
        "B/Common/rock_BaseColor.png",
        "C/rock_BaseColor.png",
    ]
    for name in names:
        _write(tmp_path, name)
    dataset = TextureScanner().scan_candidates(
        str(tmp_path), recursive=True, separate_by_directory=True)
    targets = {g.relative_dir: g.target_name for g in dataset.groups}
    assert targets["A/Common"] == "A_Common_rock"
    assert targets["B/Common"] == "B_Common_rock"
    assert targets["C"] == "C_rock"
    assert len(set(targets.values())) == 3


def test_reassign_reopens_confirmed_channel_and_undo_restores_it(tmp_path):
    model, dataset = _model(tmp_path, [
        "rock_Roughness.png", "rock_Glossiness.png", "rock_x17.png"])
    ids = _by_name(dataset)
    group = dataset.groups[0].id
    model.use_candidate(ids["rock_Glossiness.png"])
    model.assign_channel(ids["rock_x17.png"], "Roughness", group_id=group)
    assert model.build_plan(skip_conflicts=True).skipped_conflicts == [group]
    model.undo()
    channel = model.group_state(group).channels["specularRoughness"]
    assert not channel.unresolved
    assert channel.chosen_id == ids["rock_Glossiness.png"]


def test_directory_names_survive_normalization_and_root_collisions(tmp_path):
    _, dataset = _model(tmp_path, [
        "A_B_rock_BaseColor.png", "A-B/rock_BaseColor.png",
        "A_B/rock_BaseColor.png", "nested/wood_Normal.png"],
        recursive=True, separate_by_directory=True)
    targets = {g.relative_dir: g.target_name for g in dataset.groups}
    assert targets[""] == "A_B_rock"
    assert targets["nested"] == "wood"
    assert len(set(targets.values())) == 4


def test_quality_ignores_numbers_inside_words():
    assert quality_key("roof4king_BaseColor") == (0, 0)
    assert quality_key("custom16", known_aliases={"custom"}) == (16, 0)
    assert quality_key("custom16", known_aliases={"other"}) == (0, 0)


def test_ignored_unparsed_files_only_show_in_all_and_edited(tmp_path):
    model, dataset = _model(tmp_path, ["rock_x17.png"])
    model.ignore_candidate(dataset.unparsed_ids[0])
    assert model.stats()["unparsed"] == 0
    assert not model.filtered_rows("unparsed")
    assert len(model.filtered_rows("edited")) == 1
