<script setup lang="ts">
import { computed, ref, onMounted, onBeforeUnmount } from 'vue'
import { BellOutlined, LeftOutlined, RightOutlined, PauseOutlined, CaretRightOutlined } from '@ant-design/icons-vue'
import { useRouter } from 'vue-router'
import { usePlatformStore } from '@/stores/platform'
import { useConversations } from '@/stores/conversations'
import { getPreopenStatus, type PreopenSnapshot } from '@/api/preopen'
import { http } from '@/api/client'
import { account } from '@/stores/account'
import { stageStatus, type NoticeSummary } from './inspectionStatus'
import { phases, phaseKeys, isToday, useBusinessChecks } from '@/views/preopen/business'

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
interface Notice { event?:string; text:string; query:Record<string,string> }
const technical = computed<Notice[]>(()=>{
  const snap=snapshot.value
  if (snap?.status!=='ok' || !isToday(snap.checked_at)) return []
  return (snap.blockers??[]).map(item=>({
    text:'盘前 · '+item.object+' · '+item.reason,query:{phase:'pre',dimension:item.dimension}
  }))
})
const items = computed<Notice[]>(() => [
  ...(summary.value?.alerts??[]).map(item=>({
    event:'site-'+item.id,
    text:(item.urgent?'优先 · ':'')+(item.ack_at?'已确认 · ':'')+phases[item.phase]+' · '+item.title+' · '+item.seen.slice(5,16).replace('T',' '),
    query:{phase:item.phase},
  })),
  ...alerts.value.filter(row=>!row.check?.incident?.muted_until).map(row=>({event:row.check?.event_id,
    text:(row.check?.incident?.priority==='high'?'高优先级 · ':'')+(row.check?.incident?.acknowledged?'已确认 · ':'')+row.source+' · '+phases[row.phase]+' · '+row.name+' '+row.value+'，'+row.detail.replace('超出上限 ','超限 '),
    query:{ phase:row.phase, metric:row.id }})), ...technical.value,
])
const index = ref(0)
const paused = ref(false)
const hover = ref(false)
const focused = ref(false)
const position = computed(()=>index.value % (items.value.length || 1))
const current = computed(()=>items.value[position.value])
function step(by:number) {
  const total = items.value.length
  if (total) index.value = (position.value+total+by)%total
}
function details() {
  if (!current.value) return
  goToCheck(current.value)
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
  scroll=setInterval(()=>{ if(!hover.value && !focused.value && !paused.value) step(1) },5500)
})
onBeforeUnmount(()=>{clearInterval(scroll);clearInterval(poll)})
</script>

<template>
  <section class="daily" aria-label="今日巡检">
    <header>
      <strong>今日巡检</strong>
      <span>{{ platform.current.name }}</span>
      <span v-if="summary && !summary.automatic">自动调度已关闭</span>
      <router-link v-if="summary?.observed.total" :to="{name:'realtime'}" class="sample">
        今日采到 {{ summary.observed.total }} 条异常 ›
      </router-link>
    </header>
    <div class="stages">
      <button v-for="s in stages" :key="s.phase" type="button" :class="s.tone"
        @click="goToCheck({text:s.label,query:{phase:s.phase}})">
        <span class="stage-name">{{ phases[s.phase] }}巡检 <i aria-hidden="true">›</i></span>
        <span class="state">{{ s.label }}</span>
        <span class="detail">{{ s.detail }}</span>
      </button>
    </div>
    <p v-if="failed" role="status">业务巡检读取失败，当前状态未知</p>
    <p v-if="siteFailed || gatesFailed" role="status">{{ [siteFailed?'现场巡检记录':'',gatesFailed?'盘前技术快照':''].filter(Boolean).join('、') }}读取失败，稍后自动重试</p>
  </section>
  <aside v-if="current" aria-label="系统通知" @mouseenter="hover=true" @mouseleave="hover=false" @focusin="focused=true" @focusout="focused=false">
    <BellOutlined /><b>巡检通知</b>
    <button class="notice" :title="current.text" @click="details">
      <Transition name="roll"><span :key="current.event ?? current.text">{{ current.text }}</span></Transition>
    </button>
    <template v-if="items.length>1">
      <small>{{ position+1 }} / {{ items.length }}</small>
      <button aria-label="上一条" @click="step(-1)"><LeftOutlined /></button>
      <button :aria-label="paused?'继续轮播':'暂停轮播'" @click="paused=!paused">
        <CaretRightOutlined v-if="paused" /><PauseOutlined v-else />
      </button>
      <button aria-label="下一条" @click="step(1)"><RightOutlined /></button>
    </template>
  </aside>
</template>

<style scoped>
.daily { margin-top:18px; border-radius:11px; background:var(--surface); border:1px solid var(--border,#353535); padding:12px 14px; text-align:left }
.daily header {display:flex;align-items:baseline;gap:4px 12px;flex-wrap:wrap;color:var(--text-muted);font-size:12px}
.daily strong {font-size:14px;font-weight:600;color:var(--text-primary,#eee)}
.daily .sample {margin-left:auto;color:#e3b97d;font-weight:500}
.stages {display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px;margin-top:10px}
.stages button {display:grid;gap:5px;text-align:left;height:auto;padding:10px 12px;border-radius:8px;background:#1e1e1e;border:1px solid #303030;--dot:#999}
.stages button:hover,.stages button:focus-visible {background:#262626;border-color:#666}
.stages .ok {--dot:#73d9af}
.stages .warn {--dot:#e7b875}
.stages .alert {--dot:#ff9696;border-color:#673d3c;background:#2c2020}
.stages .waiting {--dot:#91bceb}
.stage-name {display:flex;justify-content:space-between;align-items:center;font-size:13px;color:#eee;font-weight:500}
.stage-name i {font-size:16px;font-style:normal;color:var(--text-secondary)}
.state {display:flex;align-items:center;gap:6px;color:var(--dot);font-size:13px}
.state::before {content:'';width:6px;height:6px;border-radius:50%;background:currentColor}
.detail {font-size:12px;line-height:1.4;color:var(--text-secondary);overflow-wrap:anywhere}
.daily p {margin:8px 0 0;color:var(--warning);font-size:12px}
@media(max-width:540px){
 .daily {padding:10px}
 .daily .sample {margin-left:0}
 .stages {grid-template-columns:1fr;gap:5px}
 .stages button {display:flex;flex-wrap:wrap;align-items:center;gap:5px 10px;padding:8px}
 .stage-name i {display:none}
 .detail {margin-left:auto}
}

aside { display:flex; align-items:center; color:var(--warning); margin:8px 0 0; background:#211e19; border:1px solid #393329; border-radius:8px; padding:5px 8px 5px 12px; font-size:12px; gap:4px; min-width:0 }
b { font-weight:500; margin:0 7px 0 3px }
button { background:none; border:0; cursor:pointer; color:var(--text-secondary); height:25px; min-width:24px; font-size:11px; padding:0 }
button:hover { color:white }
.notice { flex:1; text-align:left; position:relative; overflow:hidden; color:#e6dfd3; font-size:13px }
.notice span { position:absolute; inset:0; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; line-height:25px }
small { font-size:12px; font-variant-numeric:tabular-nums; color:var(--text-secondary); margin:0 5px }
@media(prefers-reduced-motion:no-preference) {
 .roll-enter-active,.roll-leave-active { transition:transform .32s,opacity .32s }
 .roll-enter-from { transform:translateY(100%);opacity:0 }
 .roll-leave-to { transform:translateY(-100%);opacity:0 }
}
@media(max-width:540px) {
 b,aside>small { display:none }
 aside { padding-inline:6px; gap:2px }
 .notice { font-size:12px }
}
</style>
