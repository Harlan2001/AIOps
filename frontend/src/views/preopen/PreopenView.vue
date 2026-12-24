<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { CalendarOutlined, ReloadOutlined, SettingOutlined } from '@ant-design/icons-vue'
import { message } from 'ant-design-vue'

import { dimensionNames as DIM_LABELS, dimensionStatus } from './status'
import { useConversations } from '@/stores/conversations'
import {
  getPreopenStatus,
  refreshPreopen,
  type DimensionResult,
  type PreopenSnapshot,
} from '@/api/preopen'
import { checkRows } from './evidence'
import PatrolBoard, { type Board } from '@/components/operations/PatrolBoard.vue'
import BusinessEvidence, { type Business } from '@/components/operations/BusinessEvidence.vue'
import { account } from '@/stores/account'
import BusinessPanel from './BusinessPanel.vue'
import PatrolVisuals from './PatrolVisuals.vue'
import { isToday, phaseKeys, phases, type Phase } from './business'
import { usePlatformStore } from '@/stores/platform'
import PageHeader from '@/components/PageHeader.vue'

const STATE_MAP: Record<string, { tone: 'success' | 'warning' | 'danger' | 'neutral'; text: string }> = {
  tradable: { tone: 'success', text: '可以交易' },
  degraded: { tone: 'warning', text: '待确认' },
  not_ready: { tone: 'danger', text: '暂不可交易' },
  outside_hours: { tone: 'neutral', text: '非交易时段' },
}

const SESSION_MAP: Record<string, string> = {
  trading: '交易时段',
  pre_open: '开盘前',
  lunch_break: '午间休市',
  closed: '已收盘',
  holiday: '非交易日',
}

const router = useRouter()
const route = useRoute()
const sessions = useConversations()
const platform = usePlatformStore()
const snapshot = ref<PreopenSnapshot | null>(null)
const businessPanelRef = ref<InstanceType<typeof BusinessPanel>>()
const evidenceRef = ref<InstanceType<typeof BusinessEvidence>>()
const patrolRef = ref<InstanceType<typeof PatrolBoard>>()
const evidenceData = ref<Business>()
const boardData = ref<Board>()
const detailDrawerOpen = ref(false)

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
const errorMsg = ref('')

const hasData = computed(() => snapshot.value?.status === 'ok')
const stateTone = computed(() =>
  !isToday(snapshot.value?.checked_at)
    ? { tone: 'warning' as const, text: '历史快照 · 今日待检查' }
    : STATE_MAP[snapshot.value?.preopen_state ?? ''] ?? { tone: 'neutral' as const, text: '待核对' },
)
const sessionText = computed(() => SESSION_MAP[snapshot.value?.calendar?.session ?? ''] ?? '—')
const dimensions = computed<Record<string, DimensionResult>>(() => snapshot.value?.dimensions ?? {})
const dimKeys = computed(() =>
  [...new Set([...Object.keys(DIM_LABELS), ...Object.keys(dimensions.value)])].filter(key => dimensions.value[key]),
)
const selected = computed(
  () =>
    dimKeys.value.find(key => key === route.query.dimension) ??
    dimKeys.value.find(key => dimensionStatus(dimensions.value[key]) === '未通过') ??
    dimKeys.value.find(key => dimensionStatus(dimensions.value[key]) === '待核实') ??
    dimKeys.value[0],
)

function origin() {
  const { originLabel, originPlatform, originThread, chatThread, chatPlatform } = history.state
  return { originLabel, originPlatform, originThread, chatThread, chatPlatform }
}

function switchPhase(next: Phase) {
  void router.replace({ name: 'preopen', query: { phase: next }, state: origin() })
}

function choose(dimensionKey: string) {
  void router.replace({ name: 'preopen', query: { phase: 'pre', dimension: dimensionKey }, state: origin() })
}

const dimension = computed(() => dimensions.value[selected.value])
const headings = computed(() =>
  selected.value === 'core_services'
    ? ['服务', '检查范围', '健康状态']
    : selected.value === 'bis_init'
      ? ['任务', '任务编号', '执行状态']
      : ['通道', '网络', '会话状态'],
)
const rows = computed(() => (dimension.value ? checkRows(dimension.value) : []))
const current = computed(
  () =>
    rows.value.find(r => r.id === route.query.item) ??
    rows.value.find(r => r.tone === 'danger') ??
    rows.value.find(r => r.tone === 'warning') ??
    rows.value[0],
)
const blockers = computed(() =>
  snapshot.value?.blockers?.length ? snapshot.value.blockers : Object.values(dimensions.value).flatMap(d => d.blockers ?? []),
)

const reason = computed(() => {
  if (blockers.value.length) return `${blockers.value[0].object} · ${blockers.value[0].reason}`
  const pending = dimensions.value.trade_channels?.channels?.find(c => c.session_status === 'evidence_unavailable')
  if (pending) return `${pending.id} 缺少有效心跳证据，请核对采集状态和当前会话。`
  if (!hasData.value) return loading.value ? '正在读取最近一次快照…' : '暂无可用技术快照，可点击右上角发起一次检查。'
  if (!isToday(snapshot.value?.checked_at)) return '当前为历史快照，不能据此判断今日是否可以交易。'
  if (dimensions.value.trade_channels?.channels?.some(c => c.session_status === 'degraded')) {
    return '有可选会话未连通，核心服务与初始化已通过。'
  }
  return snapshot.value?.preopen_state === 'tradable' ? '本次开盘检查全部通过，可以正常交易。' : `${sessionText.value} · 请核对下方检查明细。`
})

// 汇总可视化环数据（全部基于真实检查与现场巡检结果，未执行保持 0）
const visualSummary = computed(() => {
  const allChecks = businessPanelRef.value?.all ?? []
  const siteChecks = evidenceData.value?.checks ?? []
  const phaseSite = siteChecks.filter(c => c.phase === phase.value)
  const techRows = platform.isIquant && phase.value === 'pre' && hasData.value ? Object.values(dimensions.value).flatMap(checkRows) : []

  let passed = techRows.filter(r => r.tone === 'success').length + phaseSite.filter(c => c.state === 'normal').length
  let review = techRows.filter(r => r.tone === 'warning').length + phaseSite.filter(c => c.state === 'review' || c.state === 'unknown').length
  let blocked = techRows.filter(r => r.tone === 'danger').length + phaseSite.filter(c => c.state === 'alert').length

  const phaseBiz = allChecks.filter(r => r.phase === phase.value && r.status !== '待接入')
  passed += phaseBiz.filter(r => r.status === '正常').length
  review += phaseBiz.filter(r => r.status === '待核实').length
  blocked += phaseBiz.filter(r => r.status === '异常').length

  const totalChecked = passed + review + blocked
  const calcPhasePct = (target: Phase) => {
    const runs = boardData.value?.runs.filter(r => r.phase === target) ?? []
    if (runs.some(r => r.state === 'normal')) return 100
    if (runs.some(r => r.state === 'alert' || r.state === 'review')) return 68
    if (target === 'pre' && platform.isIquant && hasData.value && isToday(snapshot.value?.checked_at)) {
      const total = techRows.length
      return total ? Math.round((techRows.filter(r => r.tone === 'success').length / total) * 100) : 0
    }
    const items = allChecks.filter(r => r.phase === target && r.status !== '待接入')
    if (items.length) return Math.round((items.filter(r => r.status === '正常').length / items.length) * 100)
    return 0
  }

  const headline =
    platform.isIquant && phase.value === 'pre' && hasData.value
      ? `${stateTone.value.text} · ${blockers.value.length ? `${blockers.value.length} 项阻断` : review ? `${review} 项待核实` : '核心检查通过'}`
      : blocked
        ? `${phases[phase.value]}巡检发现 ${blocked} 项异常，请立即核查`
        : totalChecked
          ? `${phases[phase.value]}检查已核对 ${totalChecked} 项（${passed} 项通过）`
          : `${platform.current.name} · ${phases[phase.value]}巡检待执行`

  const subtitle =
    platform.isIquant && phase.value === 'pre'
      ? reason.value
      : `当前平台 ${platform.current.name} · 仅展示真实核对结果，未接入项已自动收口`

  const tone: 'success' | 'warning' | 'danger' | 'neutral' =
    blocked > 0 ? 'danger' : review > 0 ? 'warning' : passed > 0 ? 'success' : 'neutral'
  const toneText = blocked > 0 ? '需处理' : review > 0 ? '待确认' : passed > 0 ? '已就绪' : '待巡检'

  return {
    passed,
    review,
    blocked,
    headline,
    subtitle,
    tone,
    toneText,
    ringValues: [calcPhasePct('post'), calcPhasePct('live'), calcPhasePct('pre')] as [number, number, number],
    ringCenter: totalChecked ? `${passed} / ${totalChecked}` : '待巡检',
    ringLabel: `${phases[phase.value]}就绪`,
  }
})

function chooseRow(item: string, openDrawer = false) {
  void router.replace({ name: 'preopen', query: { phase: 'pre', dimension: selected.value, item }, state: origin() })
  if (openDrawer) detailDrawerOpen.value = true
}

function investigate() {
  const row = current.value
  if (!row) return
  sessions.open()
  sessions.current.draft = {
    text: [
      'iQuant 开盘检查',
      snapshot.value?.checked_at,
      DIM_LABELS[selected.value],
      row.name,
      `${headings.value[1]} · ${row.meta}`,
      row.status,
      row.evidence,
      row.next,
    ]
      .filter(Boolean)
      .join('\n'),
  }
  void router.push({
    name: 'diagnose',
    state: { originLabel: '业务巡检', originPlatform: 'iquant', originThread: sessions.current.id },
  })
}

async function load() {
  if (!platform.isIquant || refreshing.value || loading.value) return
  loading.value = true
  errorMsg.value = ''
  try {
    snapshot.value = await getPreopenStatus()
  } catch (e) {
    errorMsg.value = e instanceof Error ? e.message : String(e)
  } finally {
    loading.value = false
  }
}

async function manualRefresh() {
  if (!platform.isIquant || refreshing.value || loading.value) return
  refreshing.value = true
  try {
    snapshot.value = await refreshPreopen()
    void evidenceRef.value?.load()
    errorMsg.value = ''
    message.info(snapshot.value.status === 'ok' ? '盘前技术检查已完成' : snapshot.value.message || '尚无检查结果')
  } catch (e) {
    message.error(e instanceof Error ? e.message : '检查失败')
  } finally {
    refreshing.value = false
  }
}

/** 页面右上角唯一刷新位：同步刷新当前页全部数据源。 */
function refreshAll() {
  void businessPanelRef.value?.reload()
  void evidenceRef.value?.load()
  void patrolRef.value?.reload()
  if (platform.isIquant) void load()
}

function afterPatrol() {
  void evidenceRef.value?.load()
  void businessPanelRef.value?.reload()
  if (platform.isIquant) void load()
}

const POLL_INTERVAL = 30000
let timer: ReturnType<typeof setInterval> | null = null
onMounted(() => {
  if (!platform.isIquant) return
  void load()
  timer = setInterval(() => void load(), POLL_INTERVAL)
})
onBeforeUnmount(() => {
  if (timer !== null) clearInterval(timer)
})
</script>

<template>
  <div class="page-shell preopen">
    <PageHeader title="业务巡检">
      <template #title-extra>
        <div class="seg-pills" role="tablist" aria-label="巡检时段">
          <button
            v-for="key in phaseKeys"
            :key="key"
            type="button"
            :aria-pressed="phase === key"
            @click="switchPhase(key)"
          >
            <i v-if="(businessPanelRef?.alerts ?? []).some(r => r.phase === key)" class="tab-dot" />
            {{ phases[key] }}
            <small v-if="(businessPanelRef?.alerts ?? []).some(r => r.phase === key)">
              ({{ (businessPanelRef?.alerts ?? []).filter(r => r.phase === key).length }})
            </small>
          </button>
        </div>
      </template>

      <template #extra>
        <span class="stamp-note">
          {{ snapshot?.checked_at ? `${snapshot.checked_at.slice(11, 16)} 检查` : '每 30 秒同步' }}
        </span>
        <button
          type="button"
          class="icon-refresh"
          aria-label="刷新指标"
          title="刷新当前巡检页面数据"
          :disabled="loading || businessPanelRef?.loading"
          @click="refreshAll"
        >
          <ReloadOutlined :spin="loading || businessPanelRef?.loading" />
        </button>
        <a-button size="small" aria-label="巡检规则" @click="businessPanelRef?.openRules()">
          <SettingOutlined />巡检规则
        </a-button>
        <a-button v-if="account.enabled" size="small" @click="patrolRef?.openPlanModal()">
          <CalendarOutlined />新建计划
        </a-button>
        <a-button
          v-if="account.enabled"
          type="primary"
          size="small"
          :loading="patrolRef?.busy"
          @click="patrolRef?.runNow()"
        >
          立即执行{{ phases[phase] }}巡检
        </a-button>
      </template>
    </PageHeader>

    <!-- 现代可视化顶部双卡：三时段同心进度环 + 7 日基线偏差棒棒糖图 -->
    <PatrolVisuals
      :phase="phase"
      :headline="visualSummary.headline"
      :subtitle="visualSummary.subtitle"
      :tone="visualSummary.tone"
      :tone-text="visualSummary.toneText"
      :passed="visualSummary.passed"
      :review="visualSummary.review"
      :blocked="visualSummary.blocked"
      :ring-values="visualSummary.ringValues"
      :ring-center="visualSummary.ringCenter"
      :ring-label="visualSummary.ringLabel"
      :series-list="evidenceData?.series ?? []"
    />

    <!-- 主体 7:3 双栏分工 -->
    <div class="patrol-layout" :class="{ 'single-col': !account.enabled }">
      <div class="patrol-main">
        <!-- iQuant 盘前技术检查（统一紧凑列表 + 右侧抽屉看依据） -->
        <section v-if="phase === 'pre' && platform.isIquant" class="surface-card tech-card">
          <header class="tech-head">
            <div>
              <h2>盘前技术检查 <small>{{ snapshot?.checked_at || '暂无检查时间' }}</small></h2>
            </div>
            <div class="tech-actions">
              <div v-if="hasData && dimKeys.length" class="seg-pills">
                <button
                  v-for="key in dimKeys"
                  :key="key"
                  type="button"
                  :aria-pressed="selected === key"
                  @click="choose(key)"
                >
                  <i class="dim-dot" :data-status="dimensionStatus(dimensions[key])" />
                  {{ DIM_LABELS[key] || key }}
                </button>
              </div>
              <a-button size="small" :loading="refreshing" :disabled="loading" @click="manualRefresh">
                检查技术状态
              </a-button>
            </div>
          </header>

          <a-alert
            v-if="errorMsg"
            type="warning"
            show-icon
            style="margin: 0 14px 10px"
            :message="hasData ? '读取失败，仍显示上次快照' : '暂时无法读取快照'"
          />

          <template v-if="hasData && dimension">
            <p v-if="dimension.note" class="tech-note">{{ dimension.note }}</p>
            <div class="check-head check-row" aria-hidden="true">
              <span>状态</span>
              <span v-for="label in headings.slice(0, 2)" :key="label">{{ label }}</span>
              <span>检查依据</span>
              <span>操作</span>
            </div>
            <div
              v-for="row in rows"
              :key="row.id"
              class="check-row item-row"
              :class="{ active: current?.id === row.id }"
              @click="chooseRow(row.id, true)"
            >
              <span>
                <span class="status-pill" :class="row.tone"><i class="dot" />{{ row.status }}</span>
              </span>
              <span class="row-name">{{ row.name }}</span>
              <span class="row-meta">{{ row.meta }}</span>
              <span class="reason">{{ row.evidence }}</span>
              <span class="row-acts">
                <button type="button" class="link-btn" @click.stop="chooseRow(row.id, true)">查看依据</button>
                <button
                  v-if="row.tone !== 'success'"
                  type="button"
                  class="link-btn orange"
                  @click.stop="chooseRow(row.id, false); investigate()"
                >
                  排障
                </button>
              </span>
            </div>
            <p v-if="!rows.length" class="tech-empty">
              {{ dimension.state === 'skip' ? '本次未执行此项检查' : '快照未提供分项明细' }}
            </p>
          </template>
          <p v-else-if="!errorMsg" class="tech-empty">{{ reason }}</p>
        </section>

        <BusinessEvidence v-if="account.enabled" ref="evidenceRef" :phase="phase" @loaded="d => (evidenceData = d)" />
        <BusinessPanel ref="businessPanelRef" :phase="phase" />
      </div>

      <aside v-if="account.enabled" class="patrol-side">
        <PatrolBoard ref="patrolRef" :phase="phase" @checked="afterPatrol" @loaded="b => (boardData = b)" />
      </aside>
    </div>

    <!-- 盘前技术检查依据抽屉（不再铺在页面底部） -->
    <a-drawer
      :open="detailDrawerOpen && !!current"
      :title="current ? `${current.name} · 检查依据` : '检查依据'"
      width="min(520px, 96vw)"
      @close="detailDrawerOpen = false"
    >
      <div v-if="current" class="drawer-evidence">
        <dl class="ev-dl">
          <dt>检查状态</dt><dd><span class="status-pill" :class="current.tone"><i class="dot" />{{ current.status }}</span></dd>
          <dt>已确认</dt><dd>{{ headings[1] }} · {{ current.meta }}。{{ current.evidence }}</dd>
          <template v-if="current.extra.length">
            <dt>详细记录</dt>
            <dd><div v-for="line in current.extra" :key="line">{{ line }}</div></dd>
          </template>
          <template v-if="current.tone !== 'success'">
            <dt>仍需核实</dt><dd>{{ current.next }}</dd>
          </template>
          <dt>下一步</dt>
          <dd>{{ current.tone === 'success' ? current.next : '将检查对象、时间和当前依据带入会话，补充日志后继续排查。' }}</dd>
        </dl>
        <a-button type="primary" @click="investigate">带入诊断会话</a-button>
      </div>
    </a-drawer>
  </div>
</template>

<style scoped>
.preopen {
  overflow-wrap: anywhere;
}

.tab-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--accent);
}

.stamp-note {
  font-size: 11.5px;
  color: var(--text-muted);
}

.icon-refresh {
  display: inline-grid;
  place-items: center;
  width: 28px;
  height: 28px;
  border: 1px solid var(--border);
  border-radius: 7px;
  background: var(--surface);
  color: var(--text-secondary);
  cursor: pointer;
}

.icon-refresh:hover {
  background: var(--surface-hover);
  color: var(--text-primary);
}

.patrol-layout {
  display: grid;
  grid-template-columns: minmax(0, 1.9fr) minmax(300px, 1fr);
  gap: 12px;
  align-items: start;
}

.patrol-layout.single-col {
  grid-template-columns: minmax(0, 1fr);
}

.patrol-main,
.patrol-side {
  min-width: 0;
}

.tech-card {
  margin-bottom: 12px;
  overflow: hidden;
}

.tech-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 11px 14px;
  flex-wrap: wrap;
}

.tech-head h2 {
  margin: 0;
  font-size: 13.5px;
  font-weight: 600;
}

.tech-head small {
  margin-left: 7px;
  font-weight: 400;
  font-size: 11px;
  color: var(--text-muted);
}

.tech-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.dim-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--text-muted);
}

.dim-dot[data-status="通过"] { background: var(--success); }
.dim-dot[data-status="待核实"] { background: var(--accent); }
.dim-dot[data-status="未通过"] { background: var(--danger); }

.tech-note,
.tech-empty {
  margin: 0;
  padding: 8px 14px 12px;
  font-size: 12px;
  color: var(--text-secondary);
}

.check-row {
  display: grid;
  grid-template-columns: 78px minmax(110px, 1.2fr) minmax(80px, 0.9fr) minmax(0, 2fr) 104px;
  gap: 10px;
  align-items: center;
  padding: 9px 14px;
  border-top: 1px solid var(--border-soft);
  font-size: 12px;
}

.check-head {
  background: var(--surface-subtle);
  color: var(--text-muted);
  font-size: 11.5px;
  padding-block: 7px;
}

.item-row {
  cursor: pointer;
  transition: background 120ms ease;
}

.item-row:hover,
.item-row.active {
  background: var(--surface-subtle);
}

.row-name {
  font-weight: 550;
  color: var(--text-primary);
}

.row-meta {
  color: var(--text-secondary);
}

.reason {
  color: var(--text-secondary);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.row-acts,
.check-head span:last-child {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
}

.link-btn {
  border: 0;
  background: none;
  color: var(--blue-text);
  font-size: 11.5px;
  padding: 0;
  cursor: pointer;
}

.link-btn.orange {
  color: var(--accent);
}

.link-btn:hover {
  text-decoration: underline;
}

.status-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 1px 7px;
  border-radius: 99px;
  font-size: 11px;
  background: var(--surface-2);
  color: var(--text-secondary);
}

.status-pill .dot {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: currentColor;
}

.status-pill.success { background: var(--success-soft); color: var(--success); }
.status-pill.warning { background: var(--warning-soft); color: var(--warning); }
.status-pill.danger { background: var(--danger-soft); color: var(--danger); }

.ev-dl {
  display: grid;
  grid-template-columns: 74px minmax(0, 1fr);
  gap: 10px 14px;
  margin: 0 0 18px;
  font-size: 12.5px;
  line-height: 1.65;
}

.ev-dl dt {
  color: var(--text-muted);
}

.ev-dl dd {
  margin: 0;
  color: var(--text-primary);
}

@media (max-width: 1120px) {
  .patrol-layout {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 760px) {
  .check-head {
    display: none;
  }

  .check-row {
    grid-template-columns: auto 1fr auto;
    gap: 6px 8px;
  }

  .reason {
    grid-column: 1 / -1;
  }
}
</style>
