<template>
  <div id="userManagePage" class="page-shell page-shell--fixed">
    <a-form layout="inline" class="page-toolbar" :model="searchParams" @finish="doSearch">
      <a-form-item label="账号">
        <a-input v-model:value="searchParams.userAccount" placeholder="输入账号" />
      </a-form-item>
      <a-form-item label="用户名">
        <a-input v-model:value="searchParams.userName" placeholder="输入用户名" />
      </a-form-item>
      <a-form-item>
        <a-button type="primary" html-type="submit">搜索</a-button>
      </a-form-item>
    </a-form>
    <BaseTable
      :columns="columns"
      :data-source="data"
      :pagination="pagination"
      @change="doTableChange"
    >
      <template #bodyCell="{ column, record }">
        <template
          v-if="
            column.dataIndex === 'id' ||
            column.dataIndex === 'userAccount' ||
            column.dataIndex === 'userName'
          "
        >
          {{ record[column.dataIndex] }}
        </template>
        <template v-else-if="column.dataIndex === 'userRole'">
          <template v-if="record.roleCodes?.length">
            <a-tag v-for="code in record.roleCodes" :key="code" :color="roleTagColor(code)">
              {{ roleLabel(code) }}
            </a-tag>
          </template>
          <a-tag v-else color="default">普通用户</a-tag>
        </template>
        <template v-else-if="column.dataIndex === 'createTime'">
          {{ dayjs(record.createTime).format('YYYY-MM-DD HH:mm:ss') }}
        </template>
        <template v-else-if="column.key === 'action'">
          <a-button danger @click="doDelete(record.id)">删除</a-button>
        </template>
      </template>
    </BaseTable>
  </div>
</template>
<script lang="ts" setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { deleteUser, listUserVoByPage } from '@/api/userController.ts'
import BaseTable from '@/components/BaseTable.vue'
import { message } from 'ant-design-vue'
import dayjs from 'dayjs'

const columns = [
  { title: 'ID', dataIndex: 'id' },
  { title: '账号', dataIndex: 'userAccount' },
  { title: '用户名', dataIndex: 'userName' },
  { title: '简介', dataIndex: 'userProfile' },
  { title: '用户角色', dataIndex: 'userRole' },
  { title: '创建时间', dataIndex: 'createTime' },
  { title: '操作', key: 'action' },
]

const ROLE_LABELS: Record<string, string> = {
  user: '普通用户',
  admin: '管理员',
  project_admin: '项目管理员',
  biz_db_admin: '业务库管理员',
}

const ROLE_COLORS: Record<string, string> = {
  admin: 'blue',
  project_admin: 'green',
  biz_db_admin: 'purple',
}

const roleLabel = (code: string) => ROLE_LABELS[code] ?? code
const roleTagColor = (code: string) => ROLE_COLORS[code] ?? 'default'

const data = ref<API.UserVO[]>([])
const total = ref(0)

const searchParams = reactive<API.UserQueryRequest>({
  pageNum: 1,
  pageSize: 10,
})

const fetchData = async () => {
  const res = await listUserVoByPage({ ...searchParams })
  if (res.data.data) {
    data.value = res.data.data.records ?? []
    total.value = res.data.data.totalRow ?? 0
  } else {
    message.error('获取数据失败，' + res.data.message)
  }
}

const pagination = computed(() => ({
  current: searchParams.pageNum ?? 1,
  pageSize: searchParams.pageSize ?? 10,
  total: total.value,
  showSizeChanger: true,
  showTotal: (total: number) => `共 ${total} 条`,
}))

const doTableChange = (page: { current: number; pageSize: number }) => {
  searchParams.pageNum = page.current
  searchParams.pageSize = page.pageSize
  fetchData()
}

const doSearch = () => {
  searchParams.pageNum = 1
  fetchData()
}

const doDelete = async (id: string | undefined) => {
  if (!id) return
  // 后端 DeleteRequest 只接收 id 字段，传 user_id 会报参数错误
  const res = await deleteUser({ id })
  if (res.data.code === 0) {
    message.success('删除成功')
    fetchData()
  } else {
    message.error('删除失败')
  }
}

onMounted(() => {
  fetchData()
})
</script>

<style scoped>
/* 页边距统一由全局 .page-shell 模板类提供（styles/theme.css） */
/* 工具栏在卡片外：覆盖 theme.css 给 .page-shell > .ant-form-inline 加的白底卡片 */
.page-shell > .page-toolbar.ant-form-inline {
  padding: 0;
  background: transparent;
  border: none;
  border-radius: 0;
  box-shadow: none;
  margin-bottom: 12px;
}

.page-toolbar :deep(.ant-form-item) {
  margin-bottom: 0;
}

</style>
