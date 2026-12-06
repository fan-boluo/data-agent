<template>
  <div class="eval-tab">
    <a-card class="panel-card" size="small" title="新建评测任务">
      <a-form layout="inline" :model="createForm" class="create-form">
        <a-form-item label="题集">
          <a-select
            v-model:value="createForm.datasetId"
            style="width: 200px"
            placeholder="选择题集"
            :options="datasetOptions"
            @change="handleDatasetChange"
          />
        </a-form-item>
        <a-form-item label="版本">
          <a-select v-model:value="createForm.datasetVersionId" style="width: 170px" :options="versionOptions" />
        </a-form-item>
        <a-form-item label="任务名">
          <a-input v-model:value="createForm.name" placeholder="留空自动生成" style="width: 180px" allow-clear />
        </a-form-item>
        <a-form-item label="题数">
          <a-input-number v-model:value="createForm.limit" :min="0" :max="10000" style="width: 100px" />
        </a-form-item>
        <a-form-item label="基线">
          <a-select
            v-model:value="createForm.baselineRunId"
            style="width: 180px"
            placeholder="不设基线"
            allow-clear
            :options="baselineOptions"
          />
        </a-form-item>
        <a-form-item>
          <a-button type="primary" :loading="creating" :disabled="!createForm.datasetId" @click="handleCreate">
            开始评测
          </a-button>
        </a-form-item>
      </a-form>

      <div class="hint">
        题数填 0 表示全量；版本留空表示按当前草稿题集执行；任务进入队列后由后台 worker 串行消费。
      </div>
    </a-card>

    <a-card class="panel-card" size="small">
      <template #title>
        评测任务
        <span v-if="polling" class="polling-dot">自动刷新中</span>
      </template>
      <template #extra>
        <a-space>
          <a-select
            v-model:value="filter.datasetId"
            style="width: 160px"
            placeholder="全部题集"
            allow-clear
            :options="datasetOptions"
            @change="fetchRuns"
          />
          <a-select
            v-model:value="filter.status"
            style="width: 120px"
            placeholder="全部状态"
            allow-clear
            @change="fetchRuns"
          >
            <a-select-option value="pending">等待中</a-select-option>
            <a-select-option value="queued">排队中</a-select-option>
            <a-select-option value="running">运行中</a-select-option>
            <a-select-option value="completed">已完成</a-select-option>
            <a-select-option value="failed">失败</a-select-option>
            <a-select-option value="cancelled">已取消</a-select-option>
          </a-select>
          <a-button size="small" @click="fetchRuns">刷新</a-button>
        </a-space>
      </template>

      <BaseTable
        row-key="id"
        size="small"
        :loading="loading"
        :columns="columns"
        :data-source="runs"
        :pagination="false"
        :fill-height="false"
        :scroll="{ x: 1400 }"
      >
        <template #bodyCell="{ column, record }">
          <template v-if="column.dataIndex === 'status'">
            <a-tag :color="runStatusColor(record.status)">{{ runStatusLabel(record.status) }}</a-tag>
          </template>
          <template v-else-if="column.dataIndex === 'progress'">
            {{ record.case_done }}/{{ record.case_total }}
            <span v-if="record.case_failed" class="failed-text">（失败 {{ record.case_failed }}）</span>
          </template>
          <template v-else-if="column.dataIndex === 'ex'">
            {{ formatPercent(record.metrics?.ex) }}
          </template>
          <template v-else-if="column.dataIndex === 'table_recall_avg'">
            {{ formatPercent(record.metrics?.table_recall_avg) }}
          </template>
          <template v-else-if="column.dataIndex === 'valid_sql'">
            {{ formatPercent(record.metrics?.valid_sql) }}
          </template>
          <template v-else-if="column.dataIndex === 'avg_steps'">
            {{ record.metrics?.avg_steps ?? '-' }}
          </template>
          <template v-else-if="column.dataIndex === 'avg_duration_ms'">
            {{ formatDuration(record.metrics?.avg_duration_ms) }}
          </template>
          <template v-else-if="column.dataIndex === 'dataset_id'">
            {{ datasetNames[record.dataset_id] || record.dataset_id }}
          </template>
          <template v-else-if="column.dataIndex === 'dataset_version_id'">
            {{ record.dataset_version_id ? `#${record.dataset_version_id}` : '草稿' }}
          </template>
          <template v-else-if="column.dataIndex === 'created_at'">
            {{ formatDateTime(record.created_at) }}
          </template>
          <template v-else-if="column.dataIndex === 'action'">
            <a-space :size="12">
              <a-button type="link" size="small" @click="$emit('open-result', record.id)">查看结果</a-button>
              <a-popconfirm
                v-if="['pending', 'queued', 'running'].includes(record.status)"
                title="取消该评测任务？执行中任务会在当前题完成后停止"
                @confirm="handleCancel(record)"
              >
                <a-button type="link" size="small" danger>取消</a-button>
              </a-popconfirm>
            </a-space>
          </template>
        </template>
      </BaseTable>
    </a-card>
  </div>
</template>

<script lang="ts" setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { message } from 'ant-design-vue'
import {
  cancelEvalRun,
  createEvalRun,
  listEvalDatasets,
  listEvalRuns,
  listEvalVersions,
} from '@/api/evalController'
import BaseTable from '@/components/BaseTable.vue'
import type { EvalDataset, EvalDatasetVersion, EvalRun } from '@/types/eval'
import {
  errorMessage,
  formatDateTime,
  formatDuration,
  formatPercent,
  runStatusColor,
  runStatusLabel,
} from './shared'

defineEmits<{ (e: 'open-result', runId: number): void }>()

const datasets = ref<EvalDataset[]>([])
const versions = ref<EvalDatasetVersion[]>([])
const runs = ref<EvalRun[]>([])
const loading = ref(false)
const creating = ref(false)

const createForm = reactive({
  datasetId: undefined as number | undefined,
  datasetVersionId: 0,
  name: '',
  limit: 0,
  baselineRunId: null as number | null,
})

const filter = reactive({
  datasetId: undefined as number | undefined,
  status: undefined as string | undefined,
})

const columns = [
  { title: 'ID', dataIndex: 'id', width: 70 },
  { title: '任务名', dataIndex: 'name', width: 200 },
  { title: '题集', dataIndex: 'dataset_id', width: 140 },
  { title: '版本', dataIndex: 'dataset_version_id', width: 90 },
  { title: '状态', dataIndex: 'status', width: 90 },
  { title: '进度', dataIndex: 'progress', width: 130 },
  { title: 'EX', dataIndex: 'ex', width: 80 },
  { title: '表召回率', dataIndex: 'table_recall_avg', width: 100 },
  { title: 'SQL 有效率', dataIndex: 'valid_sql', width: 110 },
  { title: '平均步数', dataIndex: 'avg_steps', width: 90 },
  { title: '平均耗时', dataIndex: 'avg_duration_ms', width: 100 },
  { title: '创建时间', dataIndex: 'created_at', width: 170 },
  { title: '操作', dataIndex: 'action', width: 150 },
]

const datasetOptions = computed(() =>
  datasets.value.map((item) => ({ value: item.id, label: `${item.name}（${item.case_total} 题）` }))
)

const datasetNames = computed<Record<number, string>>(() =>
  Object.fromEntries(datasets.value.map((item) => [item.id, item.name]))
)

const versionOptions = computed(() => [
  { value: 0, label: '当前草稿' },
  ...versions.value.map((item) => ({
    value: item.id,
    label: `v${item.version_no}（${item.case_count} 题）`,
  })),
])

const baselineOptions = computed(() =>
  runs.value
    .filter((item) => !createForm.datasetId || item.dataset_id === createForm.datasetId)
    .map((item) => ({ value: item.id, label: `#${item.id} ${item.name}` }))
)

// ---------------- 数据加载 ----------------
const fetchDatasets = async () => {
  try {
    const res = await listEvalDatasets()
    if (res.data.code === 0) {
      datasets.value = res.data.data || []
      if (!createForm.datasetId && datasets.value.length) {
        createForm.datasetId = datasets.value[0]!.id
        await handleDatasetChange(createForm.datasetId)
      }
      return
    }
    message.error(res.data.message)
  } catch (error) {
    message.error(errorMessage(error, '获取题集失败'))
  }
}

const handleDatasetChange = async (datasetId: number) => {
  createForm.datasetVersionId = 0
  createForm.baselineRunId = null
  versions.value = []
  if (!datasetId) return
  try {
    const res = await listEvalVersions(datasetId)
    if (res.data.code === 0) versions.value = res.data.data || []
  } catch {
    // 版本列表失败不影响创建（默认草稿）
  }
}

const fetchRuns = async () => {
  loading.value = true
  try {
    const res = await listEvalRuns({
      datasetId: filter.datasetId,
      status: filter.status || '',
      limit: 100,
    })
    if (res.data.code === 0) {
      runs.value = res.data.data || []
      syncPolling()
      return
    }
    message.error(res.data.message)
  } catch (error) {
    message.error(errorMessage(error, '获取评测任务失败'))
  } finally {
    loading.value = false
  }
}

// ---------------- 创建 / 取消 ----------------
const handleCreate = async () => {
  if (!createForm.datasetId) {
    message.warning('请选择题集')
    return
  }
  creating.value = true
  try {
    const res = await createEvalRun({
      datasetId: createForm.datasetId,
      datasetVersionId: createForm.datasetVersionId || null,
      name: createForm.name.trim(),
      baselineRunId: createForm.baselineRunId || null,
      limit: createForm.limit || 0,
    })
    if (res.data.code === 0) {
      message.success(`已创建任务 #${res.data.data.runId}`)
      createForm.name = ''
      await fetchRuns()
      return
    }
    message.error(res.data.message)
  } catch (error) {
    message.error(errorMessage(error, '创建评测任务失败'))
  } finally {
    creating.value = false
  }
}

const handleCancel = async (record: EvalRun) => {
  try {
    const res = await cancelEvalRun(record.id)
    if (res.data.code === 0) {
      message.success('已提交取消请求')
      await fetchRuns()
      return
    }
    message.error(res.data.message)
  } catch (error) {
    message.error(errorMessage(error, '取消任务失败'))
  }
}

// ---------------- 运行中任务轮询 ----------------
const polling = ref(false)
let timer: ReturnType<typeof setInterval> | undefined

const hasActiveRun = () => runs.value.some((item) => ['pending', 'queued', 'running'].includes(item.status))

const syncPolling = () => {
  const active = hasActiveRun()
  polling.value = active
  if (active && !timer) {
    timer = setInterval(silentRefresh, 3000)
  } else if (!active && timer) {
    clearInterval(timer)
    timer = undefined
  }
}

const silentRefresh = async () => {
  try {
    const res = await listEvalRuns({
      datasetId: filter.datasetId,
      status: filter.status || '',
      limit: 100,
    })
    if (res.data.code === 0) {
      runs.value = res.data.data || []
      syncPolling()
    }
  } catch {
    // 轮询失败静默，等待下一轮
  }
}

onMounted(async () => {
  await fetchDatasets()
  await fetchRuns()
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

.create-form {
  row-gap: 8px;
}

.hint {
  margin-top: 8px;
  color: var(--text-muted);
  font-size: 12px;
}

.polling-dot {
  margin-left: 8px;
  color: var(--accent-primary);
  font-size: 12px;
  font-weight: 400;
}

.failed-text {
  color: var(--danger);
}
</style>
