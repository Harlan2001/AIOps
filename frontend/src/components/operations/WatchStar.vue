<script setup lang="ts">
import { computed } from 'vue'
import { StarFilled, StarOutlined } from '@ant-design/icons-vue'
import { useWatchlist, type Target } from './useWatchlist'

const props = defineProps<{ target: Target; text?: string }>()
const { snapshot, saving, includes, toggle } = useWatchlist()
const selected = computed(() => includes(props.target))
const label = computed(
  () => (selected.value ? '取消关注' : '关注') + props.target.service + (props.target.group_key ? ' 的同类报错' : ' 服务'),
)
</script>

<template>
  <button
    v-if="snapshot"
    type="button"
    class="watch-star"
    :class="{ 'with-text': !!text }"
    :disabled="saving"
    :aria-label="label"
    :title="label"
    :aria-pressed="selected"
    @click.stop="toggle(target)"
    @keydown.enter.stop
  >
    <StarFilled v-if="selected" />
    <StarOutlined v-else />
    <span v-if="text">{{ selected ? '已关注' : text }}</span>
  </button>
</template>

<style scoped>
.watch-star {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
  border: 0;
  background: transparent;
  cursor: pointer;
  color: var(--text-muted);
  padding: 0;
  min-width: 22px;
  height: 22px;
  flex: none;
  font-size: 13.5px;
  border-radius: 5px;
  transition: color 150ms ease, background 150ms ease, transform 140ms cubic-bezier(0.22, 1, 0.36, 1);
}

.watch-star:hover {
  transform: scale(1.1);
}

.watch-star:active {
  transform: scale(0.9);
}

.watch-star.with-text {
  padding: 0 7px;
  font-size: 11.5px;
  border: 1px solid var(--border);
  background: var(--surface-subtle);
}

.watch-star:is([aria-pressed="true"], :hover) {
  color: var(--accent);
}

.watch-star.with-text[aria-pressed="true"] {
  border-color: var(--brand-border);
  background: var(--accent-soft);
}

.watch-star:hover {
  background: var(--surface-hover);
}

.watch-star:disabled {
  cursor: wait;
}
</style>
