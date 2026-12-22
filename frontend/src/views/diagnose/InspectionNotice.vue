<script setup lang="ts">
import { computed, ref, onMounted, onBeforeUnmount } from 'vue'
import { BellOutlined, LeftOutlined, RightOutlined, PauseOutlined, CaretRightOutlined } from '@ant-design/icons-vue'
import { useRouter } from 'vue-router'
import { usePlatformStore } from '@/stores/platform'
import { useConversations } from '@/stores/conversations'
import { getPreopenStatus } from '@/api/preopen'
import { phases, isToday, useBusinessChecks } from '@/views/preopen/business'

const platform = usePlatformStore()
const sessions = useConversations()
const router = useRouter()
const { alerts, failed } = useBusinessChecks()
interface Notice { event?:string; text:string; query:Record<string,string> }
const technical = ref<Notice[]>([])
const items = computed<Notice[]>(() => [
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
async function gates() {
  if (!platform.isIquant) return
  try {
    const snap=await getPreopenStatus()
    technical.value = snap.status==='ok' && isToday(snap.checked_at) ? (snap.blockers??[]).map(item=>({
      text:'盘前 · '+item.object+' · '+item.reason,query:{phase:'pre',dimension:item.dimension}
    })) : []
  } catch { technical.value=[] }
}
let scroll:ReturnType<typeof setInterval>, poll:ReturnType<typeof setInterval>
onMounted(()=>{
  paused.value = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  void gates()
  poll=setInterval(gates,30000)
  scroll=setInterval(()=>{ if(!hover.value && !focused.value && !paused.value) step(1) },5500)
})
onBeforeUnmount(()=>{clearInterval(scroll);clearInterval(poll)})
</script>

<template>
  <p v-if="failed">业务巡检读取失败，当前状态未知</p>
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
aside { display:flex; align-items:center; color:var(--warning); margin:18px 0 0; background:#211e19; border:1px solid #393329; border-radius:8px; padding:5px 8px 5px 12px; font-size:12px; gap:4px; min-width:0 }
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
.hint { font-size:13px; color:var(--text-secondary) }
@media(max-width:540px) {
 b,aside>small { display:none }
 aside { padding-inline:6px; gap:2px }
 .notice { font-size:12px }
}
</style>
