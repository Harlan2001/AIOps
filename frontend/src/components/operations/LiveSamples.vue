<script setup lang="ts">
import { ref,onMounted } from 'vue'
import { useOperations } from './useOperations'
interface Service { service:string;total:number;last_at?:string }
interface Group extends Service { group_key:string;example:string;first_at?:string }
interface Summary {
  day:string;groups:Group[];services:Service[]
  sample?:{ checked:string;added:number;details:{name:string;state:string;count?:number}[] }
}
interface Observation { id:number;service:string;occurred?:string;summary:string;related?:string;collected:string }
const {busy,error,call,diagnose,platform}=useOperations()
const report=ref<Summary>()
const group=ref<Group>()
const rows=ref<Observation[]>([])
const offset=ref(0)
async function refresh(collect=false){
  group.value=undefined
  report.value=await call<Summary>('sample',collect?{}:undefined)
}
async function show(item:Group,start=0){
  group.value=item
  offset.value=start
  rows.value=await call<Observation[]>('events',undefined,{group:item.group_key,offset:start})??[]
}
onMounted(()=>refresh())
</script>
<template>
  <section class="op-card">
    <header><h3>今日现场异常 · 单次采样</h3>
      <a-button :disabled="busy" @click="refresh()">读取最新结果</a-button>
      <a-button type="primary" :loading="busy" @click="refresh(true)">只读采集一次</a-button>
    </header>
    <p v-if="error" role="alert">{{ error }}</p>
    <p>{{ platform==='iquant'?'每文件最多读取末尾 128 KiB，按日志位置去重':'按当日业务主键去重，每类最多读取最近 500 条' }}。仅统计采到的记录，不计手工诊断与回放。</p>
    <template v-if="report?.sample">
      <details>
        <summary>{{ report.sample.checked.replace('T',' ') }} · 本次新增 {{ report.sample.added }} 条 · 查看 {{ report.sample.details.length }} 个来源</summary>
        <div class="op-tags"><span v-for="(s,i) in report.sample.details" :key="i">{{ s.name }} · {{ s.state }} {{ s.count??'' }}</span></div>
      </details>
      <div class="op-tags"><span v-for="s in report.services" :key="s.service">{{ s.service }} {{ s.total }} 次 · {{ s.last_at||'时间未知' }}</span></div>
      <details v-if="report.groups.length" open>
        <summary>相似异常分组 · 最多 200 组</summary>
        <div class="op-scroll"><table><thead><tr><th>来源</th><th>脱敏摘要</th><th>首次 / 最近</th><th>采到次数</th></tr></thead>
          <tbody><tr v-for="g in report.groups" :key="g.group_key">
            <td>{{ g.service }}</td><td>{{ g.example }}</td><td>{{ g.first_at||'未知' }} / {{ g.last_at||'未知' }}</td>
            <td><a-button size="small" :disabled="busy" @click="show(g)">{{ g.total }} 条明细</a-button></td>
          </tr></tbody></table></div>
      </details>
      <p v-else>暂无已采到的异常，请核对各来源状态。</p>
      <a-drawer :open="!!group" title="单条记录 · 已脱敏" width="min(620px,96vw)" @close="group=undefined">
        <p v-if="error">{{ error }}</p>
        <a-pagination v-if="group" simple :current="offset/50+1" :total="group.total" :page-size="50" :disabled="busy" @change="(page:number)=>group && show(group,(page-1)*50)" />
        <article v-for="r in rows" :key="r.id" class="op-card">
          <b>{{ r.service }} · {{ r.occurred||'时间未知' }}</b><p>{{ r.summary }}</p>
          <p v-if="r.related">同一请求涉及 {{ r.related }}</p>
          <small>采集于 {{ r.collected.replace('T',' ') }}</small>
          <a-button size="small" @click="diagnose(r.service+' '+(r.occurred||'')+' '+r.summary,report.day)">带入排障</a-button>
        </article>
      </a-drawer>
    </template>
    <p v-else-if="!busy && !error">今日尚未采集。</p>
  </section>
</template>
