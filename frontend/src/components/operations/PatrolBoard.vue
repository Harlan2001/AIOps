<script setup lang="ts">
import { onMounted,ref } from 'vue'
import { useOperations } from './useOperations'
interface Evidence { name:string;state:string;note:string;value?:string|number;source:string }
interface Incident { id:number;revision:number;title:string;seen:string;opened:string;hits:number;muted:boolean;urgent:boolean;handler_name?:string;ack_at?:string;closed?:string;handled_at?:string;evidence:Evidence }
interface Board {
  automatic:boolean
  alerts:Incident[]
  runs:{id:number;phase:string;state:string;due:string;mode:string;finished?:string;evidence:Evidence[]}[]
  notes:{incident:number;operation:string;actor:string;note:string;at_time:string}[]
}
defineProps<{phase:string}>()
const {busy,error,call,diagnose}=useOperations()
const data=ref<Board>()
const due=ref('')
const emit=defineEmits<{ checked:[] }>()
const notes=ref<Record<number,string>>({})
const labels:Record<string,string>={pre:'盘前',live:'盘中',post:'盘后',expired:'过期未执行',waiting:'未到期',missed:'到期未执行',running:'执行中',failed:'检查失败',review:'待复核',unknown:'证据不足',alert:'异常',normal:'正常',ack:'确认',urgent:'优先',mute:'静默一小时',note:'交接',done:'已处置'}
async function reload(){data.value=await call<Board>('board')}
async function action(path:string,body:object,params?:object){
  await call(path,body,params)
  if (!error.value) {
    await reload()
    if (path==='plan' || path==='execute') emit('checked')
  }
}
async function handle(item:Incident,operation:string){
  await action('handle',{key:item.id,revision:item.revision,operation,note:notes.value[item.id]??''})
  if (!error.value) notes.value[item.id]=''
}
onMounted(reload)
</script>
<template>
  <section id="patrol" class="op-card">
    <header><h3>现场巡检与交接</h3><a-button :disabled="busy" @click="reload">刷新记录</a-button>
      <a-button type="primary" :loading="busy" @click="action('plan',{phase})">立即执行{{ labels[phase||''] }}巡检</a-button></header>
    <p v-if="error" role="alert">{{ error }} 请核对计划时间、交接内容和记录版本。</p>
    <template v-if="data">
      <p>{{ data.automatic?'定时执行已开启':'长期调度关闭，保存计划后需到期手动执行' }} · 未来 24 小时内，北京时间，当日有效。</p>
      <header><input v-model="due" type="datetime-local" aria-label="计划时间" />
        <a-button :disabled="busy||!due" @click="action('plan',{phase,due})">保存{{ labels[phase||''] }}计划</a-button></header>
      <details :open="data.runs.length>0">
        <summary>近一周与明天的计划及执行记录 · {{ data.runs.length }}</summary>
        <div class="op-scroll">
          <details v-for="r in data.runs" :key="r.id">
            <summary>{{ r.due.replace('T',' ') }} · {{ labels[r.phase] }} · {{ r.mode==='plan'?'计划':'手动' }} · {{ labels[r.state] }}</summary>
            <a-button v-if="r.state==='missed'" :disabled="busy" @click="action('execute',{},{key:r.id})">执行到期计划</a-button>
            <p v-if="r.finished">完成于 {{ r.finished.slice(0,19).replace('T',' ') }}</p>
            <p v-for="e in r.evidence" :key="e.name">{{ e.name }} · {{ labels[e.state] }} · {{ e.value??'—' }} · {{ e.source }} · {{ e.note }}</p>
          </details>
        </div>
      </details>
      <p>未恢复和今日恢复的告警 · {{ data.alerts.length }} 项。处置完成会保留复核状态，累计报警不自动判恢复。</p>
      <details v-for="a in data.alerts" :key="a.id" :open="!a.closed&&!a.handled_at">
        <summary>{{ a.urgent?'优先 · ':'' }}{{ a.title }} · {{ a.closed?'已恢复':a.handled_at?'已处置待复核':a.ack_at?'已确认':'未确认' }} {{ a.muted?'静默中':'' }} · {{ a.handler_name||'未接手' }} · 命中 {{ a.hits }} 次</summary>
        <p>{{ a.seen.slice(0,19).replace('T',' ') }} · {{ a.evidence.source }} · {{ a.evidence.value }} · {{ a.evidence.note }}</p>
        <p v-for="(n,i) in data.notes.filter(n=>n.incident===a.id)" :key="i">{{ n.at_time.replace('T',' ') }} {{ n.actor }} · {{ labels[n.operation] }} {{ n.note }}</p>
        <template v-if="!a.closed">
          <a-input v-model:value="notes[a.id]" placeholder="交接说明或处理结果，勿填写凭据" :maxlength="350"/>
          <header><a-button v-for="op in ['ack','urgent','mute','note','done']" :key="op" size="small"
            :disabled="busy||(['note','done'].includes(op)&&!notes[a.id]?.trim())" @click="handle(a,op)">{{ labels[op] }}</a-button>
            <a-button size="small" @click="diagnose(a.title+' · '+a.evidence.source+' · '+a.evidence.value+' · '+a.evidence.note,a.seen.slice(0,10))">带入排障</a-button></header>
        </template>
      </details>
    </template>
  </section>
</template>
<style scoped>
details{margin:10px 0}input{color-scheme:dark;padding:4px 8px;border:1px solid #555;border-radius:5px}header{margin:8px 0}
</style>
