# 授权案例：Word Crush 本地运行与 XAPK 交付

## 已确认结果（2026-10-19）

用户确认：`Word-Crush-Local-Test-1.0.5.xapk 可以运行了，正常了。`

将其标注为**用户实测可正常运行**。Agent 完成了静态检查和产物核验，但 ADB 未发现在线设备，未独立完成持续5分钟、关卡操作及存档重启验收。不要把用户反馈扩大解释为全内容、全离线或全部机型验证。

## 从现象到证据

1. 目标版本为1.0.5 / 105；输入是 base 与 `config.armeabi_v7a`，Manifest 要求 ABI split。
2. 启动日志包含 `Local install check failed due to wrong installer.`；历史安装来源为 MuMu 本地文件安装渠道，之后前台为 Play。
3. Manifest Application 为 `com.pairip.application.Application`，其 `attachBaseContext` 在原业务父类初始化前调用许可入口；本地检查后还有在线请求、重复检查、试用结束检查与退出路径。
4. 用户授权无源码本地测试；在副本里最小调整两个已核实的许可触发方法，保留业务初始化。具体改动只对该版包成立，不照搬到其他应用。
5. 原包与 split 统一用新测试证书签名；验证除目标 DEX 及签名元数据外，其他载荷未变化；最终 APK 重新反汇编核查36个类。
6. 用户使用拖入／双击 APK 反馈失败，随后运行截图报 `libmain.so not found`。库实际在 ABI split，不在 base；通用“硬件不支持”提示不足以认定硬件故障。
7. 将两个已经签名的 APK 原字节封装进含 `manifest.json` 的完整 XAPK 后，用户确认正常。最终成功不反向证明早前失败的唯一根因；没有取得当时已安装 split 清单。

## 可复用经验

- 区分“阻断 Play 跳转”和“处理许可启动路径”，不要只删除 Activity 或改一条日志。
- 不全量重建无关 DEX：本次整体重组在未修改的第三方 `ClassDefiner.smali` 失败，改为仅组装目标 DEX，其余保留原字节。
- 保持原 DEX 版本：本次 DEX 038 按 API26 组装通过；工具最高 SDK 配置导致输出失败，不以 targetSdk 推断 DEX 版本。
- 验证最终产物，不只验证中间 smali；同时区分签名通过、安装通过、游戏可操作。
- 将用户安装动作纳入交付设计：GUI用户优先完整容器，不把一组分包当成两个可独立安装的应用。
- XAPK 只是 ZIP 安装容器，不合并 ABI，不改变 `.so` 架构，不替代设备兼容性或签名检查。
- 签名工具移除旧 source-stamp 摘要应明确记录，不宣称保留了原发行身份。

## 当前项目证据入口

以下路径相对项目根目录，引用前先确认存在：

- `work/word-crush-cdn/report/设备最小闭环核查.md`：原始安装来源与许可日志。
- `work/word-crush-cdn/local-test-v105/本地测试包说明.md`：安装方法和运行边界。
- `work/word-crush-cdn/local-test-v105/evidence/build-verification.json`：输入输出哈希、载荷比较与最终 DEX 核验。
- `work/word-crush-cdn/local-test-v105/evidence/xapk-verification.json`：原案例 XAPK 清单和内部 APK 哈希验证。
- `work/word-crush-cdn/local-test-v105/evidence/method-changes.json`：仅供授权案例审计的方法差异。

不要复制 `keys/`、APK、工具 JAR 或以上构建目录到 Skill。这里只保留流程知识，不保留用户授权凭据或固定设备地址。
