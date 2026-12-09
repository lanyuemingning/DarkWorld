# 通用清单与离线验收工具

## 环境与路径

- Python 3.9+，仅标准库；不需要PowerShell、.NET、第三方密码库、原项目或网络。
- 用实际Skill安装目录定位`scripts/inventory.py`，工作目录可以任意。输入路径由调用方显式提供，输出父目录须已存在，输出文件不能已存在。
- 支持Windows/macOS/Linux路径API；JSON中的资源path统一为`/`相对路径。控制台和文件明确UTF-8。
- 以静止、可信工作目录为前提。拒绝资源根目录及祖先、资源路径中检测到的符号链接、Windows junction/reparse point，检测普通读写竞争；不是抵御恶意并发目录替换的沙箱。扫描期间停止其他写入器。

## 清单：cdn-manifest/v1

从每个目标自己的权威清单转换；不硬套服务请求DTO。顶层与每个条目只允许下列字段：

```json
{
  "schema": "cdn-manifest/v1",
  "target": "example.app@2.0/manifest-revision-a",
  "files": [
    {
      "path": "data/empty.bin",
      "size": 0,
      "sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
      "type": "binary"
    }
  ]
}
```

示例hash仅为空文件的公开测试向量，不是目标资源默认值。

- `target`：调用方选定的非空稳定标识，包含应用/包版本及清单版本或等价身份；不是授权证明。
- `files`：非空集合，顺序无关。
- `path`：最终恢复文件相对`--resources`的路径，不一定是URL路径或远端请求名。禁止绝对路径、穿越、反斜杠、ADS、保留设备名、末尾点/空格、控制符、大小写/NFC碰撞及文件/目录前缀冲突；保守限制用于跨平台可移植性。
- `size`：权威**最终明文**非负整数字节数，不能是bool、网络密文大小或猜测值。
- `sha256`：权威最终明文SHA-256，小写64位hex。缺失时不可用自产下载hash冒充；另选目标可信校验方式并降低结论范围。
- `type`：非空标签，可为image/video/assetbundle/config/audio/binary或其他目标类型。
- URL、请求名、logicalPath、加密协议和密钥留在目标适配器/受控案卷，不能加入该离线格式。没有这些字段也能独立验收。

## scan：真实读取文件

```text
python -B "<SKILL_DIR>/scripts/inventory.py" scan --manifest "<WORK>/manifest.json" --resources "<RESOURCES>" --output "<WORK>/baseline.json"
```

获取后使用相同manifest及resources，另存final.json。报告为`cdn-inventory/v1`：

- `target`和`manifest_id`绑定清单；manifest_id由规范化、路径排序后的target及所有path/size/sha256/type计算，不依赖制作机器绝对路径、JSON空格或条目顺序。
- `files`保存原4字段和`status/actual_size/actual_sha256`。
- `verified`：实际大小及完整SHA-256均一致。
- `missing`：文件或路径父目录不存在。
- `invalid`：大小/hash不符、检测到链接/非普通文件、读取异常或检测到读取期间改变。
- `summary`提供总数及状态数量。范围固定为`manifest-files-size-sha256-only`，只检查清单内文件。
- 不扫描未知额外文件，不解包、解密、转码、不验证媒体播放或来源真实性；不输出绝对资源根目录。

## compare：比较报告

```text
python -B "<SKILL_DIR>/scripts/inventory.py" compare --baseline "<WORK>/baseline.json" --final "<WORK>/final.json" --output "<WORK>/comparison.json"
```

输入必须是上述scan报告，不接受历史案例专用schema。比较会重算规范化清单身份并检查verified行是否自洽，不信任summary计数；但不能证明报告未被伪造或替代真实文件重读。

通过条件：相同target/完整清单、原verified项仍verified且size/hash不变、原非verified全部转verified、最终无未验项。待补数从基线推导，不填固定总数。按type统计新增项和明文字节。

该命令不联网、不重新读取媒体、不核对来源账本；来源唯一集合和进程结束仍由执行流程单独核对。

## 退出码与失败处理

| 退出码 | 含义 | 下一步 |
| --- | --- | --- |
| 0 | scan全齐，或compare全部条件通过 | 继续其余交付检查 |
| 1 | 有缺失/无效，或比较未达标；仍写出报告 | 读取报告，按实际剩余恢复；基线返回1通常是预期的 |
| 2 | 输入、schema、路径/链接、读写或输出已存在等错误 | 修正输入/目录，不将其计为完成 |

工具不自动建输出目录、不覆盖报告、不修改媒体；输入/输出错误仅打印概括诊断，避免在异常里泄漏原始材料。
