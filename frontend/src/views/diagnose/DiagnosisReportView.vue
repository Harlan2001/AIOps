<script setup lang="ts">
import { computed } from 'vue'

import DiagnosisCallChain from './DiagnosisCallChain.vue'
import ReadonlySqlPreview from './ReadonlySqlPreview.vue'
import WorkflowExecution from './WorkflowExecution.vue'
import type { DiagnosisResult, InvestigationWorkflowResult } from '@/types/contract'
import { formatBusinessDate } from '@/utils/diagnosis'
import { callTimeline, queryRunStatus } from './diagnosisReport'

const props = withDefaults(defineProps<{
  result: DiagnosisResult
  showInput?: boolean
  flow?: InvestigationWorkflowResult
  flowRunning?: string
  flowError?: string
}>(), {
  showInput: true,
  flowRunning: '',
  flowError: '',
})
defineEmits<{ inspect: []; query: [string] }>()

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
  answer.value?.root || ruleRes.value?.verdict || '未识别到具体故障')
const isFallback = computed(() =>
  !props.result.escalated && props.result.source?.includes('兜底'))
const sourceLabel = computed(() => {
  if (props.result.escalated) return '大模型升级'
  return isFallback.value ? '规则兜底' : '规则诊断'
})

const manualActions = computed(() => answer.value?.actions ?? [])
const pendingItems = computed(() => props.flow ? [] : finding.value?.pending ?? [])
const scope = computed(() => props.flow?.evidence.scope)
const bis = computed(() => props.flow?.kind === 'bis' ? props.flow.evidence : undefined)
const core = computed(() => props.flow?.kind === 'core' ? props.flow.evidence : undefined)
const priorityIds = computed(() => {
  const lookup = bis.value?.risk_lookup
  return lookup?.counts && lookup.counts.empty < lookup.counts.matched ? lookup.empty_result_ids ?? [] : []
})
const recoveryItems = computed(() => [...new Set([...(finding.value?.recovery ?? []), ...(core.value?.recovery ?? [])])])

// 调用链
const hasCallAnalysis = computed(() => Boolean(callAnalysis.value?.calls?.length))
const timeline = computed(() => callTimeline(callAnalysis.value, props.flow))
const processSection = computed(() => 1 + Number(props.showInput) + Number(hasCallAnalysis.value))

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
  <article class="diag">
    <section v-if="showInput" class="block input-block">
      <h2 class="block-title">1. 原始数据</h2>
      <details class="raw-log" open>
        <summary>
          <span>报错文本</span>
          <small v-if="result.ldate">业务日期 {{ formatBusinessDate(result.ldate) }}</small>
        </summary>
        <pre class="raw" tabindex="0" aria-label="原始报错文本">{{ result.text || '暂无原始报错文本。' }}</pre>
      </details>
    </section>

    <section v-if="hasCallAnalysis && callAnalysis" class="block">
      <h2 class="block-title">{{ showInput ? 2 : 1 }}. 调用链</h2>
      <DiagnosisCallChain :analysis="callAnalysis" :timeline="timeline" />
    </section>

    <section class="block">
      <h2 class="block-title">{{ processSection }}. 平台执行与取证</h2>
      <p v-if="flowRunning === 'inspect'" role="status">正在关联日志和准备查询步骤…</p>
      <div v-if="flowError" class="degrade" role="alert">
        <p>{{ flowError }}</p>
        <a-button size="small" :disabled="!!flowRunning" @click="$emit('inspect')">重新关联证据</a-button>
      </div>
      <WorkflowExecution v-if="flow" :flow="flow" :running="flowRunning" @query="$emit('query', $event)" />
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

    <section class="block">
      <h2 class="block-title">{{ processSection + 1 }}. 范围与定位结论</h2>
      <div class="root-box">
        <div class="head">
          <span class="head-type">{{ faultType }}</span>
          <span v-for="m in faultMeta" :key="m.label" class="head-meta">
            <span class="head-meta-label">{{ m.label }}</span>{{ m.value }}
          </span>
        </div>
        <p class="root-text">{{ rootCause }}</p>
        <p v-if="scope">{{ scope.summary }}</p>
        <p v-if="bis?.snapshot_diagnosis?.summary">{{ bis.snapshot_diagnosis.summary }}</p>
        <p v-if="priorityIds.length">当前字段为空，优先核对 {{ priorityIds.join('、') }}。历史值仍需同次证据确认。</p>
        <p v-if="bis?.snapshot_diagnosis?.first_candidate">
          首查候选 <code>{{ bis.snapshot_diagnosis.first_candidate.result_id }}</code>。
          {{ bis.snapshot_diagnosis.condition }}仍需同次调用证据确认。
        </p>
        <div class="root-meta">
          {{ result.source || sourceLabel }}
        </div>
        <div v-if="finding?.source_refs?.length" class="root-src">
          源码：{{ finding!.source_refs!.join('；') }}
        </div>
      </div>
    </section>

    <section v-if="manualActions.length || pendingItems.length || recoveryItems.length" class="block">
      <h2 class="block-title">{{ processSection + 2 }}. 处置与恢复</h2>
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

    <!-- ═══ 折叠区 ═══ -->
    <a-collapse v-if="secondaryText || kbCards.length" ghost style="margin-top: 8px">
      <a-collapse-panel v-if="secondaryText" key="sec" header="次要判断">
        <pre class="raw">{{ secondaryText }}</pre>
      </a-collapse-panel>
      <a-collapse-panel v-if="kbCards.length" key="kb" :header="`知识库（${kbCards.length}）`">
        <div v-for="(c, idx) in kbCards" :key="idx" class="kb">
          <b>{{ c.title || '机制说明' }}</b>
          <p>{{ (c.required_facts ?? []).join('；') || '暂无' }}</p>
        </div>
      </a-collapse-panel>
    </a-collapse>

  </article>
</template>

<style scoped>
.diag { font-size: 14px; line-height: 1.7; color: var(--text-primary); max-width: 100%; }

/* ── 头部 ── */
.head {
  display: flex; align-items: baseline; flex-wrap: wrap;
  gap: 4px 16px; margin-bottom: 6px;
}
.head-type {
  font-size: 14px; font-weight: 650; color: var(--text-primary);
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
.block { padding: 16px 0; border-bottom: 1px solid var(--border-soft); }
.block-title { font-size: 14px; font-weight: 650; color: var(--text-primary); margin: 0 0 10px; }
.input-block { padding-top: 0; }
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
  margin-bottom: 14px; padding: 14px;
  background: var(--surface-subtle); border: 1px solid var(--border-soft); border-radius: 6px;
}
.ev-head { display: flex; align-items: center; gap: 8px; margin-bottom: 8px; flex-wrap: wrap; }
.ev-title { font-weight: 600; font-size: 14px; flex: 1; min-width: 0; }
.ev-tag { font-size: 11px; font-weight: 600; padding: 1px 7px; border-radius: 3px; flex: none; color: var(--text-secondary); }
.ev-tag[data-status='ok'] { background: var(--success-soft); color: var(--success); }
.ev-tag:is([data-status='not_run'], [data-status='not_configured']) { background: var(--warning-soft); color: var(--warning); }
.ev-tag:is([data-status='error'], [data-status='denied']) { background: var(--danger-soft); color: var(--danger); }
.ev-tag.primary { background: #e6f4ff; color: var(--brand); border: 1px solid #91caff; }
.ev-msg { margin: 0 0 8px; font-size: 13px; color: var(--text-secondary); }
.ev-err { color: var(--danger); }
.ev-target { margin: 0 0 8px; font-size: 12px; color: var(--text-muted); }
.ev-empty { margin: 0; font-size: 13px; color: var(--text-muted); }

.sql-section { margin-bottom: 8px; }
.ev-table { margin-top: 0; }

/* ── 降级 ── */
.degrade {
  margin-top: 10px; padding: 10px 12px; background: #fffbe6;
  border: 1px solid #ffe58f; border-radius: 4px; font-size: 13px; color: #d48806;
}
.degrade p { margin: 2px 0; }

/* ── 根因 ── */
.root-box {
  padding: 12px; background: var(--surface-subtle); border: 1px solid var(--border-soft); border-radius: var(--radius-sm);
}
.root-text { margin: 0 0 8px; line-height: 1.7; }
.root-meta { font-size: 12px; color: var(--text-secondary); }
.root-src { margin-top: 6px; font-size: 12px; color: var(--text-muted); }

/* ── 折叠 ── */
.raw { white-space: pre-wrap; overflow-wrap: anywhere; font: 12px/1.6 ui-monospace, monospace;
  padding: 10px; background: var(--surface-subtle); border-radius: 4px; max-height: 300px; overflow: auto; }
.kb { padding: 10px 12px; background: var(--surface-subtle); border-radius: 4px; margin-bottom: 6px; }
.kb p { margin: 4px 0 0; font-size: 13px; color: var(--text-secondary); }
</style>
