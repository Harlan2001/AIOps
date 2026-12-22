<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  DashboardOutlined,
  MenuOutlined,
  MonitorOutlined,
  ReloadOutlined,
  SafetyCertificateOutlined,
  SettingOutlined,
  TableOutlined,
} from '@ant-design/icons-vue'

import ConversationNav from '@/components/ConversationNav.vue'
import { useConversations } from '@/stores/conversations'
import PlatformSettings from '@/components/PlatformSettings.vue'
import PlatformBrand from '@/components/PlatformBrand.vue'
import { useHealthStore } from '@/stores/health'
import { usePlatformStore } from '@/stores/platform'

const route = useRoute()
const router = useRouter()
const health = useHealthStore()
const sessions = useConversations()
const platform = usePlatformStore()

const selectedKeys = computed(() => [String(route.name ?? '')])
const pageTitle = computed(() => String(route.meta.title ?? '工作台'))
const contextPath = computed(() => `AIOPS > ${platform.current.name.toUpperCase()} > ${pageTitle.value}`)
const settingsOpen = ref(false)
const mobileOpen = ref(false)

const badgeStatus = computed<'processing' | 'success' | 'warning' | 'error'>(() => {
  if (health.loading && !health.data) return 'processing'
  if (health.error || !health.data) return 'error'
  return health.isDegraded ? 'warning' : 'success'
})

const badgeText = computed(() => {
  if (health.loading && !health.data) return '检查服务状态'
  if (health.error) return '健康检查失败'
  if (!health.data) return '状态未知'
  return health.isDegraded ? '服务降级' : '服务正常'
})

const menuItems = computed(() => {
  const items = [
    { key: 'realtime', icon: MonitorOutlined, label: '实时监控' },
  ]
  if (platform.current.features.includes('batch')) {
    items.push({ key: 'batch', icon: TableOutlined, label: '批量回放' })
  }
  if (platform.current.features.includes('preopen')) {
    items.push({ key: 'preopen', icon: SafetyCertificateOutlined, label: '开盘检查' })
  }
  items.push({ key: 'dashboard', icon: DashboardOutlined, label: '运维总览' })
  return items
})

function onMenuClick({ key }: { key: string }) {
  mobileOpen.value = false
  if (route.name !== key) void router.push({ name: key })
}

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
  () => route.name,
  () => {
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
  <a-layout class="app-layout">
    <aside class="desktop-sider">
      <div class="brand-shell">
        <PlatformBrand />
      </div>

      <ConversationNav :key="platform.platform" @close="mobileOpen = false">
        <a-menu
          mode="inline"
          :selected-keys="selectedKeys"
          class="app-menu"
          @click="onMenuClick"
        >
          <a-menu-item v-for="item in menuItems" :key="item.key">
            <component :is="item.icon" />
            <span>{{ item.label }}</span>
          </a-menu-item>
        </a-menu>
      </ConversationNav>

      <div class="sider-footer">
        <button type="button" class="settings-button" title="设置" aria-label="设置" @click="settingsOpen = true">
          <SettingOutlined />
        </button>
        <a-popover placement="topLeft" trigger="click" overlay-class-name="health-popover">
          <template #title>服务健康详情</template>
          <template #content>
            <dl class="health-details">
              <div><dt>GaussDB</dt><dd>{{ health.data?.gauss.msg || health.error || '暂无信息' }}</dd></div>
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

      <nav class="workspace-context" aria-label="当前功能位置">
        <span class="context-dot" aria-hidden="true" />
        <span class="context-path">{{ contextPath }}</span>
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
    :width="280"
    :closable="false"
    class="mobile-nav-drawer"
  >
    <div class="mobile-brand">
      <PlatformBrand />
    </div>
    <ConversationNav :key="platform.platform" @close="mobileOpen = false">
      <a-menu mode="inline" :selected-keys="selectedKeys" class="app-menu" @click="onMenuClick">
        <a-menu-item v-for="item in menuItems" :key="item.key">
          <component :is="item.icon" />
          <span>{{ item.label }}</span>
        </a-menu-item>
      </a-menu>
    </ConversationNav>
    <div class="mobile-footer">
      <button type="button" class="settings-button" title="设置" aria-label="设置" @click="mobileOpen = false; settingsOpen = true">
        <SettingOutlined />
      </button>
      <a-popover placement="topLeft" trigger="click" overlay-class-name="health-popover">
        <template #title>服务健康详情</template>
        <template #content>
          <dl class="health-details">
            <div><dt>GaussDB</dt><dd>{{ health.data?.gauss.msg || health.error || '暂无信息' }}</dd></div>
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
  </a-drawer>
</template>

<style scoped>
.skip-link {
  position: fixed;
  top: 8px;
  left: 8px;
  z-index: 2000;
  padding: 10px 16px;
  color: #fff;
  background: var(--brand-hover);
  border-radius: 8px;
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
  --sidebar-width: clamp(240px, 20vw, 400px);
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
  box-shadow: 1px 0 0 rgba(255, 255, 255, 0.03);
}

.brand-shell {
  padding: 14px 12px 8px;
}

.app-menu {
  padding-top: 0;
  background: transparent !important;
  border-inline-end: 0 !important;
}

.app-menu :deep(.ant-menu-item) {
  width: 100%;
  height: 42px;
  margin: 4px 0;
  padding-inline: 12px !important;
  color: var(--text-secondary);
  border-radius: 9px;
  line-height: 42px;
}

.app-menu :deep(.ant-menu-title-content) {
  display: flex;
  align-items: center;
  gap: 10px;
}

.app-menu :deep(.ant-menu-title-content .anticon + span) {
  margin-inline-start: 0;
}

.app-menu :deep(.ant-menu-item .anticon) {
  width: 14px;
  margin: 0;
  color: var(--text-muted);
  transition: color 160ms ease;
}

.app-menu :deep(.ant-menu-item:hover) {
  color: var(--text-primary) !important;
  background: var(--surface-hover) !important;
}

.app-menu :deep(.ant-menu-item:hover .anticon) {
  color: var(--text-secondary);
}

.app-menu :deep(.ant-menu-item-selected) {
  color: var(--text-primary) !important;
  background: var(--surface-selected) !important;
  font-weight: 600;
}

.app-menu :deep(.ant-menu-item-selected .anticon) {
  color: var(--brand);
}

.app-menu :deep(.ant-menu-item-selected::after) {
  display: none;
}

.settings-button {
  display: grid;
  width: 38px;
  height: 38px;
  flex: none;
  place-items: center;
  border: none;
  border-radius: 8px;
  color: var(--text-secondary);
  background: transparent;
  font-size: 18px;
  cursor: pointer;
}

.settings-button:hover,
.settings-button:focus-visible {
  background: var(--surface-hover);
  color: var(--text-primary);
}

.sider-footer,
.mobile-footer {
  flex: none;
  display: flex;
  padding: 12px 12px 14px;
  gap: 4px;
  align-items: center;
  justify-content: space-between;
  border-top: 1px solid var(--border-soft);
}

.health-button {
  display: flex;
  min-width: 0;
  padding: 7px 9px;
  gap: 8px;
  align-items: center;
  color: var(--text-muted);
  background: transparent;
  border: 0;
  border-radius: 8px;
  cursor: pointer;
  font-size: 12px;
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
  width: 7px;
  height: 7px;
  flex: none;
  background: var(--text-muted);
  border-radius: 50%;
}

.health-dot.tone-success { background: var(--success); }
.health-dot.tone-warning { background: var(--warning); }
.health-dot.tone-error { background: var(--danger); }
.health-dot.tone-processing { background: var(--brand); }

.workspace-layout {
  width: 0;
  min-width: 0;
  flex: 1 1 auto;
  background: var(--page-bg);
}

.mobile-header {
  display: none;
}

.mobile-toggle {
  display: none;
}

.health-details {
  width: min(340px, 72vw);
  margin: 0 0 12px;
}

.health-details > div {
  display: grid;
  grid-template-columns: 88px minmax(0, 1fr);
  gap: 12px;
  padding: 6px 0;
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
  height: var(--context-bar-height);
  padding: 0 28px;
  gap: 9px;
  align-items: center;
  background: rgba(13, 13, 15, 0.86);
  border-bottom: 1px solid var(--border-soft);
  backdrop-filter: blur(12px);
}

.context-dot {
  width: 6px;
  height: 6px;
  flex: none;
  background: var(--brand);
  border-radius: 50%;
  box-shadow: 0 0 0 3px var(--brand-soft);
}

.context-path {
  overflow: hidden;
  color: var(--text-primary);
  font-family: inherit;
  font-size: 14px;
  font-weight: 550;
  letter-spacing: 0.02em;
  line-height: 1;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.app-content {
  min-width: 0;
  padding: 28px;
}

.page-enter-active,
.page-leave-active {
  transition: opacity 140ms ease, transform 140ms ease;
}

.page-enter-from {
  opacity: 0;
  transform: translateY(4px);
}

.page-leave-to {
  opacity: 0;
}

@media (max-height: 670px) {
  .app-menu :deep(.ant-menu-item) { height: 36px; line-height: 36px; margin-block: 0; }
}

@media (max-height: 500px) {
  .brand-shell, .mobile-brand { display: none; }
  .app-menu :deep(.ant-menu-item) { height: 30px; line-height: 30px; }
  .sider-footer, .mobile-nav-drawer .mobile-footer { padding-block: 2px; }
}

@media (max-width: 992px) {
  .desktop-sider {
    display: none !important;
  }

  .mobile-header {
    position: sticky;
    top: 0;
    z-index: 20;
    display: flex;
    height: 56px;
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
    top: 56px;
    padding: 0 20px;
  }

  .app-content {
    padding: 20px;
  }
}

@media (max-width: 640px) {
  .app-content {
    padding: 16px;
  }

  .workspace-context {
    padding: 0 16px;
  }
}
</style>

<style>
.platform-popover .ant-popover-inner,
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
  padding: 14px 12px 8px;
  border-bottom: 1px solid var(--border-soft);
}

.mobile-nav-drawer .mobile-footer {
  margin-top: auto;
  padding: 12px 18px 18px;
}
</style>
