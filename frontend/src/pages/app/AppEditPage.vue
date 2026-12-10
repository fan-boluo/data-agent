<template>
  <div id="appEditPage" class="page-shell">
    <div class="edit-container">
      <a-card title="项目信息" :loading="loading" class="edit-card">
        <a-descriptions :column="2" bordered style="margin-bottom: 24px">
          <a-descriptions-item label="项目ID">{{ appInfo.id }}</a-descriptions-item>
          <a-descriptions-item label="项目管理员">
            {{ appInfo.ownerName || (appInfo.owner ? `用户 ${appInfo.owner}` : '未知用户') }}
          </a-descriptions-item>
          <a-descriptions-item label="创建时间">{{
            formatTime(appInfo.createTime)
          }}</a-descriptions-item>
          <a-descriptions-item label="更新时间">{{
            formatTime(appInfo.updateTime)
          }}</a-descriptions-item>
        </a-descriptions>

        <a-form
          :model="formData"
          :rules="rules"
          layout="vertical"
          @finish="handleSubmit"
          ref="formRef"
        >
          <a-form-item label="项目名称" name="appName">
            <a-input
              v-model:value="formData.appName"
              placeholder="请输入项目名称"
              :maxlength="50"
              show-count
            />
          </a-form-item>
          <a-form-item label="项目 Schema" name="schemaName">
            <a-input :value="appInfo?.schemaName" placeholder="项目 Schema 名称" disabled />
          </a-form-item>

          <a-form-item label="可访问业务库" name="datasets">
            <a-select
              v-model:value="selectedDatasets"
              mode="multiple"
              :options="candidateOptions"
              placeholder="选择项目可访问的业务库（可多选）"
              :loading="loadingCandidates"
              allow-clear
              style="width: 100%"
            />
            <div class="form-tip">仅这些业务库可在此项目的对话中问数；未选择则无可用数据集。</div>
          </a-form-item>

          <a-form-item>
            <a-space>
              <a-button type="primary" html-type="submit" :loading="submitting">保存修改</a-button>
              <a-button @click="resetForm">重置</a-button>
              <a-button type="link" @click="goToChat">进入对话</a-button>
            </a-space>
          </a-form-item>
        </a-form>
      </a-card>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, onMounted, computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { message } from 'ant-design-vue'
import { useLoginUserStore } from '@/stores/loginUser'
import { getAppVoById, updateApp, updateAppByAdmin } from '@/api/appController'
import { listDatasetCandidates } from '@/api/aiController'
import { formatTime } from '@/utils/time'
import type { FormInstance } from 'ant-design-vue'

const route = useRoute()
const router = useRouter()
const loginUserStore = useLoginUserStore()

const appInfo = ref<API.AppVO>({})
const loading = ref(false)
const submitting = ref(false)
const formRef = ref<FormInstance>()

const formData = reactive({
  appName: '',
})

// 可访问业务库：候选项来自 /api/ai/datasets/candidates，值为 db.schema
const candidateOptions = ref<{ value: string; label: string }[]>([])
const selectedDatasets = ref<string[]>([])
const loadingCandidates = ref(false)

const isAdmin = computed(() => loginUserStore.loginUser.userRole === 'admin')

const loadCandidates = async () => {
  loadingCandidates.value = true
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
  } finally {
    loadingCandidates.value = false
  }
}

const rules = {
  appName: [
    { required: true, message: '请输入项目名称', trigger: 'blur' },
    { min: 1, max: 50, message: '项目名称长度在1-50个字符', trigger: 'blur' },
  ],
}

const fetchAppInfo = async () => {
  const id = route.params.id as string
  if (!id) {
    message.error('项目ID不存在')
    router.push('/')
    return
  }
  loading.value = true
  try {
    const res = await getAppVoById({ id: String(id) })
    if (res.data.code === 0 && res.data.data) {
      appInfo.value = res.data.data
      if (!isAdmin.value && appInfo.value.owner !== loginUserStore.loginUser.id) {
        message.error('您没有权限编辑此项目')
        router.push('/')
        return
      }
      formData.appName = appInfo.value.appName || ''
      selectedDatasets.value = (appInfo.value.datasets || []).map(
        (d: API.AppDatasetVO) => `${d.dbName}.${d.schemaName}`
      )
    } else {
      message.error('获取项目信息失败')
      router.push('/')
    }
  } catch (error) {
    console.error('获取项目信息失败：', error)
    message.error('获取项目信息失败')
    router.push('/')
  } finally {
    loading.value = false
  }
}

// db.schema → {dbName, schemaName}
const toDatasetRefs = (values: string[]): API.DatasetRef[] =>
  values.map((v) => {
    const [db = '', ...rest] = v.split('.')
    return { dbName: db, schemaName: rest.join('.') }
  }).filter((d) => d.dbName && d.schemaName)

const handleSubmit = async () => {
  if (!appInfo.value?.id) return
  submitting.value = true
  try {
    const payload = {
      id: appInfo.value.id,
      appName: formData.appName,
      datasets: toDatasetRefs(selectedDatasets.value),
    }
    let res
    if (isAdmin.value) {
      res = await updateAppByAdmin(payload)
    } else {
      res = await updateApp(payload)
    }
    if (res.data.code === 0) {
      message.success('修改成功')
      await fetchAppInfo()
    } else {
      message.error('修改失败：' + res.data.message)
    }
  } catch (error) {
    console.error('修改失败：', error)
    message.error('修改失败')
  } finally {
    submitting.value = false
  }
}

const resetForm = () => {
  if (appInfo.value) {
    formData.appName = appInfo.value.appName || ''
    selectedDatasets.value = (appInfo.value.datasets || []).map(
      (d: API.AppDatasetVO) => `${d.dbName}.${d.schemaName}`
    )
  }
  formRef.value?.clearValidate()
}

const goToChat = () => {
  if (appInfo.value?.id) {
    router.push(`/app/chat/${appInfo.value.id}`)
  }
}

onMounted(() => {
  loadCandidates()
  fetchAppInfo()
})
</script>

<style scoped>
/* 页边距统一由全局 .page-shell 模板类提供（styles/theme.css），此处只保留表单居中约束 */
#appEditPage {
  max-width: 880px;
  margin: 0 auto;
}

.edit-card,
.info-card {
  background: var(--bg-surface);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-card);
  box-shadow: var(--shadow-sm);
}

.form-tip {
  font-size: 12px;
  color: var(--text-muted);
  margin-top: 4px;
}

:deep(.ant-descriptions-item-label) {
  background: var(--bg-subtle);
  color: var(--text-muted);
  font-size: 12px;
  font-weight: 500;
}

:deep(.ant-descriptions-item-content) {
  background: transparent;
  color: var(--text-primary);
}
</style>
