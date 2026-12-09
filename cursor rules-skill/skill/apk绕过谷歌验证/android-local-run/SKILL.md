---
name: android-local-run
description: 排查 Android／Unity 游戏在模拟器的本地安装与启动问题，包括启动跳 Google Play、wrong installer 许可日志、无源码的授权 APK 分析、split APK 同证书重签、libmain.so not found、ARM ABI 不匹配和完整 XAPK 交付。用户要求让已授权应用本地运行、分析 APK/XAPK 安装失败或复用这类排错流程时使用；不用于伪造服务端许可、付费权益或无授权修改。
---

# Android 本地运行排错与完整安装交付

按“识别错误 → 核查安装集 → 定点处理 → 同签名 → 完整安装 → 实际运行”的顺序工作。优先解决安装和兼容性问题；不要把所有故障都归为许可保护。

## 1. 明确范围与保留原件

- 先确认修改授权；已在当前任务确认过则不要重复询问。
- 确认只有发行 APK/XAPK，还是有源码／发布后台。有工程时优先开发构建，不默认改发行包。
- 默认新实例、新存档；未经明确许可，不卸载、不清数据、不覆盖原游戏。外部媒体缓存不等于完整进度备份。
- 使用 AskUserQuestion 收集真正阻塞的信息：安装文件名、完整错误、模拟器与新实例序列号。
- 原包只读保留，记录 SHA-256。工具、临时文件、密钥、输出放项目内独立工作目录；不上传 APK 到外部服务。
- 不把其他任务／历史中的设备地址当成当前目标。所有 ADB 命令显式指定已确认序列号；无设备时停在离线交付，不宣称实机成功。

## 2. 按证据分流

| 现象／证据 | 优先行动 | 不要直接推断 |
| --- | --- | --- |
| `wrong installer`、许可组件、随后 Play 前台 | 查安装来源、启动调用链与后续在线许可 | 不是强制更新的充分证据，也不能仅凭日志认定跳转全部因果 |
| `libmain.so not found`／`UnsatisfiedLinkError` | 查库在哪个 APK、已安装 split、实例 ABI／ARM 转译支持 | 通用“hardware does not support”不是硬件不支持的确证 |
| `INSTALL_FAILED_MISSING_SPLIT` | 一次性安装完整同版本 split 集合 | 不能靠逐个双击 APK 修复 |
| `UPDATE_INCOMPATIBLE`／证书冲突 | 换独立新实例或核对原签名 | 不擅自卸载原包 |
| `NO_MATCHING_ABIS` | 比对包内 ABI 和实例实际 ABI | 重签不会新增 ARM64／x86 库 |
| 黑屏、闪退、解析失败 | 取目标应用日志及原始安装错误 | 不通过盲改 Manifest／SDK／原生库试错 |

先运行只读盘点：

```powershell
python '.claude/skills/android-local-run/scripts/apk_set.py' inspect '<base.apk>' '<abi-split.apk>'
```

脚本读取 ZIP、DEX 标头、Unity 库和哈希；不解析二进制 Manifest、不验证签名、不证明安装集完整。用可信 Android 工具补查包名、versionCode、split 名、依赖、minSdk、`extractNativeLibs` 和证书。

## 3. 仅在必要时处理授权本地启动路径

- 查 Manifest 中 Application、provider、启动 Activity，再追踪实际 DEX 的调用点；JADX 只帮助理解，不直接重编译其 Java。
- 区分本地安装检查、在线许可、重复检查、试用结束入口及延迟退出；仅拦商店 Intent 不等于允许游戏继续运行。
- 不把某个类名、方法名或固定补丁作为通用答案。复核本包全部 DEX 的交叉引用，再做最小必要调整；保留原业务 Application 继承关系和初始化顺序。
- 不伪造服务端许可，不扩展到付费内容、远端资源权限或账号权益。遇到未闭合的完整性／原生保护时停止扩大修改。
- 只重建目标 DEX，其余 DEX、Manifest、Unity 资源和原生库保留原字节。无关 DEX 重组失败时不要顺手修它。
- 核实原始 DEX 版本与工具 API 映射；原包 DEX 038 不应仅因 targetSdk 高就按最高 API 输出。检查工具实际 API，不能假定 JAR 内某个类有命令行 main。

需要本次案例的具体入口与失败经验时，读取 [案例参考](references/word-crush-case.md)。该参考是案例证据，不是对未来应用的修改授权或固定补丁配方。

## 4. 重签并完成静态核验

- 新测试证书通常不能覆盖原官方安装。base 与所有必需 split 使用同一证书重签；不得混用原签 ABI 包与新签 base。
- 对齐后签名，用独立验证命令检查签名与对齐。工具缓存和 Java 临时目录指定在项目内；不使用默认共享调试密钥。
- 比较最终 APK 每个解压条目：只允许明确批准的 DEX 变化和已解释的签名元数据变化。不要笼统忽略整个 META-INF 的业务内容；逐项解释差异。
- 旧 Play source-stamp 摘要可能由签名工具删除；仅在观察到该差异时记录，不借此宣称官方身份。
- 从最终签名 APK 重新反汇编，确认方法变更范围、类集合及业务初始化保留。分别记录 ZIP、签名、DEX 与资源哈希结果。

## 5. 优先交付完整安装容器

当用户使用拖入／双击安装时，交付支持其安装器的完整 XAPK，而不是让用户分别安装两个 APK。

```powershell
python '.claude/skills/android-local-run/scripts/apk_set.py' pack `
  --base '<signed-base.apk>' `
  --split 'config.armeabi_v7a=<signed-abi-split.apk>' `
  --package '<已核实包名>' --version-code 105 --version-name '1.0.5' `
  --min-sdk 26 --target-sdk 36 --name '<应用名> Local Test' `
  --output '<新工作目录/output/app-local-test.xapk>'
```

- 重复 `--split ID=路径` 添加实际必需分包；不要从其他版本猜配置，不遗漏语言／密度／功能依赖。
- 脚本生成 `manifest.json` 与根目录 APK，使用原 APK 字节并验证内外哈希；它不合并、不修改、不重签 APK，也不代替签名与安装验证。
- 不默认写入不存在的 icon；不添加未提供的 OBB 元信息。
- 明确 XAPK 需要支持它的安装器；不能改名 `.apk`，不能解压后逐个安装。
- 不支持 XAPK 时，使用已确认实例上的 `adb -s <serial> install-multiple <base> <全部split>`。不要自动使用 `-r` 或卸载命令。
- `.apks` 容器与 XAPK 不是同一格式，不通过改后缀互换。

## 6. 分层验收并停止在目标范围内

按顺序报告：

1. **离线产包**：哈希、条目差异、签名、DEX 核验通过。
2. **安装成功**：确认目标新实例的 split 路径与 ABI，而不是“安装器没报错”。
3. **启动成功**：前台进入游戏而非 Play，完成一次基础操作。
4. **持续运行**：观察超过30秒及建议5分钟；切后台、重开并验证新存档。
5. **证据来源**：明确 Agent 实测、用户实测、尚未执行各是什么；用户说“正常运行”不等于已测全部关卡或完整离线资源。

交付完整安装容器／安装集、中文安装说明、修改范围、哈希和证据摘要。不要将 APK、下载工具、证书私钥或口令打进 Skill。若问题转为服务端授权、账号、缺失资源或无法解释的完整性错误，记录并停止，不扩大到其他权限。
