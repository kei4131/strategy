# 历史 GPT 意见原文摘录

来源为研究 1 导出的历史 GPT 审查原稿。各摘录保留原文内容、行号、会话附件标识与旧界面标记。当时的复核范围和当前可查证范围见相应档案首页。

## 第二阶段审查（原导出 L3120–L3261）

````text
## Assistant

看完第二阶段报告了。这次研究已经比第一阶段深入很多，不仅复现了公开的75/25目标仓位，还对之前的回测进行了独立复算，并分析了收益究竟来自哪里。

下面的结果值得认真研究。

## 一、五种策略的历史表现

<card gap={3}>
  <caption>回测区间：2019-01-18 至 2026-12-01</caption>
  **年化收益率**
  {#each [{n:"100%动态轮动",v:27.60,c:"#16a34a"},{n:"75/25动态轮动",v:20.03,c:"#16a34a"},{n:"单持红利低波",v:12.85,c:"#8499b3"},{n:"50/50静态组合",v:11.51,c:"#8499b3"},{n:"单持创业板",v:10.06,c:"#8499b3"}] as item}
    <box gap={1}>
      <row justify="between">
        <text size="sm">{item.n}</text>
        **{item.v.toFixed(2)}%**
      </row>
      <box height="20px" background="surface-tertiary" radius="sm">
        <box height="20px" width={`${item.v/30*100}%`} background={item.c} radius="sm"/>
      </box>
    </box>
  {/each}
  <divider/>
  **最大回撤幅度（越小越好）**
  {#each [{n:"100%动态轮动",v:33.72},{n:"75/25动态轮动",v:28.24},{n:"单持红利低波",v:16.53},{n:"50/50静态组合",v:28.20},{n:"单持创业板",v:56.58}] as item}
    <box gap={1}>
      <row justify="between">
        <text size="sm">{item.n}</text>
        **-{item.v.toFixed(2)}%**
      </row>
      <box height="20px" background="surface-tertiary" radius="sm">
        <box height="20px" width={`${item.v/60*100}%`} background="#c87979" radius="sm"/>
      </box>
    </box>
  {/each}
</card>

| 策略 | 年化收益 | 最大回撤 | 夏普比率 | 卡玛比率 |
|---|---:|---:|---:|---:|
| 100%轮动 | 27.60% | -33.72% | 1.08 | 0.82 |
| 75/25轮动 | 20.03% | -28.24% | 0.95 | 0.71 |
| 红利低波 | 12.85% | -16.53% | 0.80 | 0.78 |
| 50/50静态 | 11.51% | -28.20% | 0.64 | 0.41 |
| 创业板 | 10.06% | -56.58% | 0.46 | 0.18 |

<caption>来源：第二阶段研究报告，均为历史模拟结果。<FileCite ref_id="turn1file0" line_range_start={41} line_range_end={57}/></caption>

两种动态轮动策略在这段历史中的表现都不错。但75/25版本降低了回撤的同时，也牺牲了部分收益。

## 二、假设初始资金为10万元

<box border radius="lg" padding={3}>
  <Chart content={{"chartType":"bar","xKey":"strategy","series":[{"dataKey":"value","label":"期末模拟资金","valueSuffix":"万元"}],"data":[{"strategy":"100%轮动","value":63.23},{"strategy":"75/25轮动","value":39.81},{"strategy":"红利低波","value":24.96},{"strategy":"50/50","value":22.81},{"strategy":"创业板","value":20.65}]}}/>
</box>

这些结果已经由 Codex 使用另一种独立计算方法进行复算。

报告称，两种方法计算出的每日净值最大误差只有 \(3.49\times10^{-10}\) 元。这说明至少在资金计算层面，两种实现高度一致。<FileCite ref_id="turn1file0" line_range_start={32} line_range_end={39}/>

## 三、策略到底是怎么获得收益的？

这是我认为整份报告中最有研究价值的部分。

<Chart content={{"chartType":"bar","xKey":"stage","series":[{"dataKey":"full","label":"100%轮动","valueSuffix":"%"},{"dataKey":"mixed","label":"75/25轮动","valueSuffix":"%"}],"data":[{"stage":"19.5—20.7","full":76.57,"mixed":61.53},{"stage":"20.7—24.1","full":46.77,"mixed":26.69},{"stage":"24.1—26.5","full":130.31,"mixed":104},{"stage":"26.5—26.12","full":5.94,"mixed":-4.63}]}}/>

| 持仓阶段 | 偏向资产 |
|---|---|
| 2019.05—2020.07 | 创业板 |
| 2020.07—2024.01 | 红利低波 |
| 2024.01—2026.05 | 创业板 |
| 2026.05—2026.12 | 红利低波 |

特别注意第三个阶段。

<box border radius="lg" padding={3} gap={2}>
  <caption>2024年1月—2026年5月持仓阶段</caption>
  <title size="2xl" tabularNums>71.38%</title>
  75/25策略全部净利润中，由这一阶段贡献的比例。
  <box height="20px" background="surface-tertiary" radius="md" clip>
    <box height="20px" background="#658fc5" width="71.38%"/>
  </box>
</box>

这说明策略的高收益高度依赖少数几段行情。而近8年的回测实际上只有三次方向切换。<FileCite ref_id="turn1file0" line_range_start={127} line_range_end={149}/>

## 四、目前发现的主要问题

Codex 还进行了一个很有意思的实验：故意跳过某一次历史调仓，观察收益如何变化。

| 跳过的成交日期 | 100%轮动年化收益减少 | 75/25轮动年化收益减少 |
|---|---:|---:|
| 2019-05-13 | 9.23个百分点 | 7.37个百分点 |
| 2020-07-17 | 12.70个百分点 | 7.52个百分点 |
| 2024-01-10 | 9.90个百分点 | 5.74个百分点 |
| 2026-05-13 | 8.32个百分点 | 4.79个百分点 |

这揭示了一个问题：虽然我们有3139天的指数数据，但真正发生的轮动事件非常少。

**数据量大，不等于独立有效样本多。**

这其实就是一个统计学问题，也是你可以发挥数学基础的地方。

## 五、项目目前的完成度

<box border radius="lg" padding={3} gap={2}>
  {#each ["历史数据获取与清洗","双窗口动态分位数","信号生成与验证","ETF实际行情回测","交易成本与公司行动处理","75/25仓位实验","多策略对照","独立回测复算","参数敏感性分析","关键调仓事件压力测试"] as item}
    <row align="center">
      <icon name="check-circle-filled" color="success" size="lg"/>
      {item}
    </row>
  {/each}
  <divider/>
  <row align="center">
    <icon name="circle" color="secondary" size="lg"/>
    真正独立的样本外有效性检验
  </row>
  <row align="center">
    <icon name="circle" color="secondary" size="lg"/>
    原作者完整仓位执行机制核实
  </row>
</box>

我目前看到的是研究报告，还没有直接检查源代码、原始行情和全部结果附件，因此不能将报告中的审计结论视为我独立验证过的结果。

## 六、接下来应该做什么？

我认为暂时不用再给 Codex 布置开发任务了。现在的研究框架已经足够我们学习。

你目前可能还不完全理解报告中的几个金融指标：

- 年化收益率（CAGR）
- 最大回撤（MDD）
- 年化波动率
- 夏普比率
- 卡玛比率
- 换手率
- 样本外检验

这些知识比继续增加代码更重要。否则即使 Codex 做出了很复杂的量化系统，你也很难独立判断研究结论是否可靠。

接下来我们就以这份真实的回测报告作为教材，一个概念一个概念地讲，不再纠结 Python 语法。
````
