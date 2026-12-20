---
name: metric-query
description: "契约问数技能：理解意图、填充槽位，结构化 intent 走 query_metric 契约链路查数，澄清与终答遵循本技能规范。"
---

# 契约问数技能（metric-query）

用户提出**指标、口径、统计类**数据问题时使用此技能：理解意图 → 填充槽位 →
结构化 intent 走 query_metric 契约链路查数，享受门禁校验、行权限注入、
口径一致性检查与数值合理性校验的全套保护。

## 工作流（顺序强制）

1. **指标对齐（先做）**：把用户口语里的指标名用 `resolve_metrics` 对齐成语义层逻辑名——
   该工具一次完成别名精确命中 + 多路检索 + 歧义澄清（命中多个口径会弹澄清卡请你/用户点选），
   返回"直接命中 / 用户澄清后确定 / 超时默认口径 / 未登记"的直观结论、命中通道与检索证据；
   只有返回 `resolved`/`clarified`/`defaulted` 的逻辑名才能填进 intent.metrics。
   指标名不确定时也可用它试（比 `search_metrics` 更直接，后者偏浏览口径定义）；
2. **填充 intent 并执行**：用对齐后的逻辑名组装 intent，调 `query_metric` 一步完成
   「契约编译 → 门禁 → 执行」。query_metric 不再做指标消歧，传入的业务名/口语名会被引擎拒绝；
3. **按「终答规范」回复**：澄清、错误、数值引用均见对应章节。

> 边界：`resolve_metrics` 只负责**指标**对齐。维度/过滤字段、表与 JOIN 属于另一维度，
> 需要时用 `search_tables` / `describe_table_card` / `find_join_path`（自由 SQL 链路），
> 契约问数链路里这些由门禁自动处理，一般无需手动探索。

## intent 结构与必填项

```
{
  "intentType": "query" | "compare",
  "metrics":    ["指标逻辑名", ...],          // ★ 必填，须来自 resolve_metrics 对齐结果（G1/G2 硬校验）
  "metricRefs": [{"name": "指标逻辑名", "id": 42, "via": "alias|hybrid", "clarified": false}],  // 可选：resolve_metrics 的对齐证据，G2 会复核 id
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

- `metrics` ≥1 个登记指标——这是唯一无条件必填项；必须是 `resolve_metrics` 对齐后的逻辑名，不得直接写口语名；纯明细查询（无聚合）用 `fields` ≥1 替代；
- `intentType=compare` 时必须同时声明 `compare`（yoy/mom/wow）；
- **用户问题对应不到任何登记指标或多个指标无法确定时，不得编造或拼凑 metrics**——用 `resolve_metrics` 对齐（返回 `unregistered`/`needs_rewrite` 时按其提示重新表述或向用户说明）；
- `metricRefs` 可把 `resolve_metrics` 返回的 `{name, metricId, via, clarified}` 原样回填（字段映射 name/metricId→id），G2 会独立复核，填错会被拒绝——不确定就留空。

**可选槽位走默认**：time（缺省用指标卡/数据集默认时间字段）、limit（默认 100）、
order/filters/dimensions/having（缺省为空）。用户未表达的槽位一律留空走默认，
并在答复中标注「已采用默认：…」。

其余要点：

- 指标/维度/过滤字段一律用**语义层登记的逻辑名**，禁止物理列名、禁止编造；
- 时间槽位按下面「时间槽位填写规范」填写；
- "前 N" = `order` + `limit` 组合，不要在 SQL 里手写 ROW_NUMBER；
- 结果超过展示上限会自动截断并附 otherBucket 聚合与截断标记，答复时必须转述。

### 时间槽位填写规范

`time` 共 6 个字段：`preset` 与 `start`/`end` 二选一，其余可选。

| 字段 | 取值 | 说明 |
|---|---|---|
| `preset` | 见下表 | 相对时间预设，与 `start`/`end` 二选一 |
| `start` / `end` | `YYYY-MM-DD` 或 ISO datetime | 明确区间，与 `preset` 二选一；`start` 必须早于 `end` |
| `basis` | `natural` / `rolling` | 可省略；`last_7d`/`last_30d` 自动为 `rolling`，其余 `natural` |
| `grain` | `day` / `week` / `month` / `quarter` / `year` | 可省略，用户明确要求按天/周/月分组时才填 |
| `timezone` | IANA 时区名 | 可省略，缺省用平台时区 |

**自然语言 → preset 映射**（有对应 preset 时一律用 preset，不自己换算日期）：

| 用户说法 | preset |
|---|---|
| 今天 / 昨天 | `today` / `yesterday` |
| 本周 / 上周 | `this_week` / `last_week` |
| 本月 / 上个月 | `this_month` / `last_month` |
| 本季度 / 上季度 | `this_quarter` / `last_quarter` |
| 今年 / 去年 | `this_year` / `last_year` |
| 月初至今 / 年初至今 | `mtd` / `ytd` |
| 最近 7 天 / 最近 30 天 | `last_7d` / `last_30d` |

**没有对应 preset 的说法**（"前天""上上个月""去年 Q3"等）：

- 用户给了明确日期（如"2026-01-01 到 2026-01-31"）→ 直接填 `start`/`end`；
- 只有相对说法 → 按当前日期推算成 `start`/`end`，答复中标注「时间范围按相对说法推算：YYYY-MM-DD ~ YYYY-MM-DD」；推算不确定（如"最近一段时间"）→ 走 ask_user 澄清，不要猜；
- 用户未提时间 → `time` 留空，平台按指标卡默认时间字段 + 平台默认预设补全，答复中标注「已采用默认时间范围：…」。

**校验兜底（由平台执行，不需你复述）**：`preset`/`grain`/`basis` 受枚举校验，未知字段一律拒绝；具体日期区间由平台按当前时间确定性展开，并校验起止顺序、时区合法与数据就绪。填错不会静默进入 SQL，而是返回带候选的结构化错误——按 hint 修正重试，不要绕过。

## 澄清（resolve_metrics 内置 + ask_user 兜底）

**定位**：澄清是意图歧义与信息不完整的兜底策略，两个触发路径：

1. **指标口径歧义 → resolve_metrics 内置**：`resolve_metrics` 命中多个口径时，平台
   **直接向用户弹澄清卡并阻塞等待点选**（请求内完成问→选），返回 `clarified` + 确定逻辑名；
   超时按默认口径（`defaulted`）；用户选「都不是」返回 `needs_rewrite`（结合回复重试）；
   未登记返回 `unregistered` + 相近候选。你拿到结论后再决定是否调 query_metric；
2. **ask_user 兜底（其余歧义与信息不完整）**：维度歧义、时间不可确定、过滤值不在值域、
   JOIN 未确认等错误（带候选 JSON）——此时**不要**反复调用 query_metric 试错，
   把候选组装为选项直接调 ask_user 发起澄清。

**ask_user 用法（请求内阻塞，一轮完成问→选→续跑）**：

1. 把候选组装为选项（2-4 个，每项：`label` = 语义层逻辑名或候选值，`desc` = 口径差异一句话）；
2. 调用 **ask_user(question, options)**：工具向前端推送交互卡并**阻塞等待用户点选**（也可自由填写），
   用户的选择直接作为工具结果返回（整个澄清在一个请求内完成，无需等用户下一条消息）；
3. 拿到选择后：按选项对应的口径修正 intent → 重调 query_metric；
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
   未携带槽位自动继承会话最近一次成功查询（基线契约由平台按会话自动定位，无需也无法传契约 id）；
2. 列表槽位（filters/dimensions/metrics）语义为**整体替换**，想保留原过滤须显式重传；
3. 纯结果操作（"只看前 5""按数值倒序"之外不改口径的追问）未改变任何槽位时自动复用基线契约执行，数字与上一问一致；
4. 追问结果会标注继承/覆盖了哪些槽位，答复中转述口径来源；基线失效（权限/口径变更）会返回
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
- **澄清类错误**：指标口径歧义由 resolve_metrics 处理（见「澄清」一节）；其余澄清类错误按
  「澄清」一节调 ask_user 发起选择卡，候选未定禁止猜测。
- **可重试错误（retryable=true）**：按 hint 修正 intent 后重试，最多 2 次。
- **不可重试（如 E_PERMISSION_DENIED / E_CALIBER_CONFLICT）**：如实向用户说明原因，
  不要绕行 raw SQL 读取受限数据。
- 结果附 ⚠️ 提示（小基数/波动/结果不可信）时，必须在答复中转述，不得隐瞒。

## 红线

- **禁止**直接写 raw SQL 聚合绕过契约链路；
- 行数多时依赖 intent 的 `limit`，不要反复翻页。
