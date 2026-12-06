<template>
  <div id="datasetEvalPage" class="page-shell">
    <a-tabs v-model:activeKey="activeTab">
      <a-tab-pane key="datasets" tab="题集管理">
        <DatasetTab />
      </a-tab-pane>
      <a-tab-pane key="versions" tab="版本管理">
        <VersionTab />
      </a-tab-pane>
      <a-tab-pane key="runs" tab="评测任务">
        <RunTab @open-result="openResult" />
      </a-tab-pane>
      <a-tab-pane key="results" tab="结果分析">
        <ResultTab :run-id="resultRunId" />
      </a-tab-pane>
      <a-tab-pane key="review" tab="人工复核">
        <ReviewTab />
      </a-tab-pane>
    </a-tabs>
  </div>
</template>

<script lang="ts" setup>
import { ref } from 'vue'
import DatasetTab from './eval/DatasetTab.vue'
import VersionTab from './eval/VersionTab.vue'
import RunTab from './eval/RunTab.vue'
import ResultTab from './eval/ResultTab.vue'
import ReviewTab from './eval/ReviewTab.vue'

// 子模块页签：题集 / 版本 / 任务 / 结果 / 复核
const activeTab = ref('datasets')
const resultRunId = ref<number | null>(null)

// 任务列表点击「查看结果」→ 切到结果分析并定位该任务
const openResult = (runId: number) => {
  resultRunId.value = runId
  activeTab.value = 'results'
}
</script>

<style scoped>
#datasetEvalPage {
  min-height: 100%;
}
</style>
