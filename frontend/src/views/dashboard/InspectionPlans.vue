<script setup lang="ts">
import { onMounted, onBeforeUnmount, ref } from 'vue'
import { message } from 'ant-design-vue'
import { http } from '@/api/client'
import type { PlatformId } from '@/constants/platforms'
import { phaseKeys, phases, labels, type Phase } from '../preopen/business'

const props = defineProps<{ platform:PlatformId; names:Record<string,string> }>()
const emit = defineEmits<{ refresh:[] }>()
const counts = {due:'到期应查',normal:'正常',alert:'发现异常',unknown:'待核实',failed:'执行失败',overdue:'逾期未执行'}
const statuses = {...labels, failed:'执行失败',missing:'缺测'}
type Item = {status:keyof typeof statuses; value?:number; limit?:number}
type Run = {at:string; checked_at:string|null; items:Record<string,Item>}
type Plan = {phase:Phase; due:string; ready:boolean; metrics:string[]; runs:Run[]}
type Overview = {platform:PlatformId; source:'mock'; day:string; totals:Record<keyof typeof counts,number>|null; plans:Plan[]}
const overview=ref<Overview>()
const phase=ref<Phase>('pre')
const at=ref('')
const busy=ref(false)
const url='/v1/inspections/plans'
async function load(operation?:'schedule'|'run', plan?:Plan) {
  if (busy.value) return
  busy.value=true
  const platform=props.platform
  try {
    const result=operation ? await http.post<Overview>(url,{
      platform, operation, day:overview.value?.day, phase:plan?.phase ?? phase.value, at:plan?.due.slice(11,16) ?? at.value
    }) : await http.get<Overview>(url,{params:{platform}})
    if (result.data.platform!==props.platform || result.data.source!=='mock' || !Array.isArray(result.data.plans)) throw new Error()
    overview.value=result.data
    if (operation==='run') emit('refresh')
  } catch {
    if (!operation) overview.value=undefined
    else message.warning('操作未完成，请检查计划时点是否重复、是否已到期及快照来源。')
  } finally { busy.value=false }
}
let timer:ReturnType<typeof setInterval>
onMounted(()=>{ void load(); timer=setInterval(()=>load(),30000) })
onBeforeUnmount(()=>clearInterval(timer))
</script>

<template>
  <details class="plans">
    <summary>模拟巡检任务 · {{ overview?.day ?? '计划暂不可用' }}</summary>
    <p>上海时间，当日手动执行，仅复查模拟快照。每平台最多 24 轮，每轮保留最近 10 次，重启清空。</p>
    <div class="line">
      <select v-model="phase" aria-label="巡检阶段">
        <option v-for="key in phaseKeys" :key="key" :value="key">{{ phases[key] }}</option>
      </select>
      <input v-model="at" type="time" aria-label="计划时点" />
      <a-button size="small" :disabled="busy || !overview || !at" @click="load('schedule')">添加计划</a-button>
      <a-button size="small" :loading="busy" @click="load()">刷新计划</a-button>
    </div>
    <p v-if="!overview">无法读取计划，执行情况未知。</p>
    <p v-else-if="!overview.totals">尚无计划，无法统计漏检。</p>
    <div v-else class="line">
      <span v-for="(label,key) in counts" :key="key">{{ label }} {{ overview.totals[key] }}</span>
    </div>
    <article v-for="plan in overview?.plans" :key="plan.phase+plan.due">
      <div class="line">
        <strong>{{ phases[plan.phase] }} · {{ plan.due.slice(11,16) }}</strong>
        {{ plan.metrics.map(k=>names[k]).join('、') }}
        <span v-if="!plan.ready">未到期</span>
        <a-button v-else size="small" :disabled="busy" @click="load('run',plan)">{{ plan.runs.length?'重新检查':'执行检查' }}</a-button>
      </div>
      <details v-for="(run,i) in plan.runs" :key="run.at" :open="i===0">
        <summary>{{ i===0?'最新执行':'历史执行' }} {{ run.at.slice(11,19) }} · 采样 {{ run.checked_at ?? '无可用时间' }}</summary>
        <div v-for="(item,key) in run.items" :key="key">
          {{ names[key] }} · {{ statuses[item.status] }} · 实际 {{ item.value ?? '—' }} / 上限 {{ item.limit ?? '—' }}
        </div>
      </details>
    </article>
  </details>
</template>

<style scoped>
.plans { margin:12px 0; line-height:1.9 }
summary { cursor:pointer }
.line { display:flex; align-items:center; flex-wrap:wrap; gap:12px; margin:8px 0 }
article { border-top:1px solid var(--border-soft) }
input,select { background:transparent; color:inherit; border:1px solid var(--border-soft); border-radius:4px; padding:3px }
</style>
