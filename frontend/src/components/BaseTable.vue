<template>
  <div
    ref="wrapRef"
    class="base-table-wrap"
    :style="bodyHeight ? { '--base-table-body-y': `${bodyHeight}px` } : {}"
  >
    <a-table
      v-bind="$attrs"
      class="base-table"
      :row-key="rowKey"
      :columns="localColumns"
      :data-source="displayRows"
      :loading="loading"
      :pagination="finalPagination"
      :scroll="finalScroll"
      :locale="finalLocale"
      @resize-column="handleResizeColumn"
      @change="handleChange"
    >
      <template #bodyCell="slotProps">
        <slot name="bodyCell" v-bind="slotProps" />
      </template>
    </a-table>
  </div>
</template>

<script lang="ts" setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, useAttrs, watch } from 'vue'
import { useTablePagination } from '@/composables/useTablePagination'

// 统一表格：表头左对齐、表体内部滚动、可拖拽列宽、统一字号/行高、默认分页
defineOptions({ inheritAttrs: false })

const props = withDefaults(
  defineProps<{
    columns: any[]
    dataSource?: any[]
    rowKey?: string
    loading?: boolean
    /** 不传=前端分页；传对象=服务端分页；传 false=不分页 */
    pagination?: any
    scroll?: any
    pageSize?: number
    /** 默认撑满当前屏剩余高度；同屏多表时可用 bodyHeight 固定高度 */
    fillHeight?: boolean
    bodyHeight?: number
    /** 为表格下方卡片预留空间 */
    reserveBottom?: number
  }>(),
  {
    dataSource: () => [],
    rowKey: 'id',
    loading: false,
    pageSize: 10,
    fillHeight: true,
    reserveBottom: 0,
  },
)

const emit = defineEmits<{ (e: 'change', page: any): void }>()

const attrs = useAttrs()
// 默认中文空态，允许调用方用 locale 覆盖
const finalLocale = computed(() => ({
  emptyText: '暂无数据',
  ...((attrs.locale as Record<string, any>) || {}),
}))

const DEFAULT_COLUMN_WIDTH = 160

// 列拷贝到本地响应式数组：拖拽只改本地宽度，不直接改父组件入参
const localColumns = ref<any[]>([])
watch(
  () => props.columns,
  (columns) => {
    localColumns.value = (columns || []).map((column) => ({
      ...column,
      width: typeof column.width === 'number' ? column.width : DEFAULT_COLUMN_WIDTH,
      resizable: column.resizable !== false,
    }))
  },
  { immediate: true, deep: true },
)

const wrapRef = ref<HTMLElement>()
const bodyHeight = ref(0)
let resizeObserver: ResizeObserver | undefined

// 表体占满当前屏剩余空间：超出在表体内滚动，不足时保留下方空白
const updateBodyHeight = () => {
  if (!props.fillHeight) {
    bodyHeight.value = props.bodyHeight || 0
    return
  }
  const element = wrapRef.value
  if (!element || !element.offsetParent) {
    bodyHeight.value = props.bodyHeight || 240
    return
  }
  const top = element.getBoundingClientRect().top
  // 只预留表头与分页器自身高度；页面底部间距由 .page-shell 内边距提供
  const headerHeight = 41
  const paginationHeight = props.pagination === false ? 0 : 60
  bodyHeight.value = Math.max(
    160,
    Math.floor(window.innerHeight - top - headerHeight - paginationHeight - props.reserveBottom),
  )
}

const scheduleHeightUpdate = () => {
  nextTick(updateBodyHeight)
}

onMounted(() => {
  scheduleHeightUpdate()
  window.addEventListener('resize', scheduleHeightUpdate)
  if (wrapRef.value) {
    resizeObserver = new ResizeObserver(scheduleHeightUpdate)
    resizeObserver.observe(wrapRef.value)
    if (wrapRef.value.parentElement) resizeObserver.observe(wrapRef.value.parentElement)
  }
})

watch(
  () => [props.fillHeight, props.bodyHeight, props.reserveBottom, props.dataSource.length],
  scheduleHeightUpdate,
)

onBeforeUnmount(() => {
  window.removeEventListener('resize', scheduleHeightUpdate)
  resizeObserver?.disconnect()
})

// 未指定横向滚动时按列宽求和，纵向高度由表体测量结果决定
const finalScroll = computed(() => {
  const scroll = props.scroll
    ? { ...props.scroll }
    : { x: localColumns.value.reduce((sum, column) => sum + (Number(column.width) || 0), 0) }
  if (bodyHeight.value) scroll.y = bodyHeight.value
  return scroll
})

const isServerPaged = computed(() => typeof props.pagination === 'object' && !!props.pagination)
const isPlain = computed(() => props.pagination === false)

const source = computed<any[]>(() => props.dataSource || [])
const {
  rows: pagedRows,
  pagination: clientPagination,
  onChange: onClientPageChange,
} = useTablePagination(source, props.pageSize)

const displayRows = computed(() =>
  isServerPaged.value || isPlain.value ? source.value : pagedRows.value,
)

const finalPagination = computed(() => {
  if (isPlain.value) return false
  if (isServerPaged.value) return props.pagination
  return clientPagination.value
})

// 拖拽表头分割线改列宽
const handleResizeColumn = (width: number, column: any) => {
  column.width = width
}

const handleChange = (page: any) => {
  if (!isServerPaged.value && !isPlain.value) onClientPageChange(page)
  emit('change', page)
}
</script>

<style scoped>
.base-table-wrap {
  min-width: 0;
}

/* 表体固定可视高度：数据超出内部滚动，数据不足保留空白 */
.base-table :deep(.ant-table-body) {
  min-height: var(--base-table-body-y, 0);
  scrollbar-gutter: stable;
}

.base-table :deep(.ant-table-cell) {
  border-inline-end: 0 !important;
}

.base-table :deep(.ant-table-thead > tr > th::before) {
  display: none !important;
}

/* 表头统一：左对齐、字号/行高一致 */
.base-table :deep(.ant-table-thead > tr > th) {
  text-align: left;
  font-size: 13px;
  font-weight: 600;
  line-height: 20px;
  padding: 10px 12px;
  white-space: nowrap;
}

/* 正文统一字号，行高与表头对齐 */
.base-table :deep(.ant-table-tbody > tr > td) {
  font-size: 13px;
  line-height: 20px;
  padding: 8px 12px;
}
</style>
