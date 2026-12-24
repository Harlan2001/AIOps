<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useOperations } from './useOperations'

export interface HistorySeries {
  name: string
  source: string
  state: string
  today?: number
  history: { day: string; count?: number }[]
  average?: number
  difference?: number
  percent?: number
}

interface Check {
  name: string
  key: string
  phase: string
  state: string
  source: string
  note: string
  value?: number | string
}

export interface Business {
  checked_at: string
  checks: Check[]
  series: HistorySeries[]
  failed: string[]
}

const props = defineProps<{ phase: string }>()
const emit = defineEmits<{
  loaded: [report: Business | undefined]
}>()

const report = ref<Business>()
const { call, busy, error } = useOperations()
const labels: Record<string, string> = {
  normal: '通过',
  alert: '异常',
  review: '待核实',
  unknown: '证据不足',
  missing: '暂无当日记录',
  day_mismatch: '业务日不符',
  unavailable: '读取失败',
}

const checks = computed(() => report.value?.checks.filter(c => c.phase === props.phase) ?? [])

function toneClass(state: string) {
  if (state === 'normal') return 'good'
  if (state === 'alert') return 'bad'
  return 'review'
}

async function load() {
  report.value = await call<Business>('business')
  emit('loaded', report.value)
}

onMounted(load)
defineExpose({ load, report, busy })
</script>

<template>
  <section v-if="error || report?.failed.length || checks.length || (phase !== 'pre' && report?.series.length)" class="surface-card evidence-card">
    <div class="ev-head">
      <h3>现场业务核对</h3>
      <small v-if="report" :title="report.checked_at">读取于 {{ report.checked_at.slice(11, 19) }} · 缓存 30 秒</small>
    </div>

    <p v-if="error || report?.failed.length" class="ev-alert" role="alert">
      {{ error || '读取失败 · ' + report?.failed.join('、') }}
    </p>

    <div v-if="checks.length" class="ev-list">
      <div v-for="c in checks" :key="c.key" class="ev-row">
        <span class="ev-pill" :class="toneClass(c.state)"><i class="dot" />{{ labels[c.state] ?? '待核对' }}</span>
        <div class="ev-main">
          <strong>{{ c.name }}</strong>
          <small>{{ c.source }} · {{ c.note }}</small>
        </div>
        <span class="ev-val">{{ c.value ?? '—' }}</span>
      </div>
    </div>

    <div v-if="phase !== 'pre' && report?.series.length" class="series-strip">
      <div v-for="s in report.series" :key="s.name" class="series-chip">
        <span>{{ s.name }}</span>
        <strong>{{ s.today != null ? `${s.today} 条` : labels[s.state] }}</strong>
        <small v-if="s.average != null">7日均值 {{ s.average }}</small>
      </div>
    </div>
  </section>
</template>

<style scoped>
.evidence-card {
  padding: 12px 14px;
  margin-bottom: 12px;
}

.ev-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 9px;
}

.ev-head h3 {
  margin: 0;
  font-size: 13px;
  font-weight: 600;
}

.ev-head small {
  font-size: 11px;
  color: var(--text-muted);
}

.ev-alert {
  margin: 0 0 8px;
  padding: 7px 10px;
  border-radius: 7px;
  background: var(--danger-soft);
  color: var(--danger);
  font-size: 12px;
}

.ev-list {
  display: flex;
  flex-direction: column;
}

.ev-row {
  display: grid;
  grid-template-columns: 78px minmax(0, 1fr) auto;
  gap: 10px;
  align-items: center;
  padding: 8px 4px;
  border-top: 1px solid var(--border-soft);
  font-size: 12px;
}

.ev-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 1px 7px;
  border-radius: 99px;
  font-size: 11px;
  width: fit-content;
}

.ev-pill .dot {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: currentColor;
}

.ev-pill.good { background: var(--success-soft); color: var(--success); }
.ev-pill.bad { background: var(--danger-soft); color: var(--danger); }
.ev-pill.review { background: var(--warning-soft); color: var(--warning); }

.ev-main {
  min-width: 0;
}

.ev-main strong {
  display: block;
  font-weight: 550;
  color: var(--text-primary);
}

.ev-main small {
  display: block;
  margin-top: 2px;
  font-size: 11.5px;
  color: var(--text-muted);
}

.ev-val {
  font-variant-numeric: tabular-nums;
  font-weight: 600;
  color: var(--text-primary);
}

.series-strip {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 9px;
  padding-top: 9px;
  border-top: 1px solid var(--border-soft);
}

.series-chip {
  display: inline-flex;
  align-items: baseline;
  gap: 7px;
  padding: 5px 10px;
  border-radius: 7px;
  background: var(--surface-subtle);
  border: 1px solid var(--border-soft);
  font-size: 12px;
}

.series-chip span {
  color: var(--text-secondary);
}

.series-chip strong {
  color: var(--accent);
}

.series-chip small {
  font-size: 11px;
  color: var(--text-muted);
}
</style>
