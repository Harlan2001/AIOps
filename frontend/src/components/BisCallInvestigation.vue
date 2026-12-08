<script setup lang="ts">
import { computed, ref } from 'vue'
import { message } from 'ant-design-vue'

import { investigateBisMissingParameter } from '@/api/diagnose'
import ReadonlySqlPreview from '@/components/ReadonlySqlPreview.vue'
import StatusTag from '@/components/StatusTag.vue'
import type { InvestigationRun } from '@/types/contract'
import { writeClipboard } from '@/utils/clipboard'

const props = defineProps<{ text: string }>()
const running = ref(false)
const outcome = ref<InvestigationRun | null>(null)
const error = ref('')
const showAllCandidates = ref(false)
const previewLength = 4
const displayedCandidates = computed(() => {
  const candidates = outcome.value?.candidates ?? []
  return showAllCandidates.value ? candidates : candidates.slice(0, previewLength)
})
const hasTradeId = computed(() => outcome.value?.candidates.some(row => row.trade_id) ?? false)
const observedParameters = computed(
  () => outcome.value?.parameter_evidence?.filter(row => row.state !== 'unknown') ?? [],
)
const labels = { ok: '已取证', not_run: '待核实', error: '取证失败' }
const tones = { ok: 'success', not_run: 'warning', error: 'error' } as const
const causeLabels = { localized: '已定位环节', partial: '已有部分证据', pending: '待核实' }
const causeTones = { localized: 'success', partial: 'processing', pending: 'warning' } as const
const fieldStates = {
  unknown: '缺少证据', null: 'NULL', empty: '空字符串', value: '有值',
  missing: '未携带', ambiguous: '多值或证据冲突',
}
const filterLabels: Record<string, string> = {
  financialTool: '金融工具', orderId: '订单号', portfolioName: '组合名称', riskType: '风控类型', tradeDate: '交易日期',
}

async function investigate() {
  running.value = true
  outcome.value = null
  error.value = ''
  showAllCandidates.value = false
  try {
    outcome.value = await investigateBisMissingParameter(props.text)
  } catch (failure) {
    error.value = failure instanceof Error ? failure.message : '只读取证请求失败'
  } finally {
    running.value = false
  }
}

async function copyHandoff() {
  if (!outcome.value?.handoff) return
  try {
    await writeClipboard(outcome.value.handoff)
    message.success('已复制取证单')
  } catch {
    message.error('复制失败，可展开取证单后手动复制')
  }
}
</script>

<template>
  <a-card size="small" title="运维只读取证">
    <template #extra>
      <a-button type="primary" size="small" :loading="running" @click="investigate">
        {{ outcome ? '重新查证' : '运行取证脚本' }}
      </a-button>
    </template>
    <p v-if="!outcome">沿同次请求查找触发记录和参数丢失环节。</p>
    <a-alert v-if="error" type="error" show-icon :message="error" />
    <div v-if="outcome" aria-live="polite">
      <section v-if="outcome.cause" class="investigation-detail">
        <div class="step-title">
          <strong>{{ outcome.cause.title }}</strong>
          <StatusTag :tone="causeTones[outcome.cause.status]" :label="causeLabels[outcome.cause.status]" />
        </div>
        <p>{{ outcome.cause.detail }}</p>
        <p><strong>建议联系</strong> {{ outcome.cause.team }}</p>
        <a-alert v-if="outcome.next_action" type="info" show-icon :message="outcome.next_action" />
      </section>
      <div v-if="outcome.handoff" class="handoff">
        <a-button size="small" @click="copyHandoff">复制取证单</a-button>
        <details>
          <summary>预览取证单</summary>
          <pre>{{ outcome.handoff }}</pre>
        </details>
      </div>
      <dl v-if="outcome.record || outcome.caller || outcome.institution" class="investigation-result">
        <dt v-if="outcome.caller">已关联调用方</dt>
        <dd v-if="outcome.caller">{{ outcome.caller }}</dd>
        <template v-if="outcome.record">
          <dt>触发记录</dt>
          <dd>{{ outcome.record.result_id }}<span v-if="outcome.record.order_id"> · {{ outcome.record.order_id }}</span>
            <span v-if="outcome.record.trade_id"> · 成交号 {{ outcome.record.trade_id }}</span>
            <small>{{ outcome.record.source }}</small>
          </dd>
        </template>
        <template v-if="outcome.confirmed_snapshot">
          <dt>触发记录当前 TRADE_PART</dt>
          <dd>
            {{ outcome.confirmed_snapshot.state === '有值' ? outcome.confirmed_snapshot.trade_part : outcome.confirmed_snapshot.state }}
            <small>当前风控库 RISK_RESULT</small>
          </dd>
        </template>
        <template v-if="outcome.institution">
          <dt>核验的 21 位机构码</dt>
          <dd>{{ outcome.institution.inst_id }}
            <small>
              订单来源 {{ outcome.institution.order_source }} ·
              {{ outcome.institution.source }} {{ outcome.institution.lookup_field }}={{ outcome.institution.lookup_value }}
            </small>
          </dd>
        </template>
      </dl>
      <table v-if="observedParameters.length" class="parameter-evidence">
        <thead><tr><th>参数环节</th><th>实测状态</th><th>证据</th></tr></thead>
        <tbody>
          <tr v-for="row in observedParameters" :key="row.label">
            <td>{{ row.label }}</td>
            <td>{{ row.value || fieldStates[row.state] }}</td>
            <td>{{ row.source || '待查' }}</td>
          </tr>
        </tbody>
      </table>
      <section v-if="outcome.risk_lookup" class="investigation-detail">
        <h4>当前风控库核查</h4>
        <p>{{ outcome.risk_lookup.detail }}</p>
        <p>授权后可运行查询，结果反映风控库当前状态。事故发生时的值还要核对历史记录。</p>
        <ReadonlySqlPreview :query="{ sql: outcome.risk_lookup.sql, missing: [] }" />
      </section>
      <section v-if="outcome.institution_lookup" class="investigation-detail">
        <h4>BIS 机构主数据核查</h4>
        <p>{{ outcome.institution_lookup.detail }}</p>
        <ReadonlySqlPreview :query="outcome.institution_lookup.query" />
      </section>
      <section v-if="outcome.candidates.length && !outcome.record" class="investigation-detail">
        <h4>历史回包候选记录（{{ outcome.candidates.length }} 条）</h4>
        <small v-if="outcome.risk_response_source">原回包 {{ outcome.risk_response_source }}</small>
        <table>
          <thead><tr><th>结果 ID</th><th>订单号</th><th v-if="hasTradeId">成交号</th></tr></thead>
          <tbody>
            <tr v-for="row in displayedCandidates" :key="row.result_id">
              <td>{{ row.result_id }}</td><td>{{ row.order_id || '未记录' }}</td>
              <td v-if="hasTradeId">{{ row.trade_id || '未记录' }}</td>
            </tr>
          </tbody>
        </table>
        <a-button v-if="outcome.candidates.length > previewLength" type="link" size="small"
                  :aria-expanded="showAllCandidates" @click="showAllCandidates = !showAllCandidates">
          {{ showAllCandidates ? '收起候选记录' : `展开其余 ${outcome.candidates.length - previewLength} 条` }}
        </a-button>
      </section>
      <details v-if="outcome.snapshot.length" class="investigation-detail">
        <summary>当前风控库快照（{{ outcome.snapshot.length }} 条）</summary>
        <table>
          <thead><tr><th>结果 ID</th><th>状态</th><th>TRADE_PART</th></tr></thead>
          <tbody>
            <tr v-for="row in outcome.snapshot" :key="row.result_id">
              <td>{{ row.result_id }}</td><td>{{ row.state }}</td><td>{{ row.state === '未查到' ? '—' : row.trade_part ?? 'NULL' }}</td>
            </tr>
          </tbody>
        </table>
      </details>
      <details class="investigation-detail">
        <summary>查看各项只读检查</summary>
        <ol class="investigation-steps">
          <li v-for="step in outcome.steps" :key="step.title">
            <div class="step-title">
              <strong>{{ step.title }}</strong>
              <StatusTag :tone="tones[step.status]" :label="labels[step.status]" />
            </div>
            <p>{{ step.detail }}</p>
          </li>
        </ol>
      </details>
      <details v-if="outcome.retest_query" class="investigation-detail">
        <summary>按原风控查询条件复测</summary>
        <p>风控结果列表第 {{ outcome.retest_query.page }} 页，每页 {{ outcome.retest_query.page_size }} 条。</p>
        <ul v-if="Object.keys(outcome.retest_query.filters).length">
          <li v-for="(value, key) in outcome.retest_query.filters" :key="key">
            {{ filterLabels[key] || key }} · {{ value || '未填' }}
          </li>
        </ul>
        <small>原请求来源 {{ outcome.retest_query.source }}</small>
      </details>
    </div>
  </a-card>
</template>

<style scoped>
.investigation-steps {
  padding-inline-start: 1.5rem;
}

.investigation-steps p {
  margin-block: 4px 12px;
}

.step-title {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}

.investigation-detail {
  overflow-x: auto;
  margin-bottom: 12px;
}

.investigation-detail summary {
  cursor: pointer;
}

.handoff {
  margin-bottom: 16px;
}

.handoff details {
  margin-top: 8px;
}

.handoff summary {
  cursor: pointer;
}

.handoff pre {
  max-height: 22rem;
  overflow: auto;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.investigation-detail small {
  display: block;
  overflow-wrap: anywhere;
}

table {
  width: 100%;
  margin-top: 8px;
  text-align: left;
}

th,
td {
  padding: 4px 8px 4px 0;
  overflow-wrap: anywhere;
}

.investigation-result dd {
  margin: 0 0 8px;
  overflow-wrap: anywhere;
}

.investigation-result dt {
  font-weight: 600;
}

.investigation-result small {
  display: block;
}

.parameter-evidence {
  margin-bottom: 12px;
}
</style>
