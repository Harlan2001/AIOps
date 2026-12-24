<script setup lang="ts">
import type { distribution } from './distribution'

defineProps<{ data: ReturnType<typeof distribution>; total: number; label: string; active: string; disabled: boolean }>()
const emit = defineEmits<{ select: [key: string] }>()
</script>

<template>
  <section class="charts surface-card" :aria-label="label + '分布'">
    <div class="scopes">
      <div class="ring" aria-hidden="true">
        <svg viewBox="0 0 80 80">
          <circle
            v-for="s in data.segments"
            :key="s.key"
            cx="40"
            cy="40"
            r="34"
            fill="none"
            stroke-width="6.5"
            pathLength="100"
            :stroke="s.color"
            :stroke-dashoffset="-s.start"
            :stroke-dasharray="(s.share === 100 ? 100 : Math.max(s.share * 0.7, s.share - 1.5)) + ' 100'"
            :opacity="active.startsWith('scope-') && active !== s.key ? 0.28 : 1"
          />
        </svg>
        <span>{{ total }}<small>条{{ label }}</small></span>
      </div>
      <div class="legend">
        <h3>适用条件分布</h3>
        <button
          v-for="s in data.segments"
          :key="s.key"
          :aria-pressed="active === s.key"
          :disabled="disabled"
          :title="'按适用条件筛选 · ' + s.label"
          @click="emit('select', s.key)"
        >
          <i :style="{ background: s.color }" />{{ s.label }}<b>{{ s.ids.size }} 条</b>
        </button>
      </div>
    </div>
    <div class="steps">
      <div class="heading">
        <div>
          <h3>核对步骤分布</h3>
          <span>平均 {{ data.average }} 步 / 条</span>
        </div>
        <slot name="switch" />
      </div>
      <div class="plot">
        <button
          v-for="b in data.bars"
          :key="b.key"
          :aria-pressed="active === b.key"
          :title="b.label + ' · ' + b.ids.size + ' 条' + label"
          :aria-label="b.label + '，' + b.ids.size + ' 条' + label"
          :disabled="disabled || !b.ids.size"
          @click="emit('select', b.key)"
        >
          <b>{{ b.ids.size }}</b>
          <i :style="{ height: b.ids.size ? Math.max(3, (42 * b.ids.size) / data.peak) + 'px' : '0' }" />
          <span>{{ b.label }}</span>
        </button>
      </div>
    </div>
  </section>
</template>

<style scoped>
.charts {
  min-height: 120px;
  display: grid;
  grid-template-columns: minmax(280px, 36%) 1fr;
  padding: 12px 0;
  margin-bottom: 12px;
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}

.scopes,
.steps {
  display: flex;
  align-items: center;
  gap: clamp(14px, 2vw, 30px);
  padding: 0 clamp(14px, 2vw, 26px);
}

.scopes {
  border-right: 1px solid var(--border);
}

.steps {
  flex-direction: column;
  align-items: stretch;
  gap: 8px;
}

.ring {
  position: relative;
  width: 76px;
  flex: none;
  display: grid;
  place-items: center;
}

svg {
  width: 100%;
  transform: rotate(-90deg);
}

.ring span {
  position: absolute;
  text-align: center;
  font-size: 16px;
  font-weight: 600;
  line-height: 1.25;
}

small {
  display: block;
  font-size: 10px;
  font-weight: 400;
  color: var(--text-muted);
}

.legend {
  flex: 1;
}

h3 {
  font-size: 12.5px;
  margin: 0;
  font-weight: 600;
  color: var(--text-primary);
}

.legend h3 {
  margin: 0 0 4px 5px;
}

button {
  background: none;
  border: 0;
  cursor: pointer;
  font: inherit;
  color: var(--text-secondary);
  border-radius: 5px;
  padding: 0;
}

button:not(:disabled):is(:hover, [aria-pressed="true"]) {
  background: var(--surface-hover);
  color: var(--text-primary);
}

button:disabled {
  cursor: default;
}

.legend button {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 3px 5px;
  white-space: nowrap;
}

.legend i {
  width: 7px;
  height: 7px;
  border-radius: 50%;
}

b {
  font-weight: 500;
  color: var(--text-primary);
}

.legend b {
  margin-left: auto;
}

.heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.heading span {
  font-size: 11px;
  color: var(--text-muted);
  margin-left: 8px;
}

.plot {
  display: flex;
  gap: 4px;
  height: 76px;
  position: relative;
  justify-content: center;
}

.plot::before {
  content: '';
  position: absolute;
  bottom: 18px;
  height: 1px;
  width: 100%;
  background: var(--border-soft);
  pointer-events: none;
}

.plot button {
  flex: 1;
  max-width: 96px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: flex-end;
  font-size: 11px;
}

.plot b {
  line-height: 16px;
  font-size: 11.5px;
}

.plot i {
  background: linear-gradient(#ff9f43, #c9772c);
  width: 52%;
  max-width: 30px;
  border-radius: 3px 3px 0 0;
}

.plot [aria-pressed="true"] i {
  background: var(--success);
}

.plot span {
  height: 18px;
  line-height: 22px;
}

@media (max-width: 760px) {
  .charts {
    grid-template-columns: 1fr;
    padding: 12px 14px;
    gap: 12px;
  }

  .scopes,
  .steps {
    border: 0;
    padding: 0;
  }
}
</style>
