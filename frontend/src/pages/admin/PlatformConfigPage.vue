<template>
  <div id="platformConfigPage" class="page-shell">
    <a-tabs v-model:activeKey="activeTab">
      <a-tab-pane key="runtime" tab="运行参数">
        <a-empty description="暂未配置运行参数" />
      </a-tab-pane>
      <a-tab-pane key="intercept" tab="操作拦截">
        <a-empty description="暂未配置操作拦截规则" />
      </a-tab-pane>
    </a-tabs>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'

// 当前激活的配置页签：运行参数 / 操作拦截
const activeTab = ref('runtime')
</script>
