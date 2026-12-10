<template>
  <div id="roleManagePage" class="page-shell page-shell--fixed">
    <a-card class="panel-card">
      <div class="toolbar">
        <a-button v-if="canAddRole" type="primary" @click="openAddRoleModal">新增角色</a-button>
      </div>
      <BaseTable :columns="columns" :data-source="data" :pagination="false" row-key="id">
        <template #bodyCell="{ column, record }">
          <template v-if="column.dataIndex === 'roleType'">
            {{ record.roleType }}
          </template>
          <template v-else-if="column.dataIndex === 'createTime'">
            {{ dayjs(record.createTime).format('YYYY-MM-DD HH:mm:ss') }}
          </template>
          <template v-else-if="column.key === 'action'">
            <a-button v-if="canManageMembers(record)" type="link" size="small" @click="openMemberModal(record)">
              设置用户
            </a-button>
            <span v-else class="muted">—</span>
          </template>
        </template>
      </BaseTable>
    </a-card>

    <!-- 新增角色 -->
    <a-modal
      v-model:open="addRoleVisible"
      title="新增角色"
      :confirm-loading="submitting"
      @ok="doAddRole"
      @cancel="resetRoleForm"
      destroy-on-close
    >
      <a-form :model="roleForm" layout="vertical">
        <a-form-item label="角色名称" required>
          <a-input v-model:value="roleForm.roleName" placeholder="如：订单数据分析师" :maxlength="64" />
        </a-form-item>
        <a-form-item label="角色编码" required extra="小写字母、数字、下划线，以字母开头，创建后不可修改">
          <a-input v-model:value="roleForm.roleCode" placeholder="如：order_analyst" :maxlength="64" />
        </a-form-item>
        <a-form-item label="角色类型" required>
          <a-select v-model:value="roleForm.roleType" :options="roleTypeOptions" style="width: 100%" />
        </a-form-item>
        <a-form-item label="描述">
          <a-input v-model:value="roleForm.description" placeholder="角色用途说明（可选）" :maxlength="255" />
        </a-form-item>
      </a-form>
    </a-modal>

    <!-- 设置用户：左侧全部用户（含搜索），右侧当前角色用户，中间箭头移动 -->
    <a-modal
      v-model:open="memberVisible"
      :title="`设置「${activeRole?.roleName ?? ''}」的用户`"
      :confirm-loading="savingMembers"
      :width="900"
      @ok="doSaveMembers"
      @cancel="closeMemberModal"
      destroy-on-close
    >
      <div class="transfer">
        <div class="transfer-panel">
          <div class="panel-header">
            <span>全部用户</span>
            <span class="panel-count">{{ leftUsers.length }}</span>
          </div>
          <a-input-search
            v-model:value="userSearch"
            placeholder="输入账号或用户名搜索"
            allow-clear
            class="member-search"
            @search="fetchCandidates"
          />
          <div class="panel-body">
            <a-table
              :columns="userColumns"
              :data-source="leftUsers"
              :pagination="false"
              :row-selection="{ selectedRowKeys: leftSelected, onChange: onLeftSelect }"
              :row-key="'id'"
              size="small"
              :scroll="{ y: 300 }"
            />
          </div>
        </div>

        <div class="transfer-actions">
          <a-button type="primary" :disabled="!leftSelected.length" @click="moveRight">
            <RightOutlined />
          </a-button>
          <a-button :disabled="!rightSelected.length" @click="moveLeft">
            <LeftOutlined />
          </a-button>
        </div>

        <div class="transfer-panel">
          <div class="panel-header">
            <span>角色用户</span>
            <span class="panel-count">{{ rightUsers.length }}</span>
          </div>
          <div class="panel-body panel-body--offset">
            <a-table
              :columns="userColumns"
              :data-source="rightUsers"
              :pagination="false"
              :row-selection="{ selectedRowKeys: rightSelected, onChange: onRightSelect }"
              row-key="userId"
              size="small"
              :scroll="{ y: 362 }"
            />
          </div>
        </div>
      </div>
    </a-modal>
  </div>
</template>

<script lang="ts" setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { message } from 'ant-design-vue'
import { LeftOutlined, RightOutlined } from '@ant-design/icons-vue'
import dayjs from 'dayjs'
import { addRole, listRoleMembers, listRoles, setRoleMembers } from '@/api/roleController.ts'
import { listUserVoByPage } from '@/api/userController.ts'
import BaseTable from '@/components/BaseTable.vue'
import { useLoginUserStore } from '@/stores/loginUser.ts'

const MANAGEABLE_ROLE_CODES = ['admin', 'biz_db_admin']
const loginUserStore = useLoginUserStore()

const isAdmin = computed(
  () =>
    loginUserStore.loginUser.userRole === 'admin' || !!loginUserStore.loginUser.roleCodes?.includes('admin'),
)
const isBizDbAdmin = computed(() => !!loginUserStore.loginUser.roleCodes?.includes('biz_db_admin'))
const canAddRole = computed(() => isAdmin.value || isBizDbAdmin.value)

const columns = [
  { title: '角色编码', dataIndex: 'roleCode' },
  { title: '角色名称', dataIndex: 'roleName' },
  { title: '角色类型', dataIndex: 'roleType' },
  { title: '描述', dataIndex: 'description' },
  { title: '创建时间', dataIndex: 'createTime' },
  { title: '操作', key: 'action' },
]

const userColumns = [
  { title: '账号', dataIndex: 'userAccount' },
  { title: '用户名', dataIndex: 'userName' },
]

// admin 只能建系统角色，业务库管理员只能建业务角色；两者兼有则两种都可选
const roleTypeOptions = computed(() => {
  const options: { label: string; value: string }[] = []
  if (isAdmin.value) options.push({ label: '系统', value: '系统' })
  if (isBizDbAdmin.value) options.push({ label: '业务', value: '业务' })
  return options
})
const defaultRoleType = () => (isAdmin.value ? '系统' : '业务')

const data = ref<API.RoleVO[]>([])
const leftUsers = ref<API.UserVO[]>([])
const rightUsers = ref<API.RoleMemberVO[]>([])
const leftSelected = ref<string[]>([])
const rightSelected = ref<string[]>([])
const activeRole = ref<API.RoleVO | null>(null)
const roleForm = reactive<API.RoleAddRequest>({ roleCode: '', roleName: '', roleType: '业务', description: '' })
const userSearch = ref('')

const addRoleVisible = ref(false)
const memberVisible = ref(false)
const submitting = ref(false)
const savingMembers = ref(false)

const canManageMembers = (record: API.RoleVO) => !!record.roleCode && MANAGEABLE_ROLE_CODES.includes(record.roleCode)

const fetchRoles = async () => {
  const res = await listRoles()
  if (res.data.code === 0 && res.data.data) {
    data.value = res.data.data
  } else {
    message.error('获取角色列表失败：' + res.data.message)
  }
}

const fetchCandidates = async () => {
  const keyword = userSearch.value?.trim()
  const res = await listUserVoByPage({
    pageNum: 1,
    pageSize: 50,
    userAccount: keyword || undefined,
    userName: keyword || undefined,
  })
  if (res.data.code === 0 && res.data.data) {
    const rightIds = new Set(rightUsers.value.map((item) => item.userId))
    leftUsers.value = (res.data.data.records ?? []).filter((item) => !rightIds.has(item.id))
    leftSelected.value = []
  } else {
    message.error('获取用户列表失败：' + res.data.message)
  }
}

const openAddRoleModal = () => {
  if (!canAddRole.value) {
    message.error('仅管理员或业务库管理员可新增角色')
    return
  }
  resetRoleForm()
  addRoleVisible.value = true
}

const resetRoleForm = () => {
  roleForm.roleCode = ''
  roleForm.roleName = ''
  roleForm.roleType = defaultRoleType()
  roleForm.description = ''
}

const doAddRole = async () => {
  if (!roleForm.roleName?.trim() || !roleForm.roleCode?.trim()) {
    message.error('请填写角色名称和角色编码')
    return
  }
  if (roleForm.roleType === '系统' && !isAdmin.value) {
    message.error('仅管理员可新增系统类型角色')
    return
  }
  if (roleForm.roleType === '业务' && !isBizDbAdmin.value) {
    message.error('仅业务库管理员可新增业务类型角色')
    return
  }
  submitting.value = true
  try {
    const res = await addRole({
      roleCode: roleForm.roleCode.trim(),
      roleName: roleForm.roleName.trim(),
      roleType: roleForm.roleType,
      description: roleForm.description?.trim() || undefined,
    })
    if (res.data.code === 0) {
      message.success('新增角色成功')
      addRoleVisible.value = false
      resetRoleForm()
      await fetchRoles()
    } else {
      message.error('新增角色失败：' + res.data.message)
    }
  } finally {
    submitting.value = false
  }
}

const openMemberModal = async (record: API.RoleVO) => {
  if (!record.roleCode) return
  activeRole.value = record
  userSearch.value = ''
  leftSelected.value = []
  rightSelected.value = []
  const res = await listRoleMembers({ roleCode: record.roleCode })
  if (res.data.code === 0 && res.data.data) {
    rightUsers.value = res.data.data
    memberVisible.value = true
    await fetchCandidates()
  } else {
    message.error('获取角色成员失败：' + res.data.message)
  }
}

const closeMemberModal = () => {
  memberVisible.value = false
  activeRole.value = null
  leftUsers.value = []
  rightUsers.value = []
  leftSelected.value = []
  rightSelected.value = []
}

const onLeftSelect = (keys: string[]) => {
  leftSelected.value = keys.map(String)
}

const onRightSelect = (keys: string[]) => {
  rightSelected.value = keys.map(String)
}

const moveRight = () => {
  const moving = leftUsers.value.filter((item) => leftSelected.value.includes(item.id ?? ''))
  rightUsers.value = [
    ...rightUsers.value,
    ...moving.map((item) => ({
      userId: item.id,
      userAccount: item.userAccount,
      userName: item.userName,
    })),
  ]
  leftUsers.value = leftUsers.value.filter((item) => !leftSelected.value.includes(item.id ?? ''))
  leftSelected.value = []
}

const moveLeft = () => {
  const moving = rightUsers.value.filter((item) => rightSelected.value.includes(item.userId ?? ''))
  rightUsers.value = rightUsers.value.filter((item) => !rightSelected.value.includes(item.userId ?? ''))
  const rightIds = new Set(rightUsers.value.map((item) => item.userId))
  leftUsers.value = [
    ...leftUsers.value,
    ...moving
      .filter((item) => !rightIds.has(item.userId))
      .map((item) => ({ id: item.userId, userAccount: item.userAccount, userName: item.userName })),
  ]
  rightSelected.value = []
}

const doSaveMembers = async () => {
  if (!activeRole.value?.roleCode) return
  savingMembers.value = true
  try {
    const res = await setRoleMembers({
      roleCode: activeRole.value.roleCode,
      userIds: rightUsers.value.map((item) => item.userId ?? '').filter(Boolean),
    })
    if (res.data.code === 0) {
      message.success('设置成功')
      closeMemberModal()
      await fetchRoles()
    } else {
      message.error('设置失败：' + res.data.message)
    }
  } finally {
    savingMembers.value = false
  }
}

onMounted(fetchRoles)
</script>

<style scoped>
.toolbar {
  display: flex;
  justify-content: flex-end;
  margin-bottom: 8px;
}

.muted {
  color: #999;
}

.transfer {
  display: flex;
  gap: 16px;
  align-items: stretch;
}

.transfer-panel {
  flex: 1;
  min-width: 0;
  border: 1px solid #f0f0f0;
  border-radius: 6px;
  overflow: hidden;
}

.panel-header {
  display: flex;
  justify-content: space-between;
  padding: 8px 12px;
  background: #fafafa;
  font-weight: 600;
}

.panel-count {
  color: #999;
  font-weight: normal;
}

.member-search {
  margin: 8px 8px 0;
  width: calc(100% - 16px);
}

.panel-body {
  padding: 8px;
}

.panel-body--offset {
  padding-top: 48px;
}

.transfer-actions {
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 12px;
}
</style>
