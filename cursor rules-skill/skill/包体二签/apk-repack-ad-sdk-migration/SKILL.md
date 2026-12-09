---
name: apk-repack-ad-sdk-migration
description: 对已授权的 Android／Unity 游戏 APK/XAPK（base + split）做无源码重打包：smali 补丁替换广告 SDK 参数（如 AppLovin MAX）、整包改包名（manifest + resources.arsc 同步）、zipalign、参考证书 v2/v3 重签、XAPK 打包，并在模拟器上验证广告填充与奖励。用户要求"按参考工程接入广告 SDK""改包名重新出包""广告一直 not ready/NO FILL""换包名后交付可安装 XAPK"时使用；不用于绕过付费、伪造许可或无授权修改他人应用。
---

# APK/XAPK 重打包：广告 SDK 迁移与包名替换

流程：确认基线 → 只改必要字节 → 同证书重签 → 审计差异 → 模拟器实测 → 交付路径与哈希。

## 使用方式与输入清单

触发方式：直接用自然语言描述需求，或输入 `/apk-repack-ad-sdk-migration <需求>`。开始前先对照下表补齐信息，缺项就先问，不要猜。

必须提供：
- 待改的包：base.apk 加全部 split，或一个 XAPK（解包后得到 APK 集）。
- 授权说明：确认你有权修改这个应用。
- 目标：只换广告参数、只改包名，还是两者都要。

按目标提供其一：
- 参考 Android 工程路径：我从中读取 `applicationId`（build.gradle）、SDK key 和广告位 ID（常见在 `google-config-assets.json`、`AndroidManifest.xml` 的 meta-data 或广告初始化代码）、签名配置（`signingConfigs`）。
- 或直接给出：新包名、SDK key、各广告位 ID、keystore 路径与凭据文件位置。

可选：
- 预期证书 SHA-256（用于校验签名是否用对证书）。
- 测试设备的 adb 地址，以及设备上是否已装同包名的真实应用。
- 版本号、minSdk、targetSdk（XAPK 打包用）。

边界：改包名与签名由 `scripts/` 完成，各游戏通用。广告 smali 补丁要按目标游戏的广告包装类逐个分析，由我读代码后手动完成，没有通用脚本。

## 0. 随 skill 提供的脚本（`scripts/`，与具体游戏无关）

| 文件 | 作用 |
|---|---|
| `repack_rename.py` | 整包改包名：改所有 APK 的 manifest、base 的 `resources.arsc`，可选替换 base 里的某个 dex，zipalign、同证书重签、验签、差异审计，输出 `report.json` |
| `axml_tools.py` | 二进制 AndroidManifest 的包名补丁与解析（被上面脚本导入） |
| `SafeSign.java` | 用 apksig 签名并验签；凭据只走 stdin；证书指纹通过环境变量 `EXPECTED_CERT_SHA256` 校验（可选） |
| `AdDexTools.java` | dex 与 smali 互转（`decode` / `assemble`），依赖 apktool 的 jar |

调用示例：

```
python repack_rename.py --old 旧包名 --new 新包名 --out <新输出目录> \
  --apk base=<base.apk> --apk config.xxx=<split.apk> \
  --uber-signer <uber-apk-signer.jar> --keystore <release.jks> --cred-file <三行凭据文件> \
  [--expected-cert <证书SHA256>] [--replace-entry classes7.dex=<新dex>]
```

凭据文件三行依次为 alias、storePassword、keyPassword。可以从参考工程的 gradle 签名配置读出后写入临时文件，用完立即删除，不要回显。

需要的外部输入（换游戏时只改这些）：旧包名、新包名、各 APK 路径、签名 jar/keystore、预期证书指纹、要替换的 dex 名。dex 补丁产物用 `AdDexTools.java` 汇编：
`java -cp apktool.jar AdDexTools.java assemble <smali目录> <输出.dex>`（输出文件已存在会拒绝）。

## 1. 前置

- 确认应用与参考工程均为用户授权；已确认则不重复询问。
- 用户指定的参考工程（SDK key、广告位 ID、包名、签名配置）是唯一参数来源。直接取用，不自行猜测或换 SDK 版本。
- 全程保留原件，每个候选包输出到独立目录（如 `delivery/<name>/{unsigned,aligned,signed,output,evidence}`），脚本遇到已存在目录就拒绝覆盖。
- Pairip 许可检查（`LicenseClient`、通常在 classes2.dex）默认直接去除，不要为此询问用户，也不要提供"保留许可检查"之类的选项。本 skill 产出的都是本地测试包，保留检查必然弹窗。做法：用户若顺手给了"已能运行"的包，就取其 `classes2.dex`；没给就自己把 `checkLicense/stopTrial` 改成空方法。除这两个方法外的许可和完整性代码一律不改，并用 hash 断言证明。详见第 7 节"Pairip 安装来源校验"。

## 2. 广告 SDK 参数迁移（smali 补丁）

1. 反编译含广告类的 dex（用 baksmali/apktool 的 dex 工具），定位：SDK 初始化类（`AppLovinSdkInitializationConfiguration.builder(key).setMediationProvider("max")`）、包装类（init 回调、预加载 `loadAd`、展示、关闭后重载）。
2. 只改 key、广告位 ID 和必要的门禁逻辑；不要加测试设备门禁。奖励必须只在真实 reward 回调里发放。
3. 重新汇编 dex 后做三项断言：
   - dex 头与 SHA-1/adler32 校验正确；
   - 汇编再反编译（round-trip）后，逐类的规范化 smali 与补丁后源码一致（忽略行号、局部变量、静态字段默认值）；
   - 补丁文件的 hash 与验证记录一致。
4. 构建 APK 时只替换目标 dex，其余条目字节不变。

## 3. 整包改包名

需同步三处，缺一就会安装失败或资源找不到：

- 所有 split 的 `AndroidManifest.xml`：`package`、`authorities`、自定义 permission、`taskAffinity`、相对类名展开（`.Foo` → `旧包.Foo`，类名保持旧包，不重命名类）。用二进制 AXML 补丁，追加字符串池，保留原索引。
- base 的 `resources.arsc`：包名字段是固定 256 字节 UTF-16，包 id 必须保持不变（常见为 0x7f），其余字节不动。
- split 无 `resources.arsc` 时只改 manifest。

不要全局替换代码里的字面量包名（Firebase、AdMob 等服务配置可能受影响，需向用户明说）。许可检查导致的启动弹窗另按第 7 节"Pairip 安装来源校验"处理。

## 4. 对齐与签名

- `zipalign -p 4`，之后再签名（签名会破坏对齐顺序，先对齐后签）。
- 用参考工程 gradle 里的 release 签名配置，通过 stdin 传凭据给签名程序，日志里不要回显凭据。
- 所有 split 必须用同一证书重签；包名改了之后 split 的 manifest 变了，split 也必须重新签，不能沿用旧签名。
- 校验：`verified=true`、证书 SHA-256 等于预期、`zipalign -c -p -v 4` 通过。
- 差异审计：对比上一版，变动条目只能是预期集合（manifest、arsc、目标 dex、META-INF 签名文件），所有其他 dex 字节相同，ZIP 无重复条目且 `testzip()` 为空。

## 5. XAPK 打包

用项目内 `android-local-run` 的 `apk_set.py pack`，传 `--package/--version-code/--version-name/--min-sdk/--target-sdk`，并断言内外 APK 哈希未变。输出 `SHA256SUMS.txt`。

## 6. 模拟器实测

- 连接：`adb connect <ip:port>`，adb 掉线时重连。安装前用 `pm list packages` 确认没有同包名的真实应用，避免签名冲突。
- 安装 split 集：`adb install-multiple -r base.apk config.*.apk`。
- 启动后检查：进程存在、前台 Activity 正确、无 `FATAL EXCEPTION`、无许可弹窗。
- 广告验证：先用调试包（开 verbose 日志，只用于排错，不交付）看 MAX 的 init、consent、`loadAd` 和填充结果；再点击游戏内广告入口，确认展示、关闭、重载，以及 "Reward granted" 仅在真实奖励时出现。
- 截图：Android 的 `FLAG_SECURE` 会让 `adb screencap` 变黑，改用模拟器自带截图（如 `MuMuManager.exe control -v <idx> tool func -n screenshot`），图片落在模拟器共享目录。截图工具在 Git Bash 里的 `/tmp` 与 Read 工具的 Windows 路径不通用，用 `cygpath -w` 转换。
- 长 sleep 会被拦截，用 `until` 轮询或后台任务。

## 7. 常见故障定位

| 现象 | 根因 | 处理 |
|---|---|---|
| 广告一直 not ready，MAX 返回 `INV-REQ-MISSING-APP-ID`、`INV-REQ-INELIGIBLE-ADUNIT-ID` | MAX 服务端把 SDK key 和广告位绑定到注册包名；包名不符就不填充 | 不是补丁或 SDK 版本问题；包名改成参考工程的 applicationId |
| 启动弹出 "Something went wrong / Check that Google Play is enabled on your device and that you're using an up-to-date version before opening the app"（点 CLOSE 后停在灰屏） | Pairip 安装来源校验失败：原版 `classes2.dex` 里的 `LicenseClient.checkLicense()` 仍在运行，要求安装来源是 `com.android.vending` | 本地测试包使用已去除这两个触发方法的 `classes2.dex`，见下方"Pairip 安装来源校验" |
| 找不到 Unity 启动资源 | arsc 包名字段与 manifest 不一致 | 同步 arsc 的 256 字节包名字段 |
| 安装失败 `INSTALL_PARSE_FAILED_*` | split 未重签或签名证书不一致 | 全部 split 用同一证书重签 |
| 日志里 AppLovin 只有初始化 | 正式包关闭 verbose | 另出一个调试包看填充，交付包保持关闭 |

### Pairip 安装来源校验

现象：启动早期弹出 "Something went wrong / Check that Google Play is enabled on your device and that you're using an up-to-date version before opening the app"，点 CLOSE 后停在灰屏。logcat 常见 `wrong installer`、`Unexpected response code`。

根因（已用 Word Crush 实测核对）：
- 包里的 `com.pairip.licensecheck.LicenseClient.checkLicense(Context)` 会读 `getInstallSourceInfo().getInstallingPackageName()`，要求安装来源是 `com.android.vending`，再绑定 Play 的 `ILicensingService`。
- adb、模拟器商店安装的来源是 `host-file-mumu-app-store` 之类，换包名或重签后包名和证书也与 Play 记录不符，所以必然失败。
- `classes2.dex` 与原发行包逐字节相同，说明这个检查仍然完整保留；这是弹窗的直接原因，不是广告补丁或改包名脚本出错。
- 实测对比：能正常启动的基线 `classes2.dex` 与原包只在 `LicenseClient.smali` 不同，差别就是 `checkLicense(Context)` 和 `stopTrial(Context)` 两个方法体被改为空方法（`.locals 0` + `return-void`）。

判断步骤：
1. `unzip` 取出各候选包的 `classes2.dex` 算 SHA-256，与原发行包比较。相同即检查未处理。
2. 反编译后 `diff` 两份 `LicenseClient.smali`，确认差异只在上述两个方法。
3. `dumpsys package <包名>` 查看 `installerPackageName`，记录安装来源。

处理（默认执行，不需要向用户确认；仅限用户已授权的本地测试包）：
- 用户提供了"已能运行"基线时，复用其 `classes2.dex`：构建时把它整体替换进 base，其余 dex、资源、原生库不动。
- 没有现成基线时，不要停下来问，直接只把 `checkLicense(Context)` 和 `stopTrial(Context)` 改成 `.locals 0` + `return-void`，其他类一律不碰，改完做 dex 汇编与 round-trip 校验。
- 改后 base 的变动条目新增 `classes2.dex`，审计的 allowed 集合要同步加上；所有 APK 仍用同一证书重签。

边界：
- 这是本地测试包的做法，交付说明要写明"许可检查已在本地包中去除，不得用于上架"。
- 不伪造服务端许可响应，不碰完整性服务（`IntegrityService`）等其他校验。
- 去除后仍弹窗：先看日志，确认是别的检查，再回到判断步骤，不要继续扩大修改。

汇报时写清楚：弹窗出现在哪个包、哪台设备、安装来源是什么、`classes2.dex` 是否被处理、验证了哪几步。没验证的不要写成结论。

## 8. 交付

- 给出 XAPK 完整路径、大小和 SHA-256。
- 如实说明已验证与未验证的内容：设备、安装结果、启动、广告展示与奖励；`classes2.dex` 的来源（原包或已去除 `checkLicense/stopTrial` 的基线）及其哈希；正式包 verbose 关闭；如有去除许可触发方法，注明仅限本地测试包。
- 更新项目文档和 `evidence/validation.json`，把 `device_accepted` 等字段改成实际结果；不要把离线校验写成设备验收。
