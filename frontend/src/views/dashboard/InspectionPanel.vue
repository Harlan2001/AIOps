<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { getPreopenStatus, type PreopenSnapshot } from '@/api/preopen'
import { usePlatformStore } from '@/stores/platform'
import { useConversations } from '@/stores/conversations'
import { formatDateTime } from '@/utils/diagnosis'
import { useMonitorSummary } from '@/views/realtime/useMonitorSummary'
import { dimensionNames, dimensionStatus } from '@/views/preopen/status'

const platform = usePlatformStore()
const sessions = useConversations()
const router = useRouter()
const snapshot = ref<PreopenSnapshot>()
const busy = ref(false)
const error = ref('')
const all = ref(!!history.state?.includePassed)

function changeVisibility() {
  history.replaceState({ ...history.state, includePassed: all.value }, '')
}

const { summary, summaryError, collectionWarning, loadSummary } = useMonitorSummary(platform.line)
const collection = computed(() => summary.value?.collection)
const time = computed(() => (platform.isIquant ? snapshot.value?.checked_at : collection.value?.time))

interface Check {
  key: string
  name: string
  status: string
  reason: string
  summary?: string
  scheduled?: string
  dimension?: string
}

const planned = ref<Check[]>([])
const states = computed(() => (planned.value.length ? ['通过', '未通过', '待核实', '执行失败', '逾期未执行'] : ['通过', '未通过', '待核实', '跳过']))

const rows = computed<Check[]>(() => {
  if (planned.value.length) return planned.value
  if (!platform.isIquant) {
    const c = collection.value
    if (!c) return []
    const status =
      c.state === 'disabled'
        ? '跳过'
        : c.state !== 'finished' || c.failed == null || !c.total
          ? '待核实'
          : c.failed
            ? '未通过'
            : '通过'
    return [{
      key: 'collection',
      name: '实时采集',
      status,
      reason: collectionWarning.value || (status === '通过' ? c.total + ' 个采集端点均已完成' : '缺少完整采集结果'),
    }]
  }
  const snap = snapshot.value
  if (snap?.status !== 'ok') return []
  return Object.entries(snap.dimensions ?? {})
    .map(([key, item]) => {
      const status = dimensionStatus(item)
      const blockers = item.blockers?.length ? item.blockers : snap.blockers?.filter(b => b.dimension === key)
      const reasons = blockers?.map(b => [b.object, b.reason].filter(Boolean).join(' · ')).filter(Boolean) ?? []
      const reason =
        reasons.join('；') ||
        item.channels
          ?.filter(c => c.session_status === 'evidence_unavailable')
          .map(c => [c.id, c.reason || '会话心跳不可用'].filter(Boolean).join(' · '))
          .join('；') ||
        item.note ||
        (status === '通过' ? '检查通过' : '请查看分项证据')
      const summaryText = reasons.length > 1 ? `${reasons[0]}（共 ${reasons.length} 项，见详情）` : reason
      return { key, name: dimensionNames[key] || key, status, reason, summary: summaryText }
    })
    .sort((a, b) => Number(a.status === '通过') - Number(b.status === '通过') || states.value.indexOf(a.status) - states.value.indexOf(b.status))
})

const attention = computed(() => rows.value.filter(row => row.status !== '通过' && row.status !== '跳过'))
const executed = computed(() => rows.value.filter(row => !['跳过', '逾期未执行'].includes(row.status)).length)
const counts = computed(() =>
  states.value.map(status => {
    const matches = rows.value.filter(row => row.status === status)
    return {
      status,
      count: matches.length,
      hint: status === '通过' ? `占比 ${((matches.length / Math.max(1, rows.value.length)) * 100).toFixed(1)}%` : matches[0]?.name || '无此类记录',
    }
  }),
)

async function refresh() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    if (platform.isIquant) {
      snapshot.value = await getPreopenStatus()
      if (import.meta.env.DEV && import.meta.env.MODE === 'demo') {
        planned.value = (snapshot.value as PreopenSnapshot & { plan?: Check[] }).plan ?? []
      }
    } else {
      await loadSummary()
    }
  } catch {
    error.value = '开盘检查快照读取失败'
  } finally {
    busy.value = false
  }
}

onMounted(refresh)

const origin = { originPlatform: platform.platform, originLabel: '运维总览' }
function details(key?: string) {
  void router.push({ name: platform.isIquant ? 'preopen' : 'realtime', query: { dimension: key }, state: origin })
}

function investigate(row: (typeof rows.value)[number]) {
  sessions.open()
  sessions.current.draft = {
    text: [platform.current.name, row.scheduled ? [time.value?.slice(0, 10), row.scheduled].join(' ') : time.value, row.name, row.status, row.reason]
      .filter(Boolean)
      .join(' · '),
  }
  void router.push({ name: 'diagnose', state: { ...origin, originThread: sessions.current.id } })
}

defineExpose({ refresh, busy })
</script>

<template>
  <section class="inspection surface-card">
    <header class="insp-head">
      <div>
        <h2>{{ planned.length ? '今日巡检快照' : '最近一次检查快照' }}</h2>
        <span class="time-span">{{ time ? formatDateTime(time) : '暂无检查时间' }}</span>
      </div>
      <a-button size="small" @click="router.push({ name: 'preopen', state: origin })">进入业务巡检 →</a-button>
    </header>

    <a-alert v-if="error || summaryError" show-icon type="warning" style="margin-bottom: 10px" :message="(error || summaryError) + (rows.length ? '，保留上次结果' : '')" />
    <a-skeleton v-if="busy && !rows.length" active />
    <a-empty v-else-if="!rows.length && !error && !summaryError" :description="snapshot?.message || '暂无可用快照，无法判断检查结果'" />

    <template v-else-if="rows.length">
      <div class="counters">
        <div class="counter-box">
          <span>{{ planned.length ? '到期应查' : '检查分项' }}</span>
          <strong>{{ rows.length }}</strong>
          <small>已执行 {{ executed }} 项</small>
        </div>
        <div v-for="item in counts" :key="item.status" class="counter-box">
          <span>{{ item.status }}</span>
          <strong :data-state="item.count ? item.status : ''">{{ item.count }}</strong>
          <small :title="item.hint">{{ item.hint }}</small>
        </div>
      </div>

      <div class="panel">
        <div class="sub-head">
          <h3>{{ all ? '全部检查记录' : '需关注的检查项' }} <small>共 {{ all ? rows.length : attention.length }} 项</small></h3>
          <a-checkbox v-model:checked="all" @change="changeVisibility">显示全部检查</a-checkbox>
        </div>
        <div class="item labels">
          <span>{{ planned.length ? '计划时间' : '检查时间' }}</span><span>检查项</span><span>状态</span><span>依据</span><span>操作</span>
        </div>
        <p v-if="!all && !attention.length" class="panel-note">本次没有需关注的项目。可勾选“显示全部检查”查看各项依据。</p>
        <div v-for="row in all ? rows : attention" :key="row.key" class="item">
          <span class="numeric-cell">{{ row.scheduled || time?.slice(11, 16) || '—' }}</span>
          <span class="name">{{ row.name }}</span>
          <span :data-state="row.status">{{ row.status }}</span>
          <span class="reason" :title="row.reason">{{ row.summary || row.reason }}</span>
          <div class="row-acts">
            <button v-if="!planned.length || row.dimension" type="button" @click="details(platform.isIquant ? row.dimension || row.key : undefined)">详情</button>
            <button type="button" class="orange" @click="investigate(row)">排查</button>
          </div>
        </div>
      </div>
    </template>
  </section>
</template>

<style scoped>
.inspection {
  padding: 13px 15px;
}

.insp-head,
.sub-head {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;
}

h2 {
  font-size: 13.5px;
  font-weight: 600;
  margin: 0;
  display: inline-block;
  margin-right: 8px;
}

.time-span {
  font-size: 11.5px;
  color: var(--text-muted);
}

h3 {
  font-size: 12.5px;
  font-weight: 600;
  margin: 0;
}

h3 small {
  margin-left: 6px;
  font-weight: 400;
  color: var(--text-muted);
}

.counters {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(110px, 1fr));
  gap: 8px;
  margin-bottom: 12px;
}

.counter-box {
  padding: 9px 11px;
  border-radius: 8px;
  background: var(--surface-subtle);
  border: 1px solid var(--border-soft);
  font-size: 11.5px;
  color: var(--text-secondary);
}

.counter-box strong {
  display: block;
  color: var(--text-primary);
  font-size: 18px;
  margin: 3px 0;
  font-weight: 650;
}

.counter-box small {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--text-muted);
  font-size: 11px;
}

[data-state="通过"] { color: var(--success); }
[data-state="未通过"],
[data-state="执行失败"] { color: var(--danger); }
[data-state="待核实"],
[data-state="逾期未执行"] { color: var(--accent); }

.item {
  display: grid;
  grid-template-columns: 74px 1.4fr 80px 2.4fr 88px;
  gap: 10px;
  padding: 8px 10px;
  border-top: 1px solid var(--border-soft);
  align-items: center;
  font-size: 12px;
}

.labels {
  background: var(--surface-subtle);
  border-top: 0;
  border-radius: 6px;
  color: var(--text-muted);
  font-size: 11.5px;
  padding-block: 7px;
}

.name {
  font-weight: 500;
  color: var(--text-primary);
}

.reason {
  color: var(--text-secondary);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.row-acts {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
}

.row-acts button {
  border: 0;
  background: none;
  color: var(--blue-text);
  font-size: 11.5px;
  padding: 0;
  cursor: pointer;
}

.row-acts button.orange {
  color: var(--accent);
}

@media (max-width: 760px) {
  .labels { display: none; }
  .item { grid-template-columns: auto 1fr auto; gap: 6px 8px; }
  .reason { grid-column: 1 / -1; }
}
</style>
