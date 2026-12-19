<template>
  <!-- HITL 交互卡：agent 反问用户（数据集选择/指标澄清等），贴在输入框上方点选或填写 -->
  <div class="ask-panel">
    <div class="ask-head">
      <span class="ask-tag"><QuestionCircleOutlined /> 需要你的选择</span>
      <span v-if="pendingAsk.title" class="ask-title">{{ pendingAsk.title }}</span>
    </div>
    <div class="ask-question">{{ pendingAsk.question }}</div>
    <!-- 选项卡：点选即回传（value → /api/chat/ask） -->
    <div v-if="pendingAsk.options.length" class="ask-options">
      <button
        v-for="opt in pendingAsk.options"
        :key="opt.value"
        class="ask-option"
        :disabled="submitting"
        :title="opt.desc"
        @click="$emit('resolve', opt.value)"
      >
        <span class="ask-option-label">{{ opt.label }}</span>
        <span v-if="opt.desc" class="ask-option-desc">{{ opt.desc }}</span>
      </button>
    </div>
    <!-- 自由输入：无选项或允许自定义时展示 -->
    <div v-if="pendingAsk.allowInput" class="ask-input-row">
      <a-input
        v-model:value="freeText"
        size="small"
        :placeholder="pendingAsk.options.length ? '或输入自定义答案…' : '请输入你的回答…'"
        :disabled="submitting"
        @keydown.enter="submitFree"
      />
      <a-button size="small" type="primary" :loading="submitting" @click="submitFree">发送</a-button>
    </div>
    <div class="ask-foot">
      <span v-if="pendingAskCount > 1" class="ask-tip">共 {{ pendingAskCount }} 条待回复，处理完本条自动展示下一条</span>
      <span class="ask-tip">超时（{{ Math.round(pendingAsk.timeoutSeconds) }} 秒）未回复本次流程将终止</span>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { QuestionCircleOutlined } from '@ant-design/icons-vue'
import type { PendingAsk } from '../composables/useApproval'

// 回复上抛，由页面调用 useApproval.resolveAsk（与审批共用 /api/chat/ask 回传通道）
defineProps<{
  pendingAsk: PendingAsk
  submitting: boolean
  pendingAskCount?: number
}>()

const emit = defineEmits<{
  (e: 'resolve', value: string): void
}>()

const freeText = ref('')
const submitFree = () => {
  if (!freeText.value.trim()) return
  emit('resolve', freeText.value)
  freeText.value = ''
}
</script>

<style scoped>
/* HITL 交互卡：贴在输入框上方，与审批条同层位、区分色（蓝） */
.ask-panel {
  flex-shrink: 0;
  margin: 0 12px 8px;
  padding: 10px 12px;
  background: #f0f7ff;
  border: 1px solid #91caff;
  border-radius: var(--radius-card);
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.06);
}
.ask-head { display: flex; align-items: center; gap: 8px; margin-bottom: 6px; }
.ask-tag { color: #1677ff; font-size: 13px; font-weight: 500; }
.ask-title { font-size: 12px; color: #595959; }
.ask-question { margin-bottom: 8px; font-size: 13px; color: #262626; white-space: pre-wrap; }
.ask-options { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 8px; }
.ask-option {
  display: flex; flex-direction: column; align-items: flex-start; gap: 2px;
  max-width: 100%; padding: 6px 10px; text-align: left; cursor: pointer;
  background: #fff; border: 1px solid #bdd6fb; border-radius: 6px;
  transition: border-color 0.2s, box-shadow 0.2s;
}
.ask-option:hover:not(:disabled) { border-color: #1677ff; box-shadow: 0 1px 4px rgba(22, 119, 255, 0.25); }
.ask-option:disabled { opacity: 0.6; cursor: not-allowed; }
.ask-option-label { font-size: 13px; color: #262626; font-weight: 500; word-break: break-all; }
.ask-option-desc { font-size: 12px; color: #8c8c8c; word-break: break-all; }
.ask-input-row { display: flex; gap: 8px; margin-bottom: 6px; }
.ask-foot { display: flex; justify-content: flex-end; }
.ask-tip { font-size: 12px; color: #8c8c8c; margin-left: 12px; }
</style>
