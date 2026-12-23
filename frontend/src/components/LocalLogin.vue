<script setup lang="ts">
import { ref } from 'vue'
import { account, logout } from '@/stores/account'
import { http } from '@/api/client'
function retry() { location.reload() }
const name = ref('admin')
const password = ref('')
const next = ref('')
const busy = ref(false)
const tip = ref('')
async function submit() {
  if (busy.value) return
  busy.value = true
  tip.value = ''
  try {
    if (account.change) {
      await http.post('/v1/workspace/password', {current:password.value, new:next.value})
      location.replace('/')
    } else {
      await http.post('/v1/workspace/login', {name:name.value, password:password.value})
      localStorage.removeItem('aiops.monitor-platform')
      location.reload()
    }
  } catch (e) { tip.value = e instanceof Error ? e.message : '操作失败' }
  finally { busy.value = false }
}
</script>
<template>
  <main class="login">
    <form @submit.prevent="submit">
      <small>AIOps / 内网工作台</small>
      <h1>{{ account.change ? '设置新密码' : '登录工作台' }}</h1>
      <template v-if="account.ready">
        <a-input v-if="!account.change" v-model:value="name" autocomplete="username" placeholder="账号" required />
        <p v-else>首次使用请修改初始密码，保存后重新登录。</p>
        <a-input-password v-model:value="password" placeholder="当前密码" autocomplete="current-password" required />
        <a-input-password v-if="account.change" v-model:value="next" placeholder="新密码，至少 10 位" autocomplete="new-password" required />
        <a-button type="primary" html-type="submit" :loading="busy">{{ account.change ? '保存新密码' : '登录' }}</a-button>
        <a-button v-if="account.change" type="text" @click="logout">退出登录</a-button>
      </template>
      <p v-if="account.error || tip" role="alert">{{ account.error || tip }}</p>
      <a-button v-if="account.error" @click="retry">重新连接</a-button>
      <p v-else-if="!account.ready">正在连接本机服务…</p>
    </form>
  </main>
</template>
<style scoped>
.login {display:grid; place-items:center;min-height:100dvh}
form {display:grid;gap:16px;width:min(390px,92vw);padding:34px;border:1px solid #333;border-radius:14px;background:#171717}
h1 {font-size:24px} small {color:#a6aea9} [role=alert]{color:#ff9999}
</style>
