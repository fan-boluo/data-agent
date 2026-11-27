<template>
  <div id="userRegisterPage">
    <div class="register-card">
      <h2 class="title">用户注册</h2>

      <a-form :model="formState" name="basic" autocomplete="off" @finish="handleSubmit">
        <a-form-item name="userAccount" :rules="[{ required: true, message: '请输入账号' }]">
          <a-input v-model:value="formState.userAccount" placeholder="请输入账号" size="large">
            <template #prefix>
              <UserOutlined class="input-icon" />
            </template>
          </a-input>
        </a-form-item>

        <a-form-item
          name="userName"
          :rules="[
            { required: true, whitespace: true, message: '请输入用户名' },
            { max: 20, message: '用户名不能超过20个字符' },
          ]"
        >
          <a-input v-model:value="formState.userName" placeholder="请输入用户名" size="large">
            <template #prefix>
              <IdcardOutlined class="input-icon" />
            </template>
          </a-input>
        </a-form-item>

        <a-form-item
          name="userPassword"
          :rules="[
            { required: true, message: '请输入密码' },
            { min: 8, message: '密码不能小于 8 位' },
          ]"
        >
          <a-input-password v-model:value="formState.userPassword" placeholder="请输入密码" size="large">
            <template #prefix>
              <LockOutlined class="input-icon" />
            </template>
          </a-input-password>
        </a-form-item>

        <a-form-item
          name="checkPassword"
          :rules="[
            { required: true, message: '请确认密码' },
            { min: 8, message: '密码不能小于 8 位' },
            { validator: validateCheckPassword },
          ]"
        >
          <a-input-password v-model:value="formState.checkPassword" placeholder="请确认密码" size="large">
            <template #prefix>
              <LockOutlined class="input-icon" />
            </template>
          </a-input-password>
        </a-form-item>

        <div class="tips">
          已有账号
          <RouterLink to="/user/login">去登录</RouterLink>
        </div>

        <a-form-item>
          <a-button type="primary" html-type="submit" size="large" :loading="loading" style="width: 100%">
            注册
          </a-button>
        </a-form-item>
      </a-form>
    </div>
  </div>
</template>

<script setup lang="ts">
import { useRouter } from 'vue-router'
import { userRegister } from '@/api/userController.ts'
import { message } from 'ant-design-vue'
import { reactive, ref } from 'vue'
import { IdcardOutlined, LockOutlined, UserOutlined } from '@ant-design/icons-vue'

const router = useRouter()
const loading = ref(false)

type RegisterFormState = API.UserRegisterRequest & {
  userName: string
}

const formState = reactive<RegisterFormState>({
  userAccount: '',
  userPassword: '',
  checkPassword: '',
  userName: '',
})

const validateCheckPassword = (rule: unknown, value: string, callback: (error?: Error) => void) => {
  if (value && value !== formState.userPassword) {
    callback(new Error('两次输入密码不一致'))
  } else {
    callback()
  }
}

const handleSubmit = async (values: RegisterFormState) => {
  const registerPayload: API.UserRegisterRequest = {
    userAccount: values.userAccount,
    userPassword: values.userPassword,
    checkPassword: values.checkPassword,
    userName: values.userName.trim(), // 用户名必填，去除首尾空白后提交
  }
  loading.value = true
  try {
    const res = await userRegister(registerPayload)
    if (res.data.code === 0) {
      message.success('注册成功')
      router.push({ path: '/user/login', replace: true })
    } else {
      message.error('注册失败，' + res.data.message)
    }
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
/* 与登录页共用背景图与卡片风格 */
#userRegisterPage {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  min-height: calc(100vh - var(--header-height));
  padding: 24px clamp(32px, 8vw, 160px);
  position: relative;
  overflow: hidden;
  background: #f0f5ff url('@/assets/login-background.png') center / cover no-repeat;
}

.register-card {
  flex-shrink: 0;
  width: 100%;
  max-width: 360px;
  padding: 26px 28px 22px;
  background: rgba(255, 255, 255, 0.88);
  border: 1px solid rgba(255, 255, 255, 0.92);
  border-radius: 18px;
  box-shadow:
    0 24px 64px rgba(69, 106, 163, 0.16),
    0 4px 16px rgba(69, 106, 163, 0.06),
    inset 0 1px 0 rgba(255, 255, 255, 0.9);
  backdrop-filter: blur(18px) saturate(115%);
  -webkit-backdrop-filter: blur(18px) saturate(115%);
}

.title {
  margin: 0 0 18px;
  color: #243b5a;
  font-size: 21px;
  font-weight: 700;
  line-height: 1.35;
  letter-spacing: 0.04em;
  text-align: center;
}

.register-card :deep(.ant-form-item) {
  margin-bottom: 13px;
}

.register-card :deep(.ant-form-item:last-child) {
  margin-bottom: 0;
}

.register-card :deep(.ant-input-affix-wrapper) {
  min-height: 38px;
  padding-inline: 12px;
  background: rgba(247, 250, 255, 0.9);
  border: 1px solid #e1eaf6;
  border-radius: 10px;
  transition: border-color 0.2s ease, box-shadow 0.2s ease, background 0.2s ease;
}

.register-card :deep(.ant-input-affix-wrapper .ant-input) {
  color: #273b5b;
  background: transparent;
  border: 0;
  box-shadow: none;
}

.register-card :deep(.ant-input-affix-wrapper .ant-input::placeholder) {
  color: #9aaac0;
}

.register-card :deep(.ant-input-affix-wrapper:hover) {
  background: #ffffff;
  border-color: #b6cef2;
}

.register-card :deep(.ant-input-affix-wrapper-focused) {
  background: #ffffff;
  border-color: #78a9f8 !important;
  box-shadow: 0 0 0 3px rgba(59, 130, 246, 0.1) !important;
}

.register-card :deep(.ant-input-affix-wrapper-status-error) {
  background: #fffafa;
}

.register-card :deep(.ant-input-affix-wrapper-status-error.ant-input-affix-wrapper-focused) {
  border-color: #dc2626 !important;
  box-shadow: 0 0 0 3px rgba(220, 38, 38, 0.08) !important;
}

.input-icon {
  color: #8ca4c5;
  font-size: 14px;
}

.register-card :deep(.ant-btn-primary) {
  height: 38px;
  margin-top: 0;
  border: none;
  border-radius: 10px;
  box-shadow: 0 10px 24px rgba(59, 130, 246, 0.22);
  font-size: 14px;
  font-weight: 600;
  letter-spacing: 0.12em;
  transition: transform 0.2s ease, box-shadow 0.2s ease;
}

.register-card :deep(.ant-btn-primary:not(:disabled):hover) {
  box-shadow: 0 12px 28px rgba(59, 130, 246, 0.28);
  transform: translateY(-1px);
}

.register-card :deep(.ant-btn-primary:not(:disabled):active) {
  transform: translateY(0);
}

.tips {
  margin: -2px 0 12px;
  color: #8b9bb0;
  font-size: 12px;
  text-align: right;
}

.tips a {
  margin-left: 4px;
  color: var(--accent-primary);
  font-weight: 500;
}
</style>
