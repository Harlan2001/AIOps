<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { FormOutlined, SearchOutlined, DashboardOutlined, MonitorOutlined, SafetyCertificateOutlined, BookOutlined } from '@ant-design/icons-vue'
import { threadTitle, useConversations } from '@/stores/conversations'

// 两平台共享分时巡检，盘前技术检查按平台提供。
const navigation = [
  { name: 'realtime', label: '实时监控', icon: MonitorOutlined },
  { name: 'preopen', label: '业务巡检', icon: SafetyCertificateOutlined },
  { name: 'dashboard', label: '运维总览', icon: DashboardOutlined },
  { name: 'knowledge', label: '知识与记忆', icon: BookOutlined },
]
const emit = defineEmits<{ close: [] }>()
const route = useRoute()
const router = useRouter()
const sessions = useConversations()
const query = ref('')
const pendingDelete = ref<{ id: string; title: string }>()
const threadList = ref<HTMLElement>()
const matches = computed(() => sessions.search(query.value))
watch(query, () => threadList.value?.scrollTo({ top: 0 }), { flush: 'post' })

function open(id?: string) {
  sessions.open(id)
  query.value = ''
  emit('close')
  if (route.name !== 'diagnose') void router.push({ name: 'diagnose' })
}

function confirmDelete() {
  if (!pendingDelete.value) return
  sessions.remove(pendingDelete.value.id)
  pendingDelete.value = undefined
}
</script>

<template>
  <nav class="session-nav" aria-label="会话与平台功能">
    <a-input
      v-model:value="query"
      class="search"
      placeholder="搜索会话"
      aria-label="搜索会话"
      allow-clear
      @press-enter="query.trim() && matches.length && open(matches[0].id)"
      @keydown.esc.stop="query = ''"
    >
      <template #prefix><SearchOutlined /></template>
    </a-input>
    <button class="new" type="button" :class="{ active: route.name === 'diagnose' && !sessions.current.turns.length }" @click="open()">
      <FormOutlined />新建会话
    </button>
    <h2>工作区</h2>
    <div class="workspace-menu">
      <RouterLink
        v-for="item in navigation"
        :key="item.name"
        :to="route.name === item.name ? route.fullPath : { name: item.name }"
        :class="{ current: route.name === 'batch' && item.name === 'realtime' }"
        @click="emit('close')"
      >
        <component :is="item.icon" class="nav-icon" />
        <span>{{ item.label }}</span>
        <i class="active-dot" aria-hidden="true" />
      </RouterLink>
    </div>
    <h2>{{ query.trim() ? '搜索结果' : '最近会话' }}</h2>
    <div ref="threadList" class="threads">
      <div v-for="item in matches" :key="item.id" class="thread-row">
        <button
          class="thread-title"
          type="button"
          :title="threadTitle(item)"
          :aria-current="route.name === 'diagnose' && item.id === sessions.current.id ? 'page' : undefined"
          @click="open(item.id)"
        >
          <span>{{ threadTitle(item) }}{{ item.archiveId ? ' · #' + item.archiveId : '' }}</span>
        </button>
        <button
          class="thread-delete"
          type="button"
          title="删除会话"
          :aria-label="'删除会话 ' + threadTitle(item)"
          @click="pendingDelete = { id: item.id, title: threadTitle(item) }"
        >
          <svg
            width="15"
            height="15"
            viewBox="0 0 24 24"
            aria-hidden="true"
            fill="none"
            stroke="currentColor"
            stroke-width="1.5"
            stroke-linecap="round"
            stroke-linejoin="round"
          >
            <path d="M3.5 6.5h17M9 6.5V4.7A1.7 1.7 0 0 1 10.7 3h2.6A1.7 1.7 0 0 1 15 4.7v1.8" />
            <path d="m5.5 6.5.85 12.6A2 2 0 0 0 8.35 21h7.3a2 2 0 0 0 2-1.9l.85-12.6" />
            <path d="m9 10 .3 7.3M12 10v7.3M15 10l-.3 7.3" stroke-width="1.2" />
          </svg>
        </button>
      </div>
      <p v-if="!matches.length">{{ query.trim() ? '没有找到匹配的会话' : '完成诊断后，会话会显示在这里' }}</p>
    </div>
    <p v-if="sessions.temporary" class="storage-warning" role="status">会话未能完整同步，请保留当前页面，检查存储或登录状态。</p>
    <a-modal
      :open="!!pendingDelete"
      title="删除会话？"
      ok-text="删除"
      cancel-text="取消"
      :ok-button-props="{ danger: true }"
      centered
      :width="380"
      @ok="confirmDelete"
      @cancel="pendingDelete = undefined"
    >
      <p class="delete-description">将从最近会话移除「{{ pendingDelete?.title }}」及其追问。平台诊断历史会保留。</p>
    </a-modal>
  </nav>
</template>

<style scoped>
.session-nav {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
  overflow: auto;
  scrollbar-width: thin;
  padding: 6px 10px 12px;
}

.session-nav > :not(.threads) {
  flex: none;
}

.session-nav .search {
  width: 100%;
  height: 29px;
  padding: 0 9px;
  border-radius: 7px;
  background: var(--surface);
  border-color: var(--border);
  font-size: 12px;
}

.search:is(:hover, :focus-within) {
  border-color: var(--border-strong);
  box-shadow: none;
}

.search :deep(input.ant-input) {
  background: transparent;
  outline: none;
  box-shadow: none;
  font-size: 12px;
}

.search :deep(input::placeholder),
.search :deep(.ant-input-prefix) {
  color: var(--text-muted);
}

.search :deep(.ant-input-prefix) {
  margin-right: 7px;
}

button {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  min-height: 31px;
  padding: 6px 10px;
  background: none;
  border: 0;
  border-radius: 7px;
  text-align: left;
  cursor: pointer;
  color: var(--text-secondary);
}

.new {
  margin-top: 7px;
  justify-content: center;
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--text-primary);
  font-size: 12px;
  font-weight: 500;
  min-height: 30px;
}

.new:hover {
  background: var(--surface-hover);
  border-color: var(--border-strong);
}

.new.active {
  border-color: var(--brand-border);
  color: var(--accent);
}

.workspace-menu {
  display: grid;
  gap: 2px;
}

.workspace-menu a {
  display: flex;
  align-items: center;
  min-height: 32px;
  gap: 9px;
  padding: 6px 10px;
  border-radius: 7px;
  color: var(--text-secondary);
  font-size: 12.5px;
  transition: background 140ms ease, color 140ms ease;
}

.workspace-menu a:hover {
  background: var(--surface-hover);
  color: var(--text-primary);
}

.workspace-menu a:is(.router-link-active, .current) {
  color: var(--text-primary);
  background: var(--surface-hover);
  font-weight: 600;
}

.workspace-menu a:is(.router-link-active, .current) .nav-icon {
  color: var(--accent);
}

.active-dot {
  margin-left: auto;
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--accent);
  opacity: 0;
  flex: none;
}

.workspace-menu a:is(.router-link-active, .current) .active-dot {
  opacity: 1;
}

.workspace-menu a:focus-visible,
.new:focus-visible {
  outline: 1px solid var(--accent);
  outline-offset: -1px;
}

button:hover,
button[aria-current] {
  background: var(--surface-hover);
  color: var(--text-primary);
}

h2 {
  margin: 16px 10px 5px;
  font-size: 11px;
  font-weight: 500;
  color: var(--text-muted);
  letter-spacing: 0.03em;
}

.threads {
  --row-height: 30px;
  max-height: calc(6 * var(--row-height));
  min-height: min(64px, 16dvh);
  overflow-x: hidden;
  overflow-y: auto;
  overscroll-behavior-y: contain;
  scrollbar-width: thin;
  scrollbar-color: var(--text-muted) transparent;
  border-radius: 7px;
}

.thread-row {
  display: flex;
  align-items: center;
  height: var(--row-height);
  border-radius: 7px;
}

.thread-row:is(:hover, :focus-within, :has([aria-current])) {
  background: var(--surface-hover);
}

.thread-title {
  flex: 1;
  min-width: 0;
  height: 100%;
  padding-right: 0;
  font-size: 12px;
}

.thread-title span {
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

.thread-delete {
  flex: none;
  justify-content: center;
  width: var(--row-height);
  height: 100%;
  padding: 0;
  color: var(--text-muted);
}

.thread-delete:is(:hover, :focus-visible) {
  color: var(--danger);
  background: var(--danger-soft);
}

.delete-description {
  overflow-wrap: anywhere;
}

.threads p,
.storage-warning {
  font-size: 11.5px;
  line-height: 1.55;
  color: var(--text-muted);
  padding: 6px 10px;
  margin: 0;
}

@media (max-height: 670px) {
  .session-nav { padding-block: 4px; }
  h2 { margin-block: 10px 4px; }
}

@media (hover: hover) and (pointer: fine) {
  .thread-row:not(:hover):not(:focus-within) .thread-delete {
    opacity: 0;
  }
}

@media (pointer: coarse) {
  button,
  .workspace-menu a {
    min-height: 40px;
  }
  .threads {
    --row-height: 40px;
  }
}
</style>
