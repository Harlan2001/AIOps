<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { FormOutlined, SearchOutlined } from '@ant-design/icons-vue'
import { threadTitle, useConversations } from '@/stores/conversations'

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
    <a-input v-model:value="query" class="search" placeholder="搜索会话" aria-label="搜索会话" allow-clear
      @press-enter="query.trim() && matches.length && open(matches[0].id)" @keydown.esc.stop="query = ''">
      <template #prefix><SearchOutlined /></template>
    </a-input>
    <button class="new" type="button" @click="open()"><FormOutlined />新建会话</button>
    <h2>平台功能</h2>
    <slot />
    <h2>{{ query.trim() ? '搜索结果' : '最近会话' }}</h2>
    <div ref="threadList" class="threads">
      <div v-for="item in matches" :key="item.id" class="thread-row">
        <button class="thread-title" type="button" :title="threadTitle(item)"
          :aria-current="route.name === 'diagnose' && item.id === sessions.current.id ? 'page' : undefined"
          @click="open(item.id)">
          <span>{{ threadTitle(item) }}</span>
        </button>
        <button class="thread-delete" type="button" title="删除会话" :aria-label="'删除会话 ' + threadTitle(item)"
          @click="pendingDelete = { id: item.id, title: threadTitle(item) }">
          <svg width="17" height="17" viewBox="0 0 24 24" aria-hidden="true" fill="none"
            stroke="currentColor" stroke-width="1.45" stroke-linecap="round" stroke-linejoin="round">
            <path d="M3.5 6.5h17M9 6.5V4.7A1.7 1.7 0 0 1 10.7 3h2.6A1.7 1.7 0 0 1 15 4.7v1.8" />
            <path d="m5.5 6.5.85 12.6A2 2 0 0 0 8.35 21h7.3a2 2 0 0 0 2-1.9l.85-12.6" />
            <path d="m9 10 .3 7.3M12 10v7.3M15 10l-.3 7.3" stroke-width="1.2" />
          </svg>
        </button>
      </div>
      <p v-if="!matches.length">{{ query.trim() ? '没有找到匹配的会话' : '完成诊断后，会话会显示在这里' }}</p>
    </div>
    <p v-if="sessions.temporary" class="storage-warning" role="status">浏览器存储不可用或已满，刷新后可能丢失本次更改。</p>
    <a-modal :open="!!pendingDelete" title="删除会话？" ok-text="删除" cancel-text="取消"
      :ok-button-props="{ danger: true }" centered :width="400" @ok="confirmDelete" @cancel="pendingDelete = undefined">
      <p class="delete-description">将删除「{{ pendingDelete?.title }}」及其追问。平台诊断历史会保留。</p>
    </a-modal>
  </nav>
</template>

<style scoped>
.session-nav {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
  overflow: hidden;
  padding: 8px 12px 16px;
}
.session-nav > :not(.threads) { flex: none; }
.session-nav .search { width: 100%; height: 32px; padding: 0 12px; border-radius: 999px; background: var(--surface-subtle); border-color: var(--border); font-size: 13px; }
.search:is(:hover, :focus-within) { border-color: var(--border-strong); box-shadow: none; }
.search :deep(input.ant-input) { background: transparent; outline: none; box-shadow: none; font-size: 13px; }
.search :deep(input::placeholder), .search :deep(.ant-input-prefix) { color: #aaaab3; }
.search :deep(.ant-input-prefix) { margin-right: 10px; }
button { display: flex; align-items: center; gap: 10px; width: 100%; min-height: 37px; padding: 8px 12px;
  background: none; border: 0; border-radius: 9px; text-align: left; cursor: pointer; color: var(--text-secondary); }
.new { background: var(--surface-2); margin-top: 9px; color: var(--text-primary); min-height: 40px; }
button:hover, button[aria-current] { background: var(--surface-hover); color: var(--text-primary); }
h2 { margin: 24px 12px 6px; font-size: 12px; font-weight: 500; color: var(--text-muted); }
.threads {
  --row-height: 38px;
  height: calc(4.5 * var(--row-height));
  min-height: 0;
  overflow-x: hidden;
  overflow-y: auto;
  overscroll-behavior-y: contain;
  scrollbar-width: thin;
  scrollbar-color: var(--text-muted) transparent;
  border-radius: 9px;
  background: color-mix(in srgb, var(--surface-subtle) 50%, transparent);
}
.thread-row { display: flex; align-items: center; height: var(--row-height); border-radius: 9px; }
.thread-row:is(:hover, :focus-within, :has([aria-current])) { background: var(--surface-hover); }
.thread-title { flex: 1; min-width: 0; height: 100%; padding-right: 0; }
.thread-title span { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.thread-delete { flex: none; justify-content: center; width: var(--row-height); height: 100%; padding: 0; color: #f87171; }
.thread-delete:is(:hover, :focus-visible) { color: var(--danger); background: var(--danger-soft); }
.delete-description { overflow-wrap: anywhere; }
.threads p, .storage-warning { font-size: 12px; line-height: 1.6; color: var(--text-muted); padding: 8px 12px; margin: 0; }
@media (max-height: 670px) {
  .session-nav { padding-block: 4px; }
  h2 { margin-block: 10px 4px; }
}
@media (max-height: 500px) {
  .session-nav { padding-block: 2px; }
  h2 { margin-block: 4px 2px; }
  .new { margin-top: 4px; }
}
@media (pointer: coarse) {
  button { min-height: 44px; }
  .threads { --row-height: 44px; }
}
</style>
