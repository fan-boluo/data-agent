<template>
  <div class="eval-tab">
    <a-card class="panel-card" size="small">
      <template #title>题集</template>
      <template #extra>
        <a-space>
          <a-button size="small" @click="fetchDatasets">刷新</a-button>
          <a-button type="primary" size="small" @click="openDatasetModal()">新建题集</a-button>
        </a-space>
      </template>

      <BaseTable
        row-key="id"
        size="small"
        :loading="datasetLoading"
        :columns="datasetColumns"
        :data-source="datasets"
        :pagination="false"
        :fill-height="false"
        :scroll="{ x: 900 }"
        :custom-row="datasetRow"
      >
        <template #bodyCell="{ column, record }">
          <template v-if="column.dataIndex === 'created_at'">
            {{ formatDateTime(record.created_at) }}
          </template>
          <template v-else-if="column.dataIndex === 'action'">
            <a-space :size="14">
              <a-button type="link" size="small" @click.stop="selectDataset(record)">题目</a-button>
              <a-button type="link" size="small" @click.stop="openDatasetModal(record)">编辑</a-button>
              <a-popconfirm title="删除题集？题集存在评测运行引用时禁止删除" @confirm="handleDeleteDataset(record)">
                <a-button type="link" size="small" danger @click.stop>删除</a-button>
              </a-popconfirm>
            </a-space>
          </template>
        </template>
      </BaseTable>
    </a-card>

    <a-card class="panel-card" size="small">
      <template #title>
        题目
        <span class="subtle-text" v-if="selectedDataset">· {{ selectedDataset.name }}</span>
      </template>
      <template #extra>
        <a-space v-if="selectedDataset">
          <a-select v-model:value="importStatus" size="small" style="width: 120px">
            <a-select-option value="">导入为草稿</a-select-option>
            <a-select-option value="verified">导入为已校验</a-select-option>
          </a-select>
          <a-upload :show-upload-list="false" accept=".json" :before-upload="handleImportUpload">
            <a-button size="small" :loading="importing">导入题集 JSON</a-button>
          </a-upload>
          <a-button size="small" @click="fetchCases">刷新</a-button>
        </a-space>
      </template>

      <div v-if="!selectedDataset" class="empty-hint">请在上方题集列表选择「题目」查看</div>

      <template v-else>
        <a-form layout="inline" :model="caseQuery" class="filter-form">
          <a-form-item label="状态">
            <a-select v-model:value="caseQuery.status" allow-clear style="width: 120px" placeholder="全部">
              <a-select-option value="draft">草稿</a-select-option>
              <a-select-option value="verified">已校验</a-select-option>
            </a-select>
          </a-form-item>
          <a-form-item label="类型">
            <a-select v-model:value="caseQuery.answerType" allow-clear style="width: 110px" placeholder="全部">
              <a-select-option value="sql">SQL</a-select-option>
              <a-select-option value="text">文本</a-select-option>
            </a-select>
          </a-form-item>
          <a-form-item label="难度">
            <a-select v-model:value="caseQuery.difficulty" allow-clear style="width: 110px" placeholder="全部">
              <a-select-option value="easy">简单</a-select-option>
              <a-select-option value="medium">中等</a-select-option>
              <a-select-option value="hard">困难</a-select-option>
            </a-select>
          </a-form-item>
          <a-form-item label="关键词">
            <a-input
              v-model:value="caseQuery.keyword"
              allow-clear
              placeholder="题号 / 问题"
              style="width: 180px"
              @press-enter="doCaseSearch"
            />
          </a-form-item>
          <a-form-item>
            <a-space>
              <a-button type="primary" @click="doCaseSearch">查询</a-button>
              <a-button @click="resetCaseSearch">重置</a-button>
            </a-space>
          </a-form-item>
        </a-form>

        <BaseTable
          row-key="id"
          size="small"
          :loading="caseLoading"
          :columns="caseColumns"
          :data-source="cases"
          :pagination="casePagination"
          :fill-height="false"
          :scroll="{ x: 1250 }"
          @change="onCaseTableChange"
        >
          <template #bodyCell="{ column, record }">
            <template v-if="column.dataIndex === 'answer_type'">
              <a-tag :color="record.answer_type === 'sql' ? 'blue' : 'purple'">
                {{ record.answer_type === 'sql' ? 'SQL' : '文本' }}
              </a-tag>
            </template>
            <template v-else-if="column.dataIndex === 'difficulty'">
              <a-tag :color="difficultyColor(record.difficulty)">{{ difficultyLabel(record.difficulty) }}</a-tag>
            </template>
            <template v-else-if="column.dataIndex === 'status'">
              <a-tag :color="caseStatusColor(record.status)">{{ caseStatusLabel(record.status) }}</a-tag>
            </template>
            <template v-else-if="column.dataIndex === 'tables_used'">
              <span class="mono tiny">{{ (record.tables_used || []).join(', ') || '-' }}</span>
            </template>
            <template v-else-if="column.dataIndex === 'action'">
              <a-space :size="12">
                <a-button type="link" size="small" @click="openCaseDetail(record)">详情</a-button>
                <a-button type="link" size="small" @click="openCaseModal(record)">编辑</a-button>
                <a-button type="link" size="small" :loading="verifyingId === record.id" @click="handleVerify(record)">
                  校验
                </a-button>
                <a-popconfirm title="删除该题目？已被评测运行引用时禁止删除" @confirm="handleDeleteCase(record)">
                  <a-button type="link" size="small" danger>删除</a-button>
                </a-popconfirm>
              </a-space>
            </template>
          </template>
        </BaseTable>
      </template>
    </a-card>

    <!-- 题集新建 / 编辑 -->
    <a-modal v-model:open="datasetModalOpen" :title="datasetForm.id ? '编辑题集' : '新建题集'" :confirm-loading="saving" @ok="submitDataset">
      <a-form layout="vertical" :model="datasetForm">
        <a-form-item label="名称" required>
          <a-input v-model:value="datasetForm.name" placeholder="如：car_biz 标准题集" />
        </a-form-item>
        <a-form-item label="说明">
          <a-textarea v-model:value="datasetForm.description" :rows="3" placeholder="题集用途 / 数据范围" />
        </a-form-item>
      </a-form>
    </a-modal>

    <!-- 题目编辑 -->
    <a-modal v-model:open="caseModalOpen" title="编辑题目" width="820px" :confirm-loading="saving" @ok="submitCase">
      <a-form layout="vertical" :model="caseForm">
        <a-form-item label="问题" required>
          <a-textarea v-model:value="caseForm.question" :rows="2" />
        </a-form-item>
        <a-form-item label="难度">
          <a-select v-model:value="caseForm.difficulty" style="width: 180px">
            <a-select-option value="easy">简单</a-select-option>
            <a-select-option value="medium">中等</a-select-option>
            <a-select-option value="hard">困难</a-select-option>
          </a-select>
        </a-form-item>
        <a-form-item label="涉及表">
          <a-select v-model:value="caseForm.tablesUsed" mode="tags" placeholder="输入表名后回车" />
        </a-form-item>
        <a-form-item v-if="caseForm.answerType === 'sql'" label="参考 SQL（修改后参考结果失效，需重新校验）">
          <a-textarea v-model:value="caseForm.sqlQuery" :rows="6" class="mono" />
        </a-form-item>
        <a-form-item v-else label="文本题判定配置（JSON）">
          <a-textarea v-model:value="caseForm.textConfigText" :rows="5" class="mono" />
        </a-form-item>
      </a-form>
    </a-modal>

    <!-- 题目详情 -->
    <a-drawer v-model:open="caseDetailOpen" title="题目详情" width="820" destroy-on-close>
      <template v-if="caseDetail">
        <a-descriptions bordered :column="2" size="small">
          <a-descriptions-item label="题号">{{ caseDetail.case_code }}</a-descriptions-item>
          <a-descriptions-item label="状态">
            <a-tag :color="caseStatusColor(caseDetail.status)">{{ caseStatusLabel(caseDetail.status) }}</a-tag>
          </a-descriptions-item>
          <a-descriptions-item label="类型">{{ caseDetail.answer_type }}</a-descriptions-item>
          <a-descriptions-item label="难度">{{ difficultyLabel(caseDetail.difficulty) }}</a-descriptions-item>
          <a-descriptions-item label="业务库" :span="2">{{ caseDetail.db_name || '-' }}</a-descriptions-item>
          <a-descriptions-item label="问题" :span="2">{{ caseDetail.question }}</a-descriptions-item>
          <a-descriptions-item label="涉及表" :span="2">
            {{ (caseDetail.tables_used || []).join(', ') || '-' }}
          </a-descriptions-item>
        </a-descriptions>

        <template v-if="caseDetail.answer_type === 'sql'">
          <a-divider>参考 SQL</a-divider>
          <pre class="json-block">{{ caseDetail.sql_query || '-' }}</pre>
          <a-divider>参考结果（{{ caseDetail.expected_result?.row_count ?? 0 }} 行）</a-divider>
          <pre class="json-block">{{ formatJson(caseDetail.expected_result) }}</pre>
        </template>
        <template v-else>
          <a-divider>文本判定配置</a-divider>
          <pre class="json-block">{{ formatJson(caseDetail.text_config) }}</pre>
        </template>
      </template>
    </a-drawer>

    <!-- 导入结果 -->
    <a-modal v-model:open="importResultOpen" title="导入结果" :footer="null" width="720px">
      <a-alert
        :type="importResult?.ok ? 'success' : 'error'"
        :message="importResult?.ok ? '导入完成' : '导入失败'"
        show-icon
      />
      <a-descriptions v-if="importResult?.ok" bordered :column="3" size="small" style="margin-top: 12px">
        <a-descriptions-item label="新增">{{ importResult.inserted }}</a-descriptions-item>
        <a-descriptions-item label="更新">{{ importResult.updated }}</a-descriptions-item>
        <a-descriptions-item label="题集总数">{{ importResult.total }}</a-descriptions-item>
      </a-descriptions>
      <template v-if="importResult?.errors?.length">
        <a-divider>错误</a-divider>
        <ul class="msg-list error">
          <li v-for="(item, idx) in importResult.errors" :key="idx">{{ item }}</li>
        </ul>
      </template>
      <template v-if="importResult?.warnings?.length">
        <a-divider>告警</a-divider>
        <ul class="msg-list warning">
          <li v-for="(item, idx) in importResult.warnings" :key="idx">{{ item }}</li>
        </ul>
      </template>
    </a-modal>
  </div>
</template>

<script lang="ts" setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { message } from 'ant-design-vue'
import {
  createEvalDataset,
  deleteEvalCase,
  deleteEvalDataset,
  getEvalCase,
  importEvalCases,
  listEvalCases,
  listEvalDatasets,
  updateEvalCase,
  updateEvalDataset,
  verifyEvalCase,
} from '@/api/evalController'
import BaseTable from '@/components/BaseTable.vue'
import type {
  EvalCaseDetail,
  EvalCaseItem,
  EvalDataset,
  EvalImportResult,
} from '@/types/eval'
import {
  caseStatusColor,
  caseStatusLabel,
  difficultyColor,
  difficultyLabel,
  errorMessage,
  formatDateTime,
  formatJson,
} from './shared'

const datasetLoading = ref(false)
const datasets = ref<EvalDataset[]>([])
const selectedDataset = ref<EvalDataset | null>(null)

const caseLoading = ref(false)
const cases = ref<EvalCaseItem[]>([])
const caseTotal = ref(0)
const caseQuery = reactive({
  status: undefined as string | undefined,
  answerType: undefined as string | undefined,
  difficulty: undefined as string | undefined,
  keyword: '',
  page: 1,
  pageSize: 20,
})

const datasetColumns = [
  { title: '题集', dataIndex: 'name', width: 200 },
  { title: '说明', dataIndex: 'description' },
  { title: '题目数', dataIndex: 'case_total', width: 100 },
  { title: '已校验', dataIndex: 'case_verified', width: 100 },
  { title: '创建时间', dataIndex: 'created_at', width: 180 },
  { title: '操作', dataIndex: 'action', width: 200 },
]

const caseColumns = [
  { title: '题号', dataIndex: 'case_code', width: 140 },
  { title: '问题', dataIndex: 'question', width: 320 },
  { title: '类型', dataIndex: 'answer_type', width: 80 },
  { title: '难度', dataIndex: 'difficulty', width: 80 },
  { title: '业务域', dataIndex: 'domain', width: 100 },
  { title: '涉及表', dataIndex: 'tables_used', width: 180 },
  { title: '状态', dataIndex: 'status', width: 90 },
  { title: '操作', dataIndex: 'action', width: 220 },
]

const casePagination = computed(() => ({
  current: caseQuery.page,
  pageSize: caseQuery.pageSize,
  total: caseTotal.value,
  showSizeChanger: true,
  pageSizeOptions: ['10', '20', '50'],
  showTotal: (total: number) => `共 ${total} 条`,
}))

// 点击题集行直接进入题目列表，操作列按钮阻止冒泡
const datasetRow = (record: EvalDataset) => ({
  onClick: () => selectDataset(record),
  style: 'cursor: pointer;',
})

const fetchDatasets = async () => {
  datasetLoading.value = true
  try {
    const res = await listEvalDatasets()
    if (res.data.code === 0) {
      datasets.value = res.data.data || []
      if (selectedDataset.value) {
        selectedDataset.value = datasets.value.find((item) => item.id === selectedDataset.value?.id) || null
      }
      return
    }
    message.error(`获取题集失败：${res.data.message}`)
  } catch (error) {
    message.error(errorMessage(error, '获取题集失败'))
  } finally {
    datasetLoading.value = false
  }
}

const selectDataset = (record: EvalDataset) => {
  selectedDataset.value = record
  caseQuery.page = 1
  fetchCases()
}

const fetchCases = async () => {
  if (!selectedDataset.value) return
  caseLoading.value = true
  try {
    const res = await listEvalCases(selectedDataset.value.id, {
      status: caseQuery.status || '',
      answerType: caseQuery.answerType || '',
      difficulty: caseQuery.difficulty || '',
      keyword: caseQuery.keyword.trim(),
      page: caseQuery.page,
      pageSize: caseQuery.pageSize,
    })
    if (res.data.code === 0) {
      cases.value = res.data.data?.items || []
      caseTotal.value = res.data.data?.total || 0
      return
    }
    message.error(`获取题目失败：${res.data.message}`)
  } catch (error) {
    message.error(errorMessage(error, '获取题目失败'))
  } finally {
    caseLoading.value = false
  }
}

const doCaseSearch = () => {
  caseQuery.page = 1
  fetchCases()
}

const resetCaseSearch = () => {
  caseQuery.status = undefined
  caseQuery.answerType = undefined
  caseQuery.difficulty = undefined
  caseQuery.keyword = ''
  caseQuery.page = 1
  fetchCases()
}

const onCaseTableChange = (page: { current?: number; pageSize?: number }) => {
  caseQuery.page = page.current || 1
  caseQuery.pageSize = page.pageSize || caseQuery.pageSize
  fetchCases()
}

// ---------------- 题集新建 / 编辑 ----------------
const datasetModalOpen = ref(false)
const saving = ref(false)
const datasetForm = reactive({ id: 0, name: '', description: '' })

const openDatasetModal = (record?: EvalDataset) => {
  datasetForm.id = record?.id || 0
  datasetForm.name = record?.name || ''
  datasetForm.description = record?.description || ''
  datasetModalOpen.value = true
}

const submitDataset = async () => {
  if (!datasetForm.name.trim()) {
    message.warning('请填写题集名称')
    return
  }
  saving.value = true
  try {
    const payload = { name: datasetForm.name.trim(), description: datasetForm.description.trim() }
    const res = datasetForm.id
      ? await updateEvalDataset(datasetForm.id, payload)
      : await createEvalDataset(payload)
    if (res.data.code === 0) {
      message.success(datasetForm.id ? '题集已更新' : '题集已创建')
      datasetModalOpen.value = false
      await fetchDatasets()
      return
    }
    message.error(res.data.message)
  } catch (error) {
    message.error(errorMessage(error, '保存题集失败'))
  } finally {
    saving.value = false
  }
}

const handleDeleteDataset = async (record: EvalDataset) => {
  try {
    const res = await deleteEvalDataset(record.id)
    if (res.data.code === 0) {
      message.success('题集已删除')
      if (selectedDataset.value?.id === record.id) {
        selectedDataset.value = null
        cases.value = []
        caseTotal.value = 0
      }
      await fetchDatasets()
      return
    }
    message.error(res.data.message)
  } catch (error) {
    message.error(errorMessage(error, '删除题集失败'))
  }
}

// ---------------- 题目编辑 / 校验 / 删除 ----------------
const caseModalOpen = ref(false)
const caseForm = reactive({
  id: 0,
  answerType: 'sql',
  question: '',
  difficulty: '',
  tablesUsed: [] as string[],
  sqlQuery: '',
  textConfigText: '',
})

const openCaseModal = (record: EvalCaseItem) => {
  caseForm.id = record.id
  caseForm.answerType = record.answer_type
  caseForm.question = record.question || ''
  caseForm.difficulty = record.difficulty || ''
  caseForm.tablesUsed = [...(record.tables_used || [])]
  caseForm.sqlQuery = record.sql_query || ''
  caseForm.textConfigText = record.text_config ? JSON.stringify(record.text_config, null, 2) : ''
  caseModalOpen.value = true
}

const submitCase = async () => {
  if (!caseForm.question.trim()) {
    message.warning('请填写问题')
    return
  }
  const payload: Record<string, any> = {
    question: caseForm.question.trim(),
    difficulty: caseForm.difficulty || '',
    tablesUsed: caseForm.tablesUsed,
  }
  if (caseForm.answerType === 'sql') {
    payload.sqlQuery = caseForm.sqlQuery
  } else if (caseForm.textConfigText.trim()) {
    try {
      payload.textConfig = JSON.parse(caseForm.textConfigText)
    } catch {
      message.error('文本判定配置不是合法 JSON')
      return
    }
  }
  saving.value = true
  try {
    const res = await updateEvalCase(caseForm.id, payload)
    if (res.data.code === 0) {
      message.success('题目已更新，状态回到草稿')
      caseModalOpen.value = false
      await Promise.all([fetchCases(), fetchDatasets()])
      return
    }
    message.error(res.data.message)
  } catch (error) {
    message.error(errorMessage(error, '保存题目失败'))
  } finally {
    saving.value = false
  }
}

const verifyingId = ref(0)

const handleVerify = async (record: EvalCaseItem) => {
  verifyingId.value = record.id
  try {
    const res = await verifyEvalCase(record.id)
    if (res.data.code === 0) {
      const result = res.data.data
      if (result.ok) {
        message.success(result.warnings?.length ? `校验通过（${result.warnings.length} 条告警）` : '校验通过')
      } else {
        message.error(result.errors?.join('；') || '校验未通过')
      }
      await Promise.all([fetchCases(), fetchDatasets()])
      return
    }
    message.error(res.data.message)
  } catch (error) {
    message.error(errorMessage(error, '校验失败'))
  } finally {
    verifyingId.value = 0
  }
}

const handleDeleteCase = async (record: EvalCaseItem) => {
  try {
    const res = await deleteEvalCase(record.id)
    if (res.data.code === 0) {
      message.success('题目已删除')
      await Promise.all([fetchCases(), fetchDatasets()])
      return
    }
    message.error(res.data.message)
  } catch (error) {
    message.error(errorMessage(error, '删除题目失败'))
  }
}

// ---------------- 题目详情 ----------------
const caseDetailOpen = ref(false)
const caseDetail = ref<EvalCaseDetail | null>(null)

const openCaseDetail = async (record: EvalCaseItem) => {
  try {
    const res = await getEvalCase(record.id)
    if (res.data.code === 0) {
      caseDetail.value = res.data.data
      caseDetailOpen.value = true
      return
    }
    message.error(res.data.message)
  } catch (error) {
    message.error(errorMessage(error, '获取题目详情失败'))
  }
}

// ---------------- 导入 ----------------
const importing = ref(false)
const importStatus = ref('')
const importResultOpen = ref(false)
const importResult = ref<EvalImportResult | null>(null)

const handleImportUpload = async (file: File) => {
  if (!selectedDataset.value) return false
  importing.value = true
  try {
    const res = await importEvalCases(selectedDataset.value.id, file, importStatus.value)
    if (res.data.code === 0) {
      importResult.value = res.data.data
      importResultOpen.value = true
      await Promise.all([fetchCases(), fetchDatasets()])
    } else {
      message.error(res.data.message)
    }
  } catch (error) {
    message.error(errorMessage(error, '导入失败'))
  } finally {
    importing.value = false
  }
  // 阻止 a-upload 自动上传
  return false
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

.filter-form {
  row-gap: 8px;
  margin-bottom: 8px;
}

.empty-hint {
  padding: 24px 0;
  text-align: center;
  color: var(--text-muted);
}

.json-block {
  margin: 0;
  padding: 12px;
  max-height: 420px;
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

.mono {
  font-family: 'SF Mono', 'Fira Code', Menlo, Consolas, monospace;
}

.tiny {
  font-size: 12px;
}

.subtle-text {
  color: var(--text-secondary);
  font-weight: 400;
}

.msg-list {
  margin: 8px 0 0;
  padding-left: 18px;
  max-height: 260px;
  overflow: auto;
  font-size: 13px;
}

.msg-list.error {
  color: var(--danger);
}

.msg-list.warning {
  color: var(--warning);
}
</style>
