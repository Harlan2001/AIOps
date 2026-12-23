<script setup lang="ts">
import { ref,onMounted,computed } from 'vue'
import type { Business } from './BusinessEvidence.vue'
import { useOperations } from './useOperations'
interface Report {
  business:Business
  latest?:{checked:string;details:{state:string}[]}
  health?:{at:string;counts:Record<string,number>}
  trend:{day:string;total:number|null}[]
  services:{service:string;total:number;last_at?:string}[]
  top:{service:string;total:number;example:string;last_at?:string}[]
  runs:Record<string,number>
  work:Record<string,number>
}
const {busy,error,call}=useOperations()
const report=ref<Report>()
const days=ref(7)
const maximum=computed(()=>Math.max(1,...(report.value?.trend??[]).map(t=>t.total??0)))
async function load(n:number){days.value=n;report.value=await call<Report>('dashboard',undefined,{days:n})}
onMounted(()=>load(7))
</script>
<template>
  <section class="op-card">
    <header><h3>今日现场概况</h3><a-button :loading="busy" @click="load(days)">刷新概况</a-button></header>
    <p v-if="error" role="alert">{{ error }}</p>
    <template v-if="report">
      <p v-if="report.health">服务快照 {{ report.health.at.replace('T',' ') }} · 正常 {{ report.health.counts.up??0 }} · 异常 {{ report.health.counts.down??0 }} · 其他或未确认 {{ Object.entries(report.health.counts).filter(([k])=>!['up','down'].includes(k)).reduce((s,[,n])=>s+n,0) }}</p>
      <p v-else>暂无本平台今日服务健康快照</p>
      <p v-if="report.business.failed.length" role="alert">未能读取 {{ report.business.failed.join('、') }}</p>
      <div class="op-tags">
        <span v-for="s in report.business.series" :key="s.name">{{ s.name }} · {{ s.today??'待核对' }}</span>
        <span v-for="c in report.business.checks.filter(c=>c.phase==='live')" :key="c.key" :class="{bad:c.state==='alert'}">{{ c.name }} · {{ c.value??'待核对' }}</span>
      </div>
      <router-link to="/preopen#patrol">查看巡检与交接 →</router-link>
      <div class="op-tags">
        <span>应执行 {{ report.runs.due }}</span><span>已结束 {{ report.runs.finished }}</span><span>异常 {{ report.runs.abnormal }}</span>
        <span>失败 {{ report.runs.failed }}</span><span>待复核 {{ report.runs.review_count }}</span><span>未执行 {{ report.runs.missed }}</span>
      </div>
      <p>当前未确认 {{ report.work.pending }} · 未恢复 {{ report.work.unresolved }} · 今日处置 {{ report.work.handled }} · 恢复 {{ report.work.recovered }} · 重复命中 {{ report.work.repeated }} · 平均恢复 {{ report.work.recovery_seconds==null?'—':Math.round(report.work.recovery_seconds)+' 秒' }}</p>
      <header><h3>现场异常采样趋势</h3>
        <a-button v-for="n in [7,30]" :key="n" :type="days===n?'primary':'default'" :disabled="busy" @click="load(n)">{{ n }} 天</a-button>
      </header>
      <p>按采到的异常明细统计，未采样显示横线。采样范围变化会影响比较。{{ report.latest?'最近采样 '+report.latest.checked.replace('T',' '):'今日尚未采样' }}</p>
      <p v-if="report.latest?.details.some(s=>!['已读取','尾部采样'].includes(s.state))" role="alert">部分来源受限或缺失，请查看实时监控的采集详情。</p>
      <div class="bars"><div v-for="t in report.trend" :key="t.day" :title="t.day">
        <b>{{ t.total??'—' }}</b><i :style="{height:((t.total||0)/maximum*80)+'px'}"></i><small>{{ t.day.slice(5) }}</small>
      </div></div>
      <router-link to="/realtime">查看现场明细 →</router-link>
      <div class="op-tags"><span v-for="s in report.services" :key="s.service">{{ s.service }} · {{ s.total }} 次</span></div>
      <p v-for="(g,i) in report.top" :key="i">{{ i+1 }}. {{ g.service }} · {{ g.total }} 次 · 最近 {{ g.last_at||'时间未知' }} · {{ g.example }}</p>
    </template>
  </section>
</template>
<style scoped>
.bars{display:flex;align-items:flex-end;gap:6px;overflow:auto;padding:8px 0 12px}.bars div{display:grid;text-align:center;flex:1;min-width:40px;font-size:12px}.bars i{background:#79bba3;border-radius:3px 3px 0 0;margin:4px auto;width:65%;max-width:42px}.bars small{margin:0}
</style>
