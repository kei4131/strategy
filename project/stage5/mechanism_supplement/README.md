# 5.2-B · 长期有效性与经济机制补充

从仓库的 project 目录运行。需已安装项目依赖，其后安装补充统计依赖。

```powershell
python -m pip install -r stage5/mechanism_supplement/requirements.txt
python -m stage5.mechanism_supplement --output results_stage5/mechanism_supplement_recheck
python -m unittest discover -s stage5/mechanism_supplement/tests -v
```

默认另建一个原 5.2 的复跑目录。也可用 `--original-replay` 指定已独立产生的 5.2 结果；程序会对照冻结成果。估值覆盖默认读取已保存的本次公开查询记录，或者用 `--valuation-attempts` 指定另一次证据清单。重跑期间不联网取得新样本。

[补充报告与数据](../../results_stage5/mechanism_supplement/README.md) · [原 5.2](../../results_stage5/mechanism/README.md)
