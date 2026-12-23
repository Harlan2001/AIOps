<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { dimensionNames as DIM_LABELS, dimensionStatus } from './status'
import { useConversations } from '@/stores/conversations'
import { ReloadOutlined } from '@ant-design/icons-vue'
import { message } from 'ant-design-vue'

import {
  getPreopenStatus,
  refreshPreopen,
  type DimensionResult,
  type PreopenSnapshot,
} from '@/api/preopen'
import { checkRows } from './evidence'
import PatrolBoard from '@/components/operations/PatrolBoard.vue'
import BusinessEvidence from '@/components/operations/BusinessEvidence.vue'
import { account } from '@/stores/account'
import BusinessPanel from './BusinessPanel.vue'
import { isToday, phaseKeys, type Phase } from './business'
import { usePlatformStore } from '@/stores/platform'
import PageHeader from '@/components/PageHeader.vue'

/* ---- 映射 ---- */
const STATE_MAP: Record<string, { color: string; text: string }> = {
  tradable: { color: 'success', text: '可以交易' },
  degraded: { color: 'warning', text: '待确认' },
  not_ready: { color: 'error', text: '暂不可交易' },
  outside_hours: { color: 'default', text: '非交易时段' },
}
const SESSION_MAP: Record<string, string> = {
  trading: '交易时段', pre_open: '开盘前', lunch_break: '午间休市',
  closed: '已收盘', holiday: '非交易日',
}
const router = useRouter()
const route = useRoute()
const sessions = useConversations()
const platform = usePlatformStore()
const snapshot = ref<PreopenSnapshot | null>(null)
const phase = computed<Phase>(() => {
  const query = route.query.phase as Phase
  if (phaseKeys.includes(query)) return query
  if (route.query.dimension) return 'pre'
  const session = snapshot.value?.calendar?.session
  if (isToday(snapshot.value?.checked_at)) {
    if (session === 'closed') return 'post'
    if (session === 'trading' || session === 'lunch_break') return 'live'
  }
  return 'pre'
})

const loading = ref(false)
const refreshing = ref(false)
const evidenceVersion=ref(0)
function afterPatrol(){evidenceVersion.value++;void load()}
const errorMsg = ref('')

const hasData = computed(() => snapshot.value?.status === 'ok')
const stateTone = computed(() =>
  !isToday(snapshot.value?.checked_at) ? { color:'warning', text:'历史快照 · 今日待检查' } :
  STATE_MAP[snapshot.value?.preopen_state ?? ''] ?? { color: 'default', text: '未知' },
)
const sessionText = computed(() => SESSION_MAP[snapshot.value?.calendar?.session ?? ''] ?? '—')
const dimensions = computed<Record<string, DimensionResult>>(() => snapshot.value?.dimensions ?? {})
const dimKeys = computed(() => [...new Set([...Object.keys(DIM_LABELS), ...Object.keys(dimensions.value)])]
  .filter(key => dimensions.value[key]))
const selected = computed(() => dimKeys.value.find(key => key === route.query.dimension)
  ?? dimKeys.value.find(key => dimensionStatus(dimensions.value[key]) === '未通过')
  ?? dimKeys.value.find(key => dimensionStatus(dimensions.value[key]) === '待核实')
  ?? dimKeys.value[0])
function origin() {
  const { originLabel,originPlatform,originThread,chatThread,chatPlatform } = history.state
  return { originLabel,originPlatform,originThread,chatThread,chatPlatform }
}
function choose(dimension:string) {
  void router.replace({ name:'preopen', query:{ phase:'pre', dimension },state:origin() })
}
const dimension = computed(() => dimensions.value[selected.value])
const headings = computed(() => selected.value === 'core_services' ? ['服务','检查范围','健康状态']
  : selected.value === 'bis_init' ? ['任务','任务编号','执行状态'] : ['通道','网络','会话状态'])
const rows = computed(() => dimension.value ? checkRows(dimension.value) : [])
const current = computed(() => rows.value.find(r => r.id === route.query.item)
  ?? rows.value.find(r => r.tone === 'danger') ?? rows.value.find(r => r.tone === 'warning') ?? rows.value[0])
const blockers = computed(() => snapshot.value?.blockers?.length ? snapshot.value.blockers
  : Object.values(dimensions.value).flatMap(d => d.blockers ?? []))
const reason = computed(() => {
  if (blockers.value.length) return ''
  const pending = dimensions.value.trade_channels?.channels?.find(c => c.session_status === 'evidence_unavailable')
  if (pending) return pending.id + ' 缺少有效心跳证据，请核对采集状态和当前会话。'
  if (!hasData.value) return loading.value ? '正在读取最近一次快照…' : '暂无可用快照，可手动发起一次检查。'
  if (!isToday(snapshot.value?.checked_at)) return '仅供回顾，不能据此判断今日是否可以交易。'
  if (dimensions.value.trade_channels?.channels?.some(c => c.session_status === 'degraded')) {
    return '有可选会话未连通，请在交易通道分项核对受影响的功能。'
  }
  return snapshot.value?.preopen_state === 'tradable' ? '本次开盘检查通过。' : sessionText.value + ' · 请核对下方分项状态。'
})
function chooseRow(item:string) {
  void router.replace({ name:'preopen', query:{ phase:'pre', dimension:selected.value, item },state:origin() })
}
function investigate() {
  const row = current.value
  if (!row) return
  sessions.open()
  sessions.current.draft = { text:['iQuant 开盘检查', snapshot.value?.checked_at, DIM_LABELS[selected.value],
    row.name, headings.value[1] + ' · ' + row.meta, row.status, row.evidence, row.next].filter(Boolean).join('\n') }
  void router.push({ name:'diagnose', state:{ originLabel:'业务巡检', originPlatform:'iquant', originThread:sessions.current.id } })
}

/* ---- 生命周期 ---- */
async function load() {
  if (!platform.isIquant || refreshing.value || loading.value) return
  loading.value = true; errorMsg.value = ''
  try { snapshot.value = await getPreopenStatus() }
  catch (e) { errorMsg.value = e instanceof Error ? e.message : String(e) }
  finally { loading.value = false }
}
async function manualRefresh() {
  if (!platform.isIquant || refreshing.value || loading.value) return
  refreshing.value = true
  try { snapshot.value = await refreshPreopen(); evidenceVersion.value++; errorMsg.value = ''; message.info(snapshot.value.status === 'ok' ? '检查已完成' : snapshot.value.message || '尚无检查结果') }
  catch (e) { message.error(e instanceof Error ? e.message : '检查失败') }
  finally { refreshing.value = false }
}
const POLL_INTERVAL = 30000
let timer: ReturnType<typeof setInterval> | null = null
onMounted(() => { if (!platform.isIquant) return; void load(); timer = setInterval(() => void load(), POLL_INTERVAL) })
onBeforeUnmount(() => { if (timer !== null) clearInterval(timer) })
</script>

<template>
  <div class="preopen">
    <PageHeader title="业务巡检">
      <template #extra><span class="muted">{{ platform.current.name }} · 每 30 秒读取快照</span></template>
    </PageHeader>
    <BusinessEvidence v-if="account.enabled" :phase="phase" :key="evidenceVersion" />
    <PatrolBoard v-if="account.enabled" :phase="phase" @checked="afterPatrol" />
    <BusinessPanel :phase="phase" />
    <template v-if="phase==='pre' && platform.isIquant">
    <h3>盘前技术检查 <small class="muted">{{ snapshot?.checked_at || '暂无检查时间' }}</small></h3>
    <a-alert v-if="errorMsg" type="warning" show-icon :message="hasData ? '读取失败，仍显示上次快照' : '暂时无法读取快照'">
      <template #action><a-button size="small" @click="load">重试</a-button></template>
    </a-alert>
    <section class="gate surface-card">
      <div>
        <h2 :class="stateTone.color">{{ hasData ? stateTone.text : errorMsg ? '状态未知' : '尚未检查' }}
          <small v-if="snapshot?.calendar">{{ snapshot.calendar.is_trading_day ? '交易日' : '非交易日' }} · {{ sessionText }}</small>
        </h2>
        <div v-if="blockers.length" class="blocker-list" tabindex="0" aria-label="全部阻断原因">
          <p v-if="blockers.length > 3">共 {{ blockers.length }} 项阻断</p>
          <p v-for="(b,i) in blockers" :key="i">{{ b.object }} · {{ b.reason }}</p>
        </div>
        <p v-else>{{ reason }}</p>
      </div>
      <a-button type="primary" :loading="refreshing" :disabled="loading" @click="manualRefresh"><ReloadOutlined />检查技术状态</a-button>
    </section>
    <template v-if="hasData && dimension">
      <nav class="view-tabs" aria-label="检查分项">
        <button v-for="key in dimKeys" :key="key" :aria-pressed="selected === key" @click="choose(key)">
          {{ DIM_LABELS[key] || key }}<i :data-status="dimensionStatus(dimensions[key])" :title="dimensionStatus(dimensions[key])" />
        </button>
        <span class="muted">分项{{ dimensionStatus(dimension) }} · 每 30 秒读取快照</span>
      </nav>
      <p v-if="dimension.note" class="panel-note">{{ dimension.note }}</p>
      <div class="check-head check-row" aria-hidden="true"><span v-for="label in headings" :key="label">{{ label }}</span><span>检查依据</span><span>操作</span></div>
      <button v-for="row in rows" :key="row.id" class="check-row" :aria-pressed="current?.id === row.id" @click="chooseRow(row.id)">
        <span>{{ row.name }}</span><span>{{ row.meta }}</span><span :class="row.tone">{{ row.status }}</span>
        <span class="reason">{{ row.evidence }}</span><span>{{ row.tone === 'success' ? '查看' : '排查' }}</span>
      </button>
      <p v-if="!rows.length" class="panel-note">{{ dimension.state === 'skip' ? '本次未执行此项检查' : '快照未提供分项明细' }}</p>
      <section v-if="current" class="evidence surface-card" aria-live="polite">
        <h3>{{ current.name }} 的检查依据</h3>
        <dl>
          <dt>已确认</dt><dd>{{ headings[1] }} · {{ current.meta }}。{{ current.evidence }}</dd>
          <template v-if="current.extra.length"><dt>明细</dt><dd><div v-for="line in current.extra" :key="line">{{ line }}</div></dd></template>
          <template v-if="current.tone !== 'success'"><dt>仍需核实</dt><dd>{{ current.next }}</dd></template>
          <dt>下一步</dt><dd>{{ current.tone === 'success' ? current.next : '将检查对象、时间和当前依据带入会话，补充日志后继续排查。' }}</dd>
        </dl>
        <a-button type="primary" @click="investigate">带入诊断会话</a-button>
      </section>
    </template>
    </template>
  </div>
</template>

<style scoped>
.preopen { overflow-wrap:anywhere; }
.preopen :deep(.page-header) { align-items:center; }
.preopen :deep(h1) { margin:0; }
.gate,.evidence { padding:18px 20px; }
.gate { display:flex; align-items:center; justify-content:space-between; gap:16px; margin:14px 0 20px; }
.gate > div { min-width:0; }
h2 { font-size:18px; font-weight:550; margin:0 0 7px; }
h2 small,.muted { color:var(--text-secondary); font-weight:400; font-size:12px; margin-left:12px; }
.blocker-list { max-height:92px; overflow:auto; }
p { margin:0; line-height:23px; }
.success { color:var(--success); }
.error,.danger { color:var(--danger); }
.warning { color:var(--warning); }
.view-tabs .muted { margin-left:auto; }
i { display:inline-block; margin:0 0 2px 7px; width:5px; height:5px; border-radius:50%; background:var(--text-muted); }
i[data-status="通过"] { background:var(--success); }
i[data-status="待核实"] { background:var(--warning); }
i[data-status="未通过"] { background:var(--danger); }
.check-row { display:grid; width:100%; grid-template-columns:1.3fr 1fr 1fr 2.3fr 60px; gap:16px; text-align:left; padding:15px 18px; background:transparent; color:var(--text-primary); border:0; border-bottom:1px solid var(--border); align-items:center; line-height:1.6; cursor:pointer; }
.check-row > span { min-width:0; overflow-wrap:anywhere; }
.check-head { background:var(--surface); border:0; border-radius:6px; color:var(--text-secondary); font-size:13px; padding-block:9px; cursor:default; }
.check-row > span:last-child { text-align:center; }
button.check-row:hover,button.check-row[aria-pressed=true] { background:#151515; }
button.check-row[aria-pressed=true] { box-shadow:inset 2px 0 #979797; }
.reason { display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden; }
.evidence { margin-top:20px; }
h3 { font-size:16px; font-weight:550; margin:0; }
dl { display:grid; grid-template-columns:88px 1fr; line-height:1.7; gap:10px 16px; margin:16px 0 18px; }
dt { color:var(--text-secondary); }
dd { margin:0; min-width:0; }
@media(max-width:760px) {
 .preopen :deep(.page-header) { flex-direction:row; flex-wrap:wrap; gap:6px; }
 .preopen :deep(.page-actions) { width:auto; }
 .preopen :deep(h1) { white-space:nowrap; }
 .muted { margin:0; }
 .gate { flex-wrap:wrap; }
 .view-tabs { gap:12px; }
 .view-tabs .muted,.check-head { display:none; }
 button.check-row { grid-template-columns:1fr auto auto; gap:8px; padding:12px; }
 .reason { grid-column:1/3; }
 dl { grid-template-columns:65px 1fr; gap:8px; }
 .gate,.evidence { padding:14px; }
}
</style>
