import { computed, ref, type Ref } from 'vue'
import { message } from 'ant-design-vue'
import request from '@/request'
import { API_BASE_URL } from '@/config/env'
import { getAuthHeaders } from './chatHelpers'

export interface PendingApproval {
  approvalId: string
  toolName: string
  level: string
  reasons: string[]
  title: string
  sql: string
  timeoutSeconds: number
}

/** HITL 交互卡（AskRequired）：agent 反问用户，点选选项或自由填写 */
export interface PendingAskOption {
  value: string
  label: string
  desc?: string
}

export interface PendingAsk {
  askId: string
  title: string
  question: string
  options: PendingAskOption[]
  allowInput: boolean
  timeoutSeconds: number
}

/**
 * HITL 审批弹窗状态（高风险工具执行前挂起，等待人工确认）。
 * 并行工具调用会同时产生多条审批：用队列保存，队首为当前展示项，逐条处理，
 * 避免单值覆盖导致看不见的审批最终超时自动拒绝。提交走 POST /api/chat/ask
 * （HITL 回传统一通道：askId=挂起事件的 approval_id，value='approve'/'reject'）。
 */
export function useApproval(appId: Ref<string | undefined>) {
  const pendingQueue = ref<PendingApproval[]>([])
  // 队首即当前展示的审批条
  const pendingApproval = computed<PendingApproval | null>(() => pendingQueue.value[0] ?? null)
  // 待审批总数（>1 时面板提示逐条处理）
  const pendingCount = computed(() => pendingQueue.value.length)
  const approvalSubmitting = ref(false)

  // SSE ApprovalRequired 事件 → 入队（同一 approval_id 重放不重复入队）
  const showApproval = (eventData: any) => {
    const item: PendingApproval = {
      approvalId: String(eventData?.approval_id || ''),
      toolName: String(eventData?.tool_name || '工具调用'),
      level: String(eventData?.level || 'high'),
      reasons: Array.isArray(eventData?.reasons) ? eventData.reasons : [],
      title: String(eventData?.title || ''),
      sql: String(eventData?.sql || ''),
      timeoutSeconds: Number(eventData?.timeout_seconds || 1800),
    }
    if (!pendingQueue.value.some(p => p.approvalId === item.approvalId)) {
      pendingQueue.value.push(item)
    }
  }

  const clearApproval = () => { pendingQueue.value = [] }

  // ── HITL 交互卡（AskRequired）：与审批同一回传通道，但用户侧是点选/填写而非允许/拒绝 ──
  const askQueue = ref<PendingAsk[]>([])
  const pendingAsk = computed<PendingAsk | null>(() => askQueue.value[0] ?? null)
  const pendingAskCount = computed(() => askQueue.value.length)
  const askSubmitting = ref(false)

  // SSE AskRequired 事件 → 入队（同一 ask_id 重放不重复入队）
  const showAsk = (eventData: any) => {
    const item: PendingAsk = {
      askId: String(eventData?.ask_id || eventData?.askId || ''),
      title: String(eventData?.title || ''),
      question: String(eventData?.question || ''),
      options: Array.isArray(eventData?.options)
        ? eventData.options.map((o: any) => ({ value: String(o?.value ?? o?.label ?? ''), label: String(o?.label ?? o?.value ?? ''), desc: o?.desc ? String(o.desc) : undefined }))
        : [],
      allowInput: eventData?.allow_input !== false && eventData?.allowInput !== false,
      timeoutSeconds: Number(eventData?.timeout_seconds || eventData?.timeoutSeconds || 120),
    }
    if (!item.askId) return
    if (!askQueue.value.some(p => p.askId === item.askId)) {
      askQueue.value.push(item)
    }
  }

  const clearAsk = () => { askQueue.value = [] }

  // 提交审批结果：允许/拒绝后后端 future 解除挂起，同一条 SSE 流继续输出；队首出队后自动展示下一条
  const resolveApproval = async (approved: boolean) => {
    const item = pendingApproval.value
    if (!item || approvalSubmitting.value) return
    approvalSubmitting.value = true
    try {
      const baseURL = request.defaults.baseURL || API_BASE_URL
      const res = await fetch(`${baseURL}/api/chat/ask`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...getAuthHeaders() },
        body: JSON.stringify({
          appId: String(appId.value),
          askId: item.approvalId,
          value: approved ? 'approve' : 'reject',
          reason: approved ? '用户允许执行' : '用户拒绝执行',
        }),
      })
      if (!res.ok) throw new Error(`HTTP ${res.status}`)
      message.success(approved ? '已允许执行' : '已拒绝执行')
      pendingQueue.value.shift()
    } catch (error: any) {
      message.error('审批提交失败：' + (error.message || '未知错误'))
    } finally {
      approvalSubmitting.value = false
    }
  }

  // 回复交互卡：value=点选项 value 或自由填写文本；后端 future 解除挂起，同一条 SSE 流继续输出
  const resolveAsk = async (value: string) => {
    const item = pendingAsk.value
    if (!item || !value.trim() || askSubmitting.value) return
    askSubmitting.value = true
    try {
      const baseURL = request.defaults.baseURL || API_BASE_URL
      const res = await fetch(`${baseURL}/api/chat/ask`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...getAuthHeaders() },
        body: JSON.stringify({
          appId: String(appId.value),
          askId: item.askId,
          value: value.trim(),
        }),
      })
      if (!res.ok) throw new Error(`HTTP ${res.status}`)
      askQueue.value.shift()
    } catch (error: any) {
      message.error('回复提交失败：' + (error.message || '未知错误'))
    } finally {
      askSubmitting.value = false
    }
  }

  return { pendingApproval, pendingCount, approvalSubmitting, showApproval, clearApproval, resolveApproval, pendingAsk, pendingAskCount, askSubmitting, showAsk, clearAsk, resolveAsk }
}
