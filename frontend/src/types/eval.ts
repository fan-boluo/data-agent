// 评测接口返回的是数据库原始列（snake_case）；少数服务端组装字段显式驼峰（对比接口）

export interface EvalDataset {
  id: number
  name: string
  description?: string
  created_at?: string
  case_total: number
  case_verified: number
}

export interface EvalDatasetVersion {
  id: number
  dataset_id: number
  version_no: number
  case_count: number
  source: string
  remark: string
  created_at?: string
}

export interface EvalVersionDiffSummary {
  added: number
  removed: number
  changed: number
  unchanged: number
}

export interface EvalVersionDiff {
  base: Record<string, any>
  target: Record<string, any>
  added: Array<{ caseCode: string; question: string; status: string }>
  removed: Array<{ caseCode: string; question: string; status: string }>
  changed: Array<{ caseCode: string; question: string; fields: Record<string, any> }>
  summary: EvalVersionDiffSummary
}

export interface EvalCaseItem {
  id: number
  dataset_id: number
  case_code: string
  question: string
  answer_type: string
  db_name: string
  difficulty: string
  domain: string
  biz_intention: string
  category?: string[] | null
  knowledge_id?: string[] | null
  business_tags?: string[] | null
  tables_used?: string[] | null
  split: string
  status: string
  sql_query: string
  sql_compare?: Record<string, any> | null
  efficiency: boolean
  text_config?: Record<string, any> | null
  created_at?: string
  updated_at?: string
}

export interface EvalCaseDetail extends EvalCaseItem {
  expected_result?: Record<string, any> | null
}

export interface EvalCasePage {
  total: number
  items: EvalCaseItem[]
}

export interface EvalImportResult {
  ok: boolean
  dataset_id?: number | null
  inserted: number
  updated: number
  total: number
  warnings: string[]
  errors: string[]
}

export interface EvalVerifyResult {
  ok: boolean
  status: string
  warnings: string[]
  errors: string[]
}

export interface EvalRunMetrics {
  ex?: number | null
  valid_sql?: number | null
  tool_success_rate?: number | null
  tool_calls?: number
  tool_failures?: number
  avg_steps?: number | null
  avg_duration_ms?: number | null
  context_usage_avg?: number | null
  context_compress_ratio?: number | null
  table_recall_avg?: number | null
  recall_full_count?: number
  efficiency_collected?: number
  cost_ratio_avg?: number | null
  cost_high_count?: number
  case_scored?: number
  error_types?: Record<string, number>
  human_analysis_avg?: number | null
  human_answer_avg?: number | null
  human_reviewed?: number
  misjudge_count?: number
}

export interface EvalRun {
  id: number
  dataset_id: number
  dataset_version_id?: number | null
  name: string
  status: string
  cancel_requested?: boolean
  source: string
  baseline_run_id?: number | null
  limit_count: number
  case_total: number
  case_done: number
  case_failed: number
  metrics?: EvalRunMetrics
  report_md?: string | null
  error?: string | null
  started_at?: string
  ended_at?: string
  created_at?: string
  updated_at?: string
}

export interface EvalRunItem {
  id: number
  run_id: number
  case_id: number
  trace_id?: string | null
  status: string
  ex?: number | null
  ves?: number | null
  valid_sql?: number | null
  category: string
  error_type: string
  detail?: string | null
  steps?: number | null
  tool_calls?: number | null
  tool_failures?: number | null
  context_usage?: number | null
  duration_ms?: number | null
  efficiency?: Record<string, any> | null
  table_recall?: Record<string, any> | null
  error?: string | null
  case_code: string
  question: string
  difficulty: string
  case_category?: string[] | null
  answer_type: string
  db_name: string
}

export interface EvalRunDetail {
  run: EvalRun
  items: EvalRunItem[]
}

export interface EvalSpan {
  span_id: string
  parent_span_id?: string | null
  op_type: string
  name: string
  agent: string
  seq: number
  status: string
  error?: string | null
  duration_ms?: number | null
  started_at?: string | null
  input?: any
  output?: any
  attributes?: any
}

export interface EvalToolSemantic {
  tool_call_id: string
  trace_id: string
  tool_name: string
  success: boolean
  tool_args: Record<string, any>
  tool_result: Record<string, any>
  created_at?: string
  span_id?: string | null
}

export interface EvalReviewScore {
  trace_id: string
  case_id?: number | null
  name: string
  value?: number | null
  comment: string
  created_at?: string
}

export interface EvalRunItemDetail extends EvalRunItem {
  sql_query: string
  sql_compare?: Record<string, any> | null
  tables_used?: string[] | null
  expected_result?: Record<string, any> | null
  text_config?: Record<string, any> | null
  spans: EvalSpan[]
  semantics: EvalToolSemantic[]
  reviews: EvalReviewScore[]
}

export interface EvalPendingReview {
  case_id: number
  trace_id?: string | null
  error_type: string
  case_code: string
  question: string
}

// 对比接口服务端组装为驼峰协议
export interface EvalCompareMetric {
  current?: number | null
  compare?: number | null
}

export interface EvalComparePair {
  caseId: number
  question: string
  compareEx?: number | null
  currentEx?: number | null
  compareErrorType: string
  currentErrorType: string
  compareSubmission: string
  currentSubmission: string
}

export interface EvalCompare {
  runId: number
  runName: string
  compareRunId: number
  compareRunName: string
  compareSource: string
  datasetVersionId?: number | null
  compareDatasetVersionId?: number | null
  metrics: Record<string, EvalCompareMetric>
  fixed: EvalComparePair[]
  broken: EvalComparePair[]
  unchanged: Array<{ caseId: number; question: string; ex?: number | null }>
  summary: { fixed: number; broken: number; unchanged: number }
}
