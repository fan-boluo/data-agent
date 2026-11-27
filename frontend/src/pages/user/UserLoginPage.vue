<template>
  <div id="userLoginPage">
    <div class="login-card">
      <h2 class="title">用户登录</h2>

      <a-form :model="formState" name="basic" autocomplete="off" @finish="handleSubmit">
        <a-form-item name="userAccount" :rules="[{ required: true, message: '请输入账号' }]">
          <a-input v-model:value="formState.userAccount" placeholder="请输入账号" size="large">
            <template #prefix>
              <UserOutlined class="input-icon" />
            </template>
          </a-input>
        </a-form-item>

        <a-form-item
          name="userPassword"
          :rules="[
            { required: true, message: '请输入密码' },
            { min: 8, message: '密码长度不能小于 8 位' },
          ]"
        >
          <a-input-password v-model:value="formState.userPassword" placeholder="请输入密码" size="large">
            <template #prefix>
              <LockOutlined class="input-icon" />
            </template>
          </a-input-password>
        </a-form-item>

        <div class="tips">
          没有账号
          <RouterLink to="/user/register">去注册</RouterLink>
        </div>

        <a-form-item>
          <a-button type="primary" html-type="submit" size="large" style="width: 100%">登录</a-button>
        </a-form-item>
      </a-form>
    </div>
  </div>
</template>

<script lang="ts" setup>
import { reactive } from 'vue'
import { userLogin } from '@/api/userController.ts'
import { useLoginUserStore } from '@/stores/loginUser.ts'
import { useRoute, useRouter } from 'vue-router'
import { message } from 'ant-design-vue'
import { LockOutlined, UserOutlined } from '@ant-design/icons-vue'

const formState = reactive<API.UserLoginRequest>({
  userAccount: '',
  userPassword: '',
})

const router = useRouter()
const route = useRoute()
const loginUserStore = useLoginUserStore()

const handleSubmit = async (values: any) => {
  const res = await userLogin(values)
  console.log(res);
  if (res.data.code === 0 && res.data.data) {
    const token = res.data.data
    localStorage.setItem('token', token)
    await loginUserStore.fetchLoginUser()
    message.success('登录成功')
    const redirect = typeof route.query.redirect === 'string' ? route.query.redirect : '/'
    router.replace(redirect)
  } else {
    message.error('登录失败，' + res.data.message)
  }
}
</script>

<style scoped>
#userLoginPage {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  min-height: calc(100vh - var(--header-height));
  padding: 24px clamp(32px, 8vw, 160px);
  position: relative;
  overflow: hidden;
  background: #f0f5ff url('@/assets/login-background.png') center / cover no-repeat;
}

.login-card {
  flex-shrink: 0;
  width: 100%;
  max-width: 420px;
  padding: 38px 38px 32px;
  background: rgba(255, 255, 255, 0.88);
  border: 1px solid rgba(255, 255, 255, 0.92);
  border-radius: 20px;
  box-shadow:
    0 24px 64px rgba(69, 106, 163, 0.16),
    0 4px 16px rgba(69, 106, 163, 0.06),
    inset 0 1px 0 rgba(255, 255, 255, 0.9);
  backdrop-filter: blur(18px) saturate(115%);
  -webkit-backdrop-filter: blur(18px) saturate(115%);
}

.title {
  margin: 0 0 30px;
  color: #243b5a;
  font-size: 26px;
  font-weight: 700;
  line-height: 1.35;
  letter-spacing: 0.04em;
  text-align: center;
}

.login-card :deep(.ant-form-item) {
  margin-bottom: 20px;
}

.login-card :deep(.ant-form-item:last-child) {
  margin-bottom: 0;
}

.login-card :deep(.ant-input-affix-wrapper) {
  min-height: 46px;
  padding-inline: 14px;
  background: rgba(247, 250, 255, 0.9);
  border: 1px solid #e1eaf6;
  border-radius: 12px;
  transition: border-color 0.2s ease, box-shadow 0.2s ease, background 0.2s ease;
}

.login-card :deep(.ant-input-affix-wrapper .ant-input) {
  color: #273b5b;
  background: transparent;
  border: 0;
  box-shadow: none;
}

.login-card :deep(.ant-input-affix-wrapper .ant-input::placeholder) {
  color: #9aaac0;
}

.login-card :deep(.ant-input-affix-wrapper:hover) {
  background: #ffffff;
  border-color: #b6cef2;
}

.login-card :deep(.ant-input-affix-wrapper-focused) {
  background: #ffffff;
  border-color: #78a9f8 !important;
  box-shadow: 0 0 0 3px rgba(59, 130, 246, 0.1) !important;
}

.login-card :deep(.ant-input-affix-wrapper-status-error) {
  background: #fffafa;
}

.login-card :deep(.ant-input-affix-wrapper-status-error.ant-input-affix-wrapper-focused) {
  border-color: #dc2626 !important;
  box-shadow: 0 0 0 3px rgba(220, 38, 38, 0.08) !important;
}

.input-icon {
  color: #8ca4c5;
  font-size: 15px;
}

.login-card :deep(.ant-btn-primary) {
  height: 46px;
  margin-top: 4px;
  border: none;
  border-radius: 12px;
  box-shadow: 0 10px 24px rgba(59, 130, 246, 0.22);
  font-size: 15px;
  font-weight: 600;
  letter-spacing: 0.12em;
  transition: transform 0.2s ease, box-shadow 0.2s ease;
}

.login-card :deep(.ant-btn-primary:not(:disabled):hover) {
  box-shadow: 0 12px 28px rgba(59, 130, 246, 0.28);
  transform: translateY(-1px);
}

.login-card :deep(.ant-btn-primary:not(:disabled):active) {
  transform: translateY(0);
}

.tips {
  margin: -4px 0 18px;
  color: #8b9bb0;
  font-size: 13px;
  text-align: right;
}

.tips a {
  margin-left: 4px;
  color: var(--accent-primary);
  font-weight: 500;
}

</style>
