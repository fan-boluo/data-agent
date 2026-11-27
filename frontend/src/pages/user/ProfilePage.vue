<template>
  <div id="profilePage" class="profile-panel">
    <!-- 账号身份 -->
    <div class="profile-identity">
      <a-avatar :size="52" class="identity-avatar">
        {{ loginUser.userName?.charAt(0) || 'U' }}
      </a-avatar>
      <div class="identity-text">
        <div class="identity-name">
          {{ loginUser.userName || '未命名用户' }}
          <span class="role-tag" :class="{ 'role-tag--admin': loginUser.userRole === 'admin' }">
            {{ loginUser.userRole === 'admin' ? '管理员' : '普通用户' }}
          </span>
        </div>
        <div class="identity-account">账号：{{ loginUser.userAccount || '-' }}</div>
      </div>
    </div>

    <a-row :gutter="12" class="stat-row">
      <!-- 配额 -->
      <a-col :span="8">
        <div class="stat-card stat-card--blue">
          <div class="stat-head">
            <ThunderboltOutlined />
            <span>Token 配额</span>
          </div>
          <div class="stat-value">
            {{ quotaInfo.tokenQuota === -1 ? '无限制' : quotaInfo.tokenQuota || 0 }}
          </div>
          <a-progress
            v-if="quotaInfo.tokenQuota !== -1"
            :percent="usagePercent"
            :status="usagePercent > 90 ? 'exception' : 'normal'"
            :show-info="false"
            size="small"
            class="stat-progress"
          />
          <div class="stat-foot">已使用 {{ quotaInfo.usedTokens || 0 }} Tokens</div>
        </div>
      </a-col>

      <!-- Token 消耗 -->
      <a-col :span="8">
        <div class="stat-card stat-card--teal">
          <div class="stat-head">
            <LineChartOutlined />
            <span>Token 消耗</span>
          </div>
          <div class="stat-value">{{ summaryStats.totalTokens || 0 }}</div>
          <div class="stat-foot">
            请求 {{ summaryStats.totalRequests || 0 }} 次 · 成功
            {{ summaryStats.successRequests || 0 }} 次
          </div>
        </div>
      </a-col>

      <!-- 费用 -->
      <a-col :span="8">
        <div class="stat-card stat-card--sand">
          <div class="stat-head">
            <PayCircleOutlined />
            <span>费用统计</span>
          </div>
          <div class="stat-value">
            <small>¥</small>
            {{ (summaryStats.totalCost || 0).toFixed(2) }}
          </div>
          <div class="stat-foot">今日消费 ¥{{ (summaryStats.todayCost || 0).toFixed(2) }}</div>
        </div>
      </a-col>
    </a-row>

    <!-- 每日消耗趋势 -->
    <a-card class="chart-card" title="每日消耗趋势（最近 7 天）" :loading="chartLoading">
      <div ref="chartRef" class="chart-box"></div>
    </a-card>
  </div>
</template>

<script lang="ts" setup>
import { onMounted, onUnmounted, ref, computed, nextTick } from 'vue'
import { getMySummaryStats, getMyDailyStats } from '@/api/statsController'
import { message } from 'ant-design-vue'
import * as echarts from 'echarts'
import dayjs from 'dayjs'
import { LineChartOutlined, PayCircleOutlined, ThunderboltOutlined } from '@ant-design/icons-vue'
import { useLoginUserStore } from '@/stores/loginUser'

const loginUserStore = useLoginUserStore()
const loginUser = computed(() => loginUserStore.loginUser)

const chartLoading = ref(false)

const quotaInfo = ref<any>({})
const summaryStats = ref<API.UserSummaryStatsVO>({})
const dailyStats = ref<any[]>([])
const chartRef = ref()
let chartInstance: echarts.ECharts | null = null

// 计算配额使用百分比
const usagePercent = computed(() => {
  if (
    !quotaInfo.value.tokenQuota ||
    quotaInfo.value.tokenQuota === -1 ||
    !quotaInfo.value.usedTokens
  ) {
    return 0
  }
  return Math.round((quotaInfo.value.usedTokens / quotaInfo.value.tokenQuota) * 100)
})

// 加载综合统计数据
const loadSummaryStats = async () => {
  try {
    const res = await getMySummaryStats()
    if (res.data.code === 0 && res.data.data) {
      summaryStats.value = res.data.data
      quotaInfo.value = {
        tokenQuota: res.data.data.tokenQuota,
        usedTokens: res.data.data.usedTokens,
        remainingQuota: res.data.data.remainingQuota,
      }
    } else {
      message.error('获取统计数据失败：' + res.data.message)
    }
  } catch (error) {
    message.error('获取统计数据失败')
  }
}

// 加载每日统计数据
const loadDailyStats = async () => {
  chartLoading.value = true
  try {
    const endDate = new Date()
    const startDate = new Date()
    startDate.setDate(startDate.getDate() - 6)

    const res = await getMyDailyStats({
      startDate: startDate.toISOString().split('T')[0],
      endDate: endDate.toISOString().split('T')[0],
    })

    if (res.data.code === 0 && res.data.data) {
      dailyStats.value = res.data.data
      // 等待 loading 状态更新后再渲染图表
      chartLoading.value = false
      await nextTick()
      renderChart()
    } else {
      message.error('获取每日统计失败：' + res.data.message)
      chartLoading.value = false
    }
  } catch (error) {
    message.error('获取每日统计失败')
    chartLoading.value = false
  }
}

// 渲染图表
const renderChart = async () => {
  if (!chartRef.value || dailyStats.value.length === 0) {
    return
  }

  await nextTick()

  // 如果已存在图表实例，先销毁
  if (chartInstance) {
    chartInstance.dispose()
  }

  // 初始化图表
  chartInstance = echarts.init(chartRef.value)
  // 弹窗动画期间容器宽度可能为 0，下一帧修正尺寸
  requestAnimationFrame(() => chartInstance?.resize())

  // 提取并转换数据为数字类型
  const dates = dailyStats.value.map((item) => item.date)
  const tokens = dailyStats.value.map((item) => Number(item.totalTokens) || 0)
  const costs = dailyStats.value.map((item) => Number(item.totalCost) || 0)
  const requests = dailyStats.value.map((item) => Number(item.requestCount) || 0)

  const option = {
    tooltip: {
      trigger: 'axis',
      axisPointer: {
        type: 'cross',
      },
      formatter: (params: any) => {
        let result = `${params[0].axisValue}<br/>`
        params.forEach((param: any) => {
          const value =
            param.seriesName === '费用（元）' ? `¥${param.value.toFixed(2)}` : param.value
          result += `${param.marker}${param.seriesName}: ${value}<br/>`
        })
        return result
      },
    },
    legend: {
      data: ['Token消耗', '费用（元）', '请求次数'],
    },
    grid: {
      left: '3%',
      right: '4%',
      bottom: '3%',
      containLabel: true,
    },
    xAxis: {
      type: 'category',
      boundaryGap: false,
      data: dates,
    },
    yAxis: [
      {
        type: 'value',
        name: 'Tokens / 请求次数',
        position: 'left',
      },
      {
        type: 'value',
        name: '费用（元）',
        position: 'right',
        axisLabel: {
          formatter: '¥{value}',
        },
      },
    ],
    series: [
      {
        name: 'Token消耗',
        type: 'line',
        data: tokens,
        smooth: true,
        itemStyle: {
          color: '#3B82F6',
        },
        lineStyle: {
          color: '#3B82F6',
        },
      },
      {
        name: '费用（元）',
        type: 'line',
        yAxisIndex: 1,
        data: costs,
        smooth: true,
        itemStyle: {
          color: '#D9973F',
        },
        lineStyle: {
          color: '#D9973F',
        },
      },
      {
        name: '请求次数',
        type: 'line',
        data: requests,
        smooth: true,
        itemStyle: {
          color: '#2AA99A',
        },
        lineStyle: {
          color: '#2AA99A',
        },
      },
    ],
  }

  chartInstance.setOption(option)
}

// 响应式调整
const handleResize = () => {
  if (chartInstance) {
    chartInstance.resize()
  }
}

// 组件挂载时添加监听
onMounted(() => {
  loadSummaryStats()
  loadDailyStats()
  window.addEventListener('resize', handleResize)
})

// 组件卸载时清理
onUnmounted(() => {
  window.removeEventListener('resize', handleResize)
  if (chartInstance) {
    chartInstance.dispose()
    chartInstance = null
  }
})
</script>

<style scoped>
/* 个人信息面板：以弹窗形式展示，去掉页面级边距与高度 */
#profilePage {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

/* 身份信息 */
.profile-identity {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 14px 16px;
  background: linear-gradient(135deg, #f6f9ff 0%, #eef4ff 100%);
  border: 1px solid #e2ecfa;
  border-radius: var(--radius-md);
}

.identity-avatar {
  background: linear-gradient(135deg, var(--accent-primary), #6366f1);
  color: #ffffff;
  font-size: 20px;
  font-weight: 600;
}

.identity-name {
  display: flex;
  align-items: center;
  gap: 8px;
  color: #1b2c46;
  font-size: 16px;
  font-weight: 650;
}

.role-tag {
  padding: 1px 8px;
  color: var(--accent-primary);
  background: #ffffff;
  border: 1px solid #d8e7fc;
  border-radius: 999px;
  font-size: 11.5px;
  font-weight: 500;
}

.role-tag--admin {
  color: #d9973f;
  border-color: #f4e5cb;
  background: #fdf7ec;
}

.identity-account {
  margin-top: 4px;
  color: #7c8ca3;
  font-size: 12.5px;
}

/* 指标卡 */
.stat-row {
  row-gap: 12px;
}

.stat-card {
  --stat-accent: var(--accent-primary);
  --stat-soft: #f1f7ff;
  --stat-border: #d8e7fc;
  height: 100%;
  padding: 16px;
  background: linear-gradient(158deg, #ffffff 0%, #ffffff 55%, var(--stat-soft) 100%);
  border: 1px solid var(--stat-border);
  border-radius: var(--radius-lg);
}

.stat-card--teal {
  --stat-accent: var(--success);
  --stat-soft: var(--success-soft);
  --stat-border: var(--success-border);
}

.stat-card--sand {
  --stat-accent: var(--warning);
  --stat-soft: var(--warning-soft);
  --stat-border: var(--warning-border);
}

.stat-head {
  display: flex;
  align-items: center;
  gap: 7px;
  color: var(--stat-accent);
  font-size: 12.5px;
  font-weight: 600;
}

.stat-value {
  margin-top: 10px;
  color: #1b2c46;
  font-size: 26px;
  font-weight: 700;
  line-height: 1.2;
  font-variant-numeric: tabular-nums;
}

.stat-value small {
  margin-right: 2px;
  font-size: 15px;
  font-weight: 600;
}

.stat-progress {
  margin: 6px 0 0;
}

.stat-progress :deep(.ant-progress-bg) {
  background: var(--stat-accent);
}

.stat-foot {
  margin-top: 8px;
  color: #8494aa;
  font-size: 12px;
  line-height: 1.5;
}

/* 趋势图 */
.chart-card {
  border-radius: var(--radius-lg);
}

.chart-box {
  width: 100%;
  height: 300px;
}
</style>
