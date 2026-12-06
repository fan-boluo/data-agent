<template>
  <div class="eval-tab">
    <a-card class="panel-card" size="small">
      <template #title>题集版本</template>
      <template #extra>
        <a-space>
          <a-button size="small" @click="fetchVersions">刷新</a-button>
          <a-button type="primary" size="small" :disabled="!datasetId" @click="publishModalOpen = true">
            发布版本
          </a-button>
        </a-space>
      </template>

      <div class="toolbar">
        <span class="filter-label">题集</span>
        <a-select
          v-model:value="datasetId"
          style="width: 260px"
          placeholder="请选择题集"
          :options="datasetOptions"
          @change="fetchVersions"
        />
        <span class="subtle-text">版本为发布时的题目快照，历史评测绑定版本后不受题集修订影响</span>
      </div>

      <BaseTable
        row-key="id"
        size="small"
        :loading="loading"
        :columns="columns"
        :data-source="versions"
        :pagination="false"
        :fill-height="false"
        :scroll="{ x: 900 }"
      >
        <template #bodyCell="{ column, record }">
          <template v-if="column.dataIndex === 'version_no'">
            <span class="mono">v{{ record.version_no }}</span>
          </template>
          <template v-else-if="column.dataIndex === 'source'">
            <a-tag>{{ record.source }}</a-tag>
          </template>
          <template v-else-if="column.dataIndex === 'created_at'">
            {{ formatDateTime(record.created_at) }}
          </template>
          <template v-else-if="column.dataIndex === 'action'">
            <a-button type="link" size="small" @click="openDiff(record)">对比当前草稿</a-button>
          </template>
        </template>
      </BaseTable>
    </a-card>

    <!-- 发布版本 -->
    <a-modal v-model:open="publishModalOpen" title="发布版本" :confirm-loading="publishing" @ok="handlePublish">
      <a-form layout="vertical">
        <a-form-item label="说明">
          <a-textarea v-model:value="publishRemark" :rows="3" placeholder="本版本变更说明" />
        </a-form-item>
      </a-form>
    </a-modal>

    <!-- 版本 diff -->
    <a-drawer v-model:open="diffOpen" title="版本差异" width="860" destroy-on-close>
      <template v-if="diff">
        <div class="diff-head">
          <span class="mono">基准：v{{ diff.base?.version_no }}</span>
          <span class="subtle-text">→</span>
          <span class="mono">
            {{ diff.target?.draft ? '当前草稿' : `v${diff.target?.version_no}` }}
          </span>
        </div>
        <a-row :gutter="12" class="diff-summary">
          <a-col :span="6"><div class="diff-stat"><div class="label">新增</div><div class="value add">{{ diff.summary.added }}</div></div></a-col>
          <a-col :span="6"><div class="diff-stat"><div class="label">删除</div><div class="value remove">{{ diff.summary.removed }}</div></div></a-col>
          <a-col :span="6"><div class="diff-stat"><div class="label">变更</div><div class="value change">{{ diff.summary.changed }}</div></div></a-col>
          <a-col :span="6"><div class="diff-stat"><div class="label">未变</div><div class="value">{{ diff.summary.unchanged }}</div></div></a-col>
        </a-row>

        <template v-if="diff.added.length">
          <a-divider>新增题目（{{ diff.added.length }}）</a-divider>
          <ul class="diff-list">
            <li v-for="item in diff.added" :key="item.caseCode">
              <span class="mono">{{ item.caseCode }}</span> · {{ item.question }}
            </li>
          </ul>
        </template>
        <template v-if="diff.removed.length">
          <a-divider>删除题目（{{ diff.removed.length }}）</a-divider>
          <ul class="diff-list remove">
            <li v-for="item in diff.removed" :key="item.caseCode">
              <span class="mono">{{ item.caseCode }}</span> · {{ item.question }}
            </li>
          </ul>
        </template>
        <template v-if="diff.changed.length">
          <a-divider>变更题目（{{ diff.changed.length }}）</a-divider>
          <ul class="diff-list">
            <li v-for="item in diff.changed" :key="item.caseCode">
              <span class="mono">{{ item.caseCode }}</span> · {{ item.question }}
              <div class="field-list">
                <span v-for="(value, field) in item.fields" :key="field" class="field-item">
                  <b>{{ field }}</b>：{{ value.base }} → {{ value.target }}
                </span>
              </div>
            </li>
          </ul>
        </template>
        <a-empty v-if="!diff.added.length && !diff.removed.length && !diff.changed.length" description="与当前草稿无差异" />
      </template>
    </a-drawer>
  </div>
</template>

<script lang="ts" setup>
import { computed, onMounted, ref } from 'vue'
import { message } from 'ant-design-vue'
import {
  diffEvalVersion,
  listEvalDatasets,
  listEvalVersions,
  publishEvalVersion,
} from '@/api/evalController'
import BaseTable from '@/components/BaseTable.vue'
import type { EvalDataset, EvalDatasetVersion, EvalVersionDiff } from '@/types/eval'
import { errorMessage, formatDateTime } from './shared'

const datasets = ref<EvalDataset[]>([])
const datasetId = ref<number | undefined>()
const versions = ref<EvalDatasetVersion[]>([])
const loading = ref(false)

const columns = [
  { title: '版本', dataIndex: 'version_no', width: 100 },
  { title: '题目数', dataIndex: 'case_count', width: 100 },
  { title: '来源', dataIndex: 'source', width: 100 },
  { title: '说明', dataIndex: 'remark' },
  { title: '发布时间', dataIndex: 'created_at', width: 180 },
  { title: '操作', dataIndex: 'action', width: 140 },
]

const datasetOptions = computed(() =>
  datasets.value.map((item) => ({ value: item.id, label: `${item.name}（${item.case_total} 题）` }))
)

const fetchDatasets = async () => {
  try {
    const res = await listEvalDatasets()
    if (res.data.code === 0) {
      datasets.value = res.data.data || []
      if (!datasetId.value && datasets.value.length) {
        datasetId.value = datasets.value[0]!.id
        fetchVersions()
      }
      return
    }
    message.error(res.data.message)
  } catch (error) {
    message.error(errorMessage(error, '获取题集失败'))
  }
}

const fetchVersions = async () => {
  if (!datasetId.value) return
  loading.value = true
  try {
    const res = await listEvalVersions(datasetId.value)
    if (res.data.code === 0) {
      versions.value = res.data.data || []
      return
    }
    message.error(res.data.message)
  } catch (error) {
    message.error(errorMessage(error, '获取版本失败'))
  } finally {
    loading.value = false
  }
}

// ---------------- 发布版本 ----------------
const publishModalOpen = ref(false)
const publishing = ref(false)
const publishRemark = ref('')

const handlePublish = async () => {
  if (!datasetId.value) return
  publishing.value = true
  try {
    const res = await publishEvalVersion(datasetId.value, { remark: publishRemark.value.trim(), source: 'manual' })
    if (res.data.code === 0) {
      message.success(`已发布 v${res.data.data.version_no}`)
      publishModalOpen.value = false
      publishRemark.value = ''
      await fetchVersions()
      return
    }
    message.error(res.data.message)
  } catch (error) {
    message.error(errorMessage(error, '发布版本失败'))
  } finally {
    publishing.value = false
  }
}

// ---------------- 版本 diff ----------------
const diffOpen = ref(false)
const diff = ref<EvalVersionDiff | null>(null)

const openDiff = async (record: EvalDatasetVersion) => {
  try {
    const res = await diffEvalVersion(record.id)
    if (res.data.code === 0) {
      diff.value = res.data.data
      diffOpen.value = true
      return
    }
    message.error(res.data.message)
  } catch (error) {
    message.error(errorMessage(error, '获取版本差异失败'))
  }
}

onMounted(() => {
  fetchDatasets()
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

.subtle-text {
  color: var(--text-muted);
  font-size: 12px;
}

.mono {
  font-family: 'SF Mono', 'Fira Code', Menlo, Consolas, monospace;
}

.diff-head {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 12px;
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

.diff-stat .value.change {
  color: var(--warning);
}

.diff-list {
  margin: 0;
  padding-left: 18px;
  font-size: 13px;
  line-height: 1.9;
  max-height: 300px;
  overflow: auto;
}

.diff-list.remove li {
  color: var(--danger);
}

.field-list {
  display: flex;
  flex-direction: column;
  gap: 2px;
  margin: 2px 0 6px;
  color: var(--text-secondary);
  font-size: 12px;
}

.field-item b {
  color: var(--text-primary);
}
</style>
