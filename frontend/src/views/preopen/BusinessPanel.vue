<script setup lang="ts">
import { message } from 'ant-design-vue'
import { http } from '@/api/client'
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { usePlatformStore } from '@/stores/platform'
import { useConversations } from '@/stores/conversations'
import { phases, tradeDetail, useBusinessChecks, type Phase } from './business'
import InspectionRules from './InspectionRules.vue'

const props = defineProps<{ phase: Phase }>()
const platform = usePlatformStore()
const router = useRouter()
const route = useRoute()
const sessions = useConversations()
const { all, data, alerts, failed, loading, reload } = useBusinessChecks()
const rulesRef = ref<InstanceType<typeof InspectionRules>>()
const showPendingMetrics = ref(false)
const statusFilter = ref<'all' | 'abnormal'>('all')

const rows = computed(() => all.value.filter(row => row.phase === props.phase))
const activeRows = computed(() => rows.value.filter(row => row.status !== '待接入'))
const placeholderRows = computed(() => rows.value.filter(row => row.status === '待接入'))
const displayedRows = computed(() => {
  const base = activeRows.value.length ? activeRows.value : rows.value
  if (statusFilter.value === 'abnormal') return base.filter(r => r.status === '异常' || r.status === '待核实')
  return base
})
const selected = computed(
  () =>
    rows.value.find(row => row.id === route.query.metric) ??
    rows.value.find(row => row.status === '异常') ??
    activeRows.value[0] ??
    rows.value[0],
)
const stamp = computed(() => data.value?.phases[props.phase]?.checked_at)
const trades = computed(() => (props.phase === 'pre' ? undefined : tradeDetail(platform.platform, data.value)))
const incident = computed(() => selected.value.check?.incident)
const acting = ref(false)

async function act(action: 'mute' | 'resume' | 'ack' | 'escalate') {
  if (acting.value || loading.value) return
  acting.value = true
  try {
    await http.post('/v1/inspections/action', {
      platform: platform.platform,
      event_id: selected.value.check?.event_id,
      action,
    })
    await reload()
  } catch {
    message.warning('告警操作未确认，请刷新指标')
  } finally {
    acting.value = false
  }
}

function navigate(phase: Phase, metric?: string) {
  const { originLabel, originPlatform, originThread, chatThread, chatPlatform } = history.state
  void router.replace({
    name: 'preopen',
    query: { phase, metric },
    state: { originLabel, originPlatform, originThread, chatThread, chatPlatform },
  })
}

function investigate() {
  const row = selected.value
  const text = [
    row.source,
    platform.current.name,
    phases[props.phase],
    row.stamp,
    row.name,
    row.value,
    '历史均值 ' + row.average,
    '上限 ' + row.limit,
    row.detail,
    row.help,
  ]
    .filter(Boolean)
    .join(' · ')
  const check = row.check
  if (check?.report && check.event_id && data.value && data.value.source !== 'missing') {
    sessions.openInspection(
      text,
      row.stamp ?? '',
      row.id,
      check.event_id,
      check.report,
      data.value.source,
      check.token,
      check.context_id,
      check.workflow,
    )
  } else {
    sessions.open()
    sessions.current.draft = { text, policy: 'rules' }
  }
  void router.push({
    name: 'diagnose',
    state: { originLabel: '业务巡检', originPlatform: platform.platform, originThread: sessions.current.id },
  })
}

defineExpose({
  all,
  alerts,
  loading,
  reload,
  openRules: () => rulesRef.value?.show(),
})
</script>

<template>
  <!-- 隐藏入口容器，由页面顶部按钮触发或直接渲染巡检规则抽屉 -->
  <span class="hidden-rules-mount">
    <InspectionRules ref="rulesRef" :rows="all" :metric="selected.id" :snapshot="data" :loading="loading" @reload="reload" />
  </span>

  <section class="metrics surface-card">
    <header class="card-head">
      <div>
        <h2>{{ { pre: '盘前业务指标', live: '盘中交易量与行为核对', post: '盘后收盘与清算核对' }[phase] }}</h2>
        <span class="stamp">
          {{ selected.source }} ·
          {{ failed ? '指标读取失败' : stamp ? '采集于 ' + new Date(stamp).toLocaleString('zh-CN', { hour12: false }) : loading ? '读取中…' : '尚未收到业务快照' }}
        </span>
      </div>
      <div class="head-right">
        <div class="seg-pills">
          <button type="button" :aria-pressed="statusFilter === 'all'" @click="statusFilter = 'all'">
            全部 {{ activeRows.length || rows.length }}
          </button>
          <button type="button" :aria-pressed="statusFilter === 'abnormal'" @click="statusFilter = 'abnormal'">
            仅看异常 {{ rows.filter(r => r.status === '异常').length }}
          </button>
        </div>
      </div>
    </header>

    <div class="metric labels">
      <span>状态</span><span>业务指标</span><span>实际值</span><span>历史均值</span><span>上限</span>
    </div>

    <button
      v-for="row in displayedRows"
      :key="row.id"
      type="button"
      class="metric"
      :aria-pressed="selected.id === row.id"
      @click="navigate(phase, row.id)"
    >
      <span class="status-cell">
        <span class="status-pill" :data-status="row.status"><i class="dot" />{{ row.status }}</span>
      </span>
      <span class="name-cell">
        {{ row.name }}
        <small v-if="row.check?.baseline?.direction === 'down'"> · 同期偏低</small>
        <small v-if="row.check?.baseline?.direction === 'up'"> · 同期偏高</small>
      </span>
      <span class="num-cell">{{ row.value }}</span>
      <span class="num-cell muted">{{ row.average }}</span>
      <span class="num-cell muted">{{ row.limit }}</span>
    </button>

    <div v-if="statusFilter === 'abnormal' && !displayedRows.length" class="empty-filter">
      当前时段暂无异常业务指标。
    </div>

    <!-- 未接入数据源的占位指标默认折叠，不占首屏空间 -->
    <div v-if="activeRows.length && placeholderRows.length" class="placeholder-fold">
      <button type="button" class="fold-trigger" @click="showPendingMetrics = !showPendingMetrics">
        <span>{{ showPendingMetrics ? '▾' : '▸' }} 未接入数据源的占位指标（{{ placeholderRows.length }} 项：{{ placeholderRows.map(r => r.name).join('、') }}）</span>
        <small>{{ showPendingMetrics ? '收起' : '展开查看' }}</small>
      </button>
      <template v-if="showPendingMetrics">
        <button
          v-for="row in placeholderRows"
          :key="row.id"
          type="button"
          class="metric muted-row"
          :aria-pressed="selected.id === row.id"
          @click="navigate(phase, row.id)"
        >
          <span class="status-cell"><span class="status-pill" data-status="待接入"><i class="dot" />待接入</span></span>
          <span class="name-cell">{{ row.name }}</span>
          <span class="num-cell muted">{{ row.value }}</span>
          <span class="num-cell muted">{{ row.average }}</span>
          <span class="num-cell muted">{{ row.limit }}</span>
        </button>
      </template>
    </div>

    <footer v-if="trades" class="info-foot">
      <div>
        <strong>{{ trades.title }}</strong> · 仅供核对，不计入全平台交易量
        <p v-if="trades.status === 'available'">{{ trades.day }} · 当日表 {{ trades.count }} 笔</p>
        <p v-else-if="trades.status === 'day_mismatch'">库内交易日为 {{ trades.day }}，与今日不同</p>
        <p v-else-if="trades.status === 'review'">当日成交状态或编号待核实，暂不计数</p>
        <p v-else>{{ trades.status === 'unavailable' ? '读取失败' : '暂无当日明细' }}</p>
        <p v-if="trades.previous_count != null">{{ trades.previous_day }} · 历史表 {{ trades.previous_count }} 笔</p>
        <p v-else-if="trades.previous_review">{{ trades.previous_day }} · 历史成交状态或编号待核实</p>
        <small>只读查询 · {{ new Date(trades.checked_at).toLocaleString('zh-CN', { hour12: false, timeZone: 'Asia/Shanghai' }) }}</small>
      </div>
    </footer>

    <footer v-if="selected.check?.baseline" class="info-foot">
      同期对比 · {{ selected.check.baseline.text }}（独立于上限判断）
    </footer>

    <footer v-if="incident" class="info-foot">
      <div>
        异常采样 {{ incident.samples }} 次 · 首次 {{ incident.first_at }} · 最近 {{ incident.last_at }}
        <p>
          跨度 {{ incident.duration_seconds }} 秒 · 峰值 {{ incident.peak }} ·
          {{ incident.priority === 'high' ? '高优先级' : '普通优先级' }} ·
          {{ incident.acknowledged ? '已确认' : '待确认' }}
          <span v-if="incident.muted_until"> · 静默至 {{ incident.muted_until }}</span>
        </p>
      </div>
      <a-space v-if="data?.source === 'mock'" wrap>
        <a-button size="small" :disabled="acting || incident.acknowledged" @click="act('ack')">确认告警</a-button>
        <a-button size="small" :disabled="acting" @click="act(incident.muted_until ? 'resume' : 'mute')">
          {{ incident.muted_until ? '恢复提醒' : '静默 15 分钟' }}
        </a-button>
        <a-button size="small" :disabled="acting || incident.priority === 'high'" @click="act('escalate')">提升优先级</a-button>
      </a-space>
    </footer>

    <footer class="info-foot">
      <div>
        <strong>{{ selected.name }}</strong>
        <span>{{ [selected.compare, selected.detail].filter(Boolean).join(' · ') }}</span>
        <p>{{ selected.help }}{{ selected.status === '待接入' ? ' 暂无测量值，不计为通过。' : '' }}</p>
      </div>
      <a-button v-if="selected.status === '异常' && !failed" type="primary" size="small" @click="investigate">
        带入诊断会话
      </a-button>
    </footer>
  </section>
</template>

<style scoped>
.hidden-rules-mount {
  display: none;
}

.metrics {
  overflow: hidden;
  margin-bottom: 12px;
  font-variant-numeric: tabular-nums;
}

.card-head,
.info-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 11px 14px;
  gap: 10px;
  flex-wrap: wrap;
}

.card-head h2 {
  font-size: 13.5px;
  margin: 0 0 2px;
  font-weight: 600;
}

.stamp {
  font-size: 11.5px;
  color: var(--text-muted);
}

.metric {
  display: grid;
  grid-template-columns: 78px minmax(110px, 1.8fr) 1fr 1fr 1fr;
  width: 100%;
  align-items: center;
  gap: 10px;
  text-align: right;
  border: 0;
  border-top: 1px solid var(--border-soft);
  padding: 9px 14px;
  background: none;
  font-size: 12.5px;
  color: inherit;
}

.labels {
  background: var(--surface-subtle);
  color: var(--text-muted);
  font-size: 11.5px;
  padding-block: 7px;
}

.metric span:nth-child(1),
.metric span:nth-child(2) {
  text-align: left;
}

button.metric {
  cursor: pointer;
  transition: background 120ms ease;
}

button.metric:hover,
button.metric[aria-pressed="true"] {
  background: var(--surface-hover);
}

.name-cell {
  font-weight: 550;
  color: var(--text-primary);
}

.name-cell small {
  font-weight: 400;
  color: var(--accent);
}

.num-cell {
  font-variant-numeric: tabular-nums;
  font-weight: 600;
}

.num-cell.muted {
  font-weight: 400;
  color: var(--text-secondary);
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

.status-pill[data-status="异常"] {
  background: var(--danger-soft);
  color: var(--danger);
}

.status-pill[data-status="正常"] {
  background: var(--success-soft);
  color: var(--success);
}

.status-pill[data-status="待核实"] {
  background: var(--warning-soft);
  color: var(--warning);
}

.placeholder-fold {
  border-top: 1px solid var(--border-soft);
}

.fold-trigger {
  display: flex;
  width: 100%;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 8px 14px;
  border: 0;
  background: #131313;
  color: var(--text-muted);
  font-size: 11.5px;
  cursor: pointer;
  text-align: left;
}

.fold-trigger:hover {
  color: var(--text-secondary);
  background: var(--surface-subtle);
}

.empty-filter {
  padding: 14px;
  text-align: center;
  color: var(--text-muted);
  font-size: 12px;
  border-top: 1px solid var(--border-soft);
}

.info-foot {
  border-top: 1px solid var(--border-soft);
  font-size: 12px;
  color: var(--text-secondary);
}

.info-foot strong {
  color: var(--text-primary);
  margin-right: 8px;
}

.info-foot p {
  margin: 4px 0 0;
  line-height: 1.6;
}

@media (max-width: 650px) {
  .metric {
    grid-template-columns: 64px 1.4fr 1fr 1fr 0.9fr;
    padding: 8px 10px;
    gap: 6px;
    font-size: 11.5px;
  }
}
</style>
