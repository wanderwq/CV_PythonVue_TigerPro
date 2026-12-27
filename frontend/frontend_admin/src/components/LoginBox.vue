<template>
  <section class="login-box" :class="{ shake: shaking }" aria-labelledby="login-box-title">
    <header class="box-head">
      <h2 id="login-box-title" class="box-title">登录云平台</h2>
      <p class="box-desc">使用服务商开通的云平台账号登录，盒子使用本机账号</p>
    </header>

    <el-form
      ref="formRef"
      :model="form"
      :rules="rules"
      class="login-form"
      label-position="top"
      @submit.prevent="onSubmit"
    >
      <el-form-item label="用户名" prop="username">
        <el-input
          v-model="form.username"
          placeholder="请输入用户名"
          autocomplete="username"
          :prefix-icon="User"
          class="platform-input"
        />
      </el-form-item>
      <el-form-item label="密码" prop="password">
        <el-input
          v-model="form.password"
          type="password"
          placeholder="请输入密码"
          autocomplete="current-password"
          show-password
          :prefix-icon="Lock"
          class="platform-input"
        />
      </el-form-item>

      <button class="submit-btn" type="submit" :disabled="loading">
        <span v-if="!loading" class="btn-label">登录</span>
        <span v-if="loading" class="sr-only">登录中</span>
      </button>
    </el-form>

    <div v-if="registrationOpen" class="box-meta">
      <span>没有账号？</span>
      <router-link to="/register" class="link">注册新账号</router-link>
    </div>
    <div v-else class="box-meta">没有云平台账号？请联系服务商开通</div>
  </section>
</template>

<script setup>
import { ref, reactive, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { User, Lock } from '@element-plus/icons-vue'

import { login, canRegister } from '../api/auth'
import { useUserStore } from '../store/user'

const registrationOpen = ref(false)
onMounted(async () => { registrationOpen.value = await canRegister() })

const router = useRouter()
const route = useRoute()
const store = useUserStore()

/** 门户深链：仅允许站内相对路径（可含 query），防止开放重定向 */
function safeRedirect(raw) {
  const value = Array.isArray(raw) ? raw[0] : raw
  if (typeof value !== 'string') return '/index'
  let path = value.trim()
  try {
    path = decodeURIComponent(path)
  } catch {
    /* keep raw */
  }
  if (!path.startsWith('/') || path.startsWith('//') || path.includes('://')) return '/index'
  return path
}

const formRef = ref(null)
const loading = ref(false)
const shaking = ref(false)

const form = reactive({ username: '', password: '' })
const rules = {
  username: [{ required: true, message: '请输入用户名', trigger: 'blur' }],
  password: [{ required: true, message: '请输入密码', trigger: 'blur' }],
}

async function onSubmit() {
  if (loading.value) return
  try {
    await formRef.value.validate()
  } catch {
    return
  }
  loading.value = true
  try {
    const res = await login(form)
    store.setToken(res.data.token)
    await store.loadInfo()
    ElMessage.success('登录成功')
    router.push(safeRedirect(route.query.redirect))
  } catch {
    shaking.value = true
    setTimeout(() => (shaking.value = false), 600)
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.login-box { width:100%; max-width:380px; }
.box-title { margin:0; font-size:30px; font-weight:650; }
.box-desc { font-size:15px; margin:12px 0 38px; color:var(--secondary); }
.login-form .el-form-item { margin-bottom:26px; }
.login-form :deep(.el-form-item__label) { color:inherit; font-size:15px; font-weight:550; }
.login-form :deep(.el-form-item__label::before) { display:none; }
.platform-input { --el-input-bg-color:var(--input); --el-input-text-color:currentColor; color:inherit;
  --el-input-height:48px; --el-input-border-color:var(--line); --el-input-focus-border-color:var(--accent);
  --el-input-placeholder-color:var(--secondary); --el-input-icon-color:var(--secondary); font-size:15px; }
.platform-input :deep(.el-input__wrapper) { padding:0 15px; border-radius:8px; }
.submit-btn { border:0; width:100%; height:48px; background:#115ed6; color:white; font-size:16px; font-weight:600; cursor:pointer;
  display:grid; place-items:center; border-radius:8px; margin-top:32px; }
.submit-btn:hover { background:#0d4ebc; }
.submit-btn:disabled { opacity:.75; cursor:wait; }
.box-meta { margin-top:26px; color:var(--secondary); font-size:14px; text-align:center; }
.link { text-decoration:none; color:var(--accent); font-weight:550; }
.link:hover { text-decoration:underline; }
.shake { animation:shake .28s ease; }
@keyframes shake { 25%,75% { transform:translateX(4px) } 50% { transform:translateX(-4px) } }
@media(prefers-reduced-motion:reduce) { .shake { animation:none } }
</style>
