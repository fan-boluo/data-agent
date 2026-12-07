import request from '@/request'

// ═══════════════════════════════════════════════════════════
// 类型：与后端 /api/admin/semantic/* 响应字段一致（snake_case）
// ═══════════════════════════════════════════════════════════

export interface SemanticReadiness {
  level: string
  label: string
  gaps: string[]
}

export interface SemanticDatasource {
  id: number
  name: string
  dialect: string
  description: string
  enabled: boolean
  table_total: number
  table_verified: number
  column_annotated: number
  dimension_columns: number
  time_columns: number
  metric_total: number
  metric_verified: number
  metric_missing_time: number
  relation_total: number
  relation_verified: number
  /** 最近采集时间（后端按表卡 updated_at 近似） */
  last_crawl_at?: string | null
  readiness: SemanticReadiness
}

export interface SemanticTable {
  id: number
  schema_name: string
  name: string
  comment: string
  business_desc: string
  row_estimate: number
  primary_key: string[]
  status: string
  column_total: number
  column_annotated: number
}

export interface SemanticColumn {
  id: number
  name: string
  ordinal: number
  data_type: string
  nullable: boolean
  comment: string
  business_desc: string
  synonyms: string[]
  role: string
  default_agg: string | null
  value_domain: unknown
  is_pii: boolean
  table_name?: string
  schema_name?: string
}

export interface SemanticMetric {
  id: number
  name: string
  synonyms: string[]
  definition: string
  expression: string
  default_filters: string
  default_time_field: string
  grain: string
  dimensions: string[]
  owner: string
  version: number
  status: string
  /** 指标归属的 schema（选择模式筛选） */
  schema_name: string
}

export interface SemanticRelation {
  id: number
  rel_type: string
  confidence: number
  verified: boolean
  from_schema: string
  from_table: string
  from_columns: string[]
  to_schema: string
  to_table: string
  to_columns: string[]
}

// ═══════════════════════════════════════════════════════════
// 接口
// ═══════════════════════════════════════════════════════════

export async function listSemanticDatasources(options?: { [key: string]: any }) {
  return request('/api/admin/semantic/datasources', { method: 'GET', ...(options || {}) })
}

export interface SemanticSchema {
  id: number
  name: string
  table_total: number
}

export async function listSemanticTables(
  params: { datasourceId: number; keyword?: string; schema?: string; status?: string },
  options?: { [key: string]: any },
) {
  return request('/api/admin/semantic/tables', {
    method: 'GET',
    params: { ...params },
    ...(options || {}),
  })
}

export async function listSemanticSchemas(params: { datasourceId: number }) {
  return request('/api/admin/semantic/schemas', { method: 'GET', params: { ...params } })
}

export async function listSemanticTableColumns(tableId: number, options?: { [key: string]: any }) {
  return request(`/api/admin/semantic/tables/${tableId}/columns`, {
    method: 'GET',
    ...(options || {}),
  })
}

export async function listSemanticColumns(params: { datasourceId: number }) {
  return request('/api/admin/semantic/columns', { method: 'GET', params: { ...params } })
}

export async function updateSemanticTable(id: number, body: Record<string, unknown>) {
  return request(`/api/admin/semantic/tables/${id}`, { method: 'PATCH', data: body })
}

export async function updateSemanticColumn(id: number, body: Record<string, unknown>) {
  return request(`/api/admin/semantic/columns/${id}`, { method: 'PATCH', data: body })
}

export async function listSemanticMetrics(params: { datasourceId: number; schema?: string }) {
  return request('/api/admin/semantic/metrics', { method: 'GET', params: { ...params } })
}

export async function createSemanticMetric(body: Record<string, unknown>) {
  return request('/api/admin/semantic/metrics', { method: 'POST', data: body })
}

export async function updateSemanticMetric(id: number, body: Record<string, unknown>) {
  return request(`/api/admin/semantic/metrics/${id}`, { method: 'PATCH', data: body })
}

export async function listSemanticRelations(params: { datasourceId: number; schema?: string }) {
  return request('/api/admin/semantic/relations', { method: 'GET', params: { ...params } })
}

export async function updateSemanticRelation(id: number, verified: boolean) {
  return request(`/api/admin/semantic/relations/${id}`, { method: 'PATCH', data: { verified } })
}

export async function crawlSemanticDatasource(
  body: { datasourceId: number; embed?: boolean; schema?: string },
  options?: { [key: string]: any },
) {
  return request('/api/admin/semantic/crawl', { method: 'POST', data: body, ...(options || {}) })
}
