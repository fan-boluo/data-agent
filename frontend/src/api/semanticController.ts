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
  bizName: string
  /** 归属 schema（对应「选择模式」筛选） */
  schemaName: string
  tableName: string
  grain: string
  /** 基础度量有 expression，派生指标为 null 并用 formula */
  expression: SemanticMetricExpression | null
  formula: Record<string, unknown> | null
  synonyms: string[]
  definition: string
  defaultFilters: string
  defaultTimeField: string
  dimensions: string[]
  familyId: string
  discriminator: string
  confusableWith: string[]
  examples: string[]
  sourceType: string
  isAdditive: boolean
  unit: string
  outputFormat: string
  effectiveFrom: string | null
  owner: string
  version: number
  semanticBinding: string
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
  skippedTables: number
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

export interface SemanticColumnBatchItem extends SemanticColumnUpdate {
  id: number
}

export interface SemanticMetricBody {
  name: string
  bizName?: string
  schemaName: string
  tableName?: string
  grain?: string
  expression?: SemanticMetricExpression | null
  formula?: Record<string, unknown> | null
  synonyms: string[]
  definition: string
  defaultFilters: string
  defaultTimeField: string
  dimensions: string[]
  familyId?: string
  discriminator?: string
  confusableWith?: string[]
  examples?: string[]
  sourceType?: string
  isAdditive?: boolean
  unit?: string
  outputFormat?: string
  effectiveFrom?: string | null
  owner?: string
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

export async function batchUpdateSemanticColumns(columns: SemanticColumnBatchItem[]) {
  return request('/api/admin/semantic/columns/batch', { method: 'PATCH', data: { columns } })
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

export async function batchUpdateSemanticRelations(params: {
  datasourceId: number
  verified: boolean
  relationIds?: number[]
}) {
  return request('/api/admin/semantic/relations/batch/verified', { method: 'PATCH', data: { ...params } })
}

export async function crawlSemanticDatasource(body: { datasource: string; schema?: string }) {
  return request('/api/admin/semantic/crawl', { method: 'POST', data: body })
}

// ═══════════════════════════════════════════════════════════
// L0–L2 就绪判定（体检报告，不落库）
// ═══════════════════════════════════════════════════════════

export interface ReadinessCheck {
  name: string
  passed: boolean
  detail: string
}

export interface SchemaReadiness {
  schemaName: string
  level: 'L0' | 'L1' | 'L2'
  checks: ReadinessCheck[]
  gaps: string[]
  tableTotal: number
  tableVerified: number
  columnTotal: number
  columnAnnotated: number
  verifiedMetric: string
  verifiedMetricCount: number
  relationVerified: boolean
}

export interface DatasourceReadiness {
  datasource: string
  level: 'L0' | 'L1' | 'L2'
  schemas: SchemaReadiness[]
}

export async function getSemanticReadiness(datasourceId: number, schema?: string) {
  return request('/api/admin/semantic/readiness', { method: 'GET', params: { datasourceId, schema } })
}

// ═══════════════════════════════════════════════════════════
// 业务角色（semantic.biz_role，对应语义配置页的业务角色配置）
// ═══════════════════════════════════════════════════════════

export interface BizRoleVO {
  id: number
  datasourceId: number
  roleCode: string
  roleName: string
  /** 归属模式；空串表示不限模式（存量兼容） */
  schemaName: string
  description: string
  enabled: boolean
  memberCount: number
  updatedAt: string
}

export interface BizRoleUpsertBody {
  /** 所属业务库 id，来自 listSemanticDatasources */
  datasourceId: number
  roleCode: string
  roleName: string
  /** 归属模式，空串表示不限模式 */
  schemaName?: string
  description?: string
  enabled?: boolean
}

export async function listBizRoles(params: { datasourceId?: number; keyword?: string; schema?: string } = {}) {
  return request('/api/admin/semantic/biz-roles', { method: 'GET', params: { ...params } })
}

export async function upsertBizRole(body: BizRoleUpsertBody) {
  return request('/api/admin/semantic/biz-roles', { method: 'POST', data: body })
}

export async function getBizRoleMembers(bizRoleId: number) {
  return request(`/api/admin/semantic/biz-roles/${bizRoleId}/members`, { method: 'GET' })
}

export async function setBizRoleMembers(bizRoleId: number, body: { userIds: string[] }) {
  return request(`/api/admin/semantic/biz-roles/${bizRoleId}/members`, { method: 'PUT', data: body })
}

export async function deleteBizRole(bizRoleId: number) {
  return request(`/api/admin/semantic/biz-roles/${bizRoleId}`, { method: 'DELETE' })
}

// ═══════════════════════════════════════════════════════════
// 数据范围 / 行列权限策略（semantic.policy_*）
// ═══════════════════════════════════════════════════════════

export interface RoleScopeVO {
  id: number
  subjectType: string
  subjectId: string
  datasourceId: number
  scopeDim: string
  scopeType: string
  scopeValues: string[]
  enabled: boolean
  updatedAt: string
}

export interface RowPolicyVO {
  id: number
  datasourceId: number
  schemaName: string
  tableName: string
  scopeDim: string
  scopeField: string
  scopeType: string
  required: boolean
  enabled: boolean
  updatedAt: string
}

export interface ColumnPolicyVO {
  id: number
  datasourceId: number
  schemaName: string
  tableName: string
  columnName: string
  policyType: string
  maskRule: string
  subjectType: string
  subjectId: string
  enabled: boolean
  updatedAt: string
}

export async function listRoleScopes(params: { subjectType?: string; keyword?: string; datasourceId?: number; schema?: string } = {}) {
  return request('/api/admin/semantic/role-scopes', { method: 'GET', params: { ...params } })
}

export async function upsertRoleScope(body: {
  subjectType: string
  subjectId?: string
  datasourceId?: number
  scopeDim: string
  scopeType: string
  scopeValues: string[]
  enabled?: boolean
}) {
  return request('/api/admin/semantic/role-scopes', { method: 'POST', data: body })
}

export async function deleteRoleScope(params: {
  subjectType: string
  subjectId?: string
  scopeDim: string
}) {
  return request('/api/admin/semantic/role-scopes', { method: 'DELETE', params: { ...params } })
}

export async function listRowPolicies(params: { datasourceId?: number; schema?: string } = {}) {
  return request('/api/admin/semantic/row-policies', { method: 'GET', params: { ...params } })
}

export async function upsertRowPolicy(body: {
  datasourceId: number
  schemaName?: string
  tableName: string
  scopeDim: string
  scopeField: string
  scopeType: string
  required?: boolean
  enabled?: boolean
}) {
  return request('/api/admin/semantic/row-policies', { method: 'POST', data: body })
}

export async function deleteRowPolicy(params: {
  datasourceId: number
  schemaName?: string
  tableName: string
  scopeDim: string
}) {
  return request('/api/admin/semantic/row-policies', { method: 'DELETE', params: { ...params } })
}

export async function listColumnPolicies(params: { datasourceId?: number; schema?: string } = {}) {
  return request('/api/admin/semantic/column-policies', { method: 'GET', params: { ...params } })
}

export async function upsertColumnPolicy(body: {
  datasourceId: number
  schemaName?: string
  tableName: string
  columnName: string
  policyType: string
  maskRule?: string
  subjectType?: string
  subjectId?: string
  enabled?: boolean
}) {
  return request('/api/admin/semantic/column-policies', { method: 'POST', data: body })
}

export async function deleteColumnPolicy(params: {
  datasourceId: number
  schemaName?: string
  tableName: string
  columnName: string
  subjectType?: string
  subjectId?: string
}) {
  return request('/api/admin/semantic/column-policies', { method: 'DELETE', params: { ...params } })
}
