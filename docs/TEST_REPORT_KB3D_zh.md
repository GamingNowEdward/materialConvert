# KitBash3D Storefronts 材质转换测试报告

[English](TEST_REPORT_KB3D.md) | **简体中文**

**30 个方向的 1,320 次材质转换全部成功。** 往返后，1,109 例的核对项与原值一致。其余 211 例的差异仅涉及已关闭通道的参数。

- 场景来源为 [KitBash3D · Storefronts](https://kitbash3d.com/products/storefronts) · `kb3d_storefronts-arnold.ma`
- 2026-12-16 · [`5e7f029`](https://github.com/GamingNowEdward/materialConvert/commit/5e7f029163041e8ff8080684a9c45f6f3e61fd59) · Maya 2024 · MtoA 5.5.6.2 · Redshift 2026 · V-Ray 7

## 测试方法

原场景包含 447 个网格、44 个 Arnold Standard Surface 材质、44 个着色组和 185 个文件节点。所有贴图路径均可访问。其他五种源材质由这 44 个材质在内存中转换生成，因此反向测试不能覆盖原生 Redshift 或 V-Ray 工程的所有用法。

每种源材质分别转入其余五种目标，先执行 Dry Run，再从预检结果执行转换，最后转回源类型。每个方向包含 44 个材质。

## 验收结果

| 检查项 | 实测结果 |
|---|---|
| 只读预检 | 1,320 例均为 Ready。节点 UUID 集合、选择、接线、材质参数、文件节点、撤销记录顶部和场景修改标记均未变化 |
| 同类型转换 | 另测 6 组共 264 例，全部按预期标记为 Skipped |
| 转换与分配 | 1,320 例目标类型和表面着色器接线正确。44 个着色组的 5,578 条成员记录及原有置换接线保持不变 |
| 参数和贴图 | 核对 27,450 项共有静态参数和 5,550 条贴图输入。文件路径、色彩空间和 Alpha Is Luminance 均未变化 |
| 法线 | 每组 44 条法线链路的贴图来源、节点接线、切线空间模式和强度均符合预期 |
| 直接转换 | Arnold Standard Surface、Arnold OpenPBR 分别与 V-Ray 双向互转，另跑 176 例直接转换，核对结果与预检后执行一致 |
| 撤销与回归 | 62 个批次均能一次撤销并恢复核对项。1,320 条目标快照与包迁移前一致，忽略自动生成的法线节点名称，单独检查接线 |

## 哪些参数无法往返还原

下表统计源材质转入目标再转回后，所有核对项均恢复原值的例数。每个方向的分母均为 44。表中数值只衡量往返还原程度。

| 源材质 | 经 V-Ray 往返 | 经其余目标往返（每个方向） |
|---|---:|---:|
| `aiStandardSurface` | 3/44 | 44/44 |
| `aiOpenPBRSurface` | 0/44 | 44/44 |
| `RedshiftMaterial` | 3/44 | 44/44 |
| `RedshiftStandardMaterial` | 3/44 | 44/44 |
| `RedshiftOpenPBRMaterial` | 0/44 | 44/44 |
| `VRayMtl` | 同类型跳过 | 44/44 |

- **自发光**。V-Ray 将颜色和权重合并。每组 41 个关闭发光的材质转回后，颜色从白色变为黑色，权重仍为 0。AtlasBanners、AtlasBannersB 和 LightsTA 保留发光贴图。全部 1,320 例的有效发光均一致。
- **次表面散射（SSS）**。当前 V-Ray 映射缺少 `subsurfaceRadius` 和 `subsurfaceScale`。两个 OpenPBR 类型经 V-Ray 往返后，缩放从 `(1, 1, 1)` 恢复为目标默认值 `(1, 0.5, 0.25)`。场景中 SSS 权重均为 0。预检和转换分别按批次记录 INFO 提示。205 例发光颜色差异和 88 例 SSS 差异有 82 例重叠，合计 211 例。
- **透明度**。AtlasBanners、AtlasBannersB 和 LeafAtlas 在 Arnold OpenPBR 与 V-Ray 间转换时使用同一张透明度贴图的 `outAlpha` 或 `outColor`。往返后恢复原插口。