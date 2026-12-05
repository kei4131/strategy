# 历史 GPT 意见原文摘录

来源为研究 1 导出的历史 GPT 审查原稿。各摘录保留原文内容、行号、会话附件标识与旧界面标记。当时的复核范围和当前可查证范围见相应档案首页。

## 第一阶段审查（原导出 L2831–L2986）

````text
## Assistant

看完了 Codex 生成的研究报告。它已经基本完成了我们之前规划的整个研究项目，而且补充了不少数据校验和回测细节。

不过，我发现了一个非常重要的新信息：**原作者动态分位数策略的目标仓位已经找到了。**

## 一、回测结果

<card gap={3}>
  <caption>回测区间：2019-01-18 至 2026-12-01</caption>
  <grid columns={2} gap={3}>
    <grid-item>
      <caption>初始模拟资金</caption>
      <title size="2xl" tabularNums>¥100,000</title>
    </grid-item>
    <grid-item>
      <caption>期末模拟资金</caption>
      <title size="2xl" tabularNums>¥632,286</title>
    </grid-item>
    <grid-item>
      <caption>年化收益率</caption>
      <title size="2xl" color="success" tabularNums>27.60%</title>
    </grid-item>
    <grid-item>
      <caption>最大回撤</caption>
      <title size="2xl" color="danger" tabularNums>-33.72%</title>
    </grid-item>
  </grid>
  <divider/>
  **年化收益对比**
  <box gap={1}>
    {#each [{name:"动态轮动",v:27.6,c:"#16a34a"},{name:"单持创业板",v:10.06,c:"#6495cb"},{name:"单持红利低波",v:12.85,c:"#6495cb"}] as item}
      <row justify="between">
        <text size="sm">{item.name}</text>
        **{item.v.toFixed(2)}%**
      </row>
      <box height="23px" radius="sm" background="surface-tertiary">
        <box height="23px" radius="sm" width={`${item.v/30*100}%`} background={item.c}/>
      </box>
    {/each}
  </box>
  <caption>以上均为报告中的历史模拟结果，尚未独立复核。</caption>
</card>

<box border radius="lg" padding={3}>
  **10万元初始资金的期末价值**
  <Chart content={{"chartType":"bar","xKey":"strategy","series":[{"dataKey":"value","label":"期末资金","valuePrefix":"¥"}],"data":[{"strategy":"动态轮动","value":632286.02},{"strategy":"创业板","value":206550},{"strategy":"红利低波","value":249570}]}}/>
</box>

报告显示，这个基准实验在历史区间内明显跑赢了两种单独持有的对照策略。<FileCite ref_id="turn0file0" line_range_start={3} line_range_end={19}/>

## 二、实际上只进行了四次模拟成交

这一点很有意思。

| 成交日期 | 原持仓 | 新持仓 |
|---|---|---|
| 2019-05-13 | 现金 | 创业板 |
| 2020-07-17 | 创业板 | 红利低波 |
| 2024-01-10 | 红利低波 | 创业板 |
| 2026-05-13 | 创业板 | 红利低波 |

<box border radius="lg" padding={3} gap={2}>
  **历史模拟持仓变化**
  <svg viewBox="0 0 340 108" width="100%">
    <rect x="12" y="29" width="15" height="28" rx="2" fill="#9ca3af"/>
    <rect x="27" y="29" width="51" height="28" fill="#3b82f6"/>
    <rect x="78" y="29" width="145" height="28" fill="#d5a046"/>
    <rect x="223" y="29" width="88" height="28" fill="#3b82f6"/>
    <rect x="311" y="29" width="17" height="28" rx="2" fill="#d5a046"/>
    {#each [{x:12,t:"2019"},{x:78,t:"2020.7"},{x:223,t:"2024.1"},{x:328,t:"2026.12"}] as p}
      <line x1={p.x} x2={p.x} y1="58" y2="64" stroke="currentColor" opacity=".5"/>
      <text x={p.x} y="78" fontSize="10" fill="currentColor" textAnchor={p.x===12?"start":p.x===328?"end":"middle"}>{p.t}</text>
    {/each}
  </svg>
  <row justify="center" wrap="wrap" gap={4}>
    <row gap={1}><box size="10px" background="#3b82f6" radius="sm"/><caption>创业板</caption></row>
    <row gap={1}><box size="10px" background="#d5a046" radius="sm"/><caption>红利低波</caption></row>
    <row gap={1}><box size="10px" background="#9ca3af" radius="sm"/><caption>现金</caption></row>
  </row>
</box>

也就是说，近8年的模拟中，只有一次初始建仓和三次方向切换。<FileCite ref_id="turn0file0" line_range_start={25} line_range_end={34}/>

这是一个交易频率很低的轮动模型，但也意味着独立的交易样本非常少。

## 三、最重要的新发现：原策略并不是全仓切换

Codex 在报告中指出，原网页实际上展示了以下目标仓位：

<card gap={3}>
  **成长相对低位**
  <row height="32px" radius="md" clip>
    <box background="#3b82f6" width="75%" justify="center" align="center">
      <text color="#ffffff" weight="medium">75%</text>
    </box>
    <box background="#d5a046" width="25%" justify="center" align="center">
      <text color="#ffffff" weight="medium">25%</text>
    </box>
  </row>
  **红利相对低位**
  <row height="32px" radius="md" clip>
    <box background="#3b82f6" width="25%" justify="center" align="center">
      <text color="#ffffff" weight="medium">25%</text>
    </box>
    <box background="#d5a046" width="75%" justify="center" align="center">
      <text color="#ffffff" weight="medium">75%</text>
    </box>
  </row>
  <row justify="center" gap={4}>
    <row gap={1}><box size="10px" background="#3b82f6" radius="sm"/><caption>创业板</caption></row>
    <row gap={1}><box size="10px" background="#d5a046" radius="sm"/><caption>红利低波</caption></row>
  </row>
</card>

而我们当前回测采用的是100%单资产切换。

因此，**27.60%的年化收益是我们自行设定的基准实验结果，而不是原作者完整策略的回测结果。** 具体的历史仓位转换过程仍未核实。<FileCite ref_id="turn0file0" line_range_start={55} line_range_end={65}/>

## 四、参数敏感性分析

Codex 还测试了修改参数之后，策略的历史表现是否发生明显变化。

<Chart content={{"chartType":"bar","xKey":"parameter","series":[{"dataKey":"return","label":"年化收益","valueSuffix":"%"}],"data":[{"parameter":"1000日窗口","return":30.55},{"parameter":"1250日基准","return":27.6},{"parameter":"1500日窗口","return":18.37},{"parameter":"连续3日","return":28.02},{"parameter":"连续7日","return":28.03},{"parameter":"收紧阈值","return":28.44},{"parameter":"放宽阈值","return":26.93}]}}/>

可以看出：

- 连续确认天数的变化影响较小。
- 阈值适度变化，结果也比较接近。
- 历史窗口长度的影响比较大。

不过，1500日窗口的收益下降还涉及首次入场时间推迟，不能简单理解为1250日窗口一定更优秀。<FileCite ref_id="turn0file0" line_range_start={38} line_range_end={53}/>

## 五、目前研究到了什么程度？

| 模块 | 状态 |
|---|---|
| 数据获取 | 已完成 |
| 数据清洗与校验 | 已完成 |
| 动态分位数 | 已完成 |
| 信号生成 | 已完成 |
| ETF历史行情 | 已完成 |
| 分红与份额拆分处理 | 已完成初步实现 |
| 回测引擎 | 已完成 |
| 交易成本模拟 | 已完成 |
| 参数敏感性分析 | 已完成 |
| 时间留出检验 | 已完成初步实验 |
| 原作者完整策略复现 | 尚未完成 |
| 独立代码与数据复核 | 尚未完成 |

报告中比较严谨的一点是，它没有直接用指数涨跌代替 ETF 实际收益，而是使用了 ETF 历史行情，同时处理了停牌、份额拆分和交易成本。

但目前最大的研究局限还是**交易样本太少**，而且所谓留出段只有两次成交，也不能确认原作者设计规则时是否已经参考过这些历史数据。

你现在已经有了一套初步完整的量化研究框架。接下来不必急着继续开发功能，可以先理解这份报告里的年化收益、最大回撤、波动率、换手率和样本外检验，弄清楚这些结果究竟说明了什么。
````
