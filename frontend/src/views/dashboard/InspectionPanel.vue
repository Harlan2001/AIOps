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
  history.replaceState({ ...history.state, includePassed:all.value }, '')
}
const { summary, summaryError, collectionWarning, loadSummary } = useMonitorSummary(platform.line)
const collection = computed(() => summary.value?.collection)
const time = computed(() => platform.isIquant ? snapshot.value?.checked_at : collection.value?.time)
interface Check {
  key:string
  name:string
  status:string
  reason:string
  summary?:string
  scheduled?:string
  dimension?:string
}
// 计划功能尚无正式接口。独立演示服务才提供完整计划，普通页面严格使用实际快照。
const planned = ref<Check[]>([])
const states = computed(() => planned.value.length ? ['通过','未通过','待核实','执行失败','逾期未执行'] : ['通过','未通过','待核实','跳过'])
const rows = computed<Check[]>(() => {
  if (planned.value.length) return planned.value
  if (!platform.isIquant) {
    const c = collection.value
    if (!c) return []
    const status = c.state === 'disabled' ? '跳过' : c.state !== 'finished' || c.failed == null || !c.total
      ? '待核实' : c.failed ? '未通过' : '通过'
    return [{ key:'collection', name:'实时采集', status,
      reason: collectionWarning.value || (status === '通过' ? c.total + ' 个采集端点均已完成' : '缺少完整采集结果') }]
  }
  const snap = snapshot.value
  if (snap?.status !== 'ok') return []
  return Object.entries(snap.dimensions ?? {}).map(([key,item]) => {
    const status = dimensionStatus(item)
    const blockers = item.blockers?.length ? item.blockers : snap.blockers?.filter(b => b.dimension === key)
    const reasons = blockers?.map(b => [b.object, b.reason].filter(Boolean).join(' · ')).filter(Boolean) ?? []
    const reason = reasons.join('；')
      || item.channels?.filter(c => c.session_status === 'evidence_unavailable')
        .map(c => [c.id, c.reason || '会话心跳不可用'].filter(Boolean).join(' · ')).join('；')
      || item.note || (status === '通过' ? '检查通过' : '请查看分项证据')
    const summary = reasons.length > 1 ? reasons[0] + '（共 ' + reasons.length + ' 项，见详情）' : reason
    return { key, name:dimensionNames[key] || key, status, reason, summary }
  }).sort((a,b) => Number(a.status === '通过') - Number(b.status === '通过') || states.value.indexOf(a.status) - states.value.indexOf(b.status))
})
const attention = computed(() => rows.value.filter(row => row.status !== '通过' && row.status !== '跳过'))
const executed = computed(() => rows.value.filter(row => !['跳过','逾期未执行'].includes(row.status)).length)
const counts = computed(() => states.value.map(status => {
  const matches = rows.value.filter(row => row.status === status)
  return { status, count:matches.length, hint:status === '通过' ? '占比 ' + (matches.length / Math.max(1,rows.value.length) * 100).toFixed(1) + '%' : matches[0]?.name || '无此类记录' }
}))
async function refresh() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    if (platform.isIquant) {
      snapshot.value = await getPreopenStatus()
      if (import.meta.env.DEV && import.meta.env.MODE === 'demo') {
        planned.value = (snapshot.value as PreopenSnapshot & { plan?:Check[] }).plan ?? []
      }
    } else await loadSummary()
  } catch {
    error.value = '开盘检查快照读取失败'
  } finally { busy.value = false }
}
onMounted(refresh)
const origin = { originPlatform: platform.platform, originLabel:'运维总览' }
function details(key?: string) {
  void router.push({ name:platform.isIquant ? 'preopen' : 'realtime', query:{ dimension:key }, state:origin })
}
function investigate(row: typeof rows.value[number]) {
  sessions.open()
  sessions.current.draft = { text:[platform.current.name, row.scheduled ? [time.value?.slice(0,10),row.scheduled].join(' ') : time.value, row.name, row.status, row.reason].filter(Boolean).join(' · ') }
  void router.push({ name:'diagnose', state:{ ...origin, originThread:sessions.current.id } })
}
</script>

<template>
  <section class="inspection">
    <header>
      <span>{{ planned.length ? '今日计划' : '最近一次检查' }} · {{ time ? formatDateTime(time) : '暂无检查时间' }}</span>
      <a-button :loading="busy" @click="refresh">刷新快照</a-button>
      <a-button type="primary" @click="router.push({ name:'preopen',state:origin })">业务巡检</a-button>
    </header>
    <a-alert v-if="error || summaryError" show-icon type="warning" :message="(error || summaryError) + (rows.length ? '，保留上次结果' : '')" />
    <a-skeleton v-if="busy && !rows.length" active />
    <a-empty v-else-if="!rows.length && !error && !summaryError" :description="snapshot?.message || '暂无可用快照，无法判断检查结果'" />
    <template v-else-if="rows.length">
      <div class="surface-card counters">
        <div><span>{{ planned.length ? '到期应查' : '检查分项' }}</span><strong>{{ rows.length }}</strong><small>已执行 {{ executed }} 项</small></div>
        <div v-for="item in counts" :key="item.status"><span>{{ item.status }}</span>
          <strong :data-state="item.count ? item.status : ''">{{ item.count }}</strong>
          <small :title="item.hint">{{ item.hint }}</small>
        </div>
      </div>
      <div class="panel">
        <header><h2>{{ all ? '全部检查记录' : '需关注的检查项' }} <small>共 {{ all ? rows.length : attention.length }} 项</small></h2>
          <a-checkbox v-model:checked="all" @change="changeVisibility">显示全部检查</a-checkbox>
        </header>
        <div class="item labels"><span>{{ planned.length ? '计划时间' : '检查时间' }}</span><span>检查项</span><span>状态</span><span>依据</span><span>操作</span></div>
        <p v-if="!all && !attention.length" class="panel-note">本次没有需关注的项目。可勾选“显示全部检查”查看各项依据。</p>
        <div v-for="row in all ? rows : attention" :key="row.key" class="item">
          <span>{{ row.scheduled || time?.slice(11,16) || '—' }}</span>
          <span>{{ row.name }}</span><span :data-state="row.status">{{ row.status }}</span>
          <span :title="row.reason">{{ row.summary || row.reason }}</span>
          <div>
            <a-button v-if="!planned.length || row.dimension" type="text" size="small" @click="details(platform.isIquant ? row.dimension || row.key : undefined)">详情</a-button>
            <a-button type="text" size="small" @click="investigate(row)">排查</a-button>
          </div>
        </div>
      </div>
      <section class="surface-card panel distribution">
        <header><h2>本轮执行情况</h2><span>已执行 {{ executed }} / {{ rows.length }} 项</span></header>
        <div class="segments" aria-hidden="true"><i v-for="row in rows" :key="row.key" :data-state="row.status" /></div>
        <p>本次共 {{ rows.length }} 项，{{ counts.filter(c => c.count).map(c => c.count + ' 项' + c.status).join('，') }}。</p>
        <p class="panel-note">{{ planned.length ? '按计划时点统计，同一项重试只更新结果。' : platform.isIquant ? '统计来自开盘检查快照，未接入计划时不推算漏检。' : '仅反映采集端点状态，无法据此判断交易业务是否正常。' }}</p>
      </section>
    </template>
  </section>
</template>

<style scoped>
header { display:flex; flex-wrap:wrap; gap:10px; align-items:center; justify-content:space-between; margin-bottom:14px; }
header span,small { color:var(--text-secondary); font-size:12px; }
.inspection > header span { margin-right:auto; }
h2 { font-size:16px; font-weight:550; margin:0; }
h2 small { margin-left:8px; font-weight:400; }
.panel { margin-top:22px; }
.counters { display:grid; grid-auto-flow:column; grid-auto-columns:minmax(0,1fr); }
.counters div { padding:14px 16px; color:var(--text-secondary); font-size:13px; min-width:0; }
.counters div + div { border-left:1px solid var(--border); }
.counters small { display:block; overflow:hidden; white-space:nowrap; text-overflow:ellipsis; }
strong { display:block; color:var(--text-primary); font-size:19px; margin:5px 0; font-weight:500; }
[data-state="通过"] { color:var(--success); }
[data-state="未通过"],[data-state="执行失败"] { color:var(--danger); }
[data-state="待核实"],[data-state="逾期未执行"] { color:var(--warning); }
.item { display:grid; grid-template-columns:1fr 1.6fr 1.1fr 2.8fr 100px; gap:14px; padding:12px 16px; border-bottom:1px solid var(--border); align-items:center; overflow-wrap:anywhere; }
.item span:nth-child(4) { display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden; color:var(--text-secondary); font-size:13px; }
.item > :last-child { text-align:center; }
.labels { background:var(--surface); border-radius:5px; padding-block:9px; border:none; font-size:13px; color:var(--text-secondary); }
.distribution { padding:16px 18px; }
.segments { display:flex; gap:5px; margin:14px 0; }
i { flex:1; height:8px; background:currentColor; border-radius:2px; color:var(--text-muted); }
p { margin:8px 0 0; line-height:1.65; }
@media(max-width:1080px) {
  .counters { grid-auto-flow:row; grid-template-columns:repeat(3,minmax(0,1fr)); }
  .counters div { box-shadow:0 1px var(--border); }
}
@media(max-width:760px) {
 .inspection > header { justify-content:flex-start; gap:8px; }
 .inspection > header > span { flex-basis:100%; }
 .item { grid-template-columns:auto 1fr auto; gap:6px 12px; padding:12px 0; }
 .labels { display:none; }
 .item span:nth-child(4) { grid-column:1/3; }
 .counters div { padding:10px; }
 .counters small { font-size:11px; }
 .item > :last-child { display:flex; justify-content:flex-end; }
}
</style>
