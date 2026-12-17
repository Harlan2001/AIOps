<script setup lang="ts">
import { usePlatformStore } from '@/stores/platform'

defineProps<{ compact?: boolean }>()
const platform = usePlatformStore()
</script>

<template>
  <div class="brand-trigger" :class="{ 'is-compact': compact }" :title="platform.current.name">
    <img class="brand-mark" src="/brand-mark.svg" alt="" />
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
  box-shadow: 0 4px 12px rgba(76, 141, 255, 0.22);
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
  white-space: nowrap;
}

</style>
