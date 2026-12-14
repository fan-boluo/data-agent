---
name: metric-query
description: "契约问数技能：理解意图、填充槽位，结构化 intent 走 query_metric 契约链路查数，澄清与终答遵循本技能规范。"
---

# 契约问数技能（metric-query）

用户提出**指标、口径、统计类**数据问题时使用此技能：理解意图 → 填充槽位 →
结构化 intent 走 query_metric 契约链路查数，享受门禁校验、行权限注入、
口径一致性检查与数值合理性校验的全套保护。

## 工作流（顺序强制）

1. **理解意图、填充槽位**：把用户问题解析为 intent 槽位（见「intent 结构与必填项」）；
2. **search_metrics 对齐口径**：确认指标逻辑名、业务含义、聚合方式、默认过滤与时间字段；
   召回多个候选且无法从问题唯一确定时，先走澄清卡（见下节），不要硬查；
3. **query_metric 执行**：以结构化 intent 一步完成「契约编译 → 门禁 → 执行」，
   返回结果自带契约 id 与门禁通过标记；
4. **按「终答规范」回复**：澄清、错误、数值引用均见对应章节。

## intent 结构与必填项

```
{
  "intentType": "query" | "compare",
  "metrics":    ["指标逻辑名", ...],          // ★ 必填（G1 硬校验）
  "dimensions": ["维度逻辑名", ...],           // 须在指标卡 dimensions 白名单内
  "time":       {"preset": "last_month", "grain": "month"},  // 或 {"start": "...", "end": "..."}
  "filters":    [{"field": "维度名", "op": "=", "values": [...]}],
  "order":      [{"field": "指标名", "dir": "desc"}],
  "limit":      10,                           // 缺省 100，硬上限 1000
  "compare":    "yoy" | "mom",                // intentType=compare 时必填
  "having":     [{"metric": "指标名", "op": ">", "value": 100}]   // 聚合结果阈值过滤
}
```

**必填规则（缺了必被门禁打回，不要试图绕过）**：

- `metrics` ≥1 个登记指标——这是唯一无条件必填项；纯明细查询（无聚合）用 `fields` ≥1 替代；
- `intentType=compare` 时必须同时声明 `compare`（yoy/mom/wow）；
- **用户问题对应不到任何登记指标或多个指标无法确定时，不得编造或拼凑 metrics**——走澄清卡向用户确认后再查询。

**可选槽位走默认**：time（缺省用指标卡/数据集默认时间字段）、limit（默认 100）、
order/filters/dimensions/having（缺省为空）。用户未表达的槽位一律留空走默认，
并在答复中标注「已采用默认：…」。

其余要点：

- 指标/维度/过滤字段一律用**语义层登记的逻辑名**，禁止物理列名、禁止编造；
- 时间语义交给 `time.preset`（如"上个月"= last_month），不要自己换算日期；
- "前 N" = `order` + `limit` 组合，不要在 SQL 里手写 ROW_NUMBER；
- 结果超过展示上限会自动截断并附 otherBucket 聚合与截断标记，答复时必须转述。

## 澄清卡（ask_user：请求内阻塞的用户交互）

**定位**：澄清卡是意图歧义与信息不完整的兜底策略，两个触发来源：

1. **平台返回**（query_metric后）：五类可澄清错误会携带候选——指标歧义（E_METRIC_AMBIGUOUS，
   多个指标混淆或召回不唯一）、维度歧义（E_DIM_AMBIGUOUS）、时间不可确定（E_TIME_UNDEFINED）、
   过滤值不在值域（E_VALUE_NOT_IN_DOMAIN）、JOIN 路径未确认（E_JOIN_UNVERIFIED）；
2. **主动发起**（query_metric前）：意图理解后仍无法唯一确定必填槽位——典型如用户说的词命中多个指标、
   search_metrics 召回不准——此时**不要**调用 query_metric 试错，直接发起澄清卡。

**用法（请求内阻塞，一轮完成问→选→出数）**：

1. 把候选组装为选项（2-4 个，每项：`label` = 语义层逻辑名或候选值，`desc` = 口径差异一句话）；
2. 调用 **ask_user(question, options)**：工具向前端推送交互卡并**阻塞等待用户点选**（也可自由填写），
   用户的选择直接作为工具结果返回（整个澄清在一个请求内完成，无需等用户下一条消息）；
3. 拿到选择后：按选项对应的口径修正 intent（必要时带 followupContractId 锚定基线）→ 重调 query_metric；
4. 返回未答（超时/未选择）：**按默认口径出数并在答复中标注「已采用默认口径：…」**，
   不要再次发起澄清。

**规则**：

- **候选未定前禁止自行猜测指标/维度/过滤值**，也不要拿相近字段拼凑答案；
- 必填槽位缺失（问题对应不到任何登记指标）时同样走 ask_user——以召回到的相近指标作为选项发起，
  而不是编造 metrics 硬查；
- 用户明确表示都不对时，如实说明语义层暂无该指标，引导用户换个说法或联系管理员登记。

## 追问（复用基线契约）

对上一问的追问（"那华南呢""换成今年""只看可租的"）**不要重述完整 intent**：

1. `intent` 只携带**变化的槽位**（"那华南呢" = 仅 `filters: [{"field":"region_name","op":"=","values":["华南"]}]`），
   未携带槽位自动继承会话最近一次成功查询；
2. 可显式传 `followupContractId`（上一次 query_metric 结果里的契约 id）锚定基线；
3. 列表槽位（filters/dimensions/metrics）语义为**整体替换**，想保留原过滤须显式重传；
4. 纯结果操作（"只看前 5""按数值倒序"之外不改口径的追问）未改变任何槽位时自动复用基线契约执行，数字与上一问一致；
5. 追问结果会标注继承/覆盖了哪些槽位，答复中转述口径来源；基线失效（权限/口径变更）会返回
   E_SEMANTIC_STALE，此时改用完整 intent 重新提问，禁止绕行 raw SQL。

## 终答规范（数值引用与证据）

答复里的每个数字都必须有平台背书，**自报数值无效**：

1. **直接数值**（结果集里原样给出的）：直接引用，禁止心算替代、禁止编造；
2. **派生数值**（结论里出现结果集未直接给出的合计/占比/变化率）：调用 query_metric 时传
   `claims` 断言，平台用结果集重算核对——
   `[{"id":"c1","metric":"...","type":"total","value":123},
     {"id":"c2","metric":"...","type":"share","value":0.35,"filter":{"column":"brand","values":["大众"]}},
     {"id":"c3","metric":"...","type":"growth","value":0.12,"period":"current"}]`
   - type 语义：total=加总（可加性）、share=占比（份额归一）、delta/growth=两期变化（需 compare 查询）；
   - 返回 extras.claims 带 verified/mismatch/skipped 逐条结论，**mismatch 的数字禁止写入结论**；
3. **报告链路**引用数字：generate_report 传 `evidence`（`[{"contractId": 契约id, "claims": [...]}]`），
   平台重新执行契约复算，全部通过才落盘——仅报告智能体适用，问数模式不出报告；
4. 结果出现【结果不可信】（数学断言未过，已自动重算一次）时，数据仅供参考，结论必须如实说明。

## 结果与错误处理

- **成功**：按「终答规范」输出——先给结论，再列关键数值与口径说明（指标名、时间范围、维度）。
- **澄清类错误**：按「澄清卡」一节调 ask_user 发起选择卡，候选未定禁止猜测。
- **可重试错误（retryable=true）**：按 hint 修正 intent 后重试，最多 2 次。
- **不可重试（如 E_PERMISSION_DENIED / E_CALIBER_CONFLICT）**：如实向用户说明原因，
  不要绕行 raw SQL 读取受限数据。
- 结果附 ⚠️ 提示（小基数/波动/结果不可信）时，必须在答复中转述，不得隐瞒。

## 红线

- **禁止**直接写 raw SQL 聚合绕过契约链路；
- 行数多时依赖 intent 的 `limit`，不要反复翻页。
