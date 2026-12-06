<template>
  <div class="eval-tab">
    <a-card class="panel-card" size="small">
      <div class="toolbar">
        <span class="filter-label">评测任务</span>
        <a-select
          v-model:value="selectedRunId"
          style="width: 320px"
          placeholder="选择评测任务"
          :options="runOptions"
          show-search
          option-filter-prop="label"
          @change="loadDetail"
        />
        <a-button size="small" :disabled="!selectedRunId" @click="loadDetail">刷新</a-button>
        <a-select
          v-model:value="compareTargetId"
          style="width: 200px"
          placeholder="对比对象（默认基线）"
          allow-clear
          show-search
          option-filter-prop="label"
          :options="compareOptions"
        />
        <a-button size="small" :disabled="!detail" @click="openCompare">对比运行</a-button>
        <a-button size="small" :disabled="!detail?.run?.report_md" @click="openReport">查看报告</a-button>
        <a-button size="small" :disabled="!detail?.run?.report_md" @click="handleDownloadReport">下载报告</a-button>
        <span v-if="polling" class="polling-dot">运行中，自动刷新</span>
      </div>

      <a-empty v-if="!detail" description="请选择评测任务查看结果" />

      <template v-else>
        <a-descriptions bordered :column="4" size="small" class="run-meta">
          <a-descriptions-item label="任务">#{{ detail.run.id }} {{ detail.run.name }}</a-descriptions-item>
          <a-descriptions-item label="状态">
            <a-tag :color="runStatusColor(detail.run.status)">{{ runStatusLabel(detail.run.status) }}</a-tag>
          </a-descriptions-item>
          <a-descriptions-item label="进度">
            {{ detail.run.case_done }}/{{ detail.run.case_total }}
            <span v-if="detail.run.case_failed" class="failed-text">（失败 {{ detail.run.case_failed }}）</span>
          </a-descriptions-item>
          <a-descriptions-item label="版本">
            {{ detail.run.dataset_version_id ? `#${detail.run.dataset_version_id}` : '当前草稿' }}
          </a-descriptions-item>
          <a-descriptions-item label="开始时间">{{ formatDateTime(detail.run.started_at) }}</a-descriptions-item>
          <a-descriptions-item label="结束时间">{{ formatDateTime(detail.run.ended_at) }}</a-descriptions-item>
          <a-descriptions-item label="人工复核">{{ metrics.human_reviewed ?? 0 }} 题</a-descriptions-item>
          <a-descriptions-item label="运行错误">{{ detail.run.error || '-' }}</a-descriptions-item>
        </a-descriptions>

        <a-row :gutter="12" class="metric-row">
          <a-col v-for="item in metricCards" :key="item.label" :span="6">
            <div class="metric-card">
              <div class="metric-label">{{ item.label }}</div>
              <div class="metric-value">{{ item.value }}</div>
            </div>
          </a-col>
        </a-row>

        <div class="section-title">逐题结果</div>
        <BaseTable
          row-key="id"
          size="small"
          :columns="itemColumns"
          :data-source="detail.items"
          :fill-height="false"
          :scroll="{ x: 1500 }"
        >
          <template #bodyCell="{ column, record }">
            <template v-if="column.dataIndex === 'status'">
              <a-tag :color="itemStatusColor(record.status)">{{ itemStatusLabel(record.status) }}</a-tag>
            </template>
            <template v-else-if="column.dataIndex === 'difficulty'">
              <a-tag :color="difficultyColor(record.difficulty)">{{ difficultyLabel(record.difficulty) }}</a-tag>
            </template>
            <template v-else-if="column.dataIndex === 'answer_type'">
              {{ record.answer_type === 'sql' ? 'SQL' : '文本' }}
            </template>
            <template v-else-if="column.dataIndex === 'ex'">
              <a-tag v-if="record.ex === 1" color="green">正确</a-tag>
              <a-tag v-else-if="record.ex === 0" color="red">错误</a-tag>
              <span v-else>-</span>
            </template>
            <template v-else-if="column.dataIndex === 'error_type'">
              <a-tag v-if="record.error_type" :color="errorTypeColor(record.error_type)">
                {{ errorTypeLabel(record.error_type) }}
              </a-tag>
              <span v-else>-</span>
            </template>
            <template v-else-if="column.dataIndex === 'table_recall'">
              {{ itemRecall(record) }}
            </template>
            <template v-else-if="column.dataIndex === 'duration_ms'">
              {{ formatDuration(record.duration_ms) }}
            </template>
            <template v-else-if="column.dataIndex === 'cost_ratio'">
              <span :class="{ 'failed-text': record.efficiency?.cost_flag === 'high' }">
                {{ record.efficiency?.cost_ratio == null ? '-' : Number(record.efficiency.cost_ratio).toFixed(2) }}
              </span>
            </template>
            <template v-else-if="column.dataIndex === 'action'">
              <a-button type="link" size="small" @click="openItem(record)">详情</a-button>
            </template>
          </template>
        </BaseTable>
      </template>
    </a-card>

    <!-- 单题详情 -->
    <a-drawer v-model:open="itemOpen" title="单题结果详情" width="980" destroy-on-close>
      <a-spin :spinning="itemLoading">
        <template v-if="itemDetail">
          <a-descriptions bordered :column="3" size="small">
            <a-descriptions-item label="题号">{{ itemDetail.case_code }}</a-descriptions-item>
            <a-descriptions-item label="状态">
              <a-tag :color="itemStatusColor(itemDetail.status)">{{ itemStatusLabel(itemDetail.status) }}</a-tag>
            </a-descriptions-item>
            <a-descriptions-item label="判定">
              <a-tag v-if="itemDetail.ex === 1" color="green">正确</a-tag>
              <a-tag v-else-if="itemDetail.ex === 0" color="red">错误</a-tag>
              <span v-else>-</span>
            </a-descriptions-item>
            <a-descriptions-item label="问题" :span="3">{{ itemDetail.question }}</a-descriptions-item>
            <a-descriptions-item label="错误类型">{{ errorTypeLabel(itemDetail.error_type) }}</a-descriptions-item>
            <a-descriptions-item label="步骤">{{ itemDetail.steps ?? '-' }}</a-descriptions-item>
            <a-descriptions-item label="耗时">{{ formatDuration(itemDetail.duration_ms) }}</a-descriptions-item>
            <a-descriptions-item label="工具调用">
              {{ itemDetail.tool_calls ?? 0 }}（失败 {{ itemDetail.tool_failures ?? 0 }}）
            </a-descriptions-item>
            <a-descriptions-item label="上下文占用">
              {{ itemDetail.context_usage == null ? '-' : formatPercent(itemDetail.context_usage) }}
            </a-descriptions-item>
            <a-descriptions-item label="Trace">
              <span class="mono tiny">{{ itemDetail.trace_id || '-' }}</span>
            </a-descriptions-item>
          </a-descriptions>

          <a-tabs class="detail-tabs">
            <a-tab-pane key="judge" tab="判定信息">
              <a-alert v-if="itemDetail.detail" type="warning" :message="itemDetail.detail" show-icon class="detail-alert" />
              <a-alert v-if="itemDetail.error" type="error" :message="itemDetail.error" show-icon class="detail-alert" />
              <div class="block-label">表召回</div>
              <pre class="json-block">{{ formatJson(itemDetail.table_recall) }}</pre>
              <div class="block-label">计划成本（efficiency）</div>
              <pre class="json-block">{{ formatJson(itemDetail.efficiency) }}</pre>
              <div class="block-label">参考 SQL</div>
              <pre class="json-block">{{ itemDetail.sql_query || '-' }}</pre>
              <div class="block-label">参考结果</div>
              <pre class="json-block">{{ formatJson(itemDetail.expected_result) }}</pre>
              <template v-if="itemDetail.text_config">
                <div class="block-label">文本判定配置</div>
                <pre class="json-block">{{ formatJson(itemDetail.text_config) }}</pre>
              </template>
            </a-tab-pane>

            <a-tab-pane key="spans" tab="链路 Span">
              <BaseTable
                row-key="span_id"
                size="small"
                :columns="spanColumns"
                :data-source="itemDetail.spans"
                :pagination="false"
                :fill-height="false"
                :scroll="{ x: 860 }"
              >
                <template #bodyCell="{ column, record }">
                  <template v-if="column.dataIndex === 'status'">
                    <a-tag :color="record.status === 'ok' ? 'green' : record.status === 'error' ? 'red' : 'default'">
                      {{ record.status }}
                    </a-tag>
                  </template>
                  <template v-else-if="column.dataIndex === 'duration_ms'">
                    {{ formatDuration(record.duration_ms) }}
                  </template>
                  <template v-else-if="column.dataIndex === 'started_at'">
                    {{ formatDateTime(record.started_at) }}
                  </template>
                  <template v-else-if="column.dataIndex === 'action'">
                    <a-button type="link" size="small" @click="openPayload(record)">查看</a-button>
                  </template>
                </template>
              </BaseTable>
            </a-tab-pane>

            <a-tab-pane key="tools" tab="工具调用">
              <BaseTable
                row-key="tool_call_id"
                size="small"
                :columns="semanticColumns"
                :data-source="itemDetail.semantics"
                :pagination="false"
                :fill-height="false"
                :scroll="{ x: 760 }"
              >
                <template #bodyCell="{ column, record }">
                  <template v-if="column.dataIndex === 'success'">
                    <a-tag :color="record.success ? 'green' : 'red'">{{ record.success ? '成功' : '失败' }}</a-tag>
                  </template>
                  <template v-else-if="column.dataIndex === 'created_at'">
                    {{ formatDateTime(record.created_at) }}
                  </template>
                  <template v-else-if="column.dataIndex === 'action'">
                    <a-button type="link" size="small" @click="openPayload(record)">查看</a-button>
                  </template>
                </template>
              </BaseTable>
            </a-tab-pane>

            <a-tab-pane key="reviews" tab="人工复核">
              <a-empty v-if="!itemDetail.reviews.length" description="暂无人工标注" />
              <a-table
                v-else
                :row-key="(record: any) => `${record.trace_id}-${record.name}`"
                size="small"
                :columns="reviewColumns"
                :data-source="itemDetail.reviews"
                :pagination="false"
              >
                <template #bodyCell="{ column, record }">
                  <template v-if="column.dataIndex === 'created_at'">
                    {{ formatDateTime(record.created_at) }}
                  </template>
                </template>
              </a-table>
            </a-tab-pane>
          </a-tabs>
        </template>
      </a-spin>
    </a-drawer>

    <!-- span / 工具入参出参 -->
    <a-modal v-model:open="payloadOpen" title="明细" width="820px" :footer="null">
      <pre class="json-block payload-block">{{ formatJson(payload) }}</pre>
    </a-modal>

    <!-- 运行对比 -->
    <a-modal v-model:open="compareOpen" title="运行对比" width="1000px" :footer="null">
      <a-spin :spinning="compareLoading">
        <template v-if="compare">
          <div class="compare-head">
            <span class="mono">{{ compare.compareRunName || compare.compareRunId }}</span>
            <span class="subtle-text">→</span>
            <span class="mono">{{ compare.runName || compare.runId }}</span>
            <a-tag class="compare-source">{{ compare.compareSource === 'baseline' ? '与基线对比' : '自由对比' }}</a-tag>
          </div>
          <a-row :gutter="12" class="diff-summary">
            <a-col :span="8"><div class="diff-stat"><div class="label">修复</div><div class="value add">{{ compare.summary.fixed }}</div></div></a-col>
            <a-col :span="8"><div class="diff-stat"><div class="label">回归</div><div class="value remove">{{ compare.summary.broken }}</div></div></a-col>
            <a-col :span="8"><div class="diff-stat"><div class="label">未变</div><div class="value">{{ compare.summary.unchanged }}</div></div></a-col>
          </a-row>

          <a-divider>指标对比</a-divider>
          <a-table
            size="small"
            row-key="name"
            :columns="compareMetricColumns"
            :data-source="compareMetrics"
            :pagination="false"
          >
            <template #bodyCell="{ column, record }">
              <template v-if="column.dataIndex === 'compare'">{{ formatMetric(record.name, record.compare) }}</template>
              <template v-else-if="column.dataIndex === 'current'">
                {{ formatMetric(record.name, record.current) }}
              </template>
            </template>
          </a-table>

          <a-divider>修复题目（{{ compare.fixed.length }}）</a-divider>
          <a-empty v-if="!compare.fixed.length" description="无" />
          <ul v-else class="compare-list">
            <li v-for="item in compare.fixed" :key="item.caseId">
              <b>case {{ item.caseId }}</b> · {{ item.question }}
              <div class="compare-detail">
                <span class="remove">基线：{{ errorTypeLabel(item.compareErrorType) }}</span>
                <span class="add">当前：{{ errorTypeLabel(item.currentErrorType) }}</span>
              </div>
              <div class="submission">
                <div>基线提交：<span class="mono">{{ item.compareSubmission || '-' }}</span></div>
                <div>当前提交：<span class="mono">{{ item.currentSubmission || '-' }}</span></div>
              </div>
            </li>
          </ul>

          <a-divider>回归题目（{{ compare.broken.length }}）</a-divider>
          <a-empty v-if="!compare.broken.length" description="无" />
          <ul v-else class="compare-list">
            <li v-for="item in compare.broken" :key="item.caseId">
              <b>case {{ item.caseId }}</b> · {{ item.question }}
              <div class="compare-detail">
                <span class="add">基线：{{ errorTypeLabel(item.compareErrorType) }}</span>
                <span class="remove">当前：{{ errorTypeLabel(item.currentErrorType) }}</span>
              </div>
              <div class="submission">
                <div>基线提交：<span class="mono">{{ item.compareSubmission || '-' }}</span></div>
                <div>当前提交：<span class="mono">{{ item.currentSubmission || '-' }}</span></div>
              </div>
            </li>
          </ul>
        </template>
      </a-spin>
    </a-modal>

    <!-- 报告 -->
    <a-modal v-model:open="reportOpen" title="评测报告" width="980px" :footer="null">
      <div class="report-body">
        <MarkdownRenderer :content="detail?.run?.report_md || ''" />
      </div>
    </a-modal>
  </div>
</template>

<script lang="ts" setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { message } from 'ant-design-vue'
import {
  compareEvalRuns,
  downloadEvalReport,
  getEvalRunDetail,
  getEvalRunItem,
  listEvalRuns,
} from '@/api/evalController'
import BaseTable from '@/components/BaseTable.vue'
import MarkdownRenderer from '@/components/MarkdownRenderer.vue'
import type {
  EvalCompare,
  EvalRun,
  EvalRunDetail,
  EvalRunItem,
  EvalRunItemDetail,
} from '@/types/eval'
import {
  difficultyColor,
  difficultyLabel,
  errorMessage,
  errorTypeColor,
  errorTypeLabel,
  formatDateTime,
  formatDuration,
  formatJson,
  formatPercent,
  itemStatusColor,
  itemStatusLabel,
  runStatusColor,
  runStatusLabel,
} from './shared'

const props = defineProps<{ runId?: number | null }>()

const runs = ref<EvalRun[]>([])
const selectedRunId = ref<number | undefined>()
const detail = ref<EvalRunDetail | null>(null)

const runOptions = computed(() =>
  runs.value.map((item) => ({
    value: item.id,
    label: `#${item.id} ${item.name} · ${runStatusLabel(item.status)}`,
  }))
)

// 对比对象候选：排除当前任务
const compareOptions = computed(() =>
  runs.value
    .filter((item) => item.id !== selectedRunId.value)
    .map((item) => ({ value: item.id, label: `#${item.id} ${item.name}` }))
)

const metrics = computed(() => detail.value?.run?.metrics || {})

const metricCards = computed(() => {
  const m = metrics.value
  return [
    { label: '正确率 EX', value: formatPercent(m.ex) },
    { label: 'SQL 有效率', value: formatPercent(m.valid_sql) },
    { label: '表召回率', value: formatPercent(m.table_recall_avg) },
    { label: '工具成功率', value: formatPercent(m.tool_success_rate) },
    { label: '平均步数', value: m.avg_steps ?? '-' },
    { label: '平均耗时', value: formatDuration(m.avg_duration_ms) },
    { label: '计划成本比均值', value: m.cost_ratio_avg == null ? '-' : Number(m.cost_ratio_avg).toFixed(2) },
    { label: '已评分 / 总题数', value: `${m.case_scored ?? 0} / ${detail.value?.run.case_total ?? 0}` },
  ]
})

const itemColumns = [
  { title: '题号', dataIndex: 'case_code', width: 140 },
  { title: '问题', dataIndex: 'question', width: 320 },
  { title: '难度', dataIndex: 'difficulty', width: 80 },
  { title: '类型', dataIndex: 'answer_type', width: 70 },
  { title: '状态', dataIndex: 'status', width: 90 },
  { title: '判定', dataIndex: 'ex', width: 80 },
  { title: '错误类型', dataIndex: 'error_type', width: 120 },
  { title: '步骤', dataIndex: 'steps', width: 70 },
  { title: '工具调用', dataIndex: 'tool_calls', width: 90 },
  { title: '耗时', dataIndex: 'duration_ms', width: 90 },
  { title: '表召回', dataIndex: 'table_recall', width: 100 },
  { title: '成本比', dataIndex: 'cost_ratio', width: 90 },
  { title: '操作', dataIndex: 'action', width: 80 },
]

const spanColumns = [
  { title: 'Span', dataIndex: 'name', width: 220 },
  { title: 'Agent', dataIndex: 'agent', width: 130 },
  { title: '类型', dataIndex: 'op_type', width: 110 },
  { title: '状态', dataIndex: 'status', width: 80 },
  { title: '耗时', dataIndex: 'duration_ms', width: 90 },
  { title: '开始时间', dataIndex: 'started_at', width: 170 },
  { title: '操作', dataIndex: 'action', width: 70 },
]

const semanticColumns = [
  { title: '工具', dataIndex: 'tool_name', width: 180 },
  { title: '结果', dataIndex: 'success', width: 80 },
  { title: '调用时间', dataIndex: 'created_at', width: 170 },
  { title: '操作', dataIndex: 'action', width: 70 },
]

const reviewColumns = [
  { title: '标注项', dataIndex: 'name', width: 120 },
  { title: '分值', dataIndex: 'value', width: 90 },
  { title: '评语', dataIndex: 'comment' },
  { title: '时间', dataIndex: 'created_at', width: 170 },
]

const compareMetricColumns = [
  { title: '指标', dataIndex: 'name', width: 160 },
  { title: '对比运行', dataIndex: 'compare', width: 140 },
  { title: '当前运行', dataIndex: 'current', width: 140 },
]

const itemRecall = (record: EvalRunItem) => {
  const recall = record.table_recall
  if (!recall || recall.recall == null) return '-'
  const missing = (recall.missing || []).length
  return `${formatPercent(recall.recall)}${missing ? `（缺 ${missing}）` : ''}`
}

// ---------------- 任务列表 / 详情 ----------------
const fetchRuns = async () => {
  try {
    const res = await listEvalRuns({ limit: 100 })
    if (res.data.code === 0) {
      runs.value = res.data.data || []
      // 未主动选择时默认展示最近一次任务
      if (!selectedRunId.value && runs.value.length) {
        selectedRunId.value = runs.value[0]!.id
        await loadDetail()
      }
      return
    }
    message.error(res.data.message)
  } catch (error) {
    message.error(errorMessage(error, '获取评测任务失败'))
  }
}

const polling = ref(false)
let timer: ReturnType<typeof setInterval> | undefined

const loadDetail = async (silent = false) => {
  if (!selectedRunId.value) return
  if (!silent) detail.value = null
  try {
    const res = await getEvalRunDetail(selectedRunId.value)
    if (res.data.code === 0) {
      detail.value = res.data.data
      syncPolling()
      return
    }
    message.error(res.data.message)
  } catch (error) {
    if (!silent) message.error(errorMessage(error, '获取评测结果失败'))
  }
}

const syncPolling = () => {
  const active = !!detail.value && ['pending', 'queued', 'running'].includes(detail.value.run.status)
  polling.value = active
  if (active && !timer) {
    timer = setInterval(() => loadDetail(true), 3000)
  } else if (!active && timer) {
    clearInterval(timer)
    timer = undefined
  }
}

// ---------------- 单题详情 ----------------
const itemOpen = ref(false)
const itemLoading = ref(false)
const itemDetail = ref<EvalRunItemDetail | null>(null)

const openItem = async (record: EvalRunItem) => {
  if (!selectedRunId.value) return
  itemOpen.value = true
  itemLoading.value = true
  itemDetail.value = null
  try {
    const res = await getEvalRunItem(selectedRunId.value, record.case_id)
    if (res.data.code === 0) {
      itemDetail.value = res.data.data
      return
    }
    message.error(res.data.message)
  } catch (error) {
    message.error(errorMessage(error, '获取单题详情失败'))
  } finally {
    itemLoading.value = false
  }
}

const payloadOpen = ref(false)
const payload = ref<any>(null)

const openPayload = (record: any) => {
  payload.value = record.input !== undefined
    ? { input: record.input, output: record.output, attributes: record.attributes, error: record.error }
    : { tool_args: record.tool_args, tool_result: record.tool_result }
  payloadOpen.value = true
}

// ---------------- 对比 ----------------
const compareOpen = ref(false)
const compareLoading = ref(false)
const compare = ref<EvalCompare | null>(null)
const compareTargetId = ref<number | undefined>()

const compareMetrics = computed(() => {
  if (!compare.value) return []
  return Object.entries(compare.value.metrics || {}).map(([name, value]) => ({ name, ...value }))
})

// 对比指标口径：耗时/计数值直接展示，成本与人工分为普通小数，其余按比例换算
const countMetrics = new Set([
  'avg_steps',
  'tool_calls',
  'tool_failures',
  'recall_full_count',
  'efficiency_collected',
  'case_scored',
  'human_reviewed',
  'misjudge_count',
])
const decimalMetrics = new Set(['cost_ratio_avg', 'human_analysis_avg', 'human_answer_avg'])

const formatMetric = (name: string, value?: number | null) => {
  if (value == null) return '-'
  if (name === 'avg_duration_ms') return formatDuration(value)
  if (countMetrics.has(name)) return String(value)
  if (decimalMetrics.has(name)) return Number(value).toFixed(2)
  return formatPercent(value)
}

const openCompare = async () => {
  if (!selectedRunId.value) return
  compareOpen.value = true
  compareLoading.value = true
  compare.value = null
  try {
    const res = await compareEvalRuns(selectedRunId.value, compareTargetId.value)
    if (res.data.code === 0) {
      compare.value = res.data.data
      return
    }
    message.error(res.data.message)
    compareOpen.value = false
  } catch (error) {
    message.error(errorMessage(error, '对比失败（该任务可能未设置基线）'))
    compareOpen.value = false
  } finally {
    compareLoading.value = false
  }
}

// ---------------- 报告 ----------------
const reportOpen = ref(false)
const openReport = () => {
  reportOpen.value = true
}

const handleDownloadReport = async () => {
  if (!selectedRunId.value) return
  try {
    const res = await downloadEvalReport(selectedRunId.value)
    const blob: Blob = res.data
    if (blob.type && blob.type.includes('json')) {
      const parsed = JSON.parse(await blob.text())
      message.error(parsed.message || '报告下载失败')
      return
    }
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = `eval_report_run${selectedRunId.value}.md`
    link.click()
    URL.revokeObjectURL(url)
  } catch (error) {
    message.error(errorMessage(error, '报告下载失败'))
  }
}

watch(
  () => props.runId,
  async (value) => {
    if (value) {
      selectedRunId.value = value
      await loadDetail()
    }
  }
)

onMounted(async () => {
  await fetchRuns()
  if (props.runId) {
    selectedRunId.value = props.runId
    await loadDetail()
  }
})

onBeforeUnmount(() => {
  if (timer) clearInterval(timer)
})
</script>

<style scoped>
.eval-tab {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.toolbar {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 12px;
  flex-wrap: wrap;
}

.filter-label {
  color: var(--text-secondary);
  font-size: 13px;
}

.polling-dot {
  color: var(--accent-primary);
  font-size: 12px;
}

.run-meta {
  margin-bottom: 14px;
}

.failed-text {
  color: var(--danger);
}

.metric-row {
  margin-bottom: 10px;
}

.metric-card {
  padding: 12px 14px;
  background: var(--bg-subtle);
  border-radius: 10px;
}

.metric-label {
  color: var(--text-muted);
  font-size: 12px;
  margin-bottom: 4px;
}

.metric-value {
  font-size: 20px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

.section-title {
  margin: 4px 0 10px;
  font-weight: 600;
  color: var(--text-primary);
}

.detail-alert {
  margin-bottom: 10px;
}

.block-label {
  margin: 12px 0 6px;
  color: var(--text-secondary);
  font-size: 13px;
  font-weight: 500;
}

.json-block {
  margin: 0;
  padding: 12px;
  max-height: 320px;
  overflow: auto;
  background: var(--bg-subtle);
  border: 1px solid var(--border-light);
  border-radius: 8px;
  font-family: 'SF Mono', 'Fira Code', Menlo, Consolas, monospace;
  font-size: 12px;
  line-height: 1.5;
  white-space: pre-wrap;
  word-break: break-all;
}

.payload-block {
  max-height: 60vh;
}

.mono {
  font-family: 'SF Mono', 'Fira Code', Menlo, Consolas, monospace;
}

.tiny {
  font-size: 12px;
}

.subtle-text {
  color: var(--text-muted);
}

.compare-head {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 12px;
}

.compare-source {
  margin-left: auto;
}

.diff-summary {
  margin-bottom: 8px;
}

.diff-stat {
  padding: 10px 12px;
  background: var(--bg-subtle);
  border-radius: 8px;
}

.diff-stat .label {
  color: var(--text-muted);
  font-size: 12px;
}

.diff-stat .value {
  font-size: 22px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

.diff-stat .value.add {
  color: var(--success);
}

.diff-stat .value.remove {
  color: var(--danger);
}

.compare-list {
  margin: 0;
  padding-left: 18px;
  font-size: 13px;
  line-height: 1.8;
  max-height: 300px;
  overflow: auto;
}

.compare-detail {
  display: flex;
  gap: 16px;
  color: var(--text-secondary);
  font-size: 12px;
}

.compare-detail .add {
  color: var(--success);
}

.compare-detail .remove {
  color: var(--danger);
}

.submission {
  margin-top: 4px;
  color: var(--text-secondary);
  font-size: 12px;
  word-break: break-all;
}

.report-body {
  max-height: 70vh;
  overflow: auto;
  padding-right: 8px;
}
</style>
