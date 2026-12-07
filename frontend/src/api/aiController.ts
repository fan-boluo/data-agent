import request from '@/request'

/** 全部可授权数据集候选项（value=db.schema, label=展示名），供项目授权多选使用。 */
export async function listDatasetCandidates(options?: { [key: string]: any }) {
  return request<any>('/api/ai/datasets/candidates', { method: 'GET', ...(options || {}) })
}
