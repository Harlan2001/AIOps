<script setup lang="ts">
import type { InvestigationAnalysis, InvestigationWorkflowResult } from '@/types/contract'

defineProps<{ analysis: InvestigationAnalysis; flow?: InvestigationWorkflowResult; section: 'scope' | 'path' | 'summary' }>()
const labels = { unknown: '缺证据', null: 'NULL', empty: '空字符串', value: '有值', missing: '未携带', ambiguous: '有冲突' }
</script>

<template>
  <section v-if="section==='summary'" class="brief">
    <div class="title-row">
      <span class="tag">{{ analysis.service }}</span><strong>{{ analysis.function }}</strong>
    </div>
    <div class="outcomes">
      <span>现象 <b>{{ flow?.steps.find(s=>s.id==='classify')?.state==='completed' ? '已识别' : '待确认' }}</b></span>
      <span>原因 <b :class="{ localized: analysis.localized }">{{ analysis.localized ? '已定位环节' : '待核实' }}</b></span>
      <span>影响 <b>范围待核实</b></span>
      <span>恢复 <b>待复测</b></span>
    </div>
    <div class="metrics" v-if="analysis.metrics.length">
      <div v-for="metric in analysis.metrics" :key="metric.label">
        <b>{{ metric.value }}</b>{{ metric.label }}
      </div>
    </div>
    <small v-if="flow?.kind==='bis' && analysis.metrics.length">本页关联范围，实际受影响数量待核实</small>
    <p><b>下一步</b> {{ analysis.next_action }}</p>
  </section>
  <section v-else-if="section==='path'" class="evidence" data-part="path">
    <h3>业务路径与参数来源</h3>
    <div class="route">
      <template v-for="(item,i) in analysis.path" :key="i"><span v-if="i">→</span><b>{{ item }}</b></template>
    </div>
    <small>业务逻辑参考，实际经过的环节以同次日志为准。</small>
    <div v-if="flow?.kind==='bis' && flow.evidence.parameter_evidence?.length" class="transfer">
      <div v-for="field in flow.evidence.parameter_evidence" :key="field.label" :title="field.source">
        {{ field.label }}<strong :data-state="field.state">{{ field.value || labels[field.state] }}</strong>
      </div>
    </div>
    <dl v-if="analysis.fields.length">
      <template v-for="field in analysis.fields" :key="field.name">
        <dt><code>{{ field.name }}</code></dt><dd>{{ field.meaning }} <b v-if="field.value"> · {{ field.value }}</b></dd>
      </template>
    </dl>
    <details v-if="analysis.sources.length">
      <summary>源码与日志位置 · 需核对部署版本</summary>
      <p v-for="source in analysis.sources" :key="source"><code>{{ source }}</code></p>
    </details>
  </section>
  <section v-else class="evidence" data-part="impact">
    <h3>业务影响与判断依据</h3>
    <div v-for="row in [...analysis.impact,...analysis.checks]" :key="row.text" class="impact">
      <span class="tag" :data-state="row.state">{{ row.state }}</span><span>{{ row.text }}</span>
    </div>
    <details v-if="flow?.kind==='bis' && flow.evidence.candidates.length" data-part="orders">
      <summary>查看关联业务明细 · {{ flow.evidence.candidates.length }} 条候选</summary>
      <div class="table-wrap">
        <table><thead><tr><th>风控结果</th><th>订单</th><th>投资组合</th><th>成交</th><th>当前交易对手</th></tr></thead>
          <tbody><tr v-for="row in flow.evidence.candidates" :key="row.result_id">
            <td>{{ row.result_id }}</td><td>{{ row.order_id || '—' }}</td><td>{{ row.portfolio || '—' }}</td><td>{{ row.trade_id || '—' }}</td>
            <td>{{ flow.evidence.snapshot.find(s=>s.result_id===row.result_id)?.state ?? '无快照' }}</td>
          </tr></tbody>
        </table>
      </div>
    </details>
    <p><strong>建议联系</strong> {{ analysis.team }}</p>
    <ul v-if="analysis.pending.length"><li v-for="item in analysis.pending" :key="item">{{ item }}</li></ul>
  </section>
</template>

<style scoped>
.brief,.evidence{overflow-wrap:anywhere;font-size:14px}
.brief{padding:6px 0 12px}
.title-row,.metrics,.route,.transfer{display:flex;align-items:center;flex-wrap:wrap;gap:10px}
.title-row strong{font-size:16px;color:var(--text-primary)}
.tag{border-radius:5px;padding:2px 8px;font-size:12px;white-space:nowrap;color:var(--blue-text);background:var(--brand-soft)}
.outcomes{display:grid;grid-template-columns:repeat(auto-fit,minmax(112px,1fr));gap:8px;margin-top:12px;color:var(--text-secondary);font-size:12px}
.outcomes b{font-weight:500;color:var(--warning);margin-left:4px}
.outcomes .localized{color:var(--success)}
.tag[data-state="待核实"],.tag[data-state="取证受阻"]{color:var(--warning);background:var(--warning-soft)}
.tag[data-state="已确认"]{background:var(--danger-soft);color:var(--danger)}
.localized{background:var(--success-soft);color:var(--success)}
.metrics{gap:14px 30px;margin-top:14px;color:var(--text-secondary);font-size:12px}
.metrics b{display:block;font:600 23px/1.25 system-ui;color:var(--text-primary)}
.brief p,.evidence p{margin:10px 0 0}
.brief p b,summary,code{color:var(--blue-text)}
.evidence{border-bottom:1px solid var(--border-soft);padding:18px 0}
.evidence h3{font-size:15px;margin:0 0 12px;color:var(--text-primary)}
small{color:var(--text-muted);display:block;margin-top:7px}
.route b{background:var(--surface-subtle);border-radius:5px;padding:4px 9px;font-weight:500;color:var(--text-secondary)}
.route span{color:var(--text-muted)}
dl{display:grid;grid-template-columns:minmax(90px,auto) 1fr;font-size:13px;gap:6px 18px;margin:12px 0}
dt,dd{margin:0}
.transfer{margin:14px 0}
.transfer div{flex:1;min-width:112px;background:var(--surface-subtle);font-size:12px;padding:10px;border-radius:6px}
.transfer strong{display:block;color:var(--text-muted)}
.transfer [data-state=value]{color:var(--success)}
.transfer [data-state=missing],.transfer [data-state=null]{color:var(--danger)}
.impact{display:flex;align-items:baseline;gap:10px;margin:8px 0}
summary{cursor:pointer;font-size:13px;margin-top:12px}
.table-wrap{overflow:auto}
table{width:100%;white-space:nowrap;font-size:13px}
th,td{padding:7px 10px;text-align:left;border-bottom:1px solid var(--border-soft)}
th{background:var(--surface-subtle);color:var(--text-secondary)}
td{color:var(--text-primary)}
</style>
