<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { CheckOutlined, DownOutlined } from '@ant-design/icons-vue'
import { PLATFORM_OPTIONS, type PlatformId } from '@/constants/platforms'
import { account } from '@/stores/account'
import { useExperience } from '@/stores/experience'
import { usePlatformStore } from '@/stores/platform'

defineProps<{ compact?: boolean }>()
const route = useRoute()
const router = useRouter()
const platform = usePlatformStore()
const open = ref(false)

const availablePlatforms = computed(() =>
  PLATFORM_OPTIONS.filter(p => !account.enabled || !account.platforms.length || account.platforms.includes(p.id)),
)

async function switchPlatform(id: PlatformId) {
  open.value = false
  if (id === platform.platform) return
  if (useExperience().editing && !window.confirm('切换平台将丢弃未保存的资料修改，继续切换？')) return
  if (route.meta.platform && route.meta.platform !== id) {
    await router.replace({ name: 'diagnose' })
  } else if (Object.keys(route.query).length) {
    await router.replace({ path: route.path, query: {} })
  }
  platform.setPlatform(id)
  document.title = `${String(route.meta.title ?? '工作台')} · AIOps · ${platform.current.name}`
}
</script>

<template>
  <a-popover
    v-model:open="open"
    placement="bottomLeft"
    trigger="click"
    overlay-class-name="platform-switcher-popover"
  >
    <template #content>
      <div class="switcher-menu" role="menu" aria-label="切换监控平台">
        <div class="switcher-head">切换监控平台</div>
        <button
          v-for="item in availablePlatforms"
          :key="item.id"
          type="button"
          role="menuitemradio"
          class="switcher-option"
          :class="{ active: item.id === platform.platform }"
          :aria-checked="item.id === platform.platform"
          @click="switchPlatform(item.id)"
        >
          <span class="opt-avatar">{{ item.shortName }}</span>
          <span class="opt-copy">
            <strong>
              {{ item.name }}
              <span v-if="item.id === platform.platform" class="current-pill">当前</span>
            </strong>
            <small>{{ item.id === 'iquant' ? '盘前检查 · 实时日志监控' : '业务报警 · 批量回放' }}</small>
          </span>
          <CheckOutlined v-if="item.id === platform.platform" class="opt-check" />
        </button>
        <div class="switcher-foot">切换后自动保留各平台会话历史</div>
      </div>
    </template>

    <button
      type="button"
      class="brand-trigger"
      :class="{ 'is-compact': compact, open }"
      :title="`当前平台：${platform.current.name}，点击切换`"
      :aria-expanded="open"
    >
      <span class="brand-mark" aria-hidden="true">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#111" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round">
          <path d="M3 12h4l2.5-6 3 12 2.5-6h4" />
        </svg>
      </span>
      <span class="brand-copy">
        <strong class="brand-name">AIOps · {{ platform.current.name }}</strong>
      </span>
      <DownOutlined class="brand-chev" />
    </button>
  </a-popover>
</template>

<style scoped>
.brand-trigger {
  display: flex;
  width: 100%;
  min-width: 0;
  padding: 5px 7px;
  gap: 8px;
  align-items: center;
  color: var(--text-primary);
  text-align: left;
  background: transparent;
  border: 1px solid transparent;
  border-radius: 8px;
  cursor: pointer;
  transition: background 140ms ease, border-color 140ms ease;
}

.brand-trigger:hover,
.brand-trigger.open {
  background: var(--surface-subtle);
  border-color: var(--border);
}

.brand-trigger.is-compact {
  width: auto;
  padding: 5px 8px;
}

.brand-mark {
  width: 24px;
  height: 24px;
  flex: none;
  border-radius: 6px;
  background: var(--accent);
  display: grid;
  place-items: center;
}

.brand-copy {
  display: flex;
  min-width: 0;
  flex: 1;
}

.brand-name {
  color: var(--text-primary);
  font-size: 13.5px;
  font-weight: 600;
  letter-spacing: 0.01em;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.brand-chev {
  font-size: 10px;
  color: var(--text-muted);
  transition: transform 150ms ease;
}

.brand-trigger.open .brand-chev {
  transform: rotate(180deg);
}

.switcher-menu {
  width: 236px;
  display: grid;
  gap: 4px;
}

.switcher-head {
  padding: 2px 6px 6px;
  font-size: 11px;
  color: var(--text-muted);
  border-bottom: 1px solid var(--border-soft);
  margin-bottom: 2px;
}

.switcher-option {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  padding: 8px 8px;
  border: 1px solid transparent;
  border-radius: 8px;
  background: transparent;
  color: var(--text-primary);
  text-align: left;
  cursor: pointer;
}

.switcher-option:hover {
  background: var(--surface-hover);
}

.switcher-option.active {
  background: var(--surface-hover);
  border-color: var(--border);
}

.opt-avatar {
  width: 28px;
  height: 28px;
  border-radius: 7px;
  background: #252525;
  border: 1px solid #333;
  display: grid;
  place-items: center;
  font-size: 11px;
  font-weight: 650;
  color: var(--text-secondary);
  flex: none;
}

.switcher-option.active .opt-avatar {
  color: var(--accent);
  background: var(--accent-soft);
  border-color: var(--brand-border);
}

.opt-copy {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
  flex: 1;
}

.opt-copy strong {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12.5px;
  font-weight: 600;
}

.opt-copy small {
  font-size: 11px;
  color: var(--text-muted);
}

.current-pill {
  padding: 0 5px;
  border-radius: 4px;
  background: var(--success-soft);
  color: var(--success);
  font-size: 10px;
  font-weight: 500;
}

.opt-check {
  color: var(--success);
  font-size: 12px;
}

.switcher-foot {
  margin-top: 2px;
  padding: 6px 6px 2px;
  border-top: 1px solid var(--border-soft);
  font-size: 11px;
  color: var(--text-muted);
}
</style>
