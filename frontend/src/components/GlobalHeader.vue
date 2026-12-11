<template>
  <div class="app-chrome">
    <!-- 左侧边栏：logo + 竖排菜单（仅登录后可见），支持折叠 -->
    <aside v-if="loginUserStore.loginUser.id" class="app-sider" :class="{ collapsed }">
      <a class="sider-logo" href="/" @click.prevent="$router.push('/')">
        <BarChartOutlined class="logo-mark" />
        <span v-show="!collapsed" class="logo-text">智能数据分析</span>
      </a>
      <a-menu
        v-if="menuItems?.length"
        v-model:selectedKeys="selectedKeys"
        v-model:openKeys="openKeys"
        mode="inline"
        :inline-collapsed="collapsed"
        :items="menuItems"
        class="sider-menu"
        @click="handleMenuClick"
      />
      <!-- 侧栏底部用户区：头像 + 用户名，点击弹出退出登录 -->
      <div v-if="loginUserStore.loginUser.id" class="sider-user">
        <a-dropdown placement="topLeft">
          <div class="sider-user-trigger">
            <a-avatar :size="26">
              {{ loginUserStore.loginUser.userName?.charAt(0) || 'U' }}
            </a-avatar>
            <span v-show="!collapsed" class="sider-user-name">
              {{ loginUserStore.loginUser.userName }}
            </span>
          </div>
          <template #overlay>
            <a-menu @click="handleUserMenuClick">
              <a-menu-item key="profile">
                <UserOutlined />
                <span>个人信息</span>
              </a-menu-item>
              <a-menu-item key="logout">
                <LogoutOutlined />
                <span>退出登录</span>
              </a-menu-item>
            </a-menu>
          </template>
        </a-dropdown>
      </div>
    </aside>

    <div class="app-main">
      <!-- 顶部栏：收起按钮 + 打开的项目页签；未登录时仅展示 logo -->
      <header class="app-topbar">
        <a
          v-if="!loginUserStore.loginUser.id"
          class="sider-logo"
          href="/"
          @click.prevent="$router.push('/')"
        >
          <span class="logo-text">智能数据分析平台</span>
        </a>
        <template v-else>
          <!-- 侧栏完全收起后，品牌图标保留在顶栏 -->
          <a
            v-if="collapsed"
            class="topbar-logo"
            href="/"
            title="智能数据分析平台"
            @click.prevent="$router.push('/')"
          >
            <BarChartOutlined />
          </a>
          <a-button
            type="text"
            class="topbar-collapse-btn"
            :title="collapsed ? '展开菜单' : '收起菜单'"
            @click="toggleCollapsed"
          >
            <MenuUnfoldOutlined v-if="collapsed" />
            <MenuFoldOutlined v-else />
          </a-button>
        </template>
        <ChatTabsBar class="topbar-tabs" />
      </header>

      <!-- 页面内容由 BasicLayout 经 slot 注入 -->
      <div class="app-body">
        <slot />
      </div>
    </div>

    <!-- 个人信息弹窗：从侧栏头像菜单打开 -->
    <a-modal
      v-model:open="profileVisible"
      title="个人信息"
      :footer="null"
      :width="920"
      :destroy-on-close="true"
      centered
    >
      <ProfilePage />
    </a-modal>
  </div>
</template>

<script setup lang="ts">
import { computed, defineAsyncComponent, h, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { type MenuProps, message } from 'ant-design-vue'
import { useLoginUserStore } from '@/stores/loginUser.ts'
import { userLogout } from '@/api/userController.ts'
import { clearLocalAuth } from '@/request'
import { useIdleTimeout } from '@/composables/useIdleTimeout'
import ChatTabsBar from '@/components/ChatTabsBar.vue'
import {
  LogoutOutlined,
  HomeOutlined,
  AppstoreOutlined,
  UserOutlined,
  DashboardOutlined,
  LineChartOutlined,
  ExperimentOutlined,
  ApiOutlined,
  BarChartOutlined,
  SettingOutlined,
  MenuFoldOutlined,
  MenuUnfoldOutlined,
} from '@ant-design/icons-vue'

const loginUserStore = useLoginUserStore()
const router = useRouter()
const route = useRoute()

// 个人信息弹窗按需加载，避免 echarts 进入首屏包
const ProfilePage = defineAsyncComponent(() => import('@/pages/user/ProfilePage.vue'))

// 侧边栏折叠状态：本地持久化，刷新后保持
const COLLAPSE_KEY = 'codegenx:sider-collapsed'
const collapsed = ref(localStorage.getItem(COLLAPSE_KEY) === '1')
const toggleCollapsed = () => {
  collapsed.value = !collapsed.value
  localStorage.setItem(COLLAPSE_KEY, collapsed.value ? '1' : '0')
}

// 菜单选中态跟随路由（刷新/直接访问深链也能高亮）；进入子菜单页时自动展开父级
const selectedKeys = ref<string[]>([route.path])
const openKeys = ref<string[]>([])

const originItems: MenuProps['items'] = [
  {
    key: '/',
    icon: () => h(HomeOutlined),
    label: '我的项目',
    title: '我的项目',
  },
  {
    // 项目层：项目信息维护 + 项目资源授权
    key: '/admin/project',
    icon: () => h(AppstoreOutlined),
    label: '项目管理',
    title: '项目管理',
    children: [
      {
        key: '/admin/appManage',
        label: '项目信息',
        title: '项目信息',
      },
      {
        // 项目层能力授权：App owner 管理自己项目的 tool/skill 开关
        key: '/app/grant',
        label: '项目授权',
        title: '项目授权',
      },
    ],
  },
  {
    // 系统管理：用户管理（仅管理员）+ 角色管理（管理员 / 业务库管理员）
    key: '/admin/system',
    icon: () => h(SettingOutlined),
    label: '系统管理',
    title: '系统管理',
    children: [
      {
        key: '/admin/userManage',
        label: '用户管理',
        title: '用户管理',
      },
      {
        key: '/admin/roleManage',
        label: '角色管理',
        title: '角色管理',
      },
    ],
  },
  {
    // 平台层：仅管理员可见，平台资源总开关与平台级配置
    key: '/admin/platform',
    icon: () => h(ApiOutlined),
    label: '平台管理',
    title: '平台管理',
    children: [
      {
        key: '/admin/platformResource',
        label: '平台资源',
        title: '平台资源',
      },
      {
        key: '/admin/platformConfig',
        label: '平台配置',
        title: '平台配置',
      },
      {
        // 语义层配置：指标卡 / 列角色 / 关系核验
        key: '/admin/semantic',
        label: '语义配置',
        title: '语义配置',
      },
    ],
  },
  {
    key: '/admin/monitor',
    icon: () => h(DashboardOutlined),
    label: '运行追踪',
    title: '运行追踪',
  },
  {
    key: '/admin/toolStats',
    icon: () => h(LineChartOutlined),
    label: '运行统计',
    title: '运行统计',
  },
  {
    key: '/admin/eval',
    icon: () => h(ExperimentOutlined),
    label: '运行评估',
    title: '运行评估',
    children: [
      {
        key: '/admin/eval/agent',
        label: 'Agent运行评估',
        title: 'Agent运行评估',
      },
      {
        key: '/admin/eval/dataset',
        label: '标准数据集评估',
        title: '标准数据集评估',
      },
    ],
  },
]

// 子菜单项 → 父菜单 key 映射：路由变化时自动展开所属父级
const parentKeyOf: Record<string, string> = {}
const collectParentKeys = (items: MenuProps['items'], parentKey?: string) => {
  for (const item of items || []) {
    if (!item) continue
    const key = String((item as any).key || '')
    if (parentKey) parentKeyOf[key] = parentKey
    const children = (item as any).children
    if (Array.isArray(children)) collectParentKeys(children, key)
  }
}
collectParentKeys(originItems)

// 初始展开当前路由所属父级（刷新/深链直达子菜单页时）
const initialParentKey = parentKeyOf[route.path]
if (initialParentKey) openKeys.value = [initialParentKey]

watch(
  () => route.path,
  (path) => {
    selectedKeys.value = [path]
    const parentKey = parentKeyOf[path]
    if (parentKey && !openKeys.value.includes(parentKey)) {
      openKeys.value = [...openKeys.value, parentKey]
    }
  },
)

// 按叶子项做权限过滤：/admin 页面仅管理员可见；子项全被过滤时父菜单一并隐藏
const filterMenus = (items: MenuProps['items']): MenuProps['items'] => {
  const out: any[] = []
  for (const item of items || []) {
    if (!item) continue
    const key = 'key' in item ? String((item as any).key || '') : ''
    const children = (item as any).children
    if (Array.isArray(children)) {
      const filtered = filterMenus(children)
      if (filtered?.length) out.push({ ...item, children: filtered })
      continue
    }
    const canManageRole =
      loginUserStore.loginUser.userRole === 'admin' ||
      !!loginUserStore.loginUser.roleCodes?.includes('biz_db_admin')
    if (key.startsWith('/admin')) {
      const allowed = key === '/admin/roleManage' ? canManageRole : loginUserStore.loginUser.userRole === 'admin'
      if (!allowed) continue
    }
    out.push(item)
  }
  return out
}

const menuItems = computed<MenuProps['items']>(() => filterMenus(originItems))

const handleMenuClick: MenuProps['onClick'] = (e) => {
  const key = e.key as string
  selectedKeys.value = [key]
  if (key.startsWith('/')) {
    router.push(key)
  }
}

const performIdleLogout = () => {
  if (!loginUserStore.loginUser.id) return
  // 空闲超时登出也通知后端 revoke token
  userLogout().catch(() => {})
  clearLocalAuth()
  loginUserStore.setLoginUser({ userName: '未登录' })
  message.warning('长时间未操作，已自动退出登录')
  router.push('/user/login')
}

useIdleTimeout(performIdleLogout)

// 头像下拉：个人信息弹窗 / 退出登录
const profileVisible = ref(false)
const handleUserMenuClick = (e: { key: string | number }) => {
  if (e.key === 'profile') {
    profileVisible.value = true
    return
  }
  if (e.key === 'logout') doLogout()
}

const doLogout = async () => {
  const res = await userLogout()
  if (res.data.code === 0) {
    clearLocalAuth()
    loginUserStore.setLoginUser({ userName: '未登录' })
    message.success('退出登录成功')
    await router.push('/user/login')
  } else {
    message.error('退出登录失败，' + res.data.message)
  }
}
</script>

<style scoped>
/* 整体框架：左侧边栏 + 右侧（顶部栏 + 内容） */
.app-chrome {
  display: flex;
  flex: 1;
  min-height: 0;
}

/* 侧栏：完全透底，蓝色只靠整页左上角光晕带出，不额外平铺 */
.app-sider {
  width: 170px;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  background: transparent;
  transition: width 0.2s var(--ease-out);
}

/* 收起态：侧栏宽度归零完全隐藏，品牌图标改由顶栏展示 */
.app-sider.collapsed {
  width: 0;
}

.sider-logo {
  display: flex;
  align-items: center;
  gap: 8px;
  height: var(--header-height);
  padding: 0 16px;
  text-decoration: none;
  white-space: nowrap;
  flex-shrink: 0;
  overflow: hidden;
}

.app-sider.collapsed .sider-logo {
  padding: 0 16px;
}

.logo-mark {
  font-size: 20px;
  color: var(--accent-primary);
  flex-shrink: 0;
}

.logo-text {
  font-size: 18px;
  font-weight: 700;
  letter-spacing: 0.02em;
  /* 蓝→靛渐变文字，与主按钮/头像同一科技色系 */
  background: linear-gradient(135deg, var(--accent-primary), #6366f1);
  -webkit-background-clip: text;
  background-clip: text;
  -webkit-text-fill-color: transparent;
}

.sider-menu {
  flex: 1;
  border-inline-end: none !important;
  background: transparent !important;
  /* 侧栏左右留白收窄，贴近右侧内容区 */
  padding: 8px 6px;
  overflow-y: auto;
  /* 保留滚动能力，隐藏滚动条 */
  scrollbar-width: none;
  -ms-overflow-style: none;
}

.sider-menu::-webkit-scrollbar {
  width: 0;
  height: 0;
  display: none;
}

/* 竖排菜单项：胶囊选中态，收紧两侧留白 */
.sider-menu :deep(.ant-menu-item),
.sider-menu :deep(.ant-menu-submenu-title) {
  border-radius: var(--radius-btn);
  margin-block: 2px;
  margin-inline: 0;
  padding-inline: 10px;
  width: 100%;
  color: var(--text-secondary);
}

/* 子菜单加大左缩进，明确父子层级；缩小字号避免长文案被截断 */
.sider-menu :deep(.ant-menu-submenu .ant-menu-item) {
  padding-inline-start: 46px !important;
  padding-inline-end: 8px !important;
  font-size: 13px;
}

.sider-menu :deep(.ant-menu-submenu-arrow) {
  inset-inline-end: 10px;
}

/* 选中态只保留底色与文字色，去掉任何描边/右侧竖条 */
.sider-menu :deep(.ant-menu-item),
.sider-menu :deep(.ant-menu-submenu-title) {
  border: none !important;
  box-shadow: none !important;
}

.sider-menu :deep(.ant-menu-item-selected) {
  background: var(--accent-primary-light) !important;
  color: var(--accent-primary) !important;
  font-weight: 600;
  border: none !important;
}

.sider-menu :deep(.ant-menu-item::after),
.sider-menu :deep(.ant-menu-submenu-title::after) {
  display: none !important;
}

.app-sider.collapsed .sider-menu {
  padding: 8px 6px;
}

/* 底部用户区（原收起按钮位置）：主流后台的头像+退出入口 */
.sider-user {
  flex-shrink: 0;
  padding: 8px;
  border-top: 1px solid var(--border-light);
}

.sider-user-trigger {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 8px;
  border-radius: var(--radius-btn);
  cursor: pointer;
  transition: background 0.18s ease;
}

.sider-user-trigger:hover {
  background: var(--accent-primary-light);
}

.sider-user-trigger :deep(.ant-avatar) {
  background: linear-gradient(135deg, var(--accent-primary), #6366f1);
  flex-shrink: 0;
  /* 首字母字号收小，避免在 26px 圆形里显得拥挤 */
  font-size: 16px;
  font-weight: 500;
}

.sider-user-name {
  font-size: 13px;
  font-weight: 500;
  color: var(--text-primary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* ---- 右侧主区 ---- */
.app-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}

/* 顶栏与内容区同底色，去掉分割线，靠留白区分层次 */
.app-topbar {
  display: flex;
  align-items: center;
  gap: 8px;
  height: var(--header-height);
  padding: 0 20px 0 12px;
  flex-shrink: 0;
  background: transparent;
}

.app-body {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

/* 收起后顶栏左侧的品牌图标 */
.topbar-logo {
  display: flex;
  align-items: center;
  font-size: 20px;
  color: var(--accent-primary);
  text-decoration: none;
  flex-shrink: 0;
}

/* 顶栏最左侧的收起/展开图标按钮 */
.topbar-collapse-btn {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  color: var(--text-secondary);
  flex-shrink: 0;
}

.topbar-collapse-btn:hover {
  color: var(--accent-primary);
  background: var(--accent-primary-light);
}

/* 打开的项目页签：与收起按钮留出间距 */
.topbar-tabs {
  min-width: 0;
  margin-left: 12px;
}
</style>
