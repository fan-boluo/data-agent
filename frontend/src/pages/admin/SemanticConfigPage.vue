<template>
  <div id="semanticConfigPage" class="page-shell page-shell--fixed">
      <a-tabs v-model:activeKey="activeTab" @change="handleTabChange">
        <!-- ══════════════ 指标卡 ══════════════ -->
        <a-tab-pane key="metrics" tab="指标卡">
          <div class="toolbar">
            <span class="filter-label">仓库</span>
            <a-select
              v-model:value="datasourceId"
              style="width: 200px"
              placeholder="选择仓库"
              :options="datasourceOptions"
              allow-clear
              @change="handleDatasourceChange"
            />
            <span class="filter-label">选择模式</span>
            <a-select
              v-model:value="metricSchema"
              style="width: 160px"
              placeholder="请选择模式"
              :options="schemaOptions"
              @change="handleMetricSchemaChange"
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
            :scroll="{ x: 1100 }"
            :locale="{ emptyText: metricSchema ? '暂无数据' : '请先选择仓库与模式' }"
          >
          <template #bodyCell="{ column, record }">
            <template v-if="column.dataIndex === 'expression'">
              <span class="mono ellipsis">{{ formatMetricExpression(record.expression) }}</span>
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
              {{ record.columnAnnotated }}/{{ record.columnTotal }}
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
          <span class="filter-label">仓库</span>
          <a-select
            v-model:value="datasourceId"
            style="width: 200px"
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
            @change="handleRelationSchemaChange"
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
              <span class="mono">{{ record.fromSchema }}.{{ record.fromTable }}</span>
              <span class="subtle-text"> → </span>
              <span class="mono">{{ record.toSchema }}.{{ record.toTable }}</span>
            </template>
            <template v-else-if="column.dataIndex === 'columns'">
              <span class="mono tiny">{{ record.fromColumns.join(',') }} → {{ record.toColumns.join(',') }}</span>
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
              {{ currentDatasource?.lastCrawlAt ? formatTime(currentDatasource.lastCrawlAt) : '暂无记录' }}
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
      :title="activeTable ? `列标注 · ${activeTable.schemaName}.${activeTable.name}` : '列标注'"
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
            <div class="subtle-text tiny">{{ record.dataType }}<span v-if="record.comment"> · {{ record.comment }}</span></div>
          </template>
          <template v-else-if="column.dataIndex === 'role'">
            <a-select v-model:value="record.role" size="small" style="width: 120px" :options="roleOptions" />
          </template>
          <template v-else-if="column.dataIndex === 'defaultAgg'">
            <a-input v-model:value="record.defaultAgg" size="small" placeholder="sum/avg/count" style="width: 110px" />
          </template>
          <template v-else-if="column.dataIndex === 'synonyms'">
            <a-input v-model:value="record.synonymsText" size="small" placeholder="逗号分隔" style="width: 160px" />
          </template>
          <template v-else-if="column.dataIndex === 'valueDomain'">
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
            <a-form-item label="模式" required>
              <a-select
                v-model:value="metricForm.schemaName"
                :options="schemaOptions"
                @change="handleFormSchemaChange"
              />
            </a-form-item>
          </a-col>
        </a-row>
        <a-row :gutter="16">
          <a-col :span="12">
            <a-form-item label="状态">
              <a-select v-model:value="metricForm.status" :options="statusOptions" />
            </a-form-item>
          </a-col>
        </a-row>
        <a-form-item label="度量定义" required>
          <a-row :gutter="8">
            <a-col :span="10">
              <a-select
                v-model:value="metricForm.exprField"
                show-search
                placeholder="度量字段（列）"
                :options="measureColumnOptions"
              />
            </a-col>
            <a-col :span="8">
              <a-select
                v-model:value="metricForm.exprAggregator"
                placeholder="聚合算子"
                :options="aggregatorOptions"
              />
            </a-col>
            <a-col :span="6">
              <div class="additive-switch">
                <a-switch v-model:checked="metricForm.exprAdditive" />
                <span>可加</span>
              </div>
            </a-col>
          </a-row>
          <div class="field-hint">结构化度量：字段来自已登记列，算子限定为 SUM/COUNT/COUNT_DISTINCT/AVG/MAX/MIN，不接受自由 SQL。</div>
        </a-form-item>
        <a-row :gutter="16">
          <a-col :span="12">
            <a-form-item label="默认时间字段">
              <a-select
                v-model:value="metricForm.defaultTimeField"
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
              <a-input v-model:value="metricForm.defaultFilters" placeholder="SQL 片段，可留空" />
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
          <a-textarea v-model:value="tableForm.businessDesc" :rows="3" placeholder="这张表一行代表什么、边界与口径" />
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
  CrawlSummary,
  SemanticColumn,
  SemanticColumnOption,
  SemanticDatasource,
  SemanticMetric,
  SemanticMetricExpression,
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
// 指标卡 tab 的「选择模式」：必选后指标列表才加载
const metricSchema = ref('')

const tables = ref<SemanticTable[]>([])
const tableLoading = ref(false)
const tableKeyword = ref('')
const schemas = ref<SemanticSchema[]>([])
const schemaFilter = ref('')
// 采集范围：为空表示整库
const crawlSchema = ref('')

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
// 关系边 tab 的「选择模式」筛选：为空表示全部（起止任一命中即返回）
const relationSchema = ref('')

const metricModalOpen = ref(false)
const metricSaving = ref(false)
const metricForm = reactive({
  id: 0,
  name: '',
  schemaName: '',
  exprField: undefined as string | undefined,
  exprAggregator: 'SUM',
  exprAdditive: true,
  synonymsText: '',
  definition: '',
  defaultFilters: '',
  defaultTimeField: undefined as string | undefined,
  dimensions: [] as string[],
  status: 'draft',
})

const tableModalOpen = ref(false)
const tableSaving = ref(false)
const tableForm = reactive({
  id: 0,
  label: '',
  comment: '',
  businessDesc: '',
})

const allColumns = ref<SemanticColumnOption[]>([])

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
    label: `${item.name}（${item.tableTotal}）`,
  })),
)

const currentDatasource = computed(() =>
  datasources.value.find((item) => item.id === datasourceId.value),
)

// 时间列 / 全部列做提示，重名去重
const timeColumnOptions = computed(() => dedupeOptions(
  allColumns.value.filter((col) => col.role === 'time').map((col) => col.name),
))
const allColumnOptions = computed(() => dedupeOptions(allColumns.value.map((col) => col.name)))
// 度量字段优先列出 role=measure 的列；未标注角色时也允许从全部列中选择
const measureColumnOptions = computed(() => {
  const measures = allColumns.value.filter((col) => col.role === 'measure').map((col) => col.name)
  const rest = allColumns.value.filter((col) => col.role !== 'measure').map((col) => col.name)
  return dedupeOptions([...measures, ...rest])
})
const aggregatorOptions = [
  { value: 'SUM', label: 'SUM 求和' },
  { value: 'COUNT', label: 'COUNT 计数' },
  { value: 'COUNT_DISTINCT', label: 'COUNT_DISTINCT 去重计数' },
  { value: 'AVG', label: 'AVG 平均' },
  { value: 'MAX', label: 'MAX 最大' },
  { value: 'MIN', label: 'MIN 最小' },
]

const dedupeOptions = (names: string[]) =>
  Array.from(new Set(names)).map((name) => ({ value: name, label: name }))

const statusLabel = (status?: string) =>
  ({ draft: '草稿', verified: '已审核', deprecated: '已下架' } as Record<string, string>)[status || ''] || status || '-'

const statusColor = (status?: string) =>
  ({ draft: 'default', verified: 'green', deprecated: 'red' } as Record<string, string>)[status || ''] || 'default'

// ═══════════════ 表格列 ═══════════════

const metricColumns = ref([
  { title: '指标', dataIndex: 'name', width: 180, resizable: true },
  { title: '表达式', dataIndex: 'expression', width: 300, resizable: true },
  { title: '默认时间字段', dataIndex: 'defaultTimeField', width: 180, resizable: true },
  { title: '可下钻维度', dataIndex: 'dimensions', width: 260, resizable: true },
  { title: '状态', dataIndex: 'status', width: 100, resizable: true },
  { title: '操作', dataIndex: 'action', width: 100, resizable: true },
])

const tableColumns = ref([
  { title: '表名', dataIndex: 'name', width: 200, resizable: true },
  { title: '表注释', dataIndex: 'comment', width: 200, ellipsis: true, resizable: true },
  { title: '业务描述', dataIndex: 'businessDesc', width: 240, ellipsis: true, resizable: true },
  { title: '已标注列', dataIndex: 'annotated', width: 100, resizable: true },
  { title: '操作', dataIndex: 'action', width: 170, resizable: true },
])

const columnColumns = ref([
  { title: '列', dataIndex: 'name', width: 240, resizable: true },
  { title: '角色', dataIndex: 'role', width: 140, resizable: true },
  { title: '默认聚合', dataIndex: 'defaultAgg', width: 130, resizable: true },
  { title: '同义词', dataIndex: 'synonyms', width: 180, resizable: true },
  { title: '值域', dataIndex: 'valueDomain', width: 260, resizable: true },
  { title: '操作', dataIndex: 'action', width: 90, resizable: true },
])

const relationColumns = ref([
  { title: '关系', dataIndex: 'edge', width: 360, resizable: true },
  { title: '关联列', dataIndex: 'columns', width: 240, resizable: true },
  { title: '类型', dataIndex: 'relType', width: 100, resizable: true },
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
  await loadActiveTab()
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

// 按当前页签加载所需数据：各页签数据互不牵连，避免选一次仓库全量拉四个接口
const loadActiveTab = async () => {
  if (!datasourceId.value) return
  // 四个页签的筛选/下拉都依赖 schema 清单
  await fetchSchemas()
  if (activeTab.value === 'metrics') {
    // 仅一个 schema 时自动选中，免去手动点选
    if (!metricSchema.value && schemas.value.length === 1) {
      metricSchema.value = schemas.value[0].name
    }
    if (metricSchema.value) await fetchMetrics()
  } else if (activeTab.value === 'tables') {
    // 表与列必须选定 Schema 后再查，避免未选模式时展示整库数据
    if (schemaFilter.value) await fetchTables()
  } else if (activeTab.value === 'relations') {
    await fetchRelations()
  }
}

// 切换页签：进入哪页才加载哪页的数据
const handleTabChange = () => {
  loadActiveTab()
}

// 切换仓库时清空旧仓库数据，只加载当前页签所需数据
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
  if (!datasourceId.value) return
  await loadActiveTab()
}

const fetchSchemas = async () => {
  if (!datasourceId.value) return
  const res = await listSemanticSchemas({ datasourceId: datasourceId.value })
  schemas.value = unwrap(res, '获取 schema 失败') || []
}

const fetchMetrics = async () => {
  if (!datasourceId.value || !metricSchema.value) return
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

// 指标卡 tab 切换 schema 后重新查列表
const handleMetricSchemaChange = () => {
  if (!metricSchema.value) {
    metrics.value = []
    return
  }
  fetchMetrics()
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

// 列选项只在指标弹窗打开时按需拉取，并按所选 schema 过滤，避免整库全量列清单
const fetchAllColumns = async (schema: string) => {
  if (!datasourceId.value) return
  const res = await listSemanticColumns({ datasourceId: datasourceId.value, schema })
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

// 关系边 tab 切换 schema 后重新查列表
const handleRelationSchemaChange = () => {
  fetchRelations()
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
      defaultAgg: col.defaultAgg || '',
      synonymsText: (col.synonyms || []).join(','),
      valueDomainText: col.valueDomain ? JSON.stringify(col.valueDomain) : '',
    }))
  } finally {
    columnLoading.value = false
  }
}

// ═══════════════ 指标卡 ═══════════════

const openMetricModal = async (record?: SemanticMetric) => {
  // 新建需要先选仓库与模式，编辑已有指标不受限制
  if (!record && (!datasourceId.value || !metricSchema.value)) {
    message.warning('请先选择仓库与模式')
    return
  }
  metricForm.id = record?.id || 0
  metricForm.name = record?.name || ''
  metricForm.schemaName = record?.schemaName || metricSchema.value
  metricForm.exprField = record?.expression?.field || undefined
  metricForm.exprAggregator = record?.expression?.aggregator || 'SUM'
  metricForm.exprAdditive = record?.expression?.additive ?? true
  metricForm.synonymsText = (record?.synonyms || []).join(',')
  metricForm.definition = record?.definition || ''
  metricForm.defaultFilters = record?.defaultFilters || ''
  metricForm.defaultTimeField = record?.defaultTimeField || undefined
  metricForm.dimensions = [...(record?.dimensions || [])]
  metricForm.status = record?.status || 'draft'
  allColumns.value = []
  metricModalOpen.value = true
  await fetchAllColumns(metricForm.schemaName)
}

// 弹窗内切换模式：时间字段/维度选项跟随 schema 变化
const handleFormSchemaChange = async () => {
  await fetchAllColumns(metricForm.schemaName)
  // 换 schema 后原选项可能不再存在
  if (metricForm.defaultTimeField && !timeColumnOptions.value.some((o) => o.value === metricForm.defaultTimeField)) {
    metricForm.defaultTimeField = undefined
  }
}

const splitList = (text: string) =>
  text.split(',').map((item) => item.trim()).filter(Boolean)

const formatMetricExpression = (expr?: SemanticMetricExpression) =>
  expr ? `${expr.aggregator}(${expr.field})${expr.additive === false ? ' [不可加]' : ''}` : '-'

const saveMetric = async () => {
  if (!datasourceId.value) return
  if (!metricForm.name.trim() || !metricForm.exprField) {
    message.warning('指标名和度量字段必填')
    return
  }
  if (!metricForm.schemaName) {
    message.warning('请选择模式')
    return
  }
  metricSaving.value = true
  try {
    const body = {
      name: metricForm.name.trim(),
      schemaName: metricForm.schemaName,
      expression: {
        field: metricForm.exprField,
        aggregator: metricForm.exprAggregator,
        additive: metricForm.exprAdditive,
      },
      synonyms: splitList(metricForm.synonymsText),
      definition: metricForm.definition,
      defaultFilters: metricForm.defaultFilters,
      defaultTimeField: metricForm.defaultTimeField || '',
      dimensions: metricForm.dimensions,
      status: metricForm.status,
    }
    const res = metricForm.id
      ? await updateSemanticMetric(metricForm.id, body)
      : await createSemanticMetric({ ...body, datasourceId: datasourceId.value })
    if (!isOk(res, '保存指标卡失败')) return
    message.success('已保存')
    metricModalOpen.value = false
    await fetchMetrics()
  } finally {
    metricSaving.value = false
  }
}

// ═══════════════ 表与列 ═══════════════

const openTableModal = (record: SemanticTable) => {
  tableForm.id = record.id
  tableForm.label = `${record.schemaName}.${record.name}`
  tableForm.comment = record.comment || ''
  tableForm.businessDesc = record.businessDesc || ''
  tableModalOpen.value = true
}

const saveTable = async () => {
  tableSaving.value = true
  try {
    // 表语义只有管理员能改，保存即生效（后端自动置为 verified），无需二次审核
    const res = await updateSemanticTable(tableForm.id, {
      comment: tableForm.comment,
      businessDesc: tableForm.businessDesc,
    })
    if (!isOk(res, '保存表信息失败')) return
    message.success('已保存')
    tableModalOpen.value = false
    await fetchTables()
    if (activeTable.value?.id === tableForm.id) {
      activeTable.value = {
        ...activeTable.value,
        comment: tableForm.comment,
        businessDesc: tableForm.businessDesc,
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
      defaultAgg: record.defaultAgg || '',
      synonyms: splitList(record.synonymsText),
      valueDomain: valueDomain,
    })
    if (!isOk(res, '保存列标注失败')) return
    message.success('已保存')
    // 列角色影响指标表单的时间列/维度选项，表列表的标注进度也要刷新
    await fetchTables()
  } finally {
    record.saving = false
  }
}

// ═══════════════ 关系边 / 采集 ═══════════════

const toggleRelation = async (record: SemanticRelation, checked: unknown) => {
  const res = await updateSemanticRelation(record.id, Boolean(checked))
  if (!isOk(res, '更新关系边失败')) return
  record.verified = Boolean(checked)
}

const handleCrawl = async () => {
  if (!currentDatasource.value) {
    message.warning('请先选择仓库')
    return
  }
  crawling.value = true
  try {
    const res = await crawlSemanticDatasource({
      datasource: currentDatasource.value.name,
      // 选择模式为空时采集该库登记的全部模式
      schema: crawlSchema.value,
    })
    const data = unwrap(res, '采集失败') as CrawlSummary | null
    if (!data) return
    message.success(`采集完成：${data.schemas} schema / ${data.tables} 表 / ${data.columns} 列 / ${data.fkRelations} 关系`)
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

.additive-switch {
  display: flex;
  align-items: center;
  gap: 8px;
  height: 32px;
}

.field-hint {
  margin-top: 6px;
  font-size: 11px;
  color: var(--color-text-3, #86909c);
}
</style>
