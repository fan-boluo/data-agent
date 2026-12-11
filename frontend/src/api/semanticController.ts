import request from '@/request'

// ═══════════════════════════════════════════════════════════
// 类型：与后端 /api/admin/semantic/* 响应字段一致（camelCase）
// ═══════════════════════════════════════════════════════════

export interface SemanticDatasource {
  id: number
  name: string
  /** 最近采集时间（后端按表卡 updated_at 近似） */
  lastCrawlAt?: string | null
}

export interface SemanticSchema {
  name: string
  tableTotal: number
}

export interface SemanticTable {
  id: number
  schemaName: string
  name: string
  comment: string
  businessDesc: string
  columnTotal: number
  columnAnnotated: number
}

export interface SemanticColumn {
  id: number
  name: string
  dataType: string
  comment: string
  role: string
  defaultAgg: string | null
  synonyms: string[]
  valueDomain: unknown
}

export interface SemanticColumnOption {
  name: string
  role: string
}

/** 结构化度量定义（对应后端 MetricExpressionVO / 语义层设计.md §3） */
export interface SemanticMetricExpression {
  field: string
  aggregator: string
  additive: boolean
}

export interface SemanticMetric {
  id: number
  name: string
  /** 归属 schema（对应「选择模式」筛选） */
  schemaName: string
  expression: SemanticMetricExpression
  synonyms: string[]
  definition: string
  defaultFilters: string
  defaultTimeField: string
  dimensions: string[]
  status: string
}

export interface SemanticRelation {
  id: number
  relType: string
  confidence: number
  verified: boolean
  fromSchema: string
  fromTable: string
  fromColumns: string[]
  toSchema: string
  toTable: string
  toColumns: string[]
}

export interface CrawlSummary {
  schemas: number
  tables: number
  columns: number
  fkRelations: number
}

export interface SemanticTableUpdate {
  comment?: string
  businessDesc?: string
}

export interface SemanticColumnUpdate {
  role: string
  defaultAgg?: string
  synonyms?: string[]
  valueDomain?: unknown
}

export interface SemanticMetricBody {
  name: string
  schemaName: string
  expression: SemanticMetricExpression
  synonyms: string[]
  definition: string
  defaultFilters: string
  defaultTimeField: string
  dimensions: string[]
  status: string
}

// ═══════════════════════════════════════════════════════════
// 接口
// ═══════════════════════════════════════════════════════════

export async function listSemanticDatasources() {
  return request('/api/admin/semantic/datasources', { method: 'GET' })
}

export async function listSemanticSchemas(params: { datasourceId: number }) {
  return request('/api/admin/semantic/schemas', { method: 'GET', params: { ...params } })
}

export async function listSemanticTables(params: { datasourceId: number; keyword?: string; schema?: string }) {
  return request('/api/admin/semantic/tables', {
    method: 'GET',
    params: { ...params },
  })
}

export async function listSemanticTableColumns(tableId: number) {
  return request(`/api/admin/semantic/tables/${tableId}/columns`, { method: 'GET' })
}

export async function listSemanticColumns(params: { datasourceId: number; schema?: string }) {
  return request('/api/admin/semantic/columns', { method: 'GET', params: { ...params } })
}

export async function updateSemanticTable(id: number, body: SemanticTableUpdate) {
  return request(`/api/admin/semantic/tables/${id}`, { method: 'PATCH', data: body })
}

export async function updateSemanticColumn(id: number, body: SemanticColumnUpdate) {
  return request(`/api/admin/semantic/columns/${id}`, { method: 'PATCH', data: body })
}

export async function listSemanticMetrics(params: { datasourceId: number; schema?: string }) {
  return request('/api/admin/semantic/metrics', { method: 'GET', params: { ...params } })
}

export async function createSemanticMetric(body: SemanticMetricBody & { datasourceId: number }) {
  return request('/api/admin/semantic/metrics', { method: 'POST', data: body })
}

export async function updateSemanticMetric(id: number, body: SemanticMetricBody) {
  return request(`/api/admin/semantic/metrics/${id}`, { method: 'PATCH', data: body })
}

export async function listSemanticRelations(params: { datasourceId: number; schema?: string }) {
  return request('/api/admin/semantic/relations', { method: 'GET', params: { ...params } })
}

export async function updateSemanticRelation(id: number, verified: boolean) {
  return request(`/api/admin/semantic/relations/${id}`, { method: 'PATCH', data: { verified } })
}

export async function crawlSemanticDatasource(body: { datasource: string; schema?: string }) {
  return request('/api/admin/semantic/crawl', { method: 'POST', data: body })
}
