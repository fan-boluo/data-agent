import request from '@/request'

// ═══════════════════════════════════════════ 题集管理
export async function listEvalDatasets(options?: { [key: string]: any }) {
  return request('/api/admin/eval/datasets', { method: 'GET', ...(options || {}) })
}

export async function createEvalDataset(data: { name: string; description?: string }) {
  return request('/api/admin/eval/datasets', { method: 'POST', data })
}

export async function updateEvalDataset(id: number, data: { name: string; description?: string }) {
  return request(`/api/admin/eval/datasets/${id}`, { method: 'PATCH', data })
}

export async function deleteEvalDataset(id: number) {
  return request(`/api/admin/eval/datasets/${id}`, { method: 'DELETE' })
}

// ═══════════════════════════════════════════ 题集版本
export async function listEvalVersions(datasetId: number) {
  return request(`/api/admin/eval/datasets/${datasetId}/versions`, { method: 'GET' })
}

export async function publishEvalVersion(datasetId: number, data: { remark?: string; source?: string }) {
  return request(`/api/admin/eval/datasets/${datasetId}/versions`, { method: 'POST', data })
}

export async function getEvalVersion(versionId: number) {
  return request(`/api/admin/eval/versions/${versionId}`, { method: 'GET' })
}

export async function diffEvalVersion(versionId: number, against?: number) {
  return request(`/api/admin/eval/versions/${versionId}/diff`, {
    method: 'GET',
    params: against ? { against } : {},
  })
}

// ═══════════════════════════════════════════ 题目管理
export async function listEvalCases(
  datasetId: number,
  params?: {
    status?: string
    answerType?: string
    difficulty?: string
    keyword?: string
    page?: number
    pageSize?: number
  }
) {
  return request(`/api/admin/eval/datasets/${datasetId}/cases`, {
    method: 'GET',
    params: params || {},
  })
}

export async function getEvalCase(caseId: number) {
  return request(`/api/admin/eval/cases/${caseId}`, { method: 'GET' })
}

export async function updateEvalCase(caseId: number, data: Record<string, any>) {
  return request(`/api/admin/eval/cases/${caseId}`, { method: 'PATCH', data })
}

export async function deleteEvalCase(caseId: number) {
  return request(`/api/admin/eval/cases/${caseId}`, { method: 'DELETE' })
}

export async function importEvalCases(datasetId: number, file: File, status = '') {
  const form = new FormData()
  form.append('file', file)
  if (status) form.append('status', status)
  return request(`/api/admin/eval/datasets/${datasetId}/cases/import`, {
    method: 'POST',
    data: form,
  })
}

export async function verifyEvalCase(caseId: number) {
  return request(`/api/admin/eval/cases/${caseId}/verify`, { method: 'POST' })
}

// ═══════════════════════════════════════════ 评测任务
export async function createEvalRun(data: {
  datasetId?: number
  datasetName?: string
  datasetVersionId?: number | null
  name?: string
  baselineRunId?: number | null
  limit?: number
}) {
  return request('/api/admin/eval/runs', { method: 'POST', data })
}

export async function listEvalRuns(
  params?: { datasetId?: number; status?: string; limit?: number },
  options?: { [key: string]: any }
) {
  return request('/api/admin/eval/runs', {
    method: 'GET',
    params: { ...(params || {}) },
    ...(options || {}),
  })
}

export async function getEvalRunDetail(runId: number) {
  return request(`/api/admin/eval/runs/${runId}`, { method: 'GET' })
}

export async function cancelEvalRun(runId: number) {
  return request(`/api/admin/eval/runs/${runId}/cancel`, { method: 'POST' })
}

export async function getEvalRunItem(runId: number, caseId: number) {
  return request(`/api/admin/eval/runs/${runId}/items/${caseId}`, { method: 'GET' })
}

// 报告是文件流（Markdown），调用方按 blob 处理
export async function downloadEvalReport(runId: number) {
  return request(`/api/admin/eval/runs/${runId}/report/download`, {
    method: 'GET',
    responseType: 'blob',
  })
}

// ═══════════════════════════════════════════ 对比 / 人工复核
export async function compareEvalRuns(runId: number, target?: number) {
  return request(`/api/admin/eval/runs/${runId}/compare`, {
    method: 'GET',
    params: target ? { target } : {},
  })
}

export async function listPendingReviews(runId: number) {
  return request(`/api/admin/eval/runs/${runId}/review/pending`, { method: 'GET' })
}

export async function submitEvalReview(
  runId: number,
  caseId: number,
  data: {
    analysisScore?: number | null
    answerScore?: number | null
    comment?: string
    misjudge?: string
  }
) {
  return request(`/api/admin/eval/runs/${runId}/items/${caseId}/review`, {
    method: 'POST',
    data,
  })
}
