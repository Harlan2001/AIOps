<script setup lang="ts">
import { computed, ref, watch, onMounted, onBeforeUnmount } from 'vue'
import { BellOutlined, UpOutlined, DownOutlined, UnorderedListOutlined, PauseOutlined, CaretRightOutlined } from '@ant-design/icons-vue'
import { useRouter } from 'vue-router'
import { usePlatformStore } from '@/stores/platform'
import { useConversations } from '@/stores/conversations'
import { getPreopenStatus, type PreopenSnapshot } from '@/api/preopen'
import { http } from '@/api/client'
import { account } from '@/stores/account'
import { stageStatus, type NoticeSummary } from './inspectionStatus'
import { type Phase, phases, phaseKeys, isToday, useBusinessChecks } from '@/views/preopen/business'

const platform = usePlatformStore()
const sessions = useConversations()
const router = useRouter()
const { alerts, failed, data, loading } = useBusinessChecks()
const summary=ref<NoticeSummary>()
const snapshot=ref<PreopenSnapshot>()
const siteFailed=ref(false)
const gatesFailed=ref(false)
const reading=ref(false)
const stages=computed(()=>phaseKeys.map(phase=>stageStatus(phase,{
  stage:summary.value?.phases[phase],
  pending:summary.value?.alerts.filter(item=>item.phase===phase).length??0,
  snapshot:data.value, technical:snapshot.value,
  failed:failed.value || siteFailed.value || (phase==='pre' && gatesFailed.value),
  loading:(!data.value && loading.value) || (account.enabled && !summary.value && reading.value),
})))
interface Notice { event?:string; text:string; query:{phase:Phase;metric?:string;dimension?:string} }
const technical = computed<Notice[]>(()=>{
  const snap=snapshot.value
  if (snap?.status!=='ok' || !isToday(snap.checked_at)) return []
  return (snap.blockers??[]).map(item=>({
    text:item.object+' · '+item.reason,query:{phase:'pre',dimension:item.dimension}
  }))
})
const messages = computed<Notice[]>(() => [
  ...(summary.value?.alerts??[]).map(item=>({
    event:'site-'+item.id,
    text:(item.urgent?'优先 · ':'')+(item.ack_at?'已确认 · ':'')+item.title+' · '+item.seen.slice(5,16).replace('T',' '),
    query:{phase:item.phase},
  })),
  ...alerts.value.filter(row=>!row.check?.incident?.muted_until).map(row=>({event:row.check?.event_id,
    text:(row.check?.incident?.priority==='high'?'高优先级 · ':'')+(row.check?.incident?.acknowledged?'已确认 · ':'')+row.source+' · '+row.name+' '+row.value+'，'+row.detail.replace('超出上限 ','超限 '),
    query:{ phase:row.phase, metric:row.id }})), ...technical.value,
])
// 有具体告警的时段只播明细，其余时段展示最近状态，完整列表随时可查。
const items = computed<Notice[]>(()=>[
  ...messages.value,
  ...stages.value.filter(s=>!messages.value.some(m=>m.query.phase===s.phase)).map(s=>({
    text:s.label+' · '+s.detail, query:{phase:s.phase}
  })),
])
const index = ref(0)
const expanded = ref(false)
// 轮询只更新内容时保留当前位置，避免长列表反复从第一条开始。
watch(messages,(next,previous)=>{
  const before=previous[index.value]
  if (!previous.length && !next.length) return
  if (!previous.length || !next.length) { index.value=0; return }
  if (!before) return
  const match=next.findIndex(m=>(m.event??m.text)===(before.event??before.text))
  index.value=match<0 ? index.value%next.length : match
})
const paused = ref(false)
const hover = ref(false)
const focused = ref(false)
const position = computed(()=>index.value % (items.value.length || 1))
const current = computed(()=>items.value[position.value])
function step(by:number) {
  const total = items.value.length
  if (total) index.value = (position.value+total+by)%total
}
function goToCheck(item:Notice) {
  void router.push({name:'preopen', query:item.query,
    state:{originPlatform:platform.platform,originLabel:'诊断会话',chatThread:sessions.current.id,chatPlatform:platform.platform}})
}
async function loadSite() {
  if (!account.enabled) return
  const id=platform.platform
  try {
    const {data:result}=await http.get<NoticeSummary>('/v1/operations/notices',{params:{platform:id},timeout:15000})
    if (result.platform!==id || !phaseKeys.every(key=>result.phases[key]) || !Array.isArray(result.alerts)
      || !Number.isInteger(result.observed?.total)) throw new Error('巡检摘要格式不正确')
    summary.value=result
    siteFailed.value=false
  } catch { summary.value=undefined;siteFailed.value=true }
}
async function gates() {
  if (!platform.isIquant) return
  try {
    snapshot.value=await getPreopenStatus()
    gatesFailed.value=false
  } catch { snapshot.value=undefined;gatesFailed.value=true }
}
async function refresh() {
  if (reading.value) return
  reading.value=true
  try { await Promise.all([loadSite(),gates()]) }
  finally { reading.value=false }
}
let scroll:ReturnType<typeof setInterval>, poll:ReturnType<typeof setInterval>
onMounted(()=>{
  paused.value = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  void refresh()
  poll=setInterval(refresh,30000)
  scroll=setInterval(()=>{ if(!hover.value && !focused.value && !paused.value && !expanded.value) step(1) },5500)
})
onBeforeUnmount(()=>{clearInterval(scroll);clearInterval(poll)})
</script>

<template>
  <section class="ticker" aria-label="今日巡检">
    <BellOutlined class="bell" />
    <button v-if="current" class="notice" @pointerenter="hover=$event.pointerType==='mouse'" @pointerleave="hover=false"
      @focus="focused=true" @blur="focused=false" :title="current.text" @click="goToCheck(current)">
      <Transition name="roll">
        <span :key="current.event ?? current.query.phase + current.text" class="line">
          <b :class="current.query.phase">{{ phases[current.query.phase] }}</b>
          <span class="cell-text">{{ current.text }}</span>
        </span>
      </Transition>
    </button>
    <small>{{ position+1 }} / {{ items.length }}</small>
    <button aria-label="上一条" @click="step(-1)"><UpOutlined /></button>
    <button :aria-label="paused?'继续轮播':'暂停轮播'" @click="paused=!paused">
      <CaretRightOutlined v-if="paused" /><PauseOutlined v-else />
    </button>
    <button aria-label="下一条" @click="step(1)"><DownOutlined /></button>
    <button aria-label="全部巡检通知" title="全部巡检通知" @click="expanded=true"><UnorderedListOutlined /></button>
    <button v-if="failed || siteFailed || gatesFailed" class="error" @click="expanded=true">
      {{ failed?'业务巡检':siteFailed?'现场记录':'技术快照' }}读取失败
    </button>
  </section>
  <a-drawer title="今日巡检" width="min(440px, 96vw)" :open="expanded" @close="expanded=false">
    <div class="list" @keydown.esc="expanded=false">
      <p>{{ platform.current.name }}{{ summary ? (summary.automatic?' · 自动调度已开启':' · 自动调度已关闭') : '' }}</p>
      <p v-if="failed || siteFailed || gatesFailed" class="error">{{ [failed?'业务巡检':'',siteFailed?'现场记录':'',gatesFailed?'盘前技术快照':''].filter(Boolean).join('、') }}读取失败，稍后自动重试</p>
      <div v-for="s in stages" :key="s.phase">
        <button @click="goToCheck({text:s.label,query:{phase:s.phase}})">
          <b :class="s.phase">{{ phases[s.phase] }}</b> {{ s.label }} · {{ s.detail }} ›
        </button>
        <button v-for="m in messages.filter(m=>m.query.phase===s.phase)" :key="m.event ?? m.text" @click="goToCheck(m)">{{ m.text }} ›</button>
      </div>
      <router-link v-if="summary?.observed.total" :to="{name:'realtime'}">今日采到 {{ summary.observed.total }} 条异常 ›</router-link>
    </div>
  </a-drawer>
</template>

<style scoped>
.ticker,.line { display:flex; align-items:center; gap:8px; min-width:0 }
.ticker { margin-top:16px; padding:5px 8px 5px 12px; border-radius:9px; background:var(--surface); border:1px solid var(--border); gap:2px }
button { cursor:pointer; color:var(--text-secondary); border:0; background:none; font-size:12px; padding:0; min-width:24px; height:26px; border-radius:5px }
button:hover { color:var(--text-primary); background:var(--surface-hover) }
.bell { color:var(--accent); margin-right:6px; font-size:13px }
.notice { flex:1; text-align:left; position:relative; overflow:hidden; color:var(--text-primary); font-size:12.5px }
.line { position:absolute; inset:0 }
small { font:11.5px/1.4 monospace; color:var(--text-muted); margin:0 5px }
b { display:inline-block; flex:none; font-size:11px; font-weight:600; padding:1px 6px; border-radius:4px; color:var(--accent); background:var(--accent-soft) }
.live { color:var(--success); background:var(--success-soft) }
.post { color:var(--blue-text); background:var(--blue-soft) }
.list div { border-top:1px solid var(--border-soft); padding:9px 0 }
.list button { display:block; width:100%; height:auto; padding:7px 8px; text-align:left; font-size:12.5px; line-height:1.6; overflow-wrap:anywhere }
.list div button:first-child { color:var(--text-primary) }
.error { color:var(--danger); font-size:12px; cursor:pointer }
@media(prefers-reduced-motion:no-preference) {
 .roll-enter-active,.roll-leave-active { transition:transform .32s,opacity .32s }
 .roll-enter-from { transform:translateY(100%);opacity:0 }
 .roll-leave-to { transform:translateY(-100%);opacity:0 }
}
@media(max-width:570px) {
 .bell,small { display:none }
 .ticker { padding:5px; flex-wrap:wrap }
 .error { width:100%; text-align:left }
 .notice { font-size:12px }
}
</style>
