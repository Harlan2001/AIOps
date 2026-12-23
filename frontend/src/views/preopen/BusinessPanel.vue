<script setup lang="ts">
import { message } from 'ant-design-vue'
import { http } from '@/api/client'
import { computed, ref, watch } from 'vue'
import { useRoute,useRouter } from 'vue-router'
import { usePlatformStore } from '@/stores/platform'
import { useConversations } from '@/stores/conversations'
import { phases, phaseKeys, tradeDetail, useBusinessChecks, type Phase } from './business'
import { ReloadOutlined } from '@ant-design/icons-vue'

const props = defineProps<{ phase:Phase }>()
const platform = usePlatformStore()
const router = useRouter()
const route = useRoute()
const sessions = useConversations()
const { all, data, alerts, failed, loading, reload } = useBusinessChecks()
const rows = computed(() => all.value.filter(row=>row.phase===props.phase))
const selected = computed(() => rows.value.find(row=>row.id===route.query.metric) ??
  rows.value.find(row=>row.status==='异常') ?? rows.value[0])
const stamp = computed(() => data.value?.phases[props.phase]?.checked_at)
const trades = computed(() => props.phase === 'pre' ? undefined : tradeDetail(platform.platform, data.value))
const incident = computed(()=>selected.value.check?.incident)
const draft = computed(()=>selected.value.check?.draft)
const candidate = ref<number|null>(null)
watch(()=>[selected.value.id,draft.value?.revision] as const, ([id,rev],old)=>{
  if (!old || id!==old[0] || rev!==old[1]) candidate.value=draft.value?.limit ?? null
},{immediate:true})
async function saveLimit(limit:number|null) {
  if (!draft.value || acting.value || loading.value) return
  acting.value=true
  try {
    await http.post('/v1/inspections/threshold',{platform:platform.platform,metric:selected.value.id,
      checked_at:selected.value.stamp,limit,revision:draft.value.revision})
  } catch { message.warning('草稿未确认，请核对最新采样和草稿版本') }
  finally { acting.value=false; await reload() }
}
const acting = ref(false)
async function act(action:'mute'|'resume'|'ack'|'escalate') {
  if (acting.value || loading.value) return
  acting.value = true
  try {
    await http.post('/v1/inspections/action',{platform:platform.platform,event_id:selected.value.check?.event_id,action})
    await reload()
  } catch { message.warning('告警操作未确认，请刷新指标') }
  finally { acting.value=false }
}
function navigate(phase:Phase,metric?:string) {
  const {originLabel,originPlatform,originThread,chatThread,chatPlatform} = history.state
  void router.replace({name:'preopen',query:{phase,metric},state:{originLabel,originPlatform,originThread,chatThread,chatPlatform}})
}
function investigate() {
  const row = selected.value
  const text = [row.source,platform.current.name,phases[props.phase],row.stamp,row.name,row.value,
    '历史均值 '+row.average,'上限 '+row.limit,row.detail,row.help].filter(Boolean).join(' · ')
  const check = row.check
  if (check?.report && check.event_id && data.value && data.value.source!=='missing') {
    sessions.openInspection(text,row.stamp ?? '',row.id,check.event_id,check.report,data.value.source,check.token,check.context_id,check.workflow)
  } else {
    sessions.open()
    sessions.current.draft = { text, policy:'rules' }
  }
  void router.push({ name:'diagnose',state:{ originLabel:'业务巡检',originPlatform:platform.platform,originThread:sessions.current.id } })
}
</script>

<template>
  <nav class="view-tabs" aria-label="巡检时段">
    <button v-for="key in phaseKeys" :key="key" :aria-pressed="phase===key" @click="navigate(key)">
      {{ phases[key] }}<small v-if="alerts.some(row=>row.phase===key)">{{ alerts.filter(row=>row.phase===key).length }}</small>
    </button>
    <a-button size="small" :loading="loading" @click="reload"><ReloadOutlined />刷新指标</a-button>
  </nav>
  <section class="metrics surface-card">
    <header>
      <h2>{{ { pre:'业务准备与看板输出', live:'交易量与行为变化', post:'收盘汇总与清算' }[phase] }}</h2>
      <span>{{ selected.source }} · {{ failed ? '指标读取失败' : stamp ? '采集于 ' + new Date(stamp).toLocaleString('zh-CN',{hour12:false}) : loading ? '读取中…' : '尚未收到业务快照' }}</span>
    </header>
    <div class="metric labels"><span>业务指标</span><span>实际值</span><span>历史均值</span><span>上限</span><span>状态</span></div>
    <button v-for="row in rows" :key="row.id" class="metric" :aria-pressed="selected.id===row.id" @click="navigate(phase,row.id)">
      <span>{{ row.name }}</span><span>{{ row.value }}</span><span>{{ row.average }}</span><span>{{ row.limit }}</span>
      <span :data-status="row.status">{{ row.status }}<small v-if="row.check?.baseline?.direction==='down'"> · 同期偏低</small><small v-if="row.check?.baseline?.direction==='up'"> · 同期偏高</small></span>
    </button>
    <footer v-if="trades">
      <div>
        <strong>{{ trades.title }}</strong> · 仅供核对，不计入全平台交易量
        <p v-if="trades.status==='available'">{{ trades.day }} · 当日表 {{ trades.count }} 笔</p>
        <p v-else-if="trades.status==='day_mismatch'">库内交易日为 {{ trades.day }}，与今日不同</p>
        <p v-else-if="trades.status==='review'">当日成交状态或编号待核实，暂不计数</p>
        <p v-else>{{ trades.status==='unavailable' ? '读取失败' : '暂无当日明细' }}</p>
        <p v-if="trades.previous_count!=null">{{ trades.previous_day }} · 历史表 {{ trades.previous_count }} 笔</p>
        <p v-else-if="trades.previous_review">{{ trades.previous_day }} · 历史成交状态或编号待核实</p>
        只读查询 · {{ new Date(trades.checked_at).toLocaleString('zh-CN',{ hour12:false, timeZone:'Asia/Shanghai' }) }}
      </div>
    </footer>
    <footer v-if="selected.check?.baseline">
      同期对比 · {{ selected.check.baseline.text }}（独立于上限判断）
    </footer>
    <footer v-if="incident">
      <div>异常采样 {{ incident.samples }} 次 · 首次 {{ incident.first_at }} · 最近 {{ incident.last_at }}
        <p>跨度 {{ incident.duration_seconds }} 秒 · 峰值 {{ incident.peak }} · {{ incident.priority==='high'?'高优先级':'普通优先级' }} · {{ incident.acknowledged?'已确认':'待确认' }}
          <span v-if="incident.muted_until"> · 静默至 {{ incident.muted_until }}</span></p>
      </div>
      <a-space v-if="data?.source==='mock'" wrap>
        <a-button size="small" :disabled="acting || incident.acknowledged" @click="act('ack')">确认告警</a-button>
        <a-button size="small" :disabled="acting" @click="act(incident.muted_until?'resume':'mute')">{{ incident.muted_until?'恢复提醒':'静默 15 分钟' }}</a-button>
        <a-button size="small" :disabled="acting || incident.priority==='high'" @click="act('escalate')">提升优先级</a-button>
      </a-space>
    </footer>
    <footer v-if="draft && data?.source==='mock'">
      <div>
        <strong>{{ selected.name }} · 模拟阈值试算</strong> · 现行上限 {{ selected.limit }}
        <p>草稿仅当日有效，重启清空，不改变告警和任务结果。差值为实际值减去草稿上限。</p>
        <p v-if="draft.status">草稿上限 {{ draft.limit }} {{ selected.unit }} · 试算{{ draft.status==='alert'?'异常':'正常' }} · 差值 {{ draft.delta }} {{ selected.unit }}</p>
      </div>
      <a-space wrap>
        <a-input-number v-model:value="candidate" :min="0" placeholder="草稿上限" />
        <a-button size="small" :disabled="candidate==null || acting || loading" @click="saveLimit(candidate)">保存并试算</a-button>
        <a-button v-if="draft.limit!=null" size="small" :disabled="acting || loading" @click="saveLimit(null)">撤销草稿</a-button>
      </a-space>
    </footer>
    <footer>
      <div><strong>{{ selected.name }}</strong> {{ [selected.compare,selected.detail].filter(Boolean).join(' · ') }}
        <p>{{ selected.help }}{{ selected.status==='待接入' ? ' 暂无测量值，不计为通过。' : '' }}</p></div>
      <a-button v-if="selected.status==='异常' && !failed" size="small" @click="investigate">带入诊断会话</a-button>
    </footer>
  </section>
</template>

<style scoped>
.metrics { overflow:hidden; margin-bottom:20px; font-variant-numeric:tabular-nums }
header,footer { display:flex; align-items:center; justify-content:space-between; padding:15px 19px; gap:10px; flex-wrap:wrap }
header span,.labels,p { color:var(--text-secondary); font-size:12px }
h2 { font-size:15px; margin:0; font-weight:550 }
small { margin-left:6px; color:var(--warning); font-variant-numeric:tabular-nums }
.metric { display:grid; grid-template-columns:minmax(110px,1.65fr) 1fr 1fr 1fr minmax(64px,.7fr); width:100%; align-items:center; gap:12px; text-align:right; border:0; border-top:1px solid var(--border); padding:11px 19px; background:none }
.metric span:first-child { text-align:left }
button.metric { color:inherit; cursor:pointer; font-size:13px }
button.metric:hover,button.metric[aria-pressed=true] { background:var(--surface-hover) }
button.metric[aria-pressed=true] { box-shadow:inset 2px 0 #aaa }
[data-status] { color:var(--text-secondary) }
[data-status="异常"],footer { color:var(--warning) }
[data-status="正常"] { color:var(--success) }
footer { border-top:1px solid var(--border); font-size:13px }
strong { font-weight:500; color:var(--text-primary); margin-right:12px }
p { margin:5px 0 0; line-height:1.7 }
@media(max-width:650px) {
  .metric { grid-template-columns:1.7fr 1fr 1fr 1fr .7fr; padding:11px 9px; gap:6px }
  .metric span { min-width:0; overflow-wrap:anywhere; text-wrap:balance }
  button.metric,.labels { font-size:12px }
  header,footer { padding:12px }
}
</style>
