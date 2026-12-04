export interface MonitorPageData<T> {
  records: T[]
  pageNumber: number
  pageSize: number
  totalPage: number
  totalRow: number
  optimizeCountQuery?: boolean
}

export interface MonitorSessionSummary {
  sessionId: string
  appId: string
  userId: string
  status: string
  totalTurns: number
  totalToolCalls: number
  totalErrors: number
  avgLlmLatencyMs: number
  startedAt?: string
  durationMs: number
}

export interface MonitorTurnSummary {
  traceId: string
  turnId: string
  turnNumber: number
  status: string
  llmLatencyMs: number
  firstTokenMs: number
  errorCount: number
  userInput?: string
  startedAt?: string
  durationMs: number
}

export interface SessionPoolStats {
  totalSessions: number
  runningSessions: number
  idleSessions: number
  pendingRequests: number
  maxSessions: number
}

export interface MergedSessionRow {
  sessionId: string
  appId: string
  userId: string
  status: string
  inPool: boolean
  totalTurns: number
  lastActivityAt?: string
  idleSeconds: number
  pendingRequests: number
}

export interface MonitorSpanNode {
  spanId: string
  parentSpanId: string
  opType: string
  name: string
  seq: number
  status: string
  error?: string | null
  durationMs: number
  offsetMs: number
}

export interface MonitorTurnSpanTree {
  totalDurationMs: number
  spanCount: number
  spans: MonitorSpanNode[]
}

export interface MonitorToolDailyStat {
  toolName: string
  date: string
  total: number
  success: number
  failure: number
}

export interface MonitorToolDailyStats {
  dates: string[]
  records: MonitorToolDailyStat[]
}

export interface MonitorLlmDailyStat {
  modelName: string
  date: string
  total: number
  success: number
  failure: number
}

export interface MonitorLlmDailyStats {
  dates: string[]
  records: MonitorLlmDailyStat[]
}
