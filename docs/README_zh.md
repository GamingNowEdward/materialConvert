# PBR Material Converter

[English](../README.md) | **简体中文**

在 Maya 中转换 Arnold、Redshift、RenderMan 与 V-Ray 的 PBR 材质。也可以从贴图创建单个或批量材质，检查贴图色彩空间，管理场景节点。

每次显式操作还会在安装目录的 `logs/` 下保存包含结构化正文与原始 `Detailed Log` 的 Markdown 报告；Converter 标签页的 **Copy Report** 菜单可复制最近一次转换的正文或完整日志。详见 [Copy Report](guide/USER_GUIDE_zh.md#copy-report) 与 [Log 标签页与历史日志](guide/USER_GUIDE_zh.md#log)。

## 快速开始

1. 下载 `materialConvert_v1.1.2.zip` 及同名 `.sha256` 校验文件。
2. 校验压缩包哈希，并解压完整的顶层 `materialConvert/` 文件夹。
3. 在 Maya 中把 `materialConvert/install.py` 拖入视口，按安装窗口提示操作。

发行包、备份、回滚与手动启动的完整说明见[安装、升级与手动卸载](INSTALL_zh.md)。

**转换前请先保存场景。** 跨渲染器转换会原地替换共享颜色校正节点，并可能影响未选中的材质。详见[用户指南](guide/USER_GUIDE_zh.md)。

## 文档

### 指南

- [用户指南](guide/USER_GUIDE_zh.md) — 启动工具、六个界面标签页与日常操作
- [兼容性](guide/COMPATIBILITY_zh.md) — 支持的 Maya 版本、渲染器、材质类型与限制
- [已知限制](KNOWN_LIMITATIONS_zh.md) — 按源材质和目标材质查询转换损失与告警

### 参考

- [转换](reference/CONVERSION_zh.md) — 通用映射、凹凸/法线、颜色校正、置换与提交规则
- [颜色校正](reference/COLOR_CORRECTION_zh.md) — CC 参数映射、目标模式选择与守卫条件
- [配置](reference/CONFIGURATION_zh.md) — 渲染器注册表、材质、bumpNormal、CC、色彩空间与贴图通道 JSON

### 开发

- [架构](development/ARCHITECTURE_zh.md) — 模块、依赖规则与事务边界
- [测试](development/TESTING_zh.md) — 离线测试套件、Maya 集成测试与验证步骤

### 验证

- [材质](verification/MATERIALS_zh.md) — 材质转换验证报告
- [颜色校正](verification/COLOR_CORRECTION_zh.md) — CC 转换验证条件、方法与结果

### 更多

- [安装、升级与手动卸载](INSTALL_zh.md)
- [更新日志](CHANGELOG_zh.md)

## License

MIT
