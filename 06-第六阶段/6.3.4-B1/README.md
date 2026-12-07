# 6.3.4-B1 多资产数据与口径

- [中文研究报告](6.3.4-B1多资产数据建设及统计口径统一报告.md)
- [B2 预登记候选稿](B2预登记候选稿.md)
- [原始任务](../历史档案/6.3.4-B1原始任务.md)和[A 审查快照](../6.3.4-A/结项与后续规划.md)
- [源码](../../project/stage6/multi_asset_data)和[公开审计输出](../../project/results_stage6/multi_asset_data)
- [运行日志](../../project/results_stage6/multi_asset_data/run.log)和[测试记录](../../project/results_stage6/multi_asset_data/test_results.txt)

**B1-R1 已交付，等待 GPT 复审。** [修正记录](6.3.4-B1-R1修正记录.md) · [R1 测试记录](../../project/results_stage6/multi_asset_data/test_results_r1.txt)

## 复现 B1-R1

从 `project/` 使用现有原始缓存。以下命令对照原 B1 的本地审计（`$cache/audits`），修正产物写入独立目录。

```powershell
$cache = Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'Codex/multi-asset-b1-local'
$env:B1_R1_ORIGINAL_AUDIT = "$cache/audits"
$env:B1_R1_AUDIT = "$cache/r1-audits"
python -m stage6.multi_asset_data.build --cache "$cache" --private "$cache/r1-standardized" --public "$env:B1_R1_AUDIT"
python -m unittest stage6.multi_asset_data.test_audit_r1 stage6.multi_asset_data.test_standards -v
```

## B1 原始复现方式

从 `project/` 运行。使用项目的 Python 环境，安装 `pandas numpy requests openpyxl exchange-calendars==4.13.4 tzdata`。Python 和库版本与原始及输出 SHA-256 查阅 [manifest.json](../../project/results_stage6/multi_asset_data/manifest.json)。以下命令可以使用已经留存的原始缓存重复运行。缓存及逐日结果应选仓库外路径。

```powershell
$cache = Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'Codex/multi-asset-b1-local'
python -m stage6.multi_asset_data.acquire --cache "$cache"
python -m stage6.multi_asset_data.build --cache "$cache" --private "$cache/standardized" --public "$cache/audits"
python -m unittest stage6.multi_asset_data.test_standards -v
```

`acquire` 每批请求有界，已缓存文件优先，保留来源参数与哈希。访问受限时不继续迭代请求。时点复现应使用同一缓存。新下载由提供者更新时，先看清单哈希再复算比较。公开仓库保留元数据与少量验证统计，仓库外保留下载原件和标准化数据。

## 文件契约

`asset_mapping.csv` 记录底层敞口，`tool_mapping.csv` 记录产品和份额，`sequence_metadata.csv` 记录序列及证据边界。原研究的资产编号保留在映射列。主要复用源由 `manifest.json` 的仓库相对路径定位。B2-1 公司行动、B2-2 年度核验、5.4.1 数据、5.4.1-B 契约和 5.4.3 风险收益作为输入证据，仍各自保留在原目录。

本地 `standardized/{series}_levels.csv.gz` 含估值日期和点位。对应的 `{series}_returns.csv.gz` 含真实起始与结束标签、两端估值时戳、数据口径、计价币种、标示的披露可得状态及区间简单收益 `v`。明确日历下的缺口不产生当日或次日的普通日收益，解释得到的跨期行动单列。用原始点位与行动重建连续持有路径时，应保留桥接期和实际现金流。累计净值参照不产生收益表。

`L4_historical_marks.csv.gz` 保留交易状态、陈旧估价和模拟可用开盘。非冻结新工具的执行字段留空。现金及费用的占位字段由后续账本决定。`CN_frozen_calendar.csv` 和 `XNYS_modeled_calendar.csv` 为实证国内日历与排程美国日历。跨市场配对文件保留两端标签和 UTC 时钟，避免把中美同标签视为真实同步。

`quality.csv` 记录覆盖、非法价格行、原始未匹配行动、已桥接与未解决行动数，`action_details.csv` 必须与 `action_audit.csv` 的验证状态配合读取。剩余缺口、F1–F7 的准入建议和研究限制以上述报告为准。
