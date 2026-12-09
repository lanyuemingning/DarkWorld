---
name: unity-ui-ab-resource-audit
description: Audit Unity UI image usage and AssetBundle ownership, classify multi-use resources as Share by default, and report path/index/dependency results. Use when checking new UI AB relations, shared UI images, UIPanel prefab bundles, ResKit configuration, or Android AssetBundle manifests.
---

# Unity UI AB Resource Audit

用于 Unity + QFramework/ResKit 项目的 UI 图片归属、路径索引和 AB 依赖审计。

## 默认策略

- 默认是**审计/报告模式**，不要修改资源、`.meta`、脚本、计划文件或 AB 输出。
- 同一资源被两个或以上位置使用时，默认方向为 `Share`。
- `Share` 优先复用现有公共资源体系；仅在现有公共包不适用时，报告建议建立领域公共包。
- 单处使用资源默认归属使用方的父 UIPanel prefab 包。
- 嵌套 prefab 默认跟随父 UIPanel 包，不自动拆成独立包。
- 非标准扩展名（例如 `.writing`）的 UI 文件先按“工作文件/中间产物候选”审计，不默认当作运行时图片或 AB 资源。
- 只有用户明确要求“执行、应用、重组、修复”时，才进入修改和构建流程。
- 用户未确认前，不因为表格中的建议自动移动资源或改 AB 名。

## 审计范围

同时检查以下信息，不能只看文件夹名称：

1. `Assets/Art/UIPrefab/**/*.prefab` 的 YAML GUID 引用。
2. 图片 `.meta` 的 `assetBundleName`。
3. UI 脚本中的路径拼接、索引和动态加载。
4. `QAssets.cs`、ResKit 配置和目标平台 Manifest。
5. 已构建 AB 的 `Assets`、`Dependencies` 和旧包残留。
6. UI 目录中的非标准扩展名文件、对应 `.meta`、GUID 引用、生成的 `QAssets.cs` 条目和 `writing_*` 等疑似临时 AB 名。

按 GUID 去重。相同文件名但 GUID 不同的图片视为不同资源；内容相同的副本要单独报告。

## 工作流

### 1. 前置检查

- 确认当前 Unity 工程根目录和目标平台。
- 先读取当前 `git status`，保留用户已有改动。
- 不修改计划文件。
- 不修改 `Library/`、`Temp/`、`obj/`、`Logs/` 或生成的 AB 二进制。
- 优先使用 Unity MCP 或 Unity Editor API；不要反复猜坐标点击菜单。
- Unity MCP 不可用时，可使用一次性 Editor 脚本执行刷新、标记和构建；完成后删除临时脚本。

### 2. 建立使用索引

为每个图片资源记录：

- GUID、实际路径、资源名。
- 直接引用它的 prefab 和字段。
- 通过代码路径或索引加载它的调用方。
- 使用次数和使用模块。
- 当前 AB 名、父 prefab 包和 Manifest 依赖。

分类规则：

- 非标准扩展名文件即使文件签名是 PNG/JPG，也必须同时满足“有 Unity 正式 importer、存在有效引用、出现在目标构建链路”才可视为运行资源；否则标记为工作文件候选。
- `0` 处使用：标记为未使用候选，不删除。
- `1` 处使用：归属使用方父 prefab 包。
- `2+` 处使用：归属方向默认 `Share`，记录所有使用位置。

### 3. 只读报告

审计阶段不得移动、重命名、改 GUID、改 `.meta` 或写入构建输出。

最终回复必须包含一张多使用资源表，并且表格放在回复最后。表格至少包含以下列：

- 资源 / GUID
- 使用位置
- 使用次数
- 当前归属
- 默认方向
- 依赖风险
- 是否需要用户确认

多使用资源的“默认方向”填写 `Share`。如果资源目前已经在公共包中，填写“保持 Share”；如果存在重复副本，分别列出 GUID，并说明是否建议合并为一份。

### 4. 用户明确要求执行时

只有收到明确执行指令后，才进行以下操作：

- 用 Unity AssetDatabase 移动或重命名资源，保持 GUID。
- 为公共资源设置 `Share` 或领域公共包归属。
- 为根 UIPanel 标记 `<类型名小写>_prefab`。
- 让嵌套 prefab 和单处 UI 图片随父包发布。
- 更新路径工具、资源索引和动态 AB 解析。
- 通过 AssetDatabase 清理无用 AB 名，不手工编辑 `.meta` 文本。
- 用户明确确认删除工作文件候选时，同时删除源文件和对应 `.meta`；清理 `QAssets.cs` 中的陈旧条目，并通过 AssetDatabase/ResKit 重新生成配置。
- 若目标平台输出目录存在对应的 `writing_*` AB、`.manifest` 或旁车 `.meta`，只删除这些精确匹配的旧输出；不得按模糊名称删除其他 AB。
- 删除/清理后必须重新生成目标平台 AB 和 `asset_bundle_config.bin`，检查 Manifest、依赖列表和 `QAssets.cs` 中不再出现旧 `writing_*` 名称。

对于现有多个公共包的资源，优先保持兼容路径；路径变更必须同步修改所有调用方。

### 5. ResKit 构建

执行构建前：

1. 完成所有资源归属和代码索引修改。
2. 用 ResKit 清理旧输出，避免旧包名混入 Manifest。
3. 只标记根 UIPanel，不把普通嵌套 prefab 误标为独立包。
4. 重新生成 `QAssets.cs`、`asset_bundle_config.bin` 和目标平台 AB。

生成 `QAssets.cs` 后检查：

- 资源名经过 C# 标识符清洗。
- 数字开头资源名不会生成非法字段。
- 不存在编译错误后才宣称构建成功。

## 验证清单

- 所有根 UIPanel prefab 有且只有预期的 `_prefab` AB 名。
- 多使用资源的默认归属为 `Share`，且所有调用方可追踪。
- 公共包出现在使用方 Manifest 的依赖中。
- 单处资源未错误拆成独立图片包。
- Stage 或版本分包的路径、`.meta` 和 Manifest 名称一致。
- 旧包名不再出现在目标 Manifest 和输出目录。
- 已确认删除的工作文件、`.meta`、`writing_*` AB 输出和生成索引均已消失；若没有实际输出文件，要明确记录“仅清理源文件及生成索引”。
- `QAssets.cs`、脚本和编辑器程序集无编译错误。
- 静态依赖验证通过后，明确区分“未做真机/运行时回归”。

## 最终输出顺序

1. 审计或执行结果摘要。
2. 实际修改文件与资源归属变化（仅执行模式）。
3. 验证结果和未完成的运行时测试。
4. **多使用资源处理表放在最后。**

审计模式下不得把建议表格当作授权；用户需要自己查看表格并另行决定是否执行修改。
