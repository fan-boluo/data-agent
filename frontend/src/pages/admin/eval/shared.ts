import dayjs from 'dayjs'

// run 状态 → 中文标签 / 颜色
export const runStatusLabel = (status?: string) =>
  ({
    pending: '等待中',
    queued: '排队中',
    running: '运行中',
    completed: '已完成',
    failed: '失败',
    cancelled: '已取消',
  } as Record<string, string>)[status || ''] ||
  status ||
  '-'

export const runStatusColor = (status?: string) =>
  ({
    pending: 'default',
    queued: 'orange',
    running: 'blue',
    completed: 'green',
    failed: 'red',
    cancelled: 'orange',
  } as Record<string, string>)[status || ''] || 'default'

// 逐题状态 → 中文标签 / 颜色
export const itemStatusLabel = (status?: string) =>
  ({
    pending: '等待中',
    running: '运行中',
    done: '已完成',
    failed: '失败',
  } as Record<string, string>)[status || ''] ||
  status ||
  '-'

export const itemStatusColor = (status?: string) =>
  ({
    pending: 'default',
    running: 'blue',
    done: 'green',
    failed: 'red',
  } as Record<string, string>)[status || ''] || 'default'

// error_type 10 类（docs/标准题集设计.md §4.6）
export const errorTypeLabel = (type?: string) =>
  ({
    response_type_error: '响应类型错误',
    syntax_error: '语法错误',
    execution_error: '执行错误',
    wrong_columns: '列错误',
    timeout: '超时',
    wrong_tables: '用错表',
    wrong_join: 'JOIN 错误',
    wrong_filter: '过滤错误',
    wrong_aggregation: '聚合错误',
    business_misunderstood: '业务理解错误',
    run_error: '运行失败',
  } as Record<string, string>)[type || ''] ||
  type ||
  '-'

export const errorTypeColor = (type?: string) =>
  ({
    response_type_error: 'purple',
    syntax_error: 'red',
    execution_error: 'red',
    wrong_columns: 'volcano',
    timeout: 'magenta',
    wrong_tables: 'gold',
    wrong_join: 'orange',
    wrong_filter: 'geekblue',
    wrong_aggregation: 'cyan',
    business_misunderstood: 'purple',
    run_error: 'red',
  } as Record<string, string>)[type || ''] || 'default'

export const difficultyLabel = (difficulty?: string) =>
  ({ easy: '简单', medium: '中等', hard: '困难' } as Record<string, string>)[difficulty || ''] ||
  difficulty ||
  '-'

export const difficultyColor = (difficulty?: string) =>
  ({ easy: 'green', medium: 'blue', hard: 'red' } as Record<string, string>)[difficulty || ''] ||
  'default'

export const caseStatusLabel = (status?: string) =>
  ({ draft: '草稿', verified: '已校验' } as Record<string, string>)[status || ''] || status || '-'

export const caseStatusColor = (status?: string) =>
  ({ draft: 'orange', verified: 'green' } as Record<string, string>)[status || ''] || 'default'

export const formatPercent = (value?: number | null) =>
  value == null ? '-' : `${(Number(value) * 100).toFixed(1)}%`

// 后端耗时为毫秒，页面统一按秒展示
export const formatDuration = (value?: number | null) =>
  value == null ? '-' : `${(Number(value) / 1000).toFixed(2)}s`

export const formatCostRatio = (value?: number | null) =>
  value == null ? '-' : Number(value).toFixed(2)

export const formatDateTime = (value?: string) =>
  value ? dayjs(value).format('YYYY-MM-DD HH:mm:ss') : '-'

export const formatJson = (value: any) => {
  if (value == null || value === '') return '-'
  try {
    return typeof value === 'string' ? value : JSON.stringify(value, null, 2)
  } catch {
    return String(value)
  }
}

// 统一取后端业务错误信息：业务异常走 HTTP 200 + code/message，校验错误走 HTTP 4xx/5xx
export const errorMessage = (error: any, fallback: string) =>
  error?.response?.data?.message || error?.message || fallback
