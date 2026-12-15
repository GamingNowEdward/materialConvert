# KitBash3D Storefronts material conversion test report

**English** | [简体中文](TEST_REPORT_KB3D_zh.md)

**All 1,320 conversions succeeded across 30 directions.** After conversion back to the source type, 1,109 cases matched all checked values. The other 211 differed only in parameters of inactive channels.

- Scene from [KitBash3D · Storefronts](https://kitbash3d.com/products/storefronts) · `kb3d_storefronts-arnold.ma`
- 2026-12-16 · [`5e7f029`](https://github.com/GamingNowEdward/materialConvert/commit/5e7f029163041e8ff8080684a9c45f6f3e61fd59) · Maya 2024 · MtoA 5.5.6.2 · Redshift 2026 · V-Ray 7

## Method

The original scene contained 447 meshes, 44 Arnold Standard Surface materials, 44 shading groups and 185 file nodes. All texture paths resolved. The other five source types were generated in memory from the original 44 materials. These cases cover a subset of the networks an artist might build directly in Redshift or V-Ray.

For each source type, the test ran Dry Run, converted the selected preview results to each of the other five types, then converted back. Each direction covered 44 materials.

## Results

| Check | Observed result |
|---|---|
| Read-only preview | All 1,320 cases were Ready. Node UUIDs, selection, wiring, shader values, file settings, the top undo entry and the scene modified flag were unchanged. |
| Same-type preview | All 264 additional cases across six groups were Skipped as expected. |
| Conversion and assignment | All 1,320 target types and surface connections were correct. The 44 shading groups retained all 5,578 membership entries and their original displacement connections. |
| Parameters and textures | Checked 27,450 shared static parameters and 5,550 texture inputs. File paths, color spaces and Alpha Is Luminance settings stayed unchanged. |
| Normals | All 44 normal networks per direction retained the expected texture source, wiring, tangent-space mode and strength. |
| Direct conversion | Another 176 direct conversions covered both Arnold types to and from V-Ray. The checked results matched conversion from preview. |
| Undo and regression | One undo per batch restored the checked state in all 62 batches. All 1,320 target snapshots matched the baseline before the package migration. Generated normal node names were ignored and wiring was checked separately. |

## Round-trip differences

Each cell counts how many of the 44 materials recovered all checked values after conversion to the intermediate type and back. A lower count indicates a change in stored values after a successful conversion.

| Source | Via V-Ray | Via each other target |
|---|---:|---:|
| `aiStandardSurface` | 3/44 | 44/44 |
| `aiOpenPBRSurface` | 0/44 | 44/44 |
| `RedshiftMaterial` | 3/44 | 44/44 |
| `RedshiftStandardMaterial` | 3/44 | 44/44 |
| `RedshiftOpenPBRMaterial` | 0/44 | 44/44 |
| `VRayMtl` | Same type skipped | 44/44 |

- **Emission.** V-Ray combines color and weight. For each source converted through V-Ray, 41 inactive colors returned as black instead of white with weight still at zero. AtlasBanners, AtlasBannersB and LightsTA retained their emission textures. Effective emission matched in all 1,320 cases.
- **Subsurface scattering (SSS).** The current V-Ray mapping omits `subsurfaceRadius` and `subsurfaceScale`. Both OpenPBR types returned from V-Ray with the target default scale of `(1, 0.5, 0.25)` in place of `(1, 1, 1)`. All SSS weights were zero. Preview and conversion each logged one INFO notice per affected batch. Of 205 emission differences and 88 SSS differences, 82 overlapped, giving 211 distinct cases.
- **Opacity.** AtlasBanners, AtlasBannersB and LeafAtlas switched between `outAlpha` and `outColor` on the same opacity texture when converting between Arnold OpenPBR and V-Ray. Each round trip restored the original plug.
