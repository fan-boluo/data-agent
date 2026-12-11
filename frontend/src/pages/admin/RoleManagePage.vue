<template>
  <div id="roleManagePage" class="page-shell page-shell--fixed">
    <a-card class="panel-card">
      <a-tabs v-model:activeKey="activeTab">
        <a-tab-pane key="system" tab="系统角色">
          <div class="toolbar">
            <a-button v-if="isAdmin" type="primary" @click="openAddRoleModal('system')">新增角色</a-button>
          </div>
          <BaseTable :columns="systemColumns" :data-source="data" :pagination="false" row-key="id">
            <template #bodyCell="{ column, record }">
              <template v-if="column.dataIndex === 'createTime'">
                {{ dayjs(record.createTime).format('YYYY-MM-DD HH:mm:ss') }}
              </template>
              <template v-else-if="column.key === 'action'">
                <a-button v-if="canManageMembers(record)" type="link" size="small" @click="openMemberModal(record, 'system')">
                  设置用户
                </a-button>
                <span v-else class="muted">—</span>
              </template>
            </template>
          </BaseTable>
        </a-tab-pane>

        <a-tab-pane key="biz" tab="业务角色">
          <div class="toolbar">
            <a-button v-if="canAddBizRole" type="primary" @click="openAddRoleModal('biz')">新增角色</a-button>
          </div>
          <BaseTable :columns="bizColumns" :data-source="bizRows" :pagination="false" row-key="id">
            <template #bodyCell="{ column, record }">
              <template v-if="column.key === 'action'">
                <a-button type="link" size="small" @click="openMemberModal(record, 'biz')">设置用户</a-button>
              </template>
            </template>
          </BaseTable>
        </a-tab-pane>
      </a-tabs>
    </a-card>

    <!-- 新增角色：系统/业务共用，业务角色额外选择所属业务库 -->
    <a-modal
      v-model:open="addRoleVisible"
      :title="addRoleKind === 'biz' ? '新增业务角色' : '新增系统角色'"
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
        <a-form-item v-if="addRoleKind === 'biz'" label="所属业务库" required>
          <a-select
            v-model:value="roleForm.datasourceId"
            :options="datasourceOptions"
            placeholder="请选择业务库"
            show-search
            option-filter-prop="label"
            style="width: 100%"
          />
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
import {
  getBizRoleMembers,
  listBizRoles,
  listSemanticDatasources,
  setBizRoleMembers,
  upsertBizRole,
} from '@/api/semanticController.ts'
import type { BizRoleVO } from '@/api/semanticController.ts'
import { listUserVoByPage } from '@/api/userController.ts'
import BaseTable from '@/components/BaseTable.vue'
import { useLoginUserStore } from '@/stores/loginUser.ts'

type RoleKind = 'system' | 'biz'
type ActiveRole = { kind: RoleKind; id?: number; roleCode?: string; roleName: string }

const MANAGEABLE_ROLE_CODES = ['admin', 'biz_db_admin']
const loginUserStore = useLoginUserStore()

const isAdmin = computed(
  () =>
    loginUserStore.loginUser.userRole === 'admin' || !!loginUserStore.loginUser.roleCodes?.includes('admin'),
)
const isBizDbAdmin = computed(() => !!loginUserStore.loginUser.roleCodes?.includes('biz_db_admin'))
const canAddBizRole = computed(() => isAdmin.value || isBizDbAdmin.value)

const activeTab = ref<string>('system')
const systemColumns = [
  { title: '角色编码', dataIndex: 'roleCode' },
  { title: '角色名称', dataIndex: 'roleName' },
  { title: '描述', dataIndex: 'description' },
  { title: '创建时间', dataIndex: 'createTime' },
  { title: '操作', key: 'action' },
]
const bizColumns = [
  { title: '角色编码', dataIndex: 'roleCode' },
  { title: '角色名称', dataIndex: 'roleName' },
  { title: '所属业务库', dataIndex: 'datasourceName' },
  { title: '描述', dataIndex: 'description' },
  { title: '成员数', dataIndex: 'memberCount' },
  { title: '更新时间', dataIndex: 'updatedAt' },
  { title: '操作', key: 'action' },
]

const userColumns = [
  { title: '账号', dataIndex: 'userAccount' },
  { title: '用户名', dataIndex: 'userName' },
]

const data = ref<API.RoleVO[]>([])
const bizRoles = ref<BizRoleVO[]>([])
const datasourceOptions = ref<{ label: string; value: number }[]>([])
const leftUsers = ref<API.UserVO[]>([])
const rightUsers = ref<API.RoleMemberVO[]>([])
const leftSelected = ref<string[]>([])
const rightSelected = ref<string[]>([])
const activeRole = ref<ActiveRole | null>(null)
const roleForm = reactive({
  roleCode: '',
  roleName: '',
  datasourceId: undefined as number | undefined,
  description: '',
})
const userSearch = ref('')

const addRoleKind = ref<RoleKind>('system')
const addRoleVisible = ref(false)
const memberVisible = ref(false)
const submitting = ref(false)
const savingMembers = ref(false)

// 业务角色 VO 带 datasourceId，表格展示时补上业务库名称
const datasourceNameById = computed(() => new Map(datasourceOptions.value.map((item) => [item.value, item.label])))
const bizRows = computed(() =>
  bizRoles.value.map((item) => ({
    ...item,
    datasourceName: datasourceNameById.value.get(item.datasourceId) ?? String(item.datasourceId),
  })),
)

const canManageMembers = (record: API.RoleVO) => !!record.roleCode && MANAGEABLE_ROLE_CODES.includes(record.roleCode)

const fetchRoles = async () => {
  const res = await listRoles()
  if (res.data.code === 0 && res.data.data) {
    data.value = res.data.data
  } else {
    message.error('获取角色列表失败：' + res.data.message)
  }
}

const fetchDatasourceOptions = async () => {
  const res = await listSemanticDatasources()
  if (res.data.code === 0 && res.data.data) {
    datasourceOptions.value = (res.data.data as { id: number; name: string }[]).map((item) => ({
      label: item.name,
      value: item.id,
    }))
  } else {
    message.error('获取业务库列表失败：' + res.data.message)
  }
}

const fetchBizRoles = async () => {
  const res = await listBizRoles()
  if (res.data.code === 0 && res.data.data) {
    bizRoles.value = res.data.data as BizRoleVO[]
  } else {
    message.error('获取业务角色列表失败：' + res.data.message)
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

const openAddRoleModal = (kind: RoleKind) => {
  if (kind === 'system' && !isAdmin.value) {
    message.error('仅管理员可新增系统角色')
    return
  }
  if (kind === 'biz' && !canAddBizRole.value) {
    message.error('仅管理员或业务库管理员可新增业务角色')
    return
  }
  resetRoleForm()
  addRoleKind.value = kind
  addRoleVisible.value = true
}

const resetRoleForm = () => {
  roleForm.roleCode = ''
  roleForm.roleName = ''
  roleForm.datasourceId = datasourceOptions.value[0]?.value
  roleForm.description = ''
}

const doAddRole = async () => {
  if (!roleForm.roleName?.trim() || !roleForm.roleCode?.trim()) {
    message.error('请填写角色名称和角色编码')
    return
  }
  if (addRoleKind.value === 'biz' && !roleForm.datasourceId) {
    message.error('请选择所属业务库')
    return
  }
  submitting.value = true
  try {
    const common = {
      roleCode: roleForm.roleCode.trim(),
      roleName: roleForm.roleName.trim(),
      description: roleForm.description?.trim() || undefined,
    }
    const res =
      addRoleKind.value === 'biz'
        ? await upsertBizRole({
            ...common,
            datasourceId: roleForm.datasourceId as number,
          })
        : await addRole({ ...common, roleType: '系统' })
    if (res.data.code === 0) {
      message.success('新增角色成功')
      addRoleVisible.value = false
      resetRoleForm()
      if (addRoleKind.value === 'biz') {
        await fetchBizRoles()
      } else {
        await fetchRoles()
      }
    } else {
      message.error('新增角色失败：' + res.data.message)
    }
  } finally {
    submitting.value = false
  }
}

const openMemberModal = async (record: API.RoleVO | BizRoleVO, kind: RoleKind) => {
  activeRole.value = {
    kind,
    id: 'id' in record ? record.id ?? undefined : undefined,
    roleCode: 'roleCode' in record ? record.roleCode ?? undefined : undefined,
    roleName: record.roleName ?? '',
  }
  userSearch.value = ''
  leftSelected.value = []
  rightSelected.value = []

  if (kind === 'system') {
    if (!activeRole.value.roleCode) return
    const res = await listRoleMembers({ roleCode: activeRole.value.roleCode })
    if (res.data.code === 0 && res.data.data) {
      rightUsers.value = res.data.data
      memberVisible.value = true
      await fetchCandidates()
    } else {
      message.error('获取角色成员失败：' + res.data.message)
    }
    return
  }

  if (!activeRole.value.id) return
  const res = await getBizRoleMembers(activeRole.value.id)
  if (res.data.code !== 0 || !res.data.data) {
    message.error('获取角色成员失败：' + res.data.message)
    return
  }
  const memberIds = (res.data.data as string[]).map(String)
  // 业务角色成员接口只返回 user_id，需从用户目录补齐展示字段
  const userRes = await listUserVoByPage({ pageNum: 1, pageSize: 500 })
  const users = userRes.data.code === 0 ? (userRes.data.data?.records ?? []) : []
  const userMap = new Map(users.map((item) => [String(item.id), item]))
  rightUsers.value = memberIds.map((id) => {
    const user = userMap.get(id)
    return { userId: id, userAccount: user?.userAccount ?? id, userName: user?.userName ?? '—' }
  })
  memberVisible.value = true
  await fetchCandidates()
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
  const role = activeRole.value
  if (!role) return
  const userIds = rightUsers.value.map((item) => item.userId ?? '').filter(Boolean)
  savingMembers.value = true
  try {
    const res =
      role.kind === 'system'
        ? await setRoleMembers({ roleCode: role.roleCode as string, userIds })
        : await setBizRoleMembers(role.id as number, { userIds })
    if (res.data.code === 0) {
      message.success('设置成功')
      closeMemberModal()
      if (role.kind === 'biz') {
        await fetchBizRoles()
      } else {
        await fetchRoles()
      }
    } else {
      message.error('设置失败：' + res.data.message)
    }
  } finally {
    savingMembers.value = false
  }
}

onMounted(() => {
  void fetchRoles()
  void fetchDatasourceOptions()
  void fetchBizRoles()
})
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
