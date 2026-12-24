<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useOperations } from './useOperations'

interface Evidence {
  name: string
  state: string
  note: string
  value?: string | number
  source: string
}

export interface Incident {
  id: number
  revision: number
  title: string
  seen: string
  opened: string
  hits: number
  muted: boolean
  urgent: boolean
  handler_name?: string
  ack_at?: string
  closed?: string
  handled_at?: string
  evidence: Evidence
}

export interface Board {
  automatic: boolean
  alerts: Incident[]
  runs: {
    id: number
    phase: string
    state: string
    due: string
    mode: string
    finished?: string
    evidence: Evidence[]
  }[]
  notes: { incident: number; operation: string; actor: string; note: string; at_time: string }[]
}

const props = defineProps<{ phase: string }>()
const emit = defineEmits<{
  checked: []
  loaded: [board: Board | undefined]
}>()

const { busy, error, call, diagnose } = useOperations()
const data = ref<Board>()
const due = ref('')
const planModalOpen = ref(false)
const showClosed = ref(false)
const activeRunId = ref<number | null>(null)
const notes = ref<Record<number, string>>({})

const phaseRuns = computed(() => data.value?.runs.filter(r => r.phase === props.phase) ?? [])
const openAlerts = computed(() => data.value?.alerts.filter(a => !a.closed) ?? [])
const closedCount = computed(() => (data.value?.alerts.length ?? 0) - openAlerts.value.length)
const visibleAlerts = computed(() => (showClosed.value ? data.value?.alerts ?? [] : openAlerts.value))

watch(
  () => props.phase,
  () => {
    due.value = ''
    planModalOpen.value = false
    activeRunId.value = null
  },
)

const labels: Record<string, string> = {
  pre: '盘前',
  live: '盘中',
  post: '盘后',
  expired: '过期未执行',
  waiting: '未到期',
  missed: '到期未执行',
  running: '执行中',
  failed: '检查失败',
  review: '待复核',
  unknown: '证据不足',
  alert: '异常',
  normal: '正常',
  ack: '确认',
  urgent: '优先',
  mute: '静默1h',
  note: '交接',
  done: '已处置',
}

async function reload() {
  data.value = await call<Board>('board')
  emit('loaded', data.value)
}

async function action(path: string, body: object, params?: object) {
  if (busy.value) return
  await call(path, body, params)
  if (!error.value) {
    await reload()
    if (path === 'plan' && body && 'due' in body) {
      due.value = ''
      planModalOpen.value = false
    }
    if (path === 'plan' || path === 'execute') emit('checked')
  }
}

async function handle(item: Incident, operation: string) {
  if (busy.value) return
  await action('handle', {
    key: item.id,
    revision: item.revision,
    operation,
    note: notes.value[item.id] ?? '',
  })
  if (!error.value) notes.value[item.id] = ''
}

function runNow() {
  void action('plan', { phase: props.phase })
}

function openPlanModal() {
  due.value = ''
  planModalOpen.value = true
}

function runDotClass(state: string) {
  if (state === 'normal') return 'done'
  if (state === 'missed' || state === 'alert' || state === 'failed') return 'bad'
  if (state === 'waiting' || state === 'review' || state === 'running') return 'next'
  return ''
}

onMounted(reload)
defineExpose({ reload, runNow, openPlanModal, busy, data })
</script>

<template>
  <div id="patrol" class="patrol-sidebar">
    <p v-if="error" class="patrol-alert" role="alert">{{ error }} 请核对计划时间、交接内容和记录版本。</p>

    <!-- 卡片 1：今日巡检计划与执行时间线（告别原生 details 套娃） -->
    <section class="surface-card side-card">
      <div class="side-head">
        <h3>{{ labels[phase] }}巡检计划与记录</h3>
        <small :class="data?.automatic ? 'good' : 'muted'">
          {{ data?.automatic ? '自动调度已开' : '手动执行模式' }}
        </small>
      </div>

      <div v-if="phaseRuns.length" class="timeline">
        <div v-for="r in phaseRuns.slice(0, 8)" :key="r.id" class="tl-block">
          <div class="tl-row" @click="activeRunId = activeRunId === r.id ? null : r.id">
            <span class="tl-dot" :class="runDotClass(r.state)" />
            <span class="tl-time">{{ r.due.slice(11, 16) || r.due.slice(5, 16) }}</span>
            <span class="tl-title">{{ r.mode === 'plan' ? '计划巡检' : '手动执行' }}</span>
            <span class="tl-state" :class="runDotClass(r.state)">{{ labels[r.state] || r.state }}</span>
          </div>
          <div v-if="r.state === 'missed'" class="tl-extra">
            <a-button size="small" type="primary" :disabled="busy" @click="action('execute', {}, { key: r.id })">
              执行到期计划
            </a-button>
          </div>
          <div v-if="activeRunId === r.id && r.evidence.length" class="tl-detail">
            <div v-if="r.finished" class="tl-fin">完成于 {{ r.finished.slice(0, 19).replace('T', ' ') }}</div>
            <div v-for="e in r.evidence" :key="e.name" class="tl-ev">
              <span>{{ e.name }}</span>
              <small>{{ labels[e.state] || e.state }} · {{ e.value ?? '—' }}</small>
            </div>
          </div>
        </div>
      </div>
      <p v-else class="side-empty">当前时段暂无计划或执行记录。</p>
    </section>

    <!-- 卡片 2：待交接与告警处置（结构化卡片，零嵌套 details） -->
    <section class="surface-card side-card">
      <div class="side-head">
        <h3>
          待交接与告警处置
          <span v-if="openAlerts.length" class="count-badge">{{ openAlerts.length }}</span>
        </h3>
        <button v-if="closedCount" type="button" class="toggle-closed" @click="showClosed = !showClosed">
          {{ showClosed ? '仅看未恢复' : `已恢复 ${closedCount}` }}
        </button>
      </div>

      <div v-if="visibleAlerts.length" class="alert-list">
        <article v-for="a in visibleAlerts" :key="a.id" class="alert-item">
          <div class="ai-head">
            <i class="status-dot" :class="a.closed ? 'done' : a.urgent ? 'bad' : 'next'" />
            <strong>{{ a.title }}</strong>
            <span class="ai-state">
              {{ a.closed ? '已恢复' : a.handled_at ? '已处置待复核' : a.ack_at ? '已确认' : '未确认' }}
            </span>
          </div>
          <div class="ai-meta">
            {{ a.seen.slice(11, 19) }} · 命中 {{ a.hits }} 次 · {{ a.handler_name || '未接手' }}
            <template v-if="a.muted"> · 静默中</template>
          </div>
          <div class="ai-evidence">
            {{ a.evidence.source }} · {{ a.evidence.value }} · {{ a.evidence.note }}
          </div>

          <div v-if="data?.notes.filter(n => n.incident === a.id).length" class="ai-notes">
            <div v-for="(n, i) in data.notes.filter(n => n.incident === a.id)" :key="i" class="ai-note-line">
              <small>{{ n.at_time.slice(11, 16) }} {{ n.actor }}</small>
              <span>{{ labels[n.operation] }} {{ n.note }}</span>
            </div>
          </div>

          <template v-if="!a.closed">
            <a-input
              v-model:value="notes[a.id]"
              size="small"
              placeholder="填写交接说明或处理结果（勿填凭据）"
              :maxlength="350"
            />
            <div class="ai-actions">
              <a-button
                v-for="op in ['ack', 'urgent', 'mute', 'note', 'done']"
                :key="op"
                size="small"
                :disabled="busy || (['note', 'done'].includes(op) && !notes[a.id]?.trim())"
                @click="handle(a, op)"
              >
                {{ labels[op] }}
              </a-button>
              <a-button
                size="small"
                class="diagnose-btn"
                @click="diagnose(`${a.title} · ${a.evidence.source} · ${a.evidence.value} · ${a.evidence.note}`, a.seen.slice(0, 10))"
              >
                去排障
              </a-button>
            </div>
          </template>
        </article>
      </div>
      <p v-else class="side-empty">当前没有未恢复的告警与交接事项。</p>
    </section>

    <!-- 新建巡检计划弹窗 -->
    <a-modal
      v-model:open="planModalOpen"
      :title="`新建${labels[phase]}巡检计划`"
      ok-text="保存计划"
      cancel-text="取消"
      :confirm-loading="busy"
      :ok-button-props="{ disabled: !due }"
      :width="400"
      @ok="action('plan', { phase, due })"
    >
      <p class="plan-tip">请选择未来 24 小时内的北京时间，仅计划当日有效。</p>
      <a-date-picker
        v-model:value="due"
        show-time
        value-format="YYYY-MM-DDTHH:mm"
        format="YYYY-MM-DD HH:mm"
        placeholder="选择计划执行时间"
        style="width: 100%"
      />
    </a-modal>
  </div>
</template>

<style scoped>
.patrol-sidebar {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.patrol-alert {
  margin: 0;
  padding: 8px 11px;
  border-radius: 8px;
  background: var(--danger-soft);
  color: var(--danger);
  font-size: 12px;
}

.side-card {
  padding: 12px 14px;
}

.side-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 10px;
}

.side-head h3 {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  margin: 0;
  font-size: 13px;
  font-weight: 600;
}

.side-head small {
  font-size: 11px;
}

.side-head small.good { color: var(--success); }
.side-head small.muted { color: var(--text-muted); }

.count-badge {
  min-width: 18px;
  height: 17px;
  padding: 0 5px;
  border-radius: 99px;
  background: var(--accent-soft);
  color: var(--accent);
  font-size: 11px;
  display: inline-grid;
  place-items: center;
}

.toggle-closed {
  border: 0;
  background: none;
  color: var(--text-muted);
  font-size: 11px;
  cursor: pointer;
  padding: 0;
}

.toggle-closed:hover {
  color: var(--text-primary);
}

.timeline {
  display: flex;
  flex-direction: column;
  gap: 9px;
  position: relative;
}

.tl-row {
  display: flex;
  align-items: center;
  gap: 9px;
  font-size: 12px;
  cursor: pointer;
  padding: 3px 4px;
  border-radius: 6px;
}

.tl-row:hover {
  background: var(--surface-subtle);
}

.tl-dot,
.status-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex: none;
  background: #555;
}

.tl-dot.done,
.status-dot.done { background: var(--success); }
.tl-dot.next,
.status-dot.next { background: var(--accent); }
.tl-dot.bad,
.status-dot.bad { background: var(--danger); }

.tl-time {
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
  width: 44px;
  flex: none;
}

.tl-title {
  flex: 1;
  color: var(--text-primary);
}

.tl-state {
  font-size: 11px;
  color: var(--text-muted);
}

.tl-state.done { color: var(--success); }
.tl-state.next { color: var(--accent); }
.tl-state.bad { color: var(--danger); }

.tl-extra {
  padding: 6px 0 2px 18px;
}

.tl-detail {
  margin: 4px 0 2px 17px;
  padding: 7px 9px;
  border-radius: 7px;
  background: var(--surface-subtle);
  border: 1px solid var(--border-soft);
  font-size: 11.5px;
}

.tl-fin {
  color: var(--text-muted);
  margin-bottom: 5px;
}

.tl-ev {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  padding: 2px 0;
}

.tl-ev small {
  color: var(--text-secondary);
}

.alert-list {
  display: flex;
  flex-direction: column;
  gap: 9px;
  max-height: 400px;
  overflow: auto;
}

.alert-item {
  padding: 10px 11px;
  border-radius: 8px;
  background: var(--surface-subtle);
  border: 1px solid var(--border);
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.ai-head {
  display: flex;
  align-items: center;
  gap: 7px;
  font-size: 12.5px;
}

.ai-head strong {
  flex: 1;
  min-width: 0;
  font-weight: 600;
}

.ai-state {
  font-size: 11px;
  color: var(--accent);
}

.ai-meta {
  font-size: 11px;
  color: var(--text-muted);
}

.ai-evidence {
  padding: 6px 8px;
  border-radius: 6px;
  background: var(--code-bg);
  border: 1px solid var(--border-soft);
  font-size: 11.5px;
  color: var(--text-secondary);
  line-height: 1.5;
}

.ai-notes {
  display: flex;
  flex-direction: column;
  gap: 3px;
  font-size: 11.5px;
}

.ai-note-line {
  display: flex;
  gap: 6px;
  color: var(--text-secondary);
}

.ai-note-line small {
  color: var(--text-muted);
  flex: none;
}

.ai-actions {
  display: flex;
  gap: 5px;
  flex-wrap: wrap;
}

.diagnose-btn {
  border-color: var(--brand-border) !important;
  color: var(--accent) !important;
  background: var(--accent-soft) !important;
}

.side-empty {
  margin: 0;
  font-size: 12px;
  color: var(--text-muted);
  padding: 8px 0;
}

.plan-tip {
  margin: 0 0 12px;
  font-size: 12px;
  color: var(--text-secondary);
}
</style>
