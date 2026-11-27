import { computed, ref, type Ref } from 'vue'

/**
 * 前端分页：数据一次全量载入时按页切片。
 * 分页器配置与「项目信息」页保持一致（可切换每页条数 + 总数文案）。
 */
export function useTablePagination<T>(source: Ref<T[]>, defaultPageSize = 10) {
  const current = ref(1)
  const pageSize = ref(defaultPageSize)

  const total = computed(() => source.value.length)
  const maxPage = computed(() => Math.max(1, Math.ceil(total.value / pageSize.value)))

  // 数据变少（切换仓库/搜索过滤）时自动落到最后一页，避免空白页
  const rows = computed(() => {
    const page = Math.min(current.value, maxPage.value)
    const start = (page - 1) * pageSize.value
    return source.value.slice(start, start + pageSize.value)
  })

  const pagination = computed(() => ({
    current: Math.min(current.value, maxPage.value),
    pageSize: pageSize.value,
    total: total.value,
    showSizeChanger: true,
    showTotal: (value: number) => `共 ${value} 条`,
  }))

  const onChange = (page: { current: number; pageSize: number }) => {
    current.value = page.current
    pageSize.value = page.pageSize
  }

  const resetPage = () => {
    current.value = 1
  }

  return { rows, pagination, onChange, resetPage }
}
