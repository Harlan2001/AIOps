<script setup lang="ts">
import { computed, ref } from 'vue'
import { account, logout, session } from '@/stores/account'
import { http } from '@/api/client'

const LAST_USER_KEY = 'aiops.last-username'

function readSavedName() {
  try {
    return localStorage.getItem(LAST_USER_KEY) || ''
  } catch {
    return ''
  }
}

const initialSaved = readSavedName()
const name = ref(initialSaved)
const remember = ref(!!initialSaved)
const password = ref('')
const next = ref('')
const confirmNext = ref('')
const busy = ref(false)
const tip = ref('')

const passwordValid = computed(() => next.value.length >= 10)

function retry() {
  void session()
}

async function submit() {
  if (busy.value) return
  tip.value = ''
  if (account.change) {
    if (!passwordValid.value) {
      tip.value = '新密码长度至少为 10 位'
      return
    }
    if (next.value !== confirmNext.value) {
      tip.value = '两次输入的新密码不一致'
      return
    }
  }
  busy.value = true
  try {
    if (account.change) {
      await http.post('/v1/workspace/password', { current: password.value, new: next.value })
      password.value = ''
      next.value = ''
      confirmNext.value = ''
      await session()
    } else {
      const trimmed = name.value.trim()
      await http.post('/v1/workspace/login', { name: trimmed, password: password.value })
      try {
        if (remember.value && trimmed) localStorage.setItem(LAST_USER_KEY, trimmed)
        else localStorage.removeItem(LAST_USER_KEY)
      } catch {
        // 忽略本地存储受限场景
      }
      password.value = ''
      await session()
    }
  } catch (e) {
    tip.value = e instanceof Error ? e.message : '操作失败，请核对账号与密码'
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <main class="login-page">
    <form class="login-card" @submit.prevent="submit">
      <div class="brand-bar">
        <span class="brand-icon" aria-hidden="true">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#111" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">
            <path d="M3 12h4l2.5-6 3 12 2.5-6h4" />
          </svg>
        </span>
        <span class="brand-title">AIOps 智能运维工作台</span>
        <span class="env-pill">内网工作区</span>
      </div>

      <div class="login-head">
        <h1>{{ account.change ? '设置新密码' : '登录工作台' }}</h1>
        <p>{{ account.change ? '首次登录请修改初始密码，保存后请使用新密码重新登录。' : '使用运维账号登录，将自动进入上次使用的监控平台。' }}</p>
      </div>

      <template v-if="account.ready">
        <div v-if="!account.change" class="field">
          <label for="login-username">账号</label>
          <a-input
            id="login-username"
            v-model:value="name"
            autocomplete="username"
            placeholder="请输入运维账号"
            required
          />
        </div>

        <div class="field">
          <label for="login-password">{{ account.change ? '当前密码' : '密码' }}</label>
          <a-input-password
            id="login-password"
            v-model:value="password"
            :placeholder="account.change ? '请输入初始密码' : '请输入密码'"
            autocomplete="current-password"
            required
          />
        </div>

        <template v-if="account.change">
          <div class="field">
            <label for="login-new-password">新密码</label>
            <a-input-password
              id="login-new-password"
              v-model:value="next"
              placeholder="至少 10 位字符"
              autocomplete="new-password"
              required
            />
          </div>
          <div class="field">
            <label for="login-confirm-password">确认新密码</label>
            <a-input-password
              id="login-confirm-password"
              v-model:value="confirmNext"
              placeholder="再次输入新密码"
              autocomplete="new-password"
              required
            />
          </div>
        </template>

        <div v-else class="options-row">
          <a-checkbox v-model:checked="remember">记住账号</a-checkbox>
        </div>

        <a-button type="primary" html-type="submit" class="submit-btn" :loading="busy">
          {{ account.change ? '保存新密码' : '登录' }}
        </a-button>

        <a-button v-if="account.change" type="text" class="logout-btn" @click="logout">
          退出登录
        </a-button>
      </template>

      <p v-if="account.error || tip" class="login-error" role="alert">{{ account.error || tip }}</p>
      <a-button v-if="account.error" @click="retry">重新连接</a-button>
      <p v-else-if="!account.ready" class="connecting">正在连接本机服务…</p>

      <p class="login-foot">首次登录须修改初始密码 · 仅授权内网工作台访问</p>
    </form>
  </main>
</template>

<style scoped>
.login-page {
  display: grid;
  place-items: center;
  min-height: 100dvh;
  padding: 20px;
  background: radial-gradient(circle at 50% 28%, rgba(255, 159, 67, 0.06), transparent 46%), var(--page-bg);
}

.login-card {
  display: grid;
  gap: 14px;
  width: min(372px, 100%);
  padding: 26px 26px 22px;
  border: 1px solid var(--border);
  border-radius: 12px;
  background: var(--surface);
  box-shadow: 0 20px 56px rgba(0, 0, 0, 0.55);
}

.brand-bar {
  display: flex;
  align-items: center;
  gap: 9px;
}

.brand-icon {
  width: 26px;
  height: 26px;
  border-radius: 7px;
  background: var(--accent);
  display: grid;
  place-items: center;
  flex: none;
}

.brand-title {
  font-size: 13.5px;
  font-weight: 600;
  color: var(--text-primary);
}

.env-pill {
  margin-left: auto;
  padding: 2px 7px;
  border-radius: 5px;
  border: 1px solid var(--border);
  background: var(--surface-subtle);
  color: var(--text-secondary);
  font-size: 11px;
}

.login-head h1 {
  margin: 4px 0 4px;
  font-size: 19px;
  font-weight: 600;
  color: var(--text-primary);
}

.login-head p {
  margin: 0;
  font-size: 12px;
  color: var(--text-secondary);
  line-height: 1.55;
}

.field {
  display: grid;
  gap: 5px;
}

.field label {
  font-size: 12px;
  color: var(--text-secondary);
  font-weight: 500;
}

.options-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: -2px;
}

.submit-btn {
  height: 34px;
  margin-top: 2px;
  font-size: 13px;
}

.logout-btn {
  color: var(--text-secondary);
}

.login-error {
  margin: 0;
  padding: 8px 10px;
  border-radius: 7px;
  background: var(--danger-soft);
  color: var(--danger);
  font-size: 12px;
}

.connecting {
  margin: 4px 0;
  color: var(--text-secondary);
  font-size: 12.5px;
  text-align: center;
}

.login-foot {
  margin: 4px 0 0;
  padding-top: 10px;
  border-top: 1px solid var(--border-soft);
  color: var(--text-muted);
  font-size: 11px;
  text-align: center;
}
</style>
