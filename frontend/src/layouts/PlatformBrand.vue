<script setup lang="ts">
import { usePlatformStore } from '@/stores/platform'

defineProps<{ compact?: boolean }>()
const platform = usePlatformStore()
</script>

<template>
  <div class="brand-trigger" :class="{ 'is-compact': compact }" :title="platform.current.name">
    <svg class="brand-mark" viewBox="0 0 32 32" fill="none" aria-hidden="true">
      <rect x="1" y="1" width="30" height="30" rx="7" stroke="#555" fill="#252525" />
      <path d="M5 17h5l4-9 4 16 4-10 2 3h3" stroke="#eee" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" />
    </svg>
    <span class="brand-copy">
      <strong class="brand-name">AIOps.{{ platform.current.name }}</strong>
      <small v-if="!compact">{{ platform.current.description }}</small>
    </span>
  </div>
</template>

<style scoped>
.brand-trigger {
  display: flex;
  width: 100%;
  min-width: 0;
  padding: 6px 8px;
  gap: 10px;
  align-items: center;
  color: var(--text-primary);
  text-align: left;
  background: transparent;
  border: 0;
  border-radius: 10px;
}

.brand-trigger.is-compact {
  width: auto;
  padding: 6px 10px;
}

.brand-mark {
  width: 31px;
  height: 31px;
  flex: none;
  border-radius: 9px;
}

.brand-copy {
  display: flex;
  min-width: 0;
  flex-direction: column;
}

.brand-name {
  color: var(--text-primary);
  font-family: inherit;
  font-size: 15px;
  font-weight: 650;
  letter-spacing: 0.01em;
}

.brand-copy small {
  margin-top: 4px;
  color: var(--text-muted);
  font-size: 12px;
  line-height: 1.3;
  transition: color 160ms ease;
  overflow:hidden; text-overflow:ellipsis; white-space:nowrap;
}

</style>
