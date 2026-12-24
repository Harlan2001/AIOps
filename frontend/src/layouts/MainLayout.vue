<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  MenuOutlined,
  ReloadOutlined,
  ArrowLeftOutlined,
  KeyOutlined,
  UserAddOutlined,
  SettingOutlined,
  LogoutOutlined,
  UpOutlined,
} from '@ant-design/icons-vue'
import { message } from 'ant-design-vue'

import ConversationNav from './ConversationNav.vue'
import { useConversations } from '@/stores/conversations'
import PlatformSettings from '@/components/PlatformSettings.vue'
import AccountSettings from '@/components/AccountSettings.vue'
import PlatformBrand from './PlatformBrand.vue'
import { useHealthStore } from '@/stores/health'
import { usePlatformStore } from '@/stores/platform'
import { account, logout } from '@/stores/account'
import { http } from '@/api/client'

const demo = import.meta.env.DEV && import.meta.env.MODE === 'demo'
const route = useRoute()
const router = useRouter()
const health = useHealthStore()
const sessions = useConversations()
const platform = usePlatformStore()

const returnLabel = ref('')
watch(
  () => [route.fullPath, platform.platform, sessions.current.id],
  () => {
    const { originPlatform, originThread, originLabel, back } = history.state ?? {}
    const valid = originPlatform === platform.platform && (!originThread || originThread === sessions.current.id)
    returnLabel.value = valid && back ? originLabel : ''
  },
  { immediate: true },
)

const showContextBar = computed(() => Boolean(returnLabel.value || route.name === 'batch' || demo))

function backToSource() {
  if (returnLabel.value) router.back()
  else void router.replace({ name: 'realtime', query: { view: 'history' } })
}

const settingsOpen = ref(false)
const mobileOpen = ref(false)
const accountMenuOpen = ref(false)
const passwordOpen = ref(false)
const userModalOpen = ref(false)

const currentPwd = ref('')
const nextPwd = ref('')
const confirmPwd = ref('')
const pwdBusy = ref(false)
const pwdError = ref('')

const displayName = computed(() => (account.enabled && account.name ? account.name : '本机工作台'))
const avatarLetter = computed(() => displayName.value.slice(0, 1).toUpperCase())
const roleLabel = computed(() => (!account.enabled ? '离线' : account.admin ? '管理员' : '运维'))

function openPasswordModal() {
  accountMenuOpen.value = false
  mobileOpen.value = false
  currentPwd.value = ''
  nextPwd.value = ''
  confirmPwd.value = ''
  pwdError.value = ''
  passwordOpen.value = true
}

function openCreateUserModal() {
  accountMenuOpen.value = false
  mobileOpen.value = false
  userModalOpen.value = true
}

function openPreferences() {
  accountMenuOpen.value = false
  mobileOpen.value = false
  settingsOpen.value = true
}

async function submitPassword() {
  if (pwdBusy.value) return
  pwdError.value = ''
  if (!currentPwd.value) {
    pwdError.value = '请输入当前密码'
    return
  }
  if (nextPwd.value.length < 10) {
    pwdError.value = '新密码长度至少为 10 位'
    return
  }
  if (nextPwd.value !== confirmPwd.value) {
    pwdError.value = '两次输入的新密码不一致'
    return
  }
  pwdBusy.value = true
  try {
    await http.post('/v1/workspace/password', { current: currentPwd.value, new: nextPwd.value })
    message.success('密码已修改，请使用新密码重新登录')
    passwordOpen.value = false
    location.replace('/')
  } catch (e) {
    pwdError.value = e instanceof Error ? e.message : '修改密码失败，请核对当前密码'
  } finally {
    pwdBusy.value = false
  }
}

const badgeStatus = computed<'processing' | 'success' | 'warning' | 'error'>(() => {
  if (health.loading && !health.data) return 'processing'
  if (health.error || !health.data) return 'error'
  return health.isDegraded ? 'warning' : 'success'
})

const badgeText = computed(() => {
  if (health.loading && !health.data) return '检查服务状态'
  if (health.error) return '健康检查失败'
  if (!health.data) return '状态未知'
  return health.isDegraded ? '服务在线 · 诊断库不可达' : '服务正常 · 诊断库可达'
})

function formatHealthTime(value?: string) {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN', { hour12: false })
}

const POLL_INTERVAL = 30000
let timer: ReturnType<typeof setInterval> | null = null

onMounted(() => {
  void health.refresh()
  timer = setInterval(() => void health.refresh(), POLL_INTERVAL)
})

watch(
  [() => route.name, () => platform.platform],
  ([, current], [, previous]) => {
    if (current !== previous) health.data = null
    mobileOpen.value = false
    void health.refresh()
  },
)

onBeforeUnmount(() => {
  if (timer !== null) clearInterval(timer)
})
</script>

<template>
  <PlatformSettings v-if="settingsOpen" @close="settingsOpen = false" />
  <a class="skip-link" href="#main-content">跳转到主要内容</a>
  <a-layout class="app-layout" :style="{ '--context-bar-height': showContextBar ? '36px' : '0px' }">
    <aside class="desktop-sider">
      <div class="brand-shell">
        <PlatformBrand />
      </div>

      <ConversationNav :key="platform.platform" @close="mobileOpen = false" />

      <div class="sider-footer">
        <a-popover v-model:open="accountMenuOpen" placement="topLeft" trigger="click" overlay-class-name="account-popover">
          <template #content>
            <div class="account-menu">
              <div class="account-head">
                <strong>{{ displayName }}</strong>
                <small v-if="account.enabled">{{ roleLabel }} · 已授权 {{ account.platforms.join(' / ') || '无' }}</small>
                <small v-else>未启用账号登录 · 仅本机标签页模式</small>
              </div>
              <div class="menu-items">
                <button v-if="account.enabled" type="button" @click="openPasswordModal">
                  <KeyOutlined />修改登录密码
                </button>
                <button v-if="account.enabled && account.admin" type="button" @click="openCreateUserModal">
                  <UserAddOutlined />新增运维账号
                </button>
                <button type="button" @click="openPreferences">
                  <SettingOutlined />{{ account.enabled ? '切换平台与设置' : '平台与标注署名' }}
                </button>
              </div>
              <div v-if="account.enabled" class="menu-danger">
                <button type="button" @click="logout">
                  <LogoutOutlined />退出登录
                </button>
              </div>
            </div>
          </template>
          <button type="button" class="account-pill" title="账号与设置" aria-label="账号与设置">
            <span class="account-avatar">{{ avatarLetter }}</span>
            <span class="account-name">{{ displayName }}</span>
            <span class="account-role">{{ roleLabel }}</span>
            <UpOutlined class="account-chev" />
          </button>
        </a-popover>

        <a-popover placement="topLeft" trigger="click" overlay-class-name="health-popover">
          <template #title>服务健康详情</template>
          <template #content>
            <dl class="health-details">
              <div><dt>诊断库端口</dt><dd>{{ health.data?.gauss.msg || health.error || '暂无信息' }}</dd></div>
              <div><dt>规则数量</dt><dd>{{ health.data?.rules_count ?? '—' }}</dd></div>
              <div><dt>噪音关键词</dt><dd>{{ health.data?.noise_keywords ?? '—' }}</dd></div>
              <div><dt>服务时间</dt><dd>{{ formatHealthTime(health.data?.time) }}</dd></div>
            </dl>
            <a-button size="small" :loading="health.loading" @click="health.refresh">
              <ReloadOutlined /> 重新检查
            </a-button>
          </template>
          <button type="button" class="health-button" :aria-label="`服务状态：${badgeText}`">
            <span class="health-dot" :class="`tone-${badgeStatus}`" />
            <span class="health-text">{{ badgeText }}</span>
          </button>
        </a-popover>
      </div>
    </aside>

    <a-layout class="workspace-layout">
      <header class="mobile-header">
        <a-button
          type="text"
          class="mobile-toggle"
          aria-label="打开导航"
          @click="mobileOpen = true"
        >
          <MenuOutlined />
        </a-button>
        <PlatformBrand compact />
      </header>

      <nav v-if="showContextBar" class="workspace-context" aria-label="当前功能位置">
        <button v-if="returnLabel || route.name === 'batch'" class="return" @click="backToSource">
          <ArrowLeftOutlined /> 返回{{ returnLabel || '诊断历史' }}
        </button>
        <span v-if="demo" class="demo-note">演示环境 · 模拟数据</span>
      </nav>

      <a-content class="app-content">
        <main id="main-content" class="page-shell" tabindex="-1">
          <router-view v-slot="{ Component }" :key="platform.platform">
            <transition name="page" mode="out-in">
              <component :is="Component" :key="route.name === 'diagnose' ? sessions.current.id : String(route.name)" />
            </transition>
          </router-view>
        </main>
      </a-content>
    </a-layout>
  </a-layout>

  <a-drawer
    v-model:open="mobileOpen"
    placement="left"
    :width="260"
    :closable="false"
    class="mobile-nav-drawer"
  >
    <div class="mobile-brand">
      <PlatformBrand />
    </div>
    <ConversationNav :key="platform.platform" @close="mobileOpen = false" />
    <div class="mobile-footer">
      <button type="button" class="account-pill" aria-label="设置" @click="openPreferences">
        <span class="account-avatar">{{ avatarLetter }}</span>
        <span class="account-name">{{ displayName }}</span>
        <span class="account-role">{{ roleLabel }}</span>
      </button>
      <div class="mobile-account-actions" v-if="account.enabled">
        <a-button size="small" @click="openPasswordModal">改密</a-button>
        <a-button v-if="account.admin" size="small" @click="openCreateUserModal">新增账号</a-button>
        <a-button size="small" danger @click="logout">退出</a-button>
      </div>
    </div>
  </a-drawer>

  <a-modal
    v-model:open="passwordOpen"
    title="修改登录密码"
    :confirm-loading="pwdBusy"
    ok-text="保存新密码"
    cancel-text="取消"
    :width="400"
    @ok="submitPassword"
  >
    <a-form layout="vertical" @submit.prevent="submitPassword">
      <a-alert v-if="pwdError" type="error" show-icon :message="pwdError" style="margin-bottom: 12px" />
      <a-form-item label="当前密码" required>
        <a-input-password v-model:value="currentPwd" autocomplete="current-password" placeholder="请输入当前密码" />
      </a-form-item>
      <a-form-item label="新密码" required>
        <a-input-password v-model:value="nextPwd" autocomplete="new-password" placeholder="至少 10 位字符" />
      </a-form-item>
      <a-form-item label="确认新密码" required>
        <a-input-password v-model:value="confirmPwd" autocomplete="new-password" placeholder="请再次输入新密码" />
      </a-form-item>
    </a-form>
  </a-modal>

  <a-modal
    v-model:open="userModalOpen"
    title="新增运维账号"
    :footer="null"
    :width="440"
  >
    <AccountSettings embedded />
  </a-modal>
</template>

<style scoped>
.demo-note {
  margin-left: auto;
  font-size: 11.5px;
  color: var(--accent);
  white-space: nowrap;
}

.skip-link {
  position: fixed;
  top: 8px;
  left: 8px;
  z-index: 2000;
  padding: 8px 14px;
  color: #111;
  background: var(--accent);
  border-radius: 7px;
  transform: translateY(-160%);
}

.skip-link:focus {
  transform: translateY(0);
}

.app-layout {
  display: flex;
  width: 100%;
  min-height: 100vh;
  flex-direction: row;
  background: var(--page-bg);
}

.desktop-sider {
  --sidebar-width: 212px;
  display: flex;
  flex-direction: column;
  flex: 0 0 var(--sidebar-width);
  width: var(--sidebar-width) !important;
  min-width: var(--sidebar-width) !important;
  max-width: var(--sidebar-width) !important;
  position: sticky !important;
  top: 0;
  z-index: 30;
  height: 100vh;
  overflow: hidden;
  background: var(--sider-bg) !important;
  border-right: 1px solid var(--border);
}

.brand-shell {
  padding: 10px 10px 4px;
}

.sider-footer,
.mobile-footer {
  flex: none;
  display: flex;
  flex-direction: column;
  padding: 10px;
  gap: 6px;
  border-top: 1px solid var(--border-soft);
}

.account-pill {
  display: flex;
  width: 100%;
  min-width: 0;
  align-items: center;
  gap: 8px;
  padding: 6px 8px;
  border: 1px solid var(--border-soft);
  border-radius: 8px;
  background: var(--surface);
  color: var(--text-primary);
  cursor: pointer;
  transition: background 140ms ease, border-color 140ms ease;
}

.account-pill:hover {
  background: var(--surface-hover);
  border-color: var(--border);
}

.account-avatar {
  width: 23px;
  height: 23px;
  border-radius: 50%;
  background: var(--surface-selected);
  border: 1px solid var(--border-strong);
  display: grid;
  place-items: center;
  font-size: 11px;
  font-weight: 600;
  color: var(--text-primary);
  flex: none;
}

.account-name {
  flex: 1;
  min-width: 0;
  font-size: 12px;
  font-weight: 500;
  text-align: left;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.account-role {
  padding: 1px 5px;
  border-radius: 4px;
  background: var(--surface-2);
  border: 1px solid var(--border);
  color: var(--text-secondary);
  font-size: 10.5px;
  flex: none;
}

.account-chev {
  font-size: 10px;
  color: var(--text-muted);
  flex: none;
}

.account-menu {
  width: 218px;
  display: grid;
  gap: 6px;
}

.account-head {
  padding: 2px 6px 8px;
  border-bottom: 1px solid var(--border-soft);
}

.account-head strong {
  display: block;
  font-size: 13px;
  color: var(--text-primary);
}

.account-head small {
  display: block;
  margin-top: 2px;
  font-size: 11px;
  color: var(--text-muted);
}

.menu-items,
.menu-danger {
  display: grid;
  gap: 2px;
}

.menu-danger {
  padding-top: 6px;
  border-top: 1px solid var(--border-soft);
}

.account-menu button {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  padding: 7px 8px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--text-secondary);
  font-size: 12.5px;
  cursor: pointer;
  text-align: left;
}

.account-menu button:hover {
  background: var(--surface-hover);
  color: var(--text-primary);
}

.menu-danger button {
  color: var(--danger);
}

.menu-danger button:hover {
  background: var(--danger-soft);
  color: var(--danger);
}

.health-button {
  display: flex;
  width: 100%;
  min-width: 0;
  padding: 4px 8px;
  gap: 7px;
  align-items: center;
  color: var(--text-muted);
  background: transparent;
  border: 0;
  border-radius: 6px;
  cursor: pointer;
  font-size: 11px;
}

.health-button:hover {
  color: var(--text-secondary);
  background: var(--surface-hover);
}

.health-text {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.health-dot {
  width: 6px;
  height: 6px;
  flex: none;
  background: var(--text-muted);
  border-radius: 50%;
}

.health-dot.tone-success {
  background: var(--success);
  box-shadow: 0 0 0 0 rgba(75, 227, 181, 0.45);
  animation: health-pulse 2.8s ease-out infinite;
}
.health-dot.tone-warning { background: var(--warning); }
.health-dot.tone-error { background: var(--danger); }
.health-dot.tone-processing { background: var(--blue-text); }

@keyframes health-pulse {
  0% { box-shadow: 0 0 0 0 rgba(75, 227, 181, 0.45); }
  70% { box-shadow: 0 0 0 5px rgba(75, 227, 181, 0); }
  100% { box-shadow: 0 0 0 0 rgba(75, 227, 181, 0); }
}

.workspace-layout {
  width: 0;
  min-width: 0;
  flex: 1 1 auto;
  background: var(--page-bg);
}

.mobile-header,
.mobile-toggle {
  display: none;
}

.mobile-account-actions {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}

.health-details {
  width: min(320px, 72vw);
  margin: 0 0 10px;
  font-size: 12px;
}

.health-details > div {
  display: grid;
  grid-template-columns: 82px minmax(0, 1fr);
  gap: 10px;
  padding: 5px 0;
}

.health-details dt {
  color: var(--text-muted);
}

.health-details dd {
  margin: 0;
  color: var(--text-primary);
  overflow-wrap: anywhere;
}

.workspace-context {
  position: sticky;
  top: 0;
  z-index: 18;
  display: flex;
  height: 36px;
  padding: 0 22px;
  gap: 10px;
  align-items: center;
  background: rgba(9, 9, 9, 0.88);
  border-bottom: 1px solid var(--border-soft);
  backdrop-filter: blur(10px);
}

.return {
  flex: none;
  display: flex;
  gap: 6px;
  align-items: center;
  padding: 3px 8px;
  border: 1px solid var(--border);
  border-radius: 6px;
  color: var(--text-primary);
  background: var(--surface);
  cursor: pointer;
  font-size: 12px;
}

.return:hover {
  background: var(--surface-hover);
}

.app-content {
  min-width: 0;
  padding: 16px 22px 20px;
}

.page-enter-active,
.page-leave-active {
  transition: opacity 170ms cubic-bezier(0.22, 1, 0.36, 1), transform 170ms cubic-bezier(0.22, 1, 0.36, 1);
}

.page-enter-from {
  opacity: 0;
  transform: translateY(5px);
}

.page-leave-to {
  opacity: 0;
  transform: translateY(-2px);
}

@media (max-width: 1023px) {
  .desktop-sider {
    display: none !important;
  }

  .mobile-header {
    position: sticky;
    top: 0;
    z-index: 20;
    display: flex;
    height: 50px;
    padding: 0 12px;
    gap: 6px;
    align-items: center;
    background: color-mix(in srgb, var(--sider-bg) 92%, transparent);
    border-bottom: 1px solid var(--border-soft);
    backdrop-filter: blur(12px);
  }

  .mobile-toggle {
    display: inline-flex;
  }

  .workspace-context {
    top: 50px;
    padding: 0 16px;
  }

  .app-content {
    padding: 14px 16px;
  }
}

@media (max-width: 640px) {
  .app-content {
    padding: 12px 14px;
  }
}
</style>

<style>
.platform-switcher-popover .ant-popover-inner,
.account-popover .ant-popover-inner,
.health-popover .ant-popover-inner {
  padding: 10px;
}

.mobile-nav-drawer .ant-drawer-body {
  display: flex;
  overflow: hidden;
  padding: 0;
  flex-direction: column;
}

.mobile-nav-drawer .mobile-brand {
  padding: 10px 10px 6px;
  border-bottom: 1px solid var(--border-soft);
}

.mobile-nav-drawer .mobile-footer {
  margin-top: auto;
  padding: 10px 12px 14px;
}
</style>
