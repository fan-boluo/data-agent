<template>
  <div class="eval-tab">
    <a-card class="panel-card" size="small">
      <template #title>人工复核</template>
      <template #extra>
        <a-button size="small" :disabled="!runId" @click="fetchPending">刷新</a-button>
      </template>

      <div class="toolbar">
        <span class="filter-label">评测任务</span>
        <a-select
          v-model:value="runId"
          style="width: 320px"
          placeholder="选择评测任务"
          :options="runOptions"
          show-search
          option-filter-prop="label"
          @change="fetchPending"
        />
        <span class="subtle-text">仅列出判定为错误、且已有 trace 的题目；提交后报告自动刷新</span>
      </div>

      <BaseTable
        row-key="case_id"
        size="small"
        :loading="loading"
        :columns="columns"
        :data-source="pending"
        :pagination="false"
        :fill-height="false"
        :scroll="{ x: 900 }"
        :locale="{ emptyText: runId ? '暂无待复核题目' : '请选择评测任务' }"
      >
        <template #bodyCell="{ column, record }">
          <template v-if="column.dataIndex === 'error_type'">
            <a-tag :color="errorTypeColor(record.error_type)">{{ errorTypeLabel(record.error_type) }}</a-tag>
          </template>
          <template v-else-if="column.dataIndex === 'trace_id'">
            <span class="mono tiny">{{ record.trace_id || '-' }}</span>
          </template>
          <template v-else-if="column.dataIndex === 'action'">
            <a-button type="link" size="small" @click="openReview(record)">复核</a-button>
          </template>
        </template>
      </BaseTable>
    </a-card>

    <a-modal
      v-model:open="modalOpen"
      title="人工复核"
      width="860px"
      :confirm-loading="submitting"
      @ok="submitReview"
    >
      <a-spin :spinning="detailLoading">
        <template v-if="currentItem">
          <a-descriptions bordered :column="2" size="small">
            <a-descriptions-item label="题号">{{ currentItem.case_code }}</a-descriptions-item>
            <a-descriptions-item label="错误类型">
              <a-tag :color="errorTypeColor(currentItem.error_type)">
                {{ errorTypeLabel(currentItem.error_type) }}
              </a-tag>
            </a-descriptions-item>
            <a-descriptions-item label="问题" :span="2">{{ currentItem.question }}</a-descriptions-item>
            <a-descriptions-item label="判定说明" :span="2">{{ currentItem.detail || '-' }}</a-descriptions-item>
            <a-descriptions-item label="参考 SQL" :span="2">
              <span class="mono tiny">{{ currentItem.sql_query || '-' }}</span>
            </a-descriptions-item>
          </a-descriptions>

          <template v-if="currentItem.reviews.length">
            <a-divider>已有标注</a-divider>
            <ul class="review-list">
              <li v-for="(item, idx) in currentItem.reviews" :key="idx">
                <b>{{ item.name }}</b>：{{ item.value ?? '-' }} {{ item.comment ? `· ${item.comment}` : '' }}
              </li>
            </ul>
          </template>

          <a-divider>本次复核</a-divider>
          <a-form layout="vertical" :model="reviewForm">
            <a-row :gutter="16">
              <a-col :span="12">
                <a-form-item label="分析质量（1~5）">
                  <a-rate v-model:value="reviewForm.analysisScore" allow-clear />
                </a-form-item>
              </a-col>
              <a-col :span="12">
                <a-form-item label="回复质量（1~5）">
                  <a-rate v-model:value="reviewForm.answerScore" allow-clear />
                </a-form-item>
              </a-col>
            </a-row>
            <a-form-item label="判定纠错">
              <a-radio-group v-model:value="reviewForm.misjudge">
                <a-radio value="">不标记</a-radio>
                <a-radio value="agent_correct">实际正确（判错）</a-radio>
                <a-radio value="gold_wrong">金标准有误</a-radio>
              </a-radio-group>
            </a-form-item>
            <a-form-item label="评语">
              <a-textarea v-model:value="reviewForm.comment" :rows="3" :maxlength="2000" show-count placeholder="错误原因 / 改进建议" />
            </a-form-item>
          </a-form>
        </template>
      </a-spin>
    </a-modal>
  </div>
</template>

<script lang="ts" setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { message } from 'ant-design-vue'
import {
  getEvalRunItem,
  listEvalRuns,
  listPendingReviews,
  submitEvalReview,
} from '@/api/evalController'
import BaseTable from '@/components/BaseTable.vue'
import type { EvalPendingReview, EvalRun, EvalRunItemDetail } from '@/types/eval'
import { errorMessage, errorTypeColor, errorTypeLabel, runStatusLabel } from './shared'

const runs = ref<EvalRun[]>([])
const runId = ref<number | undefined>()
const pending = ref<EvalPendingReview[]>([])
const loading = ref(false)

const columns = [
  { title: '题号', dataIndex: 'case_code', width: 150 },
  { title: '问题', dataIndex: 'question', width: 420 },
  { title: '错误类型', dataIndex: 'error_type', width: 130 },
  { title: 'Trace', dataIndex: 'trace_id', width: 240 },
  { title: '操作', dataIndex: 'action', width: 90 },
]

const runOptions = computed(() =>
  runs.value
    .filter((item) => item.status === 'completed')
    .map((item) => ({ value: item.id, label: `#${item.id} ${item.name} · ${runStatusLabel(item.status)}` }))
)

const fetchRuns = async () => {
  try {
    const res = await listEvalRuns({ limit: 100 })
    if (res.data.code === 0) {
      runs.value = res.data.data || []
      if (!runId.value && runOptions.value.length) {
        runId.value = runOptions.value[0]!.value
        fetchPending()
      }
      return
    }
    message.error(res.data.message)
  } catch (error) {
    message.error(errorMessage(error, '获取评测任务失败'))
  }
}

const fetchPending = async () => {
  if (!runId.value) return
  loading.value = true
  try {
    const res = await listPendingReviews(runId.value)
    if (res.data.code === 0) {
      pending.value = res.data.data || []
      return
    }
    message.error(res.data.message)
  } catch (error) {
    message.error(errorMessage(error, '获取待复核清单失败'))
  } finally {
    loading.value = false
  }
}

// ---------------- 复核表单 ----------------
const modalOpen = ref(false)
const submitting = ref(false)
const detailLoading = ref(false)
const currentItem = ref<EvalRunItemDetail | null>(null)
const currentCaseId = ref(0)
const reviewForm = reactive({
  analysisScore: 0,
  answerScore: 0,
  misjudge: '',
  comment: '',
})

const openReview = async (record: EvalPendingReview) => {
  if (!runId.value) return
  currentCaseId.value = record.case_id
  reviewForm.analysisScore = 0
  reviewForm.answerScore = 0
  reviewForm.misjudge = ''
  reviewForm.comment = ''
  modalOpen.value = true
  detailLoading.value = true
  currentItem.value = null
  try {
    const res = await getEvalRunItem(runId.value, record.case_id)
    if (res.data.code === 0) {
      currentItem.value = res.data.data
      return
    }
    message.error(res.data.message)
  } catch (error) {
    message.error(errorMessage(error, '获取单题详情失败'))
  } finally {
    detailLoading.value = false
  }
}

const submitReview = async () => {
  if (!runId.value || !currentCaseId.value) return
  const payload: Record<string, any> = {
    comment: reviewForm.comment.trim(),
    misjudge: reviewForm.misjudge,
  }
  if (reviewForm.analysisScore) payload.analysisScore = reviewForm.analysisScore
  if (reviewForm.answerScore) payload.answerScore = reviewForm.answerScore
  if (!payload.analysisScore && !payload.answerScore && !payload.misjudge && !payload.comment) {
    message.warning('请至少填写一项复核内容')
    return
  }
  submitting.value = true
  try {
    const res = await submitEvalReview(runId.value, currentCaseId.value, payload)
    if (res.data.code === 0) {
      message.success('复核已提交，报告已刷新')
      modalOpen.value = false
      await fetchPending()
      return
    }
    message.error(res.data.message)
  } catch (error) {
    message.error(errorMessage(error, '提交复核失败'))
  } finally {
    submitting.value = false
  }
}

onMounted(() => {
  fetchRuns()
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

.tiny {
  font-size: 12px;
}

.review-list {
  margin: 0;
  padding-left: 18px;
  font-size: 13px;
  line-height: 1.9;
}
</style>
