<script setup lang="ts">
defineProps<{
  metrics: { key: string; label: string; value?: number | string; color: string; hint: string; note?: string; ratio?: number; points?: (number | null)[] }[]
  loading: boolean
}>()
defineEmits<{ select: [key: string] }>()
</script>

<template>
  <div class="metrics" :aria-busy="loading">
    <button
      v-for="item in metrics"
      :key="item.key"
      type="button"
      class="metric-card"
      :style="{ '--accent': item.color }"
      :disabled="loading || item.value == null"
      :title="item.hint"
      @click="$emit('select', item.key)"
    >
      <div class="metric-head">
        <span>{{ item.label }}</span>
        <i class="metric-dot" aria-hidden="true" />
      </div>
      <div class="value">
        <strong>{{ item.value?.toLocaleString('zh-CN') ?? '—' }}</strong>
        <span v-if="item.ratio != null" class="ratio" aria-hidden="true"><i :style="{ width: Math.min(100, item.ratio * 100) + '%' }" /></span>
        <span v-else-if="item.points && item.points.length > 1" class="spark" aria-hidden="true">
          <i
            v-for="(point, i) in item.points"
            :key="i"
            :style="{ opacity: item.key === 'peak' && point !== item.value ? 0.32 : 1, height: Math.max(12, (point ?? 0) / Math.max(1, ...item.points.map(p => p ?? 0)) * 100) + '%' }"
          />
        </span>
      </div>
      <small v-if="item.note" :title="item.note">{{ item.note }}</small>
    </button>
  </div>
</template>

<style scoped>
.metrics {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
  margin-bottom: 12px;
}

.metric-card {
  min-width: 0;
  text-align: left;
  padding: 11px 13px;
  color: var(--text-secondary);
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 10px;
  font-size: 12px;
  cursor: pointer;
  transition: background 140ms ease, border-color 140ms ease;
}

.metric-card:disabled {
  cursor: default;
}

.metric-card:enabled:hover,
.metric-card:focus-visible {
  background: var(--surface-subtle);
  border-color: var(--border-strong);
}

.metric-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.metric-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--accent);
  flex: none;
}

.value {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin: 5px 0 4px;
}

strong {
  color: var(--accent);
  font-weight: 650;
  font-size: 20px;
  line-height: 1.2;
  font-variant-numeric: tabular-nums;
}

small {
  display: block;
  font-size: 11.5px;
  color: var(--text-muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ratio,
.spark {
  display: flex;
  width: min(38%, 74px);
  overflow: hidden;
  align-items: end;
}

.ratio {
  height: 4px;
  background: #272727;
  border-radius: 99px;
}

.ratio i {
  background: var(--accent);
  height: 100%;
  border-radius: inherit;
}

.spark {
  height: 20px;
  gap: 2.5px;
  justify-content: flex-end;
}

.spark i {
  flex: 1;
  max-width: 6px;
  border-radius: 2px;
  background: var(--accent);
}

@media (max-width: 760px) {
  .metrics {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 8px;
  }

  .metric-card {
    padding: 10px 11px;
  }
}
</style>
