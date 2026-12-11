<template>
  <div id="appManagePage" class="page-shell page-shell--fixed">
    <a-form layout="inline" class="page-toolbar" :model="searchParams" @finish="doSearch">
      <a-form-item label="项目名称">
        <a-input v-model:value="searchParams.appName" placeholder="输入项目名称" />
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
      :scroll="{ x: 1200 }"
    >
      <template #bodyCell="{ column, record }">
        <template v-if="column.dataIndex === 'id' || column.dataIndex === 'appName'">
          {{ record[column.dataIndex] }}
        </template>
        <template v-else-if="column.dataIndex === 'createTime'">
          {{ formatTime(record.createTime) }}
        </template>
        <template v-else-if="column.dataIndex === 'owner'">
          {{ record.ownerName || (record.owner ? `用户 ${record.owner}` : '未知用户') }}
        </template>
        <template v-else-if="column.key === 'action'">
          <a-space>
            <a-button type="primary" size="small" @click="editApp(record)">编辑</a-button>
            <a-popconfirm title="确定要删除这个项目吗？" @confirm="deleteApp(record.id)">
              <a-button danger size="small">删除</a-button>
            </a-popconfirm>
          </a-space>
        </template>
      </template>
    </BaseTable>
    <!-- 编辑弹窗 -->
    <a-modal
      v-model:open="editModalOpen"
      :title="`编辑项目 - ${currentApp?.appName}`"
      width="800px"
      @ok="handleEditOk"
      @cancel="handleEditCancel"
      :footer="null"
    >
      <div class="edit-form-container">
        <a-descriptions :column="2" bordered style="margin-bottom: 24px">
          <a-descriptions-item label="项目ID">{{ currentApp?.id }}</a-descriptions-item>
          <a-descriptions-item label="创建者">
            {{ currentApp?.ownerName || (currentApp?.owner ? `用户 ${currentApp.owner}` : '未知用户') }}
          </a-descriptions-item>
          <a-descriptions-item label="创建时间">{{
            formatTime(currentApp?.createTime)
          }}</a-descriptions-item>
          <a-descriptions-item label="更新时间">{{
            formatTime(currentApp?.updateTime)
          }}</a-descriptions-item>
        </a-descriptions>

        <a-form
          :model="formData"
          :rules="rules"
          layout="vertical"
          @finish="handleSubmit"
          ref="formRef"
        >
          <!-- 项目名称与数据库同行展示 -->
          <a-row :gutter="16">
            <a-col :span="12">
              <a-form-item label="项目名称" name="appName">
                <a-input
                  v-model:value="formData.appName"
                  placeholder="请输入项目名称"
                  :maxlength="50"
                  show-count
                />
              </a-form-item>
            </a-col>
            <a-col :span="12">
              <a-form-item label="项目 Schema" name="schemaName">
                <a-input :value="currentApp?.schemaName" placeholder="项目 Schema 名称" disabled />
              </a-form-item>
            </a-col>
          </a-row>

          <a-form-item label="可访问业务库">
            <a-select
              v-model:value="selectedDatasets"
              mode="multiple"
              :options="candidateOptions"
              placeholder="选择项目可访问的业务库（可多选）"
              allow-clear
              style="width: 100%"
            />
          </a-form-item>

          <!-- 项目成员管理：展示普通成员（owner 不在其中），可添加/移除 -->
          <a-form-item label="项目成员">
            <div class="member-add-row">
              <a-select
                v-model:value="selectedUserIds"
                mode="multiple"
                show-search
                :options="userOptions"
                :filter-option="filterUserOption"
                :disabled="addingMember"
                placeholder="选择要添加的用户（可多选，账号/用户名）"
                style="flex: 1"
              />
              <a-button
                type="primary"
                :disabled="!selectedUserIds.length"
                :loading="addingMember"
                @click="handleAddMember"
              >
                添加
              </a-button>
            </div>
            <a-spin :spinning="memberLoading">
              <div v-if="members.length" class="member-chips">
                <span v-for="m in members" :key="m.userId ?? m.userAccount ?? ''" class="member-chip">
                  {{ m.userName || m.userAccount || m.userId }}
                  <a-popconfirm title="确定移除该成员？" @confirm="handleRemoveMember(m.userId ?? undefined)">
                    <CloseOutlined class="chip-remove" />
                  </a-popconfirm>
                </span>
              </div>
              <div v-else class="member-empty">暂无其他成员，可通过上方下拉框添加</div>
            </a-spin>
          </a-form-item>

          <a-form-item style="margin-bottom: 0">
            <a-space>
              <a-button type="primary" html-type="submit" :loading="submitting">保存修改</a-button>
              <a-button @click="handleEditCancel">关闭</a-button>
            </a-space>
          </a-form-item>
        </a-form>
      </div>
    </a-modal>
  </div>
</template>

<script lang="ts" setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { message } from 'ant-design-vue'
import { CloseOutlined } from '@ant-design/icons-vue'
import {
  listAppVoByPageByAdmin,
  deleteAppByAdmin,
  updateAppByAdmin,
  getAppVoById,
  listAppMembers,
  addAppMembers,
  removeAppMember,
} from '@/api/appController'
import { listUserVoByPage } from '@/api/userController'
import { listDatasetCandidates } from '@/api/aiController'
import BaseTable from '@/components/BaseTable.vue'
import { formatTime } from '@/utils/time'
const router = useRouter()

const columns = [
  { title: 'ID', dataIndex: 'id', width: 80, fixed: 'left' },
  { title: '项目名称', dataIndex: 'appName', width: 150 },
  { title: '项目库', dataIndex: 'schemaName', width: 130 },
  {
    title: '可访问业务库',
    dataIndex: 'datasets',
    width: 200,
    customRender: ({ text }: { text?: API.AppDatasetVO[] }) =>
      (text || []).map((d) => `${d.dbName}.${d.schemaName}`).join(', ') || '-',
  },
  { title: '项目管理员', dataIndex: 'owner', width: 120 },
  { title: '创建时间', dataIndex: 'createTime', width: 160 },
  { title: '操作', key: 'action', width: 130, fixed: 'right' },
]

const data = ref<API.AppVO[]>([])
const total = ref(0)

const searchParams = reactive<API.AppQueryRequest>({
  pageNum: 1,
  pageSize: 10,
})
// 弹窗相关
const editModalOpen = ref(false)
const currentApp = ref<API.AppVO>({})
const formData = reactive({
  appName: '',
})
const formRef = ref()
const submitting = ref(false)

// 可访问业务库多选（值 db.schema）
const candidateOptions = ref<{ value: string; label: string }[]>([])
const selectedDatasets = ref<string[]>([])

const loadCandidates = async () => {
  try {
    const res = await listDatasetCandidates()
    if (res.data?.code === 0 && Array.isArray(res.data.data)) {
      candidateOptions.value = res.data.data.map((d: { value: string; label: string }) => ({
        value: d.value,
        label: d.label,
      }))
    }
  } catch (error) {
    console.error('加载数据集候选项失败：', error)
  }
}

const toDatasetRefs = (values: string[]): API.DatasetRef[] =>
  values.map((v) => {
    const [db = '', ...rest] = v.split('.')
    return { dbName: db, schemaName: rest.join('.') }
  }).filter((d) => d.dbName && d.schemaName)

// ---------------------- 项目成员管理 ----------------------
const members = ref<API.AppMemberVO[]>([])
const memberLoading = ref(false)
const users = ref<API.UserVO[]>([])
const selectedUserIds = ref<string[]>([])
const addingMember = ref(false)

// 下拉选项：排除属主与已有成员，label 展示 账号（用户名）
const userOptions = computed(() =>
  users.value
    .filter(
      (u) =>
        String(u.id) !== String(currentApp.value?.owner) &&
        !members.value.some((m) => String(m.userId) === String(u.id)),
    )
    .map((u) => ({
      value: String(u.id),
      label: `${u.userAccount ?? ''}（${u.userName ?? ''}）`,
      keywords: `${u.userAccount ?? ''} ${u.userName ?? ''}`.toLowerCase(),
    })),
)

const filterUserOption = (input: string, option: any) => {
  const keyword = input.trim().toLowerCase()
  if (!keyword) return true
  return String(option?.keywords ?? '').includes(keyword)
}

const fetchMembers = async () => {
  if (!currentApp.value?.id) return
  memberLoading.value = true
  try {
    const res = await listAppMembers({ app_id: String(currentApp.value.id) })
    if (res.data.code === 0 && res.data.data) {
      members.value = res.data.data ?? []
    } else {
      message.error('获取成员列表失败，' + res.data.message)
    }
  } catch (error) {
    console.error('获取成员列表失败：', error)
    message.error('获取成员列表失败')
  } finally {
    memberLoading.value = false
  }
}

const fetchUsers = async () => {
  try {
    const res = await listUserVoByPage({ pageNum: 1, pageSize: 100 })
    if (res.data.code === 0 && res.data.data) {
      users.value = res.data.data.records ?? []
    }
  } catch (error) {
    console.error('获取用户列表失败：', error)
  }
}

const handleAddMember = async (): Promise<boolean> => {
  if (!currentApp.value?.id || !selectedUserIds.value.length) return false
  addingMember.value = true
  try {
    const res = await addAppMembers({
      appId: String(currentApp.value.id),
      userIds: [...selectedUserIds.value],
    })
    if (res.data.code === 0) {
      const result = res.data.data ?? {}
      const added = result.addedCount ?? 0
      const skipped = result.skippedCount ?? 0
      if (added > 0) {
        message.success(
          `已添加 ${added} 个成员${skipped ? `，跳过 ${skipped} 个（已是成员/属主/无效）` : ''}`
        )
      } else {
        message.warning(`未添加成员：${skipped} 个已存在或无效`)
      }
      selectedUserIds.value = []
      await fetchMembers()
      return true
    }
    message.error('添加成员失败：' + res.data.message)
  } catch (error: any) {
    console.error('添加成员失败：', error)
    message.error('添加成员失败：' + (error?.response?.data?.message || error?.message || '网络错误'))
  } finally {
    addingMember.value = false
  }
  return false
}

const handleRemoveMember = async (userId?: string) => {
  if (!currentApp.value?.id || !userId) return
  try {
    const res = await removeAppMember({
      appId: String(currentApp.value.id),
      userId,
    })
    if (res.data.code === 0) {
      message.success('已移除成员')
      await fetchMembers()
    } else {
      message.error('移除成员失败：' + res.data.message)
    }
  } catch (error) {
    console.error('移除成员失败：', error)
    message.error('移除成员失败')
  }
}

const fetchData = async () => {
  try {
    const res = await listAppVoByPageByAdmin({ ...searchParams })
    if (res.data.data) {
      data.value = res.data.data.records ?? []
      total.value = res.data.data.totalRow ?? 0
    } else {
      message.error('获取数据失败，' + res.data.message)
    }
  } catch (error) {
    console.error('获取数据失败：', error)
    message.error('获取数据失败')
  }
}

onMounted(() => {
  loadCandidates()
  fetchData()
})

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

const editApp = async (app: API.AppVO) => {
  try {
    const res = await getAppVoById({ id: app.id as string })
    console.log(res)
    if (res.data.code === 0 && res.data.data) {
      currentApp.value = res.data.data
      formData.appName = res.data.data.appName || ''
      selectedDatasets.value = (res.data.data.datasets || []).map(
        (d: API.AppDatasetVO) => `${d.dbName}.${d.schemaName}`
      )
      editModalOpen.value = true
      // 打开弹框时拉取成员列表与全量用户（下拉框数据源）
      selectedUserIds.value = []
      fetchMembers()
      fetchUsers()
    } else {
      message.error('获取项目信息失败')
    }
  } catch (error) {
    console.error('获取项目信息失败: ', error)
    message.error('获取项目信息失败')
  }
}

const handleSubmit = async () => {
  if (!currentApp.value?.id) return
  submitting.value = true
  try {
    const res = await updateAppByAdmin({
      id: currentApp.value.id,
      appName: formData.appName,
      datasets: toDatasetRefs(selectedDatasets.value),
    })
    if (res.data.code !== 0) {
      message.error('修改失败: ' + res.data.message)
      return
    }
    // 底部「保存修改」时，把多选里未提交的成员一并加入（不再需要单独点「添加」）
    if (selectedUserIds.value.length) {
      const ok = await handleAddMember()
      if (!ok) {
        message.warning('项目信息已保存，但成员添加失败，请检查后重试')
        return
      }
    }
    message.success('修改成功')
    editModalOpen.value = false
    await fetchData()
  } catch (error: any) {
    console.error('修改失败: ', error)
    message.error('修改失败：' + (error?.response?.data?.message || error?.message || '网络错误'))
  } finally {
    submitting.value = false
  }
}

const handleEditOk = async () => {
  await handleSubmit()
}

const handleEditCancel = () => {
  editModalOpen.value = false
  currentApp.value = {}
  formData.appName = ''
  selectedDatasets.value = []
  members.value = []
  selectedUserIds.value = []
}

const rules = {
  appName: [
    { required: true, message: '请输入项目名称', trigger: 'blur' },
    { min: 1, max: 50, message: '项目名称长度在1-50个字符', trigger: 'blur' },
  ],
}

const deleteApp = async (id: string | undefined) => {
  if (!id) return
  try {
    const res = await deleteAppByAdmin({ id })
    if (res.data.code === 0) {
      message.success('删除成功')
      fetchData()
    } else {
      message.error('删除失败：' + res.data.message)
    }
  } catch (error) {
    console.error('删除失败：', error)
    message.error('删除失败')
  }
}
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

.text-muted {
  color: var(--text-muted);
}
.edit-form-container {
  padding: 16px;
}

.edit-form-container :deep(.ant-descriptions-item-label) {
  background: var(--bg-subtle);
  color: var(--text-muted);
  font-size: 12px;
  font-weight: 500;
}

.edit-form-container :deep(.ant-descriptions-item-content) {
  background: transparent;
  color: var(--text-primary);
}

.member-add-row {
  display: flex;
  gap: 8px;
  align-items: center;
  margin-bottom: 12px;
}

.member-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.member-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 2px 10px;
  border-radius: var(--radius-btn, 6px);
  font-size: 13px;
  color: var(--text-primary);
  background: var(--bg-subtle);
  border: 1px solid var(--border-light);
}

.chip-remove {
  font-size: 10px;
  color: var(--text-muted);
  cursor: pointer;
  transition: color 0.2s ease;
}

.chip-remove:hover {
  color: var(--error-color, #ff4d4f);
}

.member-empty {
  padding: 8px 0;
  font-size: 13px;
  color: var(--text-muted);
}
</style>
