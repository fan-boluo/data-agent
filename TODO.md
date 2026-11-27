# TODO —— 数据分析智能体能力补齐计划

> 目标：Agent 基建（编排 / 记忆 / 韧性 / 可观测 / HITL / 图表报告）已基本闭环，
> 当前主线转入**垂直问数层**：把"模型自由写 SQL"改成"模型填槽位 + 平台编译契约"。
>
> 设计文档：`docs/问答设计.md`（能力矩阵 / 契约内核 / 时间语义解析 / 启用清单）。
>
> 执行顺序：**A 能力矩阵 → B 契约内核 → C 就绪门禁 → D 元数据 onboarding
> → F 冒烟回归 → G 可信度与归因**，逐轮路由（Q5）作为优化穿插；评测重规划与 P1/P2 并行推进。
> 原则：**确定性归平台，语义理解归模型**。每项完成即更新本文档勾选状态。

---

## 0. 验收标准

### 已有能力（基建）
- [x] **危险操作**：HITL 拦截 → 审批通过后执行 → 拒绝后 agent 改路（E2E 已验证拒绝分支）
- [x] **图表与报告**：一句话 → 交互式 ECharts + PNG + Markdown 报告，前端可预览
- [x] **链路可见**：前端时间线展示 think / 工具调用 / 结果，可折叠
- [ ] **工具故障**：熔断 → 自动下线 → 其他 agent 改路 → 恢复后半开探测（链路测试已覆盖，E2E 演示待补）
- [ ] **复杂分析**：planner 拆 DAG → 并行派发 → 中途 kill → 恢复续跑

### 问数层（新增主线）
- [ ] **口径不猜**：指标 / 时间 / 维度歧义时返回澄清，不落默认猜测
- [ ] **结果不漂移**：同一问题两次执行结果指纹一致；追问复用上轮契约，不重写指标与时间
- [ ] **结果可复现**：契约 + SQL + 结果指纹 + 数据哈希全量留痕，可回放
- [ ] **结论有校验**：归因类结论通过数学断言（Σ贡献=总变化 / Σ份额=1 / 变化量自洽）
- [ ] **一句话问数**：语义层召回 → 契约 → SQL → 图表 → 结论，端到端可复现
- [ ] **一键评测**：题集自动跑完 → 对比报告 → 失败归因

---

## 一、问数层（当前主线）

> 定位：现有语义层（表卡 / 列卡 / 关系边 / 指标卡 / 已验证问答）已经是"数据地图"，
> 但它只在提示词层影响模型；缺的是语义 → SQL 之间的**确定性编译层**。
> 完整设计见 `docs/问答设计.md`。

**阶段划分（平台优先，前四阶段与数据无关）**

| 阶段 | 内容 | 对应条目 | 依赖数据 | 设计 |
|---|---|---|---|---|
| A | 能力矩阵：确定契约必须支持的 SQL 形态 | Q00-1 | 否 | ✅ 已完成 |
| B | 契约内核：intent schema + 编译器 + 校验 + 时间解析 | Q1 / Q3 | 否 | ✅ 已完成 |
| C | 就绪门禁 + 自动回退 + 零业务词校验 | Q00-2/3/4 | 否 | ✅ 已完成 |
| D | 元数据 onboarding 流水线 | Q0 / Q00-5 | 通用 | ✅ 已完成 |
| E | 端到端冒烟与回归（用库中 dvdrental / tpcds_sf1） | 现有评测链路 | 是（可替换） | — |
| F | 可信度与归因：澄清 → 快照 → 数学验证 → 归因 | Q2 / Q4 / Q6 / Q7 | 是 | 待设计 |
| 优化 | 逐轮路由 | Q5 | 否 | — |

### Q00 平台底座前置（无数据依赖，先做）
- [x] **能力矩阵**（`docs/问答设计.md` §一）：19 格四分法判定完成
      —— 契约原生 9 / 契约受限 5 / 逃生通道 2 / 不支持 3
- [ ] **契约就绪门禁**：≥1 个 verified 指标 + 指标绑定默认时间字段 + 涉及维度列已登记 +
      join 图对用到的表为 verified，才允许走契约链路
- [ ] **自动回退**：未就绪数据集继续走现有 raw SQL 链路，答复标注"未走契约校验"
- [ ] **零业务词校验**：源码扫描规则，编译器目录出现业务词 / 表名 / 字段名即判失败
- [ ] **onboarding 流水线**（设计见 `docs/问答设计.md` 附录 A.4 / E）：爬 catalog（`catalog/pg_crawler.py`）→
      按注释生成表卡草稿 → LLM 草拟 role / value_domain / default_time_field → 人工审核置 verified → 输出"契约就绪报告"
- [ ] **两套数据集完成初始化**：dvdrental / tpcds_sf1 按附录 E 清单补齐列角色、指标卡、verified 关系
      （由用户执行，不额外造夹具）

### Q0 语义层字段补齐（并入阶段 D：onboarding 流水线）
- [x] `meta_metric` 增加 `default_time_field`（默认时间字段，避免"上个月"猜错列）—— DDL 已加
- [x] `meta_column` 增加 `role`（dimension / measure / time / key）、`default_agg`、`value_domain`（受控枚举 + 别名映射）—— DDL 已加
- [ ] 指标卡 `expression` / `dimensions` 与契约 schema 对齐，明确可用维度清单
- [ ] 语义层同步脚本：从 information_schema 同步后补齐上述字段（草稿态人工确认）
- 涉及：`init/semantic_schema.sql`、`ai_service/semantic/`、语义层导入脚本

### Q1 查询契约（Contract-first，最高杠杆）—— 设计见 `docs/问答设计.md` §二
- [x] `QueryIntent` schema 落地（`semantic/contract/intent.py`：含 `fields` 明细选列、枚举白名单、注入扫描）
- [x] 契约编译器（`contract/compiler.py`：标识符取自元数据、参数化、强制 LIMIT、稳定排序、BFS join）
- [x] 十道门禁 G1-G10（`contract/gates.py`，按序短路，产出归一化 `ResolvedQuery`）
- [x] 结构化错误协议（`contract/errors.py`：`{code, message, candidates[], hint, retryable}`）
- [x] 契约落库：`semantic.query_contract` / `semantic.query_snapshot`（`contract/store.py` + DDL）
- [x] 两个工具：`build_query_contract` / `execute_query`（`tools/contract.py`）
- [ ] `data_explore` agent 改为"输出 intent 优先"，SQL 直写降级为逃生通道（保留沙箱能力）
- 已知偏差（B 阶段实现）：
  - HAVING、自关联 JOIN、窗口/CTE 未做模板：分别按 `E_ROLE_MISMATCH` / `E_JOIN_UNVERIFIED` 拒绝或走逃生通道
  - 大结果仅强制 LIMIT，采样与截断标记待补
  - G7 仅做数据源/schema 白名单，行级过滤与列脱敏待补
  - 工具已注册但 agent 提示词未改，需在 F 阶段按灰度开关接入
- 涉及：`init/semantic_schema.sql`、`ai_service/semantic/`（新增 contract 模块）、
  `agent/agents/data_explore_agent.py`、`ai_service/tools/`

### Q2 澄清门禁（clarify before guess）
- [ ] 执行前四项检查：指标唯一命中 / 时间范围明确 / 维度无歧义 / 值域可映射
- [ ] 澄清结果经 SSE 下发，前端渲染选项卡片（复用 HITL 弹窗交互）
- [ ] 澄清结果写回本任务状态，下一轮直接复用，不重复提问
- [ ] 澄清次数上限与超时降级策略（超限走默认口径并在答复中标注）
- 涉及：`agent/hitl.py`（同构的 gate）、`gateway/api/chat.py`、`frontend/src/pages/app/AppChatPage.vue`

### Q3 时间语义确定性解析 —— 规则见 `docs/问答设计.md` §三
- [x] 确定性时间解析器（`contract/time_parser.py`）：14 个 preset 左闭右开，yoy/mom/wow 基期，闰日回退
- [ ] 解析结果回显（答复首行标注时间范围），可被用户纠正
- [x] 时区与口径（natural / rolling）可配置（`config.json#qa`）
- 涉及：`ai_service/semantic/`（新增 time_parser）、`utils/config.py`

### Q4 结果快照与追问复用
- [ ] 每轮落 result snapshot：契约 + SQL + 行数 + 结果指纹 + 结果文件
- [ ] 追问只覆盖变更槽位（"那华南呢" → 仅改 filter），指标/时间/维度复用上轮契约
- [ ] 结果指纹用于"同题两次一致性"回归，纳入评测
- [ ] 与现有 turn snapshot / 记忆水位机制对齐，避免双份事实源
- 涉及：`chat_message/persist.py`、`ai_service/semantic/`、`agent/runtime_schema.py`

### Q5 逐轮路由（快速链路 / 规划链路）
- [ ] 单指标单表简单问数 → 契约快链路（低延迟、低随机性）
- [ ] 多步对比 / 归因 / 报告 → 现有 planner 规划链路
- [ ] 每轮重新判断路由，不把会话锁定在某一模式；快链路的中间结果补入后续复杂分析的规范上下文
- 涉及：`agent/auto_plan_manager.py`、`agent/agents/leader_agent.py`、`utils/config.py`

### Q6 结果数学验证器
- [ ] 可加性：`Σ贡献 = 总变化量`
- [ ] 份额归一：`Σ份额 = 1`
- [ ] 变化量自洽：`变化量 = 当前值 - 基期值`
- [ ] 不通过则打回重算或标注"结果不可信"，不允许直接输出结论
- [ ] 验证结果进 Trace 与评测报告
- 涉及：`guardrail/`（输出验证同层）、`agent/critic.py`（重做时的可信度输入）

### Q7 指标归因（依赖 Q1 + Q6）
- [ ] 归因 Planner：时间对比 → 维度下钻 → 贡献度分解 → Top-N 归因
- [ ] 贡献度算法：绝对差 / 相对差 / 份额，多因素叠加给置信度
- [ ] 归因报告模板（结论先行 + 依据 + 下钻路径）
- [ ] 评测：构造"已知注入异动"场景，度量 Top-1 / Top-3 维度命中率、贡献度误差
- 涉及：`agent/agents/`（新增归因 agent）、`ai_service/semantic/`、`scripts/eval/`

---

## 二、待完成（原有计划剩余项）

### P0-1  PG 回归基线 —— ⏸ 暂停（随评测体系重新规划）
- [ ] 确认环境：宿主机 PG（5432）+ 业务库 `business.dvdrental` / `tpcds_sf1` 可连
- [ ] 确认语义层已注册该数据源（`semantic.meta_datasource` 有记录）
- [ ] 启动后端（8456），跑 `ai_service/eval/eval.py` 四步：`import-cases` → `replay` → `score` → `report`
- [ ] 用 `scripts/eval/dvdrental/question.json` 跑一轮，产出台账
- [ ] 基线指标：EX / VES / ValidRate / 平均步数 / 平均耗时 / 工具失败率
- [ ] 结果落 `scripts/eval/report/baseline_YYYYMMDD.md`
- 备注：MySQL→PG 迁移后未验证的部分（工具、语义层召回、trace 落库）在此一并暴露

### P0-2  评测平台化 —— 服务端已完成，方向待重新规划
- [x] 建表（`init/eval_schema.sql`）：`eval_datasets` / `eval_cases` / `eval_runs` / `eval_run_items`
- [x] 服务层：`ai_service/eval/`（runner + scorer + store + reporter），CLI 与服务端同一份口径
- [x] API：`POST /admin/eval/runs` 异步触发；`GET /admin/eval/runs/{id}` 查进度；
      `GET /admin/eval/runs/{id}/compare` 基线对比
- [x] 6 维指标：准确性(EX) / 有效性(VES) / SQL 有效率 / 工具成功率 / 平均步数 / 平均耗时
      （另含上下文占用均值与压缩率，失败归类写 `metrics.categories`）
- [x] 失败归因：规则化归类 + 报告内失败题明细
- [x] 后台执行开关关闭：`config.json#eval.enabled=false`，`create_run` 前置拒绝
- [ ] 前端页面：评估基准 / 评估执行（进度）/ 评估结果（雷达图）/ 评估榜单
- 现状：`router.py` 已迁为 `api/eval_router.py`；整体方向待重规划后再定保留/改造范围

### 评测体系（待重新规划，暂缓）
- 现状：自定义标准题集（dvdrental / tpcds_sf1）+ 离线重放 + EX/VES 打分 + 服务端 run/对比 API
- 问题：本质是"把命令行搬到前端"，只评 SQL 对错，覆盖不到真实使用形态
- [ ] 在线评测：采样用户真实请求（无标准答案），指标 = 回答质量 / 工具链合理性 / 步骤效率 / 记忆命中
- [ ] 自定义题集保留为**回归评测**（有 gold_sql 时才用 EX/VES）
- [ ] 把 agent 当"分析师"评：过程（工具选择、参数、纠错）+ 结果（结论正确性、可解释性）+ 记忆一致性
- [ ] 参考开源方案（LangFuse / DeepEval / RAGAS / DB-GPT 评测模块）后再定实现
- 结论：P0-1 / P0-2 不作为当前阻塞项

### P0-6  Critic（终答质量审查）—— 已下线，待重新规划
> 已知问题：① 复杂任务多步证据链无法用一次终答审查覆盖；② 整段 `chat_messages` 送审会混入其他轮次；
> ③ 审查内容需按任务复杂度分级。重新规划前不得恢复无条件审查。
- [x] 只读审查实现（`agent/critic.py`，不挂执行类工具）
- [x] 结构化 verdict：`{answered, grounded, issues[], suggestion, score}`
- [ ] 门控重设计：按任务复杂度/证据范围决定是否审查、审查哪些内容（废弃"整段历史送审"）
- [ ] 接入点：planner 模式逐任务回传后审查（看板任务进 reviewed 态）
- [ ] 可观测：verdict 写看板；评测报告加"审查通过率 / 重派率"
- 说明：Q6 数学验证器落地后，critic 的可信度判定以验证结果为依据

### P1-2  工具可用性管控（DB 化）—— 框架完成，表结构待设计
- [x] 工具可用性来源 `agent.tool_setting`（按 app_id 管控），不再从内存熔断器判断
- [x] `_resolve_tool_catalog(app_id)` 每次按 app 查可用工具集 + agent 白名单构建目录
- [x] 熔断与目录解耦：熔断只在执行层兜底，open 时返回失败由 LLM in-loop 改路
- [ ] `agent.tool_setting` 表结构 + 读写实现
- [ ] skill 可用性同样按 app_id 开关（与 tool 同模型）

### P1-5  memory 效果评测 —— 脚本就绪，待运行
- [x] 20 条样本：跨 session 追问命中率（10）/ 污染率（5）/ 一致性（5）
- [ ] 运行脚本产出 MD 报告，并入服务端评测体系
- 前置：PG memory schema + embedding 可用

### P1-6  并发 / 熔断 / 工具异常测试 —— 用例已补齐，待运行
- [x] `test_tool_concurrency.py`：限流 / 两级信号量 / 同批去重 / 回填映射
- [x] `test_tool_degradation.py`：熔断 → 目录解耦 → 半开恢复
- [x] `test_skill_loader.py`：skill 加载与渲染
- [ ] 批量运行并归档结果，补一条工具故障 E2E 演示

### P1-7  监控指标验证
- [ ] 启动 `monitoring` profile，逐项核对 LLM / tool / memory / 上下文 指标
- [ ] 截图归档（用 Grafana，不自研面板）

### P2（可选，控制投入）
- [ ] TPC-DS SF1 抽 20-30 题跑一遍，重点看复杂 SQL 失败归因（不追求高分）
- [ ] Locust 并发压测，出 P99 数据
- [ ] 轻量 MCP client（加分项，非必须）

---

## 三、明确不做
- 把 agent-as-tool 改成 handoff（现有 Supervisor 模式够用）
- 照搬 yolo-data 的 14 阶段 Workflow / Skill 层抽象（个人项目过重）
- 多数据源适配 Doris / TiDB（非当前场景）
- 自研监控面板（用 Grafana）

---

## 四、已完成（留档）

### 问数层设计
- [x] 能力矩阵：19 格四分法判定（`docs/问答设计.md` §一）
- [x] 契约内核设计：Intent / Contract / 十道门禁 / 错误协议 / 落库 / 接入方式（§二）
- [x] 时间语义解析：12 个预设 + 口径与时区规则（§三）
- [x] 启用清单：初始化顺序与管理员审核职责（附录 E）

### 问数层实现
- [x] 契约内核与工具：`semantic/contract/`（intent / errors / time_parser / gates / compiler / store）+
      `tools/contract.py`（`build_query_contract` / `execute_query`）
- [x] DDL 与配置：`init/semantic_schema.sql` 增量（`default_time_field` / `role` / `default_agg` /
      `value_domain` / `query_contract` / `query_snapshot`）；`config.json#qa`（`enabled=false`）
- [x] 语义配置管理端：`api/semantic_admin_router.py`（概览/就绪、表列标注、指标卡、关系核验、采集）
      + `semantic/store/admin_store.py` + 前端 `SemanticConfigPage.vue` / `semanticController.ts`

### 编排与执行
- [x] 多 Agent 编排：`Supervisor + Planner + 执行型子 Agent`，agent-as-tool 派发，
      并行派发与单任务失败隔离（`auto_plan_manager.py`）
- [x] ReAct 引擎：`BaseReActAgent` think → act → observation → verify，工具白名单按 agent 粒度配置
- [x] 子 Agent 失败处理（P1-1）：重试只在 in-loop（observation 阶段），dispatch 层不自动外重试；
      最终失败以原因原文回填，由 leader 改路；`retry_count` 收入 `SubAgentInfo`

### 稳定性与可观测
- [x] LLM 熔断 / fallback / 恢复实测（`backend/tests/llm_breaker/`）
- [x] 工具级三态熔断（`agent/tools/tool_circuit.py`：闭合 / 打开 / 半开探测）
- [x] 全链路 Trace：多级 Span + Prometheus 指标 + Grafana 看板（LLM / tool 已核验，memory 待补）
- [x] 输出护轨（P1-3）：PII 脱敏 / 无依据数字检测 / 越权表名拦截，挂 `AFTER_LLM_INVOKE`

### 交互闭环
- [x] HITL Gate（P0-3）：风险策略（写操作 / 全表扫 / 导出 / 跨 schema）→ 统一收敛到
      `BEFORE_TOOL_CALL` 两个监听器（权限守卫 + 审批守卫）；挂起 + SSE `ApprovalRequired`；
      `POST /chat/approval`（approve / reject / approve_with_edit）；前端审批弹窗；E2E 已验证拒绝分支
- [x] 图表可视化 + 分析报告（P0-4）：`plot_chart` 双输出（ECharts option / PNG）、`MessageType.CHART`、
      `reporter` 子智能体规划图表并拼接 `generate_report`、保留期清理统一收口 `RetentionScheduler`
- [x] 前端分析链路展示（P0-5）：`AnalysisTimeline.vue` + `ToolNodeItem.vue` + `ToolResultMedia.vue`，
      按 turn 分组、与看板 task_id 关联
- [x] skill 集成到 agent（P1-4）：`SkillManager.build_prompt()` 注入，按 agent allowlist 配置

### 语义层与评测
- [x] **评测基线（2026-11-05）**：dvdrental 46 题，EX 84.00% / Valid SQL 92.00% / VES 0.712；
      easy 84.62%（11/13）、medium 100%（21/21）、hard 83.33%（10/12）；
      失败归因全部为 `result_mismatch`，集中在 `window_function`(0/1)、`cte`(2/3)、`having`(3/4)，
      典型形态"执行 1 行 vs gold 14596 行""45 行 vs gold 3794 行"（过滤条件/粒度丢失）——
      正好是契约校验（时间明确、过滤必填、维度白名单）能直接命中的失败模式
      → 报告：`scripts/eval/report/report_20261105_193101.md`
- [x] 语义层元数据：表卡 / 列卡 / 关系边 / 指标卡 / 已验证问答（PostgreSQL + pgvector + pg_trgm）
- [x] 语义层检索工具：`search_tables` / `describe_table_card` / `find_join_path` /
      `search_metrics` / `find_verified_queries`
- [x] 评测脚本四步链路（`ai_service/eval/eval.py`）
- [x] 评测服务端（P0-2 服务层部分）：建表 / runner / scorer / store / API
