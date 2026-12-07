<template>
  <div id="semanticConfigPage" class="page-shell page-shell--fixed">
    <a-tabs v-model:activeKey="activeTab">
      <!-- ══════════════ 指标卡 ══════════════ -->
      <a-tab-pane key="metrics" tab="指标卡">
        <div class="toolbar">
          <a-select
            v-model:value="datasourceId"
            style="width: 220px"
            placeholder="选择仓库"
            :options="datasourceOptions"
            allow-clear
            @change="handleDatasourceChange"
          />
          <span class="filter-label">选择模式</span>
          <a-select
            v-model:value="metricSchema"
            style="width: 160px"
            placeholder="全部模式"
            :options="schemaOptions"
            allow-clear
            @change="fetchMetrics"
          />
          <a-button type="primary" @click="openMetricModal()">
            新建指标
          </a-button>
        </div>
        <BaseTable
          row-key="id"
          size="small"
          :loading="metricLoading"
          :columns="metricColumns"
          :data-source="metrics"
          :scroll="{ x: 1210 }"
        >
          <template #bodyCell="{ column, record }">
            <template v-if="column.dataIndex === 'expression'">
              <span class="mono ellipsis">{{ record.expression }}</span>
            </template>
            <template v-else-if="column.dataIndex === 'dimensions'">
              <a-tag v-for="dim in record.dimensions" :key="dim">{{ dim }}</a-tag>
              <span v-if="!record.dimensions?.length" class="subtle-text">-</span>
            </template>
            <template v-else-if="column.dataIndex === 'status'">
              <a-tag :color="statusColor(record.status)">{{ statusLabel(record.status) }}</a-tag>
            </template>
            <template v-else-if="column.dataIndex === 'action'">
              <a-button type="link" size="small" @click="openMetricModal(record)">编辑</a-button>
            </template>
          </template>
        </BaseTable>
      </a-tab-pane>

      <!-- ══════════════ 表与列 ══════════════ -->
      <a-tab-pane key="tables" tab="表与列">
        <div class="toolbar">
          <span class="filter-label">仓库</span>
          <a-select
            v-model:value="datasourceId"
            style="width: 160px"
            placeholder="选择仓库"
            :options="datasourceOptions"
            allow-clear
            @change="handleDatasourceChange"
          />
          <span class="filter-label">选择模式</span>
          <a-select
            v-model:value="schemaFilter"
            style="width: 140px"
            placeholder="请选择模式"
            :options="schemaOptions"
            @change="handleSchemaChange"
          />
          <span class="filter-label">表名</span>
          <a-input
            v-model:value="tableKeyword"
            placeholder="表名或表注释"
            style="width: 180px"
            allow-clear
            @press-enter="handleSearchTables"
          />
          <a-button type="primary" :loading="tableLoading" @click="handleSearchTables">查询</a-button>
        </div>

        <BaseTable
          row-key="id"
          size="small"
          :loading="tableLoading"
          :columns="tableColumns"
          :data-source="tables"
          :scroll="{ x: 910 }"
          :locale="{ emptyText: schemaFilter ? '暂无数据' : '请先选择仓库与 Schema' }"
        >
          <template #bodyCell="{ column, record }">
            <template v-if="column.dataIndex === 'name'">
              <span class="mono">{{ record.name }}</span>
            </template>
            <template v-else-if="column.dataIndex === 'annotated'">
              {{ record.column_annotated }}/{{ record.column_total }}
            </template>
            <template v-else-if="column.dataIndex === 'action'">
              <!-- 操作列只做可点击文字，不显示按钮外框 -->
              <a-space :size="14">
                <a-button type="link" size="small" @click.stop="openTableModal(record)">表标注</a-button>
                <a-button type="link" size="small" @click.stop="loadColumns(record)">列标注</a-button>
              </a-space>
            </template>
          </template>
        </BaseTable>
      </a-tab-pane>

      <!-- ══════════════ 关系边 ══════════════ -->
      <a-tab-pane key="relations" tab="关系边">
        <div class="toolbar">
          <a-select
            v-model:value="datasourceId"
            style="width: 220px"
            placeholder="选择仓库"
            :options="datasourceOptions"
            allow-clear
            @change="handleDatasourceChange"
          />
          <span class="filter-label">选择模式</span>
          <a-select
            v-model:value="relationSchema"
            style="width: 160px"
            placeholder="全部模式"
            :options="schemaOptions"
            allow-clear
            @change="fetchRelations"
          />
        </div>
        <BaseTable
          row-key="id"
          size="small"
          :loading="relationLoading"
          :columns="relationColumns"
          :data-source="relations"
          :scroll="{ x: 900 }"
        >
          <template #bodyCell="{ column, record }">
            <template v-if="column.dataIndex === 'edge'">
              <span class="mono">{{ record.from_schema }}.{{ record.from_table }}</span>
              <span class="subtle-text"> → </span>
              <span class="mono">{{ record.to_schema }}.{{ record.to_table }}</span>
            </template>
            <template v-else-if="column.dataIndex === 'columns'">
              <span class="mono tiny">{{ record.from_columns.join(',') }} → {{ record.to_columns.join(',') }}</span>
            </template>
            <template v-else-if="column.dataIndex === 'verified'">
              <a-switch :checked="record.verified" size="small" @change="toggleRelation(record, $event)" />
            </template>
          </template>
        </BaseTable>
      </a-tab-pane>

      <!-- ══════════════ 采集 ══════════════ -->
      <a-tab-pane key="crawl" tab="采集">
        <a-card class="panel-card" size="small" title="元数据采集">
          <div class="toolbar">
            <span class="filter-label">仓库</span>
            <a-select
              v-model:value="datasourceId"
              style="width: 160px"
              placeholder="选择仓库"
              :options="datasourceOptions"
              allow-clear
              @change="handleDatasourceChange"
            />
            <span class="filter-label">选择模式</span>
            <a-select
              v-model:value="crawlSchema"
              style="width: 160px"
              placeholder="全部模式"
              :options="schemaOptions"
              allow-clear
            />
            <a-button type="primary" :loading="crawling" @click="handleCrawl">
              开始采集
            </a-button>
          </div>
          <div class="crawl-meta">
            <span>最后采集时间：</span>
            <span class="crawl-time">
              {{ currentDatasource?.last_crawl_at ? formatTime(currentDatasource.last_crawl_at) : '暂无记录' }}
            </span>
          </div>
          <div class="crawl-desc">
            <p>采集会读取目标库的 schema、表、列与主外键关系，写入语义层元数据库，作为标注与问答的底座。</p>
            <p>采集只覆盖结构信息，已人工标注的列角色、同义词、值域与业务描述不会被冲掉；新表默认为草稿，需在「表与列」中完成表标注后才参与问数。</p>
            <p>「选择模式」为空时采集整库；指定模式时只刷新该 schema 的表与关系，其他 schema 不受影响。</p>
          </div>
        </a-card>
      </a-tab-pane>
    </a-tabs>

    <!-- 列标注编辑弹窗：逐列改角色/聚合/同义词/值域 -->
    <a-modal
      v-model:open="columnModalOpen"
      :title="activeTable ? `列标注 · ${activeTable.schema_name}.${activeTable.name}` : '列标注'"
      width="1080px"
      :footer="null"
      destroy-on-close
    >
      <BaseTable
        row-key="id"
        size="small"
        :loading="columnLoading"
        :columns="columnColumns"
        :data-source="columnRows"
        :scroll="{ x: 1040 }"
        :fill-height="false"
        :body-height="420"
      >
        <template #bodyCell="{ column, record }">
          <template v-if="column.dataIndex === 'name'">
            <span class="mono">{{ record.name }}</span>
            <div class="subtle-text tiny">{{ record.data_type }}<span v-if="record.comment"> · {{ record.comment }}</span></div>
          </template>
          <template v-else-if="column.dataIndex === 'role'">
            <a-select v-model:value="record.role" size="small" style="width: 120px" :options="roleOptions" />
          </template>
          <template v-else-if="column.dataIndex === 'default_agg'">
            <a-input v-model:value="record.default_agg" size="small" placeholder="sum/avg/count" style="width: 110px" />
          </template>
          <template v-else-if="column.dataIndex === 'synonyms'">
            <a-input v-model:value="record.synonymsText" size="small" placeholder="逗号分隔" style="width: 160px" />
          </template>
          <template v-else-if="column.dataIndex === 'value_domain'">
            <a-input v-model:value="record.valueDomainText" size="small" placeholder='["A","B"] 或 {"标准":["别名"]}' style="width: 240px" />
          </template>
          <template v-else-if="column.dataIndex === 'action'">
            <a-button type="link" size="small" :loading="record.saving" @click="saveColumn(record)">
              保存
            </a-button>
          </template>
        </template>
      </BaseTable>
    </a-modal>

    <!-- 指标卡编辑 -->
    <a-modal
      v-model:open="metricModalOpen"
      :title="metricForm.id ? '编辑指标卡' : '新建指标卡'"
      :confirm-loading="metricSaving"
      width="680px"
      @ok="saveMetric"
    >
      <a-form layout="vertical">
        <a-row :gutter="16">
          <a-col :span="12">
            <a-form-item label="指标名" required>
              <a-input v-model:value="metricForm.name" placeholder="如：销售额" />
            </a-form-item>
          </a-col>
          <a-col :span="12">
            <a-form-item label="状态">
              <a-select v-model:value="metricForm.status" :options="statusOptions" />
            </a-form-item>
          </a-col>
        </a-row>
        <a-form-item label="选择模式">
          <a-select
            v-model:value="metricForm.schema_name"
            placeholder="指标归属的模式"
            :options="schemaNameOptions"
            allow-clear
          />
        </a-form-item>
        <a-form-item label="表达式" required>
          <a-textarea
            v-model:value="metricForm.expression"
            :rows="2"
            placeholder="SQL 聚合片段，如 sum(amount)"
          />
        </a-form-item>
        <a-row :gutter="16">
          <a-col :span="12">
            <a-form-item label="默认时间字段">
              <a-select
                v-model:value="metricForm.default_time_field"
                show-search
                allow-clear
                placeholder="从时间列中选择"
                :options="timeColumnOptions"
              />
            </a-form-item>
          </a-col>
          <a-col :span="12">
            <a-form-item label="可下钻维度">
              <a-select
                v-model:value="metricForm.dimensions"
                mode="multiple"
                show-search
                allow-clear
                placeholder="从列中选择"
                :options="allColumnOptions"
              />
            </a-form-item>
          </a-col>
        </a-row>
        <a-row :gutter="16">
          <a-col :span="12">
            <a-form-item label="同义词">
              <a-input v-model:value="metricForm.synonymsText" placeholder="逗号分隔" />
            </a-form-item>
          </a-col>
          <a-col :span="12">
            <a-form-item label="默认过滤">
              <a-input v-model:value="metricForm.default_filters" placeholder="SQL 片段，可留空" />
            </a-form-item>
          </a-col>
        </a-row>
        <a-form-item label="业务定义">
          <a-textarea v-model:value="metricForm.definition" :rows="2" placeholder="口径说明" />
        </a-form-item>
      </a-form>
    </a-modal>

    <!-- 表注释 / 业务描述编辑 -->
    <a-modal
      v-model:open="tableModalOpen"
      :title="tableForm.label ? `编辑表 · ${tableForm.label}` : '编辑表'"
      :confirm-loading="tableSaving"
      width="560px"
      @ok="saveTable"
    >
      <a-form layout="vertical">
        <a-form-item label="表注释">
          <a-input v-model:value="tableForm.comment" placeholder="一句话说明这张表存什么" />
        </a-form-item>
        <a-form-item label="业务描述">
          <a-textarea v-model:value="tableForm.business_desc" :rows="3" placeholder="这张表一行代表什么、边界与口径" />
        </a-form-item>
      </a-form>
    </a-modal>
  </div>
</template>

<script lang="ts" setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { message } from 'ant-design-vue'
import {
  createSemanticMetric,
  crawlSemanticDatasource,
  listSemanticColumns,
  listSemanticDatasources,
  listSemanticMetrics,
  listSemanticRelations,
  listSemanticSchemas,
  listSemanticTableColumns,
  listSemanticTables,
  updateSemanticColumn,
  updateSemanticMetric,
  updateSemanticRelation,
  updateSemanticTable,
} from '@/api/semanticController'
import type {
  SemanticColumn,
  SemanticDatasource,
  SemanticMetric,
  SemanticRelation,
  SemanticSchema,
  SemanticTable,
} from '@/api/semanticController'
import BaseTable from '@/components/BaseTable.vue'
import { formatTime } from '@/utils/time'

const activeTab = ref('metrics')
const crawling = ref(false)

const datasources = ref<SemanticDatasource[]>([])
const datasourceId = ref<number | undefined>()

const metrics = ref<SemanticMetric[]>([])
const metricLoading = ref(false)
// 各页签的「选择模式」（schema）筛选：表与列为必选，其余可为空表示全部
const metricSchema = ref('')
const relationSchema = ref('')
const crawlSchema = ref('')

const tables = ref<SemanticTable[]>([])
const tableLoading = ref(false)
const tableKeyword = ref('')
const schemas = ref<SemanticSchema[]>([])
const schemaFilter = ref('')

const activeTable = ref<SemanticTable | null>(null)
const columnModalOpen = ref(false)
const columnLoading = ref(false)
// 列编辑行：在接口数据上追加可编辑文本字段
const columnRows = ref<Array<SemanticColumn & {
  synonymsText: string
  valueDomainText: string
  saving?: boolean
}>>([])

const relations = ref<SemanticRelation[]>([])
const relationLoading = ref(false)

const metricModalOpen = ref(false)
const metricSaving = ref(false)
const metricForm = reactive({
  id: 0,
  name: '',
  expression: '',
  synonymsText: '',
  definition: '',
  default_filters: '',
  default_time_field: undefined as string | undefined,
  dimensions: [] as string[],
  status: 'draft',
  schema_name: '',
})

const tableModalOpen = ref(false)
const tableSaving = ref(false)
const tableForm = reactive({
  id: 0,
  label: '',
  comment: '',
  business_desc: '',
})

const allColumns = ref<SemanticColumn[]>([])

// ═══════════════ 选项与映射 ═══════════════

const statusOptions = [
  { value: 'draft', label: '草稿' },
  { value: 'verified', label: '已审核' },
  { value: 'deprecated', label: '已下架' },
]

const roleOptions = [
  { value: 'unknown', label: '未标注' },
  { value: 'dimension', label: '维度' },
  { value: 'measure', label: '度量' },
  { value: 'time', label: '时间' },
  { value: 'key', label: '主外键' },
]

const datasourceOptions = computed(() =>
  datasources.value.map((item) => ({ value: item.id, label: item.name })),
)

const schemaOptions = computed(() =>
  schemas.value.map((item) => ({
    value: item.name,
    label: `${item.name}（${item.table_total}）`,
  })),
)

// 指标表单只显示模式名，不带表数量
const schemaNameOptions = computed(() => schemas.value.map((item) => ({ value: item.name, label: item.name })))

const currentDatasource = computed(() =>
  datasources.value.find((item) => item.id === datasourceId.value),
)

// 时间列 / 全部列做提示，重名去重
const timeColumnOptions = computed(() => dedupeOptions(
  allColumns.value.filter((col) => col.role === 'time').map((col) => col.name),
))
const allColumnOptions = computed(() => dedupeOptions(allColumns.value.map((col) => col.name)))

const dedupeOptions = (names: string[]) =>
  Array.from(new Set(names)).map((name) => ({ value: name, label: name }))

const statusLabel = (status?: string) =>
  ({ draft: '草稿', verified: '已审核', deprecated: '已下架' } as Record<string, string>)[status || ''] || status || '-'

const statusColor = (status?: string) =>
  ({ draft: 'default', verified: 'green', deprecated: 'red' } as Record<string, string>)[status || ''] || 'default'

// ═══════════════ 表格列 ═══════════════

const metricColumns = ref([
  { title: '指标', dataIndex: 'name', width: 180, resizable: true },
  { title: '模式', dataIndex: 'schema_name', width: 110, resizable: true },
  { title: '表达式', dataIndex: 'expression', width: 280, resizable: true },
  { title: '默认时间字段', dataIndex: 'default_time_field', width: 180, resizable: true },
  { title: '可下钻维度', dataIndex: 'dimensions', width: 260, resizable: true },
  { title: '状态', dataIndex: 'status', width: 100, resizable: true },
  { title: '操作', dataIndex: 'action', width: 100, resizable: true },
])

const tableColumns = ref([
  { title: '表名', dataIndex: 'name', width: 200, resizable: true },
  { title: '表注释', dataIndex: 'comment', width: 200, ellipsis: true, resizable: true },
  { title: '业务描述', dataIndex: 'business_desc', width: 240, ellipsis: true, resizable: true },
  { title: '已标注列', dataIndex: 'annotated', width: 100, resizable: true },
  { title: '操作', dataIndex: 'action', width: 170, resizable: true },
])

const columnColumns = ref([
  { title: '列', dataIndex: 'name', width: 240, resizable: true },
  { title: '角色', dataIndex: 'role', width: 140, resizable: true },
  { title: '默认聚合', dataIndex: 'default_agg', width: 130, resizable: true },
  { title: '同义词', dataIndex: 'synonyms', width: 180, resizable: true },
  { title: '值域', dataIndex: 'value_domain', width: 260, resizable: true },
  { title: '操作', dataIndex: 'action', width: 90, resizable: true },
])

const relationColumns = ref([
  { title: '关系', dataIndex: 'edge', width: 360, resizable: true },
  { title: '关联列', dataIndex: 'columns', width: 240, resizable: true },
  { title: '类型', dataIndex: 'rel_type', width: 100, resizable: true },
  { title: '置信度', dataIndex: 'confidence', width: 100, resizable: true },
  { title: '已核验', dataIndex: 'verified', width: 100, resizable: true },
])

// ═══════════════ 数据加载 ═══════════════

const unwrap = (res: any, fallback: string) => {
  if (res?.data?.code === 0) return res.data.data
  message.error(res?.data?.message || fallback)
  return null
}

// 写操作只关心是否成功
const isOk = (res: any, fallback: string) => {
  if (res?.data?.code === 0) return true
  message.error(res?.data?.message || fallback)
  return false
}

const refreshAll = async () => {
  await fetchDatasources()
  await loadDatasourceScope()
}

const fetchDatasources = async () => {
  try {
    const res = await listSemanticDatasources()
    const data = unwrap(res, '获取数据源失败')
    if (!data) return
    // 管理员可见全部仓库，但不预选：表列表需先选仓库再展示
    datasources.value = data
  } catch {
    message.error('获取数据源失败')
  }
}

// 按当前仓库加载 schema/指标/表/关系/列提示
const loadDatasourceScope = async () => {
  if (!datasourceId.value) return
  await fetchSchemas()
  await Promise.all([fetchMetrics(), fetchRelations(), fetchAllColumns()])
  // 表与列必须选定 Schema 后再查，避免未选模式时展示整库数据
  if (schemaFilter.value) await fetchTables()
}

// 切换仓库时清空旧仓库数据，再按新仓库加载
const handleDatasourceChange = async () => {
  activeTable.value = null
  columnRows.value = []
  metrics.value = []
  tables.value = []
  relations.value = []
  allColumns.value = []
  schemas.value = []
  schemaFilter.value = ''
  metricSchema.value = ''
  relationSchema.value = ''
  crawlSchema.value = ''
  await loadDatasourceScope()
}

const fetchSchemas = async () => {
  if (!datasourceId.value) return
  const res = await listSemanticSchemas({ datasourceId: datasourceId.value })
  schemas.value = unwrap(res, '获取 schema 失败') || []
}

const fetchMetrics = async () => {
  if (!datasourceId.value) return
  metricLoading.value = true
  try {
    const res = await listSemanticMetrics({
      datasourceId: datasourceId.value,
      schema: metricSchema.value,
    })
    metrics.value = unwrap(res, '获取指标卡失败') || []
  } finally {
    metricLoading.value = false
  }
}

// 表列表：必须先选 schema 才发起查询
const fetchTables = async () => {
  if (!datasourceId.value || !schemaFilter.value) {
    tables.value = []
    return
  }
  tableLoading.value = true
  try {
    const res = await listSemanticTables({
      datasourceId: datasourceId.value,
      keyword: tableKeyword.value,
      schema: schemaFilter.value,
    })
    tables.value = unwrap(res, '获取表列表失败') || []
  } finally {
    tableLoading.value = false
  }
}

// 切换 Schema 后重新查表；清空则回到未选状态
const handleSchemaChange = () => {
  if (!schemaFilter.value) {
    tables.value = []
    return
  }
  fetchTables()
}

// 按关键词/schema 筛选表
const handleSearchTables = () => {
  if (!datasourceId.value) {
    message.warning('请先选择仓库')
    return
  }
  if (!schemaFilter.value) {
    message.warning('请先选择 Schema')
    return
  }
  fetchTables()
}

const fetchAllColumns = async () => {
  if (!datasourceId.value) return
  const res = await listSemanticColumns({ datasourceId: datasourceId.value })
  allColumns.value = unwrap(res, '获取列清单失败') || []
}

const fetchRelations = async () => {
  if (!datasourceId.value) return
  relationLoading.value = true
  try {
    const res = await listSemanticRelations({
      datasourceId: datasourceId.value,
      schema: relationSchema.value,
    })
    relations.value = unwrap(res, '获取关系边失败') || []
  } finally {
    relationLoading.value = false
  }
}

const loadColumns = async (table: SemanticTable) => {
  activeTable.value = table
  columnModalOpen.value = true
  columnLoading.value = true
  try {
    const res = await listSemanticTableColumns(table.id)
    const data: SemanticColumn[] = unwrap(res, '获取列失败') || []
    columnRows.value = data.map((col) => ({
      ...col,
      default_agg: col.default_agg || '',
      synonymsText: (col.synonyms || []).join(','),
      valueDomainText: col.value_domain ? JSON.stringify(col.value_domain) : '',
    }))
  } finally {
    columnLoading.value = false
  }
}

// ═══════════════ 指标卡 ═══════════════

const openMetricModal = (record?: SemanticMetric) => {
  // 新建需要先选仓库，编辑已有指标不受限制
  if (!record && !datasourceId.value) {
    message.warning('请先选择仓库')
    return
  }
  metricForm.id = record?.id || 0
  metricForm.name = record?.name || ''
  metricForm.expression = record?.expression || ''
  metricForm.synonymsText = (record?.synonyms || []).join(',')
  metricForm.definition = record?.definition || ''
  metricForm.default_filters = record?.default_filters || ''
  metricForm.default_time_field = record?.default_time_field || undefined
  metricForm.dimensions = [...(record?.dimensions || [])]
  metricForm.status = record?.status || 'draft'
  // 新建默认落在当前筛选的模式上
  metricForm.schema_name = record?.schema_name || metricSchema.value || ''
  metricModalOpen.value = true
}

const splitList = (text: string) =>
  text.split(',').map((item) => item.trim()).filter(Boolean)

const saveMetric = async () => {
  if (!datasourceId.value) return
  if (!metricForm.name.trim() || !metricForm.expression.trim()) {
    message.warning('指标名和表达式必填')
    return
  }
  metricSaving.value = true
  try {
    const body: Record<string, unknown> = {
      name: metricForm.name.trim(),
      expression: metricForm.expression.trim(),
      synonyms: splitList(metricForm.synonymsText),
      definition: metricForm.definition,
      defaultFilters: metricForm.default_filters,
      defaultTimeField: metricForm.default_time_field || '',
      dimensions: metricForm.dimensions,
      status: metricForm.status,
      schemaName: metricForm.schema_name || '',
    }
    const res = metricForm.id
      ? await updateSemanticMetric(metricForm.id, body)
      : await createSemanticMetric({ ...body, datasourceId: datasourceId.value })
    if (!isOk(res, '保存指标卡失败')) return
    message.success('已保存')
    metricModalOpen.value = false
    await Promise.all([fetchMetrics(), fetchDatasources()])
  } finally {
    metricSaving.value = false
  }
}

// ═══════════════ 表与列 ═══════════════

const openTableModal = (record: SemanticTable) => {
  tableForm.id = record.id
  tableForm.label = `${record.schema_name}.${record.name}`
  tableForm.comment = record.comment || ''
  tableForm.business_desc = record.business_desc || ''
  tableModalOpen.value = true
}

const saveTable = async () => {
  tableSaving.value = true
  try {
    // 表语义只有管理员能改，保存即生效（后端自动置为 verified），无需二次审核
    const res = await updateSemanticTable(tableForm.id, {
      comment: tableForm.comment,
      businessDesc: tableForm.business_desc,
    })
    if (!isOk(res, '保存表信息失败')) return
    message.success('已保存')
    tableModalOpen.value = false
    await Promise.all([fetchTables(), fetchDatasources()])
    if (activeTable.value?.id === tableForm.id) {
      activeTable.value = {
        ...activeTable.value,
        comment: tableForm.comment,
        business_desc: tableForm.business_desc,
      }
    }
  } finally {
    tableSaving.value = false
  }
}

const saveColumn = async (record: SemanticColumn & { synonymsText: string; valueDomainText: string; saving?: boolean }) => {
  let valueDomain: unknown = null
  const raw = record.valueDomainText.trim()
  if (raw) {
    try {
      valueDomain = JSON.parse(raw)
    } catch {
      message.error('值域不是合法 JSON')
      return
    }
  }
  record.saving = true
  try {
    const res = await updateSemanticColumn(record.id, {
      role: record.role,
      defaultAgg: record.default_agg || '',
      synonyms: splitList(record.synonymsText),
      valueDomain: valueDomain,
    })
    if (!isOk(res, '保存列标注失败')) return
    message.success('已保存')
    await Promise.all([fetchAllColumns(), fetchDatasources(), fetchTables()])
  } finally {
    record.saving = false
  }
}

// ═══════════════ 关系边 / 采集 ═══════════════

const toggleRelation = async (record: SemanticRelation, checked: unknown) => {
  const res = await updateSemanticRelation(record.id, Boolean(checked))
  if (!isOk(res, '更新关系边失败')) return
  record.verified = Boolean(checked)
  await fetchDatasources()
}

const handleCrawl = async () => {
  if (!datasourceId.value) {
    message.warning('请先选择仓库')
    return
  }
  crawling.value = true
  try {
    const res = await crawlSemanticDatasource({
      datasourceId: datasourceId.value,
      // 选择模式为空时采集整库
      schema: crawlSchema.value,
    })
    const data = unwrap(res, '采集失败')
    if (!data) return
    message.success(`采集完成：${data.schemas} schema / ${data.tables} 表 / ${data.columns} 列 / ${data.fk_relations} 关系`)
    await refreshAll()
  } finally {
    crawling.value = false
  }
}

onMounted(refreshAll)
</script>

<style scoped>
.toolbar {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
}

/* 筛选框前的中文标签 */
.filter-label {
  font-size: 13px;
  color: var(--text-secondary);
  white-space: nowrap;
}

.crawl-meta {
  font-size: 13px;
  color: var(--text-secondary);
  margin-bottom: 8px;
}

.crawl-time {
  color: var(--text-primary);
  font-weight: 500;
}

.crawl-desc {
  font-size: 13px;
  color: var(--text-secondary);
  line-height: 1.9;
}

.crawl-desc p {
  margin: 0;
}

.mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 12px;
}

.ellipsis {
  display: inline-block;
  max-width: 360px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  vertical-align: bottom;
}

.tiny {
  font-size: 11px;
}
</style>
