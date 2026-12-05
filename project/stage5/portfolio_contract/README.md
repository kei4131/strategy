# 5.4.1-B 数据契约与账本验证

`schema.py` 定义三张规范化表和三种研究口径；`calendar.py` 处理估值、可得性和执行区分；`ledger.py` 实现构造用的现金、公司行动与穿透账本；`evidence.py` 校验原始分红公告，`audit.py` 复用冻结目录并复跑 A 审计。所有输出写入独立空目录。

从仓库的 `project` 目录运行。使用仓库已有 Python 依赖，另需 `pypdf`，在没有系统 IANA 时区数据的平台用 `tzdata`。官方证据请求另使用 `requests`。

```powershell
python -m pip install pypdf==7.2.0 tzdata
python -B stage5/portfolio_contract/capture_evidence.py "$env:TEMP/strategy-541b-sources"
python -B -m stage5.portfolio_contract --evidence "$env:TEMP/strategy-541b-sources" --output "$env:TEMP/strategy-541b-check" --checkpoint 05a95a83f7367909fd30fa5f5c6440b8fa25d22a
$env:PYTHONPATH = "$PWD/stage5"
$env:PORTFOLIO_CONTRACT_EXAMPLES = "$env:TEMP/strategy-541b-check/contract_examples.json"
python -B -m unittest discover -s stage5/portfolio_contract/tests -v
python -B -m unittest discover -s stage5/portfolio_data/tests -v
```

捕获证据要求联网。也可以从结果索引取得原 PDF 的直接地址，按 `evidence_request_log.json` 中的原文件名保存，将日志一并放入本地证据目录并更名为 `request_log.json`。使用已保存的 A 审计复跑目录时可传 `--original-a-replay`，否则自动在临时目录复跑 A。源下载时钟是再次获取的时间，因此新来源日志整体哈希会变化；原件 SHA-256 可与本次记录比较。若原件不可用，审计输出保留保守证据区间，禁止自动用转载替代。构造样例及原报价片段只用于契约验证。

[A 原始重放](../portfolio_data/README.md) · [B 结果、原件哈希及运行依赖](../../results_stage5/portfolio_contract/README.md)
