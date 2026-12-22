<script setup lang="ts">
import ReportEvidence from './ReportEvidence.vue'
import MarkedText from './MarkedText.vue'
import { computed } from 'vue'

import DiagnosisCallChain from './DiagnosisCallChain.vue'
import ReadonlySqlPreview from './ReadonlySqlPreview.vue'
import WorkflowExecution from './WorkflowExecution.vue'
import type { DiagnosisResult, InvestigationWorkflowResult } from '@/types/contract'
import { formatBusinessDate } from '@/utils/diagnosis'
import { callTimeline, queryRunStatus } from './diagnosisReport'

const props = withDefaults(defineProps<{
  result: DiagnosisResult
  inline?: boolean
  showInput?: boolean
  flow?: InvestigationWorkflowResult
  locked?: boolean
  pendingId?: string
  flowRunning?: string
  flowError?: string
}>(), {
  showInput: true,
  flowRunning: '',
  flowError: '',
})
defineEmits<{ inspect: []; query: [string] }>()

const analysis = computed(() => props.flow?.analysis ?? props.result.rule_res?.analysis)
const ruleRes = computed(() => props.result.rule_res)
const answer = computed(() => props.result.answer)
const finding = computed(() => ruleRes.value?.finding)
const callAnalysis = computed(() => ruleRes.value?.call_analysis)

// 故障概要
const faultType = computed(() => ruleRes.value?.type?.title || '故障类型待确认')
const faultMeta = computed(() => {
  const rows: { label: string; value: string }[] = []
  const svc = finding.value?.fields?.find((f: { label: string }) => f.label === '服务')
  if (svc) rows.push({ label: '服务', value: svc.value as string })
  const loc = finding.value?.fields?.find((f: { label: string }) =>
    ['日志位置', '失败位置', '应用栈位置'].includes(f.label))
  if (loc) rows.push({ label: '位置', value: loc.value as string })
  else if (props.result.loc) rows.push({ label: '位置', value: props.result.loc })
  return rows
})

// 证据
const evidence = computed(() => ruleRes.value?.evidence ?? [])
const missingParams = computed(() => ruleRes.value?.missing_params ?? [])
const sqlErrors = computed(() => ruleRes.value?.sql_errors ?? [])

// 根因
const rootCause = computed(() =>
  analysis.value?.conclusion || answer.value?.root || ruleRes.value?.verdict || '未识别到具体故障')
const isFallback = computed(() =>
  !props.result.escalated && props.result.source?.includes('兜底'))
const sourceLabel = computed(() => {
  if (props.result.escalated) return '大模型升级'
  return isFallback.value ? '规则兜底' : '规则诊断'
})

const manualActions = computed(() => analysis.value
  ? [...new Set([analysis.value.next_action, ...(props.result.escalated ? answer.value?.actions ?? [] : [])])]
  : answer.value?.actions ?? [])
const pendingItems = computed(() => props.flow ? [] : finding.value?.pending ?? [])
const scope = computed(() => props.flow?.evidence.scope)
const bis = computed(() => props.flow?.kind === 'bis' ? props.flow.evidence : undefined)
const core = computed(() => props.flow?.kind === 'core' ? props.flow.evidence : undefined)
const priorityIds = computed(() => {
  const lookup = bis.value?.risk_lookup
  return lookup?.counts && lookup.counts.empty < lookup.counts.matched ? lookup.empty_result_ids ?? [] : []
})
const recoveryItems = computed(() => [...new Set([...(finding.value?.recovery ?? []), ...(core.value?.recovery ?? []), ...(analysis.value?.recovery ?? [])])])

// 判因分支与只读排查 SQL（runbook 人工排查固化）
const causeBranches = computed(() => finding.value?.cause_branches ?? [])
const readonlyQueries = computed(() => finding.value?.queries ?? [])
const findingImpact = computed(() => finding.value?.impact ?? '')

// 调用链
const hasCallAnalysis = computed(() => Boolean(callAnalysis.value?.calls?.length))
const timeline = computed(() => callTimeline(callAnalysis.value, props.flow))


// 折叠区
const secondaryText = computed(() => {
  const rows = answer.value?.secondary ?? []
  return rows.length ? JSON.stringify(rows, null, 2) : ''
})
const kbCards = computed(() => props.result.kb_card?.cards ?? [])

// 工具
function colsOf(cols?: string[]) {
  return (cols ?? []).map(c => ({ title: c, dataIndex: c, key: c }))
}
function rowsOf(cols?: string[], rows?: unknown[][]) {
  return (rows ?? []).map((row, ri) => ({
    ...Object.fromEntries((cols ?? []).map((c, ci) => [c, (row as unknown[])[ci] ?? '—'])),
    _k: String(ri),
  }))
}
</script>

<template>
  <article class="diag" :class="{ inline }">
    <section class="block">
      <div class="root-box">
        <div v-if="!inline || faultMeta.length" class="head">
          <span v-if="!inline" class="head-type">{{ faultType }}</span>
          <span v-for="m in faultMeta" :key="m.label" class="head-meta">
            <span class="head-meta-label">{{ m.label }}</span>{{ m.value }}
          </span>
        </div>
        <p class="root-text">{{ rootCause }}</p>
        <p v-if="result.escalated && analysis && answer?.root">模型建议（待核实） · {{ answer.root }}</p>
        <p v-if="scope">{{ scope.summary }}</p>
        <p v-if="bis?.snapshot_diagnosis?.summary">{{ bis.snapshot_diagnosis.summary }}</p>
        <p v-if="priorityIds.length">当前字段为空，优先核对 {{ priorityIds.join('、') }}。历史值仍需同次证据确认。</p>
        <p v-if="bis?.snapshot_diagnosis?.first_candidate">
          首查候选 <code>{{ bis.snapshot_diagnosis.first_candidate.result_id }}</code>。
          {{ bis.snapshot_diagnosis.condition }}仍需同次调用证据确认。
        </p>
        <div v-if="!inline" class="root-meta">
          {{ result.source || sourceLabel }}
        </div>
        <div v-if="finding?.source_refs?.length" class="root-src">
          源码：{{ finding!.source_refs!.join('；') }}
        </div>
      </div>
    </section>

    <ReportEvidence v-if="analysis" section="summary" :analysis="analysis" :flow="flow" />
    <section v-if="showInput" class="block input-block">
      <h2 class="block-title">原始数据</h2>
      <details class="raw-log" :open="!analysis">
        <summary>
          <span>报错文本</span>
          <small v-if="result.ldate">业务日期 {{ formatBusinessDate(result.ldate) }}</small>
        </summary>
        <pre class="raw" tabindex="0" aria-label="原始报错文本"><MarkedText :text="result.text || '暂无原始报错文本。'" /></pre>
      </details>
    </section>

    <section v-if="hasCallAnalysis && callAnalysis" class="block">
      <h2 class="block-title">调用链</h2>
      <DiagnosisCallChain :analysis="callAnalysis" :timeline="timeline" />
    </section>

    <ReportEvidence v-if="analysis" section="path" :analysis="analysis" :flow="flow" />
    <section v-if="flow || flowRunning || flowError || evidence.length || missingParams.length || sqlErrors.length || !inline" class="block" data-part="steps">
      <h2 class="block-title">排查过程与证据</h2>
      <p v-if="flowRunning === 'inspect'" role="status">正在关联日志和准备查询步骤…</p>
      <div v-if="flowError" class="degrade" role="alert">
        <p>{{ flowError }}</p>
        <a-button size="small" :disabled="locked || !!flowRunning" @click="$emit('inspect')">重新关联证据</a-button>
      </div>
      <WorkflowExecution v-if="flow" :flow="flow" :running="flowRunning" :locked="locked" :pending-id="pendingId" @query="$emit('query', $event)" />
      <p v-if="!flow && !flowRunning && !flowError && !evidence.length" class="empty-evidence">暂无平台取证步骤。</p>

      <!-- 非流程诊断的规则证据 -->
      <div v-if="!flow && evidence.length">
        <!-- 定位字段 -->
        <div v-if="finding?.fields?.length" class="field-row">
          <span v-for="f in finding!.fields!" :key="f.label" class="field-badge">
            <em>{{ f.label }}</em>
            <b>{{ f.value }}</b>
          </span>
        </div>

        <!-- 每条证据一张卡片，SQL在前、结果在后 -->
        <div v-for="(ev, i) in evidence" :key="ev.id || i" class="ev-card">
          <!-- 卡片头：标题 + 状态 -->
          <div class="ev-head">
            <span class="ev-title">{{ ev.title || ev.id || '证据' }}</span>
            <span v-if="queryRunStatus(ev.r)" class="ev-tag" :data-status="ev.r?.status">{{ queryRunStatus(ev.r) }}</span>
            <span v-else-if="ev.primary" class="ev-tag primary">主证据</span>
          </div>

          <!-- 说明文本 -->
          <p v-if="ev.r?.message" class="ev-msg">{{ ev.r.message }}</p>
          <p v-else-if="ev.r?.error" class="ev-msg ev-err">{{ ev.r.error }}</p>

          <!-- 目标库信息 -->
          <p v-if="ev.r?.target" class="ev-target">
            目标库：{{ ev.r.target.database || '未配置' }} · 表：{{ ev.r.target.table }}
            <span v-if="ev.r.target.environment"> · 环境：{{ ev.r.target.environment }}</span>
          </p>

          <!-- SQL（如果有） — 始终跟在说明后面 -->
          <div v-if="ev.r?.query" class="sql-section">
            <ReadonlySqlPreview :query="ev.r.query" />
          </div>

          <!-- 查询结果表格 — 紧跟在 SQL 下方 -->
          <a-table
            v-if="ev.r?.rows?.length"
            size="small"
            :columns="colsOf(ev.r.cols)"
            :data-source="rowsOf(ev.r.cols, ev.r.rows)"
            :pagination="false"
            :scroll="{ x: 'max-content' }"
            row-key="_k"
            class="ev-table"
          />
          <p v-else-if="ev.r?.status === 'ok' && !ev.r?.rows?.length && !ev.r?.message" class="ev-empty">
            查询完成，无匹配记录。
          </p>
        </div>

        <!-- 降级提示 -->
        <div v-if="missingParams.length || sqlErrors.length" class="degrade">
          <p v-for="mp in missingParams" :key="'mp-'+mp.step">
            步骤 {{ mp.step }}：缺少 {{ (mp.missing ?? []).join('、') }}
          </p>
          <p v-for="se in sqlErrors" :key="'se-'+se.step">
            步骤 {{ se.step }}：{{ se.error }}
          </p>
        </div>
      </div>
    </section>

    <ReportEvidence v-if="analysis" :key="flow?.revision" section="scope" :analysis="analysis" :flow="flow" />

    <section v-if="causeBranches.length || readonlyQueries.length" class="block" data-part="diagnosis">
      <h2 class="block-title">判因分支与排查 SQL</h2>
      <p v-if="findingImpact" class="finding-impact">影响：{{ findingImpact }}</p>
      <div v-if="causeBranches.length" class="cause-branches">
        <div v-for="b in causeBranches" :key="b.id" class="cause-branch">
          <div class="cause-head">
            <span class="cause-tag">{{ b.id }}</span>
            <b>{{ b.name }}</b>
          </div>
          <p class="cause-cond">条件：{{ b.condition }}</p>
          <pre v-if="b.source_logic" class="cause-logic">{{ b.source_logic }}</pre>
        </div>
      </div>
      <div v-if="readonlyQueries.length" class="queries">
        <section v-for="q in readonlyQueries" :key="q.id" class="query">
          <div class="query-title">
            <span class="q-tag">SQL {{ q.id }}</span>{{ q.title }}
            <small v-if="q.readonly" class="readonly-badge">只读</small>
          </div>
          <p v-if="q.precondition" class="q-precondition">前置条件：{{ q.precondition }}</p>
          <p class="q-purpose">{{ q.purpose }}</p>
          <pre class="q-sql">{{ q.sql }}</pre>
          <div v-if="q.params_hint && Object.keys(q.params_hint).length" class="q-params">
            <span class="q-params-title">参数来源：</span>
            <span v-for="(hint, name) in q.params_hint" :key="name" class="q-param">
              <code>{{ name }}</code> {{ hint }}
            </span>
          </div>
          <div v-if="q.interpretation && Object.keys(q.interpretation).length" class="q-interp">
            <span class="q-params-title">结果判读：</span>
            <p v-for="(text, key) in q.interpretation" :key="key" class="q-interp-row">
              <code>{{ key }}</code> → {{ text }}
            </p>
          </div>
        </section>
      </div>
    </section>

    <section v-if="manualActions.length || pendingItems.length || recoveryItems.length" class="block" data-part="recovery">
      <h2 class="block-title">处置与恢复验证</h2>
      <ul v-if="manualActions.length">
        <li v-for="(action, index) in manualActions" :key="index">{{ action }}</li>
      </ul>
      <template v-if="pendingItems.length">
        <h4>待核实</h4>
        <ul><li v-for="item in pendingItems" :key="item">{{ item }}</li></ul>
      </template>
      <template v-if="recoveryItems.length">
        <h4>恢复验证</h4>
        <ul><li v-for="item in recoveryItems" :key="item">{{ item }}</li></ul>
      </template>
    </section>

    <section v-if="secondaryText" class="block">
      <h2 class="block-title">次要判断</h2>
      <pre class="raw">{{ secondaryText }}</pre>
    </section>
    <section v-if="kbCards.length" class="block">
      <h2 class="block-title">知识库 · {{ kbCards.length }} 条依据</h2>
        <div v-for="(c, idx) in kbCards" :key="idx" class="kb">
          <b>{{ c.title || '机制说明' }}</b>
          <p>{{ (c.required_facts ?? []).join('；') || '暂无' }}</p>
        </div>
    </section>

  </article>
</template>

<style scoped>
.diag { overflow-wrap: anywhere; font-size: 14px; line-height: 1.8; color: var(--text-primary); max-width: 100%; }

.inline .block { padding:8px 0; }
.inline .block:first-child { padding-top:0; }
.inline .block-title { font-size:14px; font-weight:550; margin-bottom:6px; }
.inline .root-text { margin:0; font-size:15px; line-height:1.8; }
.inline ul { margin:4px 0; padding-left:20px; }
.inline .block > p { margin-bottom:4px; }
.head {
  display: flex; align-items: baseline; flex-wrap: wrap;
  gap: 4px 16px; margin-bottom: 6px;
}
.head-type {
  font-size: 18px; font-weight: 650; color: var(--text-primary);
  overflow-wrap: anywhere;
}
.head-meta {
  font-size: 13px; color: var(--text-secondary);
  overflow-wrap: anywhere;
}
.head-meta-label {
  color: var(--text-muted); margin-right: 4px;
}

/* ── 区块 ── */
.block { padding: 12px 0; }
.block:first-child { padding-top: 0; }
.block-title { font-size: 16px; font-weight: 650; color: var(--text-primary); margin: 0 0 10px; }
.input-block { padding-top: 0; }

/* ── 判因分支与排查 SQL ── */
.cause-branches { display: flex; flex-direction: column; gap: 10px; margin-bottom: 12px; }
.cause-branch { background: var(--surface-subtle); border: 1px solid var(--border-soft); border-radius: var(--radius-sm); padding: 10px 12px; }
.cause-head { display: flex; align-items: center; gap: 8px; margin-bottom: 4px; }
.cause-tag { font-size: 11px; font-weight: 700; color: #fff; background: var(--accent, #1677ff); padding: 1px 6px; border-radius: 3px; }
.cause-cond { font-size: 13px; color: var(--text-secondary); margin: 2px 0 4px; }
.cause-logic { font-size: 12px; color: var(--text-muted); white-space: pre-wrap; margin: 4px 0 0; font-family: inherit; }
.queries { display: flex; flex-direction: column; gap: 8px; }
.query { background: var(--surface-subtle); border: 1px solid var(--border-soft); border-radius: var(--radius-sm); }
.query .query-title { padding: 8px 12px; font-size: 13px; font-weight: 600; color: var(--text-primary); display: flex; align-items: center; gap: 8px; }
.q-tag { font-size: 11px; font-weight: 700; color: var(--text-secondary); background: var(--surface-hover, #eef); padding: 1px 6px; border-radius: 3px; }
.readonly-badge { font-size: 10px; color: var(--success); border: 1px solid var(--success); padding: 0 4px; border-radius: 3px; margin-left: auto; }
.q-purpose { font-size: 12px; color: var(--text-secondary); padding: 0 12px 4px; margin: 0; }
.q-precondition { font-size: 12px; color: var(--warning); padding: 4px 12px 0; margin: 0; font-weight: 600; }
.finding-impact { font-size: 13px; color: var(--text-secondary); background: var(--surface-subtle); border-left: 3px solid var(--warning); padding: 6px 10px; margin: 0 0 10px; border-radius: 0 var(--radius-sm) var(--radius-sm) 0; }
.q-sql { font-size: 12px; font-family: ui-monospace, Menlo, Consolas, monospace; background: var(--surface-subtle); border: 1px solid var(--border-soft); border-radius: var(--radius-sm); padding: 8px 12px; margin: 0 12px 6px; overflow-x: auto; white-space: pre; color: var(--text-primary); }
.q-params, .q-interp { padding: 0 12px 8px; font-size: 12px; }
.q-params-title { color: var(--text-muted); font-weight: 600; display: block; margin-bottom: 2px; }
.q-param { display: inline-block; margin-right: 12px; color: var(--text-secondary); }
.q-param code { background: var(--surface-hover, #eef); padding: 0 4px; border-radius: 2px; }
.q-interp-row { margin: 2px 0; color: var(--text-secondary); }
.q-interp-row code { background: var(--surface-hover, #eef); padding: 0 4px; border-radius: 2px; margin-right: 4px; }
.raw-log { background: var(--surface-subtle); border: 1px solid var(--border-soft); border-radius: var(--radius-sm); }
.raw-log summary { padding: 7px 12px; cursor: pointer; color: var(--text-secondary); font-size: 12px; font-weight: 600; }
.raw-log summary small { margin-inline-start: 10px; font-size: 11px; font-weight: 400; }
.raw-log[open] summary { border-bottom: 1px solid var(--border-soft); }
.raw-log .raw { max-height: 9.6em; margin: 0; padding: 8px 12px; }
.empty-evidence { margin: 0; color: var(--text-secondary); font-size: 13px; }

/* ── 定位字段 ── */
.field-row { display: flex; flex-wrap: wrap; gap: 6px 10px; margin-bottom: 14px; }
.field-badge {
  display: inline-flex; align-items: baseline; gap: 4px;
  padding: 3px 10px; background: var(--surface-subtle);
  border: 1px solid var(--border-soft); border-radius: 4px; font-size: 13px;
}
.field-badge em { font-style: normal; font-size: 11px; color: var(--text-muted); }
.field-badge b { font-weight: 600; }

/* ── 证据卡片 ── */
.ev-card {
  margin: 12px 0; padding-left: 14px;
  border-left: 2px solid var(--border);
}
.ev-head { display: flex; align-items: center; gap: 8px; margin-bottom: 8px; flex-wrap: wrap; }
.ev-title { font-weight: 600; font-size: 14px; flex: 1; min-width: 0; }
.ev-tag { font-size: 11px; font-weight: 600; padding: 1px 7px; border-radius: 3px; flex: none; color: var(--text-secondary); }
.ev-tag[data-status='ok'] { background: var(--success-soft); color: var(--success); }
.ev-tag:is([data-status='not_run'], [data-status='not_configured']) { background: var(--warning-soft); color: var(--warning); }
.ev-tag:is([data-status='error'], [data-status='denied']) { background: var(--danger-soft); color: var(--danger); }
.ev-tag.primary { background: var(--brand-soft); color: var(--blue-text); border: 1px solid var(--brand-border); }
.ev-msg { margin: 0 0 8px; font-size: 13px; color: var(--text-secondary); }
.ev-err { color: var(--danger); }
.ev-target { margin: 0 0 8px; font-size: 12px; color: var(--text-muted); }
.ev-empty { margin: 0; font-size: 13px; color: var(--text-muted); }

.sql-section { margin-bottom: 8px; }
.ev-table { margin-top: 0; }

/* ── 降级 ── */
.degrade {
  margin-top: 10px; padding: 10px 12px; background: var(--warning-soft);
  border: 1px solid var(--warning); border-radius: 4px; font-size: 13px; color: var(--warning);
}
.degrade p { margin: 2px 0; }

/* ── 根因 ── */
.root-text { margin: 0 0 8px; line-height: 1.7; }
.root-meta { font-size: 12px; color: var(--text-secondary); }
.root-src { margin-top: 6px; font-size: 12px; color: var(--text-muted); }

/* 原始文本和知识依据 */
.raw { white-space: pre-wrap; overflow-wrap: anywhere; font: 12px/1.6 ui-monospace, monospace;
  padding: 10px; background: var(--surface-subtle); border-radius: 4px; max-height: 300px; overflow: auto; }
.kb { padding: 10px 12px; background: var(--surface-subtle); border-radius: 4px; margin-bottom: 6px; }
.kb p { margin: 4px 0 0; font-size: 13px; color: var(--text-secondary); }
</style>
