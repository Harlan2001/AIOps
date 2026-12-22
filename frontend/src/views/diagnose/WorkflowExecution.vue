<script setup lang="ts">
import { fmtWorkflowTime, workflowStepStatus } from './diagnosisReport'
import type { InvestigationWorkflowResult } from '@/types/contract'
import ReadonlySqlPreview from './ReadonlySqlPreview.vue'

defineProps<{ flow: InvestigationWorkflowResult; running: string; locked?: boolean; pendingId?: string }>()
defineEmits<{ query: [string] }>()
</script>

<template>
  <div class="workflow-execution">
    <small class="flow-ref" :title="flow.run_id">{{ flow.title }} · v{{ flow.version }} · 第 {{ flow.revision }} 次更新</small>
    <ol class="steps" aria-label="后端排障步骤">
      <li v-for="(step, index) in flow.steps" :key="step.id" class="step" :data-state="pendingId===step.id ? 'pending' : step.state" :class="{ working: running === step.id }" :data-step="step.id">
        <div class="step-header">
          <strong>{{ index + 1 }}. {{ step.title }}</strong>
          <span class="step-state" :data-state="step.state" aria-live="polite">
            {{ running === step.id ? '正在查询' : pendingId === step.id ? '等待确认' : workflowStepStatus(step) }}
          </span>
          <a-button
            v-if="step.can_query && !locked"
            type="primary"
            size="small"
            :loading="running === step.id"
            :disabled="!!running && running !== step.id"
            @click="$emit('query', step.id)"
          >{{ step.attempts?.length ? '再次请求只读查询' : '请求只读查询' }}</a-button>
        </div>
        <p v-if="step.purpose" class="purpose">{{ step.purpose }}</p>
        <p>{{ step.detail }}</p>
        <p v-if="step.interpretation" :key="flow.revision" class="interpretation">{{ step.interpretation }}</p>
        <small v-if="step.source">依据或参数来源 · {{ step.source }}</small>

        <details v-if="step.snapshot?.query" class="step-details" open>
          <summary>SQL、参数与结果</summary>
          <small v-if="step.snapshot.target">
            {{ step.snapshot.target.environment || '环境待确认' }} ·
            {{ step.snapshot.target.database || '数据库待配置' }} ·
            {{ step.snapshot.target.table }}
          </small>
          <ReadonlySqlPreview :query="step.snapshot.query" />
          <details v-if="step.snapshot.query.template">
            <summary>查看实际模板和绑定值</summary>
            <pre>{{ step.snapshot.query.template }}</pre>
            <dl v-if="step.snapshot.query.parameters?.length" class="step-fields">
              <template v-for="param in step.snapshot.query.parameters" :key="param.name">
                <dt><code>:{{ param.name }}</code></dt><dd>{{ param.value }}</dd>
              </template>
            </dl>
          </details>
          <p v-if="step.snapshot.checked_at">
            本次查询于 {{ fmtWorkflowTime(step.snapshot.checked_at) }} · 当前库快照 ·
            {{ step.snapshot.truncated ? '至少 ' : '' }}{{ step.snapshot.matched }} 条匹配
          </p>
          <div v-if="step.snapshot.rows?.length" class="table-scroll">
            <table>
              <thead><tr><th v-for="column in step.snapshot.cols" :key="column" scope="col">{{ column }}</th></tr></thead>
              <tbody>
                <tr v-for="(row, rowIndex) in step.snapshot.rows" :key="rowIndex">
                  <td v-for="(value, columnIndex) in row" :key="columnIndex" :class="{ absent: value == null || value === '' }">{{ value ?? 'NULL' }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <details v-if="step.attempts?.length" class="step-details" open>
            <summary>执行记录（最近 {{ step.attempts.length }} 次）</summary>
            <ul>
              <li v-for="(attempt, attemptIndex) in step.attempts" :key="attempt.number">
                第 {{ attempt.number }} 次 · {{ fmtWorkflowTime(attempt.at) }} · {{ attempt.detail }}
                <div v-if="attempt.snapshot.checked_at">当前快照 · {{ attempt.snapshot.matched }} 条匹配</div>
                <details v-if="attempt.snapshot.rows?.length && attemptIndex < step.attempts.length - 1">
                  <summary>查看该次快照</summary>
                  <pre>{{ attempt.snapshot.cols?.join(' | ') }}
{{ attempt.snapshot.rows.map(row => row.map(value => value ?? 'NULL').join(' | ')).join('\n') }}</pre>
                </details>
              </li>
            </ul>
          </details>
        </details>

        <details v-if="step.inputs?.length || step.logs?.length || step.fields?.length
          || step.candidates?.length" class="step-details" open>
          <summary>查看输入和证据明细</summary>
          <dl v-if="step.inputs?.length" class="step-fields">
            <template v-for="input in step.inputs" :key="input.label">
              <dt>{{ input.label }}</dt><dd>{{ input.value }}</dd>
            </template>
          </dl>
          <ul v-if="step.logs?.length">
            <li v-for="(log, logIndex) in step.logs" :key="logIndex">
              {{ log.label }} · {{ log.time }} · {{ log.source }}<span v-if="log.detail"> · {{ log.detail }}</span>
            </li>
          </ul>
          <ul v-if="step.fields?.length">
            <li v-for="field in step.fields" :key="field.label">
              {{ field.label }} · {{ field.value || field.state }} · {{ field.source }}
            </li>
          </ul>
          <details v-if="step.candidates?.length">
            <summary>历史候选记录（{{ step.candidates.length }} 条）</summary>
            <ul>
              <li v-for="candidate in step.candidates" :key="candidate.result_id">
                <code>{{ candidate.result_id }}</code>
                <span v-if="candidate.order_id"> · 订单 {{ candidate.order_id }}</span>
                <span v-if="candidate.portfolio"> · 组合 {{ candidate.portfolio }}</span>
                <span v-if="candidate.trade_id"> · 成交 {{ candidate.trade_id }}</span>
              </li>
            </ul>
          </details>
        </details>
      </li>
    </ol>
  </div>
</template>

<style scoped>
.step .purpose {color:var(--text-secondary);font-size:13px}
.step .interpretation {padding:8px 12px;background:var(--blue-soft);color:var(--blue-text);border-left:3px solid var(--brand);animation: reveal .45s ease-out}
.step .absent {background:var(--warning-soft);color:var(--warning);font-weight:600}
.step.working {box-shadow:inset 3px 0 var(--brand)}
@keyframes reveal {from {background:var(--brand-soft)}}
@media(prefers-reduced-motion:reduce){.step .interpretation{animation:none}}
.workflow-execution { display: grid; gap: 12px; }
.flow-ref { font-size:12px; }
.step::before { content:''; position:absolute; left:-5px; top:11px; width:9px; height:9px; background:#aaa; border-radius:50%; box-shadow:0 0 0 4px var(--page-bg); }
.step[data-state=completed]::before { background:var(--success); }
.step[data-state=pending]::before,.step[data-state=ready]::before { background:var(--warning); }
.step[data-state=failed]::before { background:var(--danger); }
.step[data-state=pending] .step-state { color:var(--warning); }
.workflow-execution small { color: var(--text-secondary); overflow-wrap: anywhere; }
.steps { list-style: none; display: grid; gap: 0; padding: 0 0 0 6px; margin: 0; }
.step { position:relative; padding:2px 0 9px 18px; border-left:1px solid var(--border-strong); overflow-wrap: anywhere; }
.step-header { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 12px; }
.step-header :deep(.ant-btn) { margin-inline-start: auto; }
.step p { margin: 3px 0; font-size:13px; }
.step-state { color: var(--text-secondary); font-size: 12px; }
.step-state[data-state='failed'] { color: var(--danger); }
.step-details { margin-top: 8px; }
.step-fields { display: grid; grid-template-columns: max-content minmax(0, 1fr); gap: 4px 12px; margin: 8px 0; }
.step-fields dd { margin: 0; }
.table-scroll { overflow: auto; }
.table-scroll th, .table-scroll td { padding: 4px 8px; text-align: left; }
.step pre { white-space: pre-wrap; overflow-wrap: anywhere; color: var(--text-secondary); }
</style>
