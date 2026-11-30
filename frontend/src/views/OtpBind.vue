<!-- frontend/src/views/OtpBind.vue —— 管理端 2FA 绑定 / 校验 -->
<template>
  <div class="otp-page">
    <div class="otp-card">
      <h1 class="otp-title">{{ isSetup ? '绑定动态验证码' : '输入动态验证码' }}</h1>
      <p class="otp-sub" v-if="isSetup">
        管理端账号需强制开启二次验证。请用 Google Authenticator / 微信小程序验证器扫描下方二维码。
      </p>
      <p class="otp-sub" v-else>请输入验证器上的 6 位动态码</p>

      <div v-if="isSetup" class="otp-qr">
        <div v-if="!secret" class="otp-loading">正在生成密钥…</div>
        <template v-else>
          <img v-if="qrUrl" :src="qrUrl" class="otp-qr-img" alt="OTP 二维码" />
          <p class="otp-secret">手动输入密钥：<code>{{ secret }}</code></p>
        </template>
      </div>

      <input
        v-model="code"
        class="otp-input"
        inputmode="numeric"
        maxlength="6"
        placeholder="6 位动态码"
        @keyup.enter="submit"
      />
      <p v-if="error" class="otp-err">{{ error }}</p>

      <button class="otp-btn" :disabled="loading || code.length !== 6" @click="submit">
        {{ loading ? '校验中…' : (isSetup ? '完成绑定并登录' : '验证并登录') }}
      </button>

      <p class="otp-back" @click="$router.replace('/login')">返回登录</p>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import api from '../api'
import { useUserStore } from '../store/user'

const router = useRouter()
const userStore = useUserStore()

const ticket = ref(sessionStorage.getItem('otp_ticket') || '')
const isSetup = ref((sessionStorage.getItem('otp_mode') || 'verify') === 'setup')
const role = ref(sessionStorage.getItem('otp_role') || 'ops')

const secret = ref('')
const qrUrl = ref('')
const code = ref('')
const error = ref('')
const loading = ref(false)

const HOME = {
  ops: '/admin/dash',
  gov: '/admin/dash',
  hq_ops: '/admin/dash',
  city_gov: '/admin/dash',
  city_ops: '/admin/dash'
}

onMounted(async () => {
  if (!ticket.value) return router.replace('/login')
  if (!isSetup.value) return
  try {
    const res = await api.post('/auth/2fa/setup', { otp_ticket: ticket.value })
    secret.value = res.data?.secret || ''
    // 用公开二维码接口把 otpauth URI 转成图片，避免引额外依赖
    qrUrl.value = `https://api.qrserver.com/v1/create-qr-code/?size=180x180&data=${encodeURIComponent(res.data?.otpauth_uri || '')}`
  } catch (err) {
    error.value = err.response?.data?.detail || '生成密钥失败，请返回重新登录'
  }
})

const submit = async () => {
  if (code.value.length !== 6) return
  loading.value = true
  error.value = ''
  try {
    const res = await api.post('/auth/2fa/verify', { otp_ticket: ticket.value, otp_code: code.value })
    userStore.setLogin(res.data, role.value)
    sessionStorage.removeItem('otp_ticket')
    sessionStorage.removeItem('otp_mode')
    sessionStorage.removeItem('otp_role')
    window.$toast && window.$toast('验证通过')
    router.replace(HOME[role.value] || '/worker/home')
  } catch (err) {
    error.value = err.response?.data?.detail || '动态码错误'
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.otp-page { min-height: 100vh; background: #f0f4f8; display: flex; align-items: center; justify-content: center; padding: 30px; }
.otp-card { width: 100%; max-width: 380px; background: #fff; border-radius: 16px; padding: 28px 24px; box-shadow: 0 8px 30px rgba(31, 79, 143, 0.08); }
.otp-title { font-size: 20px; font-weight: 800; color: #1f2937; }
.otp-sub { font-size: 13px; color: #6b7280; line-height: 1.7; margin: 10px 0 18px; }
.otp-qr { text-align: center; margin-bottom: 16px; }
.otp-qr-img { width: 180px; height: 180px; }
.otp-loading { font-size: 13px; color: #9ca3af; padding: 20px 0; }
.otp-secret { font-size: 12px; color: #6b7280; margin-top: 8px; word-break: break-all; }
.otp-secret code { background: #f3f4f6; padding: 2px 6px; border-radius: 4px; }
.otp-input { width: 100%; height: 52px; border: 1px solid #e5e7eb; border-radius: 10px; text-align: center; font-size: 24px; letter-spacing: 8px; font-weight: 700; outline: none; }
.otp-input:focus { border-color: #2563eb; }
.otp-err { color: #ef4444; font-size: 13px; margin-top: 8px; }
.otp-btn { margin-top: 18px; width: 100%; height: 50px; border: none; border-radius: 10px; background: #2563eb; color: #fff; font-size: 16px; font-weight: 800; }
.otp-btn:disabled { opacity: 0.5; }
.otp-back { margin-top: 16px; text-align: center; font-size: 13px; color: #6b7280; cursor: pointer; }
</style>
