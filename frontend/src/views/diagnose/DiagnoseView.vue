<script setup lang="ts">
import { computed, nextTick, reactive, ref, watch } from 'vue'
import { CopyOutlined, SettingOutlined } from '@ant-design/icons-vue'
import { message } from 'ant-design-vue'

import { diagnose, runInvestigationWorkflow } from '@/api/diagnose'
import { ApiError } from '@/api/client'
import DiagnosisReportView from './DiagnosisReportView.vue'
import { DIAGNOSE_SOURCES } from '@/constants/sources'
import { SOURCE_KEYS } from '@/constants/sourceKeys'
import type { DiagnosisResult, InvestigationWorkflowResult } from '@/types/contract'
import { writeClipboard } from '@/utils/clipboard'
import { diagnosisReport } from './diagnosisReport'

const mode = ref<'text' | 'record'>('text')
const text = ref('')
const textSource = ref<'default' | 'iquant_log'>('default')
const ldate = ref('')
const source = ref(DIAGNOSE_SOURCES[0].id)
const date = ref('')
const keyMode = ref<'fields' | 'json'>('fields')
const keyValues = reactive<Record<string, string>>({})
const keyText = ref('')
const escalate = ref(false)
const loading = ref(false)
const errorMsg = ref('')
const result = ref<DiagnosisResult | null>(null)
const flow = ref<InvestigationWorkflowResult>()
const flowRunning = ref('')
const flowError = ref('')
const reportRevision = ref(0)
const showReport = ref(false)
const reportText = computed(() => result.value
  ? diagnosisReport(result.value, flow.value)
  : '')
const errors = reactive<Record<string, string>>({})
const resultSection = ref<HTMLElement | null>(null)
let generation = 0

const keyMeta = computed(() => SOURCE_KEYS[source.value])
const keyLabels: Record<string, string> = {
  trader_no: '交易员代码',
  local_no: '本地委托号',
  purpose_code: '交易用途',
  seq_no: '序号',
  alarm_type: '报警类型',
  member_id: '会员代码',
  flow_code: '流程代码',
  exch_code: '交易所',
}

function clearErrors() {
  Object.keys(errors).forEach((key) => delete errors[key])
}

watch(source, () => {
  Object.keys(keyValues).forEach((key) => delete keyValues[key])
  keyText.value = ''
  delete errors.key
})

watch(mode, clearErrors)

function fillSample() {
  if (keyMode.value === 'json') {
    keyText.value = JSON.stringify(keyMeta.value.sample, null, 2)
  } else {
    Object.entries(keyMeta.value.sample).forEach(([key, value]) => {
      keyValues[key] = value
    })
  }
  delete errors.key
}

function validDate(value: string) {
  const match = /^(\d{4})(\d{2})(\d{2})$/.exec(value)
  if (!match) return false
  const year = Number(match[1])
  const month = Number(match[2])
  const day = Number(match[3])
  const parsed = new Date(Date.UTC(year, month - 1, day))
  return parsed.getUTCFullYear() === year && parsed.getUTCMonth() === month - 1 && parsed.getUTCDate() === day
}

function buildKey(): Record<string, unknown> | null {
  if (keyMode.value === 'fields') {
    return Object.fromEntries(keyMeta.value.requiredKeys.map((key) => [key, keyValues[key]?.trim() ?? '']))
  }
  try {
    const parsed: unknown = keyText.value ? JSON.parse(keyText.value) : {}
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      errors.key = '主键 JSON 需要是对象，例如 {"seq_no":"1"}'
      return null
    }
    return parsed as Record<string, unknown>
  } catch {
    errors.key = '主键 JSON 格式错误，请检查引号、逗号和括号'
    return null
  }
}

function validate() {
  clearErrors()
  if (mode.value === 'text') {
    if (!text.value.trim()) errors.text = '请粘贴需要诊断的报错文本'
    if (ldate.value && !validDate(ldate.value)) errors.ldate = '请选择有效的业务日期'
    return !Object.keys(errors).length
  }

  if (!date.value || !validDate(date.value)) errors.date = '请选择有效的业务日期'
  const key = buildKey()
  if (!key) return false
  const missing = keyMeta.value.requiredKeys.filter(
    (field) => key[field] === undefined || key[field] === null || String(key[field]).trim() === '',
  )
  if (missing.length) errors.key = `请补充：${missing.map((field) => keyLabels[field] ?? field).join('、')}`
  return !Object.keys(errors).length
}

async function scrollToResult() {
  await nextTick()
  resultSection.value?.scrollTo({ top: 0, behavior: 'auto' })
}

async function copyReport() {
  try {
    await writeClipboard(reportText.value)
    message.success('已复制诊断报告')
  } catch {
    showReport.value = true
    message.error('复制失败，可以在文本预览中手动复制')
  }
}

async function run() {
  if (loading.value || !validate()) return
  const requestGeneration = ++generation
  const submittedText = mode.value === 'text' ? text.value : null
  loading.value = true
  errorMsg.value = ''
  if (submittedText !== null) text.value = ''
  void scrollToResult()
  try {
    let response: DiagnosisResult
    if (submittedText !== null) {
      response = await diagnose({
        text: submittedText.trim(),
        text_source: textSource.value === 'iquant_log' ? textSource.value : undefined,
        ldate: ldate.value || undefined,
        escalate: escalate.value,
      })
    } else {
      response = await diagnose({
        record: { source: source.value, date: date.value, key: buildKey() ?? {} },
        escalate: escalate.value,
      })
    }
    if (requestGeneration !== generation) return
    reportRevision.value = requestGeneration
    flow.value = undefined
    flowError.value = ''
    flowRunning.value = ''
    result.value = response
    if (response.rule_res?.call_analysis || response.rule_res?.core_investigation) void loadWorkflow()
    await scrollToResult()
  } catch (error) {
    if (requestGeneration !== generation) return
    if (submittedText !== null && !text.value) text.value = submittedText
    if (error instanceof ApiError) {
      errorMsg.value = error.status === 409
        ? '当前部署未开启大模型升级。可关闭高级选项中的升级开关后重试。'
        : error.status === 0
          ? `无法连接诊断服务：${error.message}`
          : `诊断请求未完成（${error.status}）：${error.message}`
    } else {
      errorMsg.value = '诊断请求异常，请检查输入后重试'
    }
    await scrollToResult()
  } finally {
    if (requestGeneration === generation) loading.value = false
  }
}

async function loadWorkflow(stepId?: string) {
  const diagnosis = result.value
  if (!diagnosis || flowRunning.value || (stepId && !flow.value)) return
  flowRunning.value = stepId || 'inspect'
  flowError.value = ''
  try {
    const selection = stepId && flow.value ? { runId: flow.value.run_id, stepId } : undefined
    const response = await runInvestigationWorkflow(diagnosis.text, selection)
    if (result.value === diagnosis) flow.value = response
  } catch (error) {
    if (result.value !== diagnosis) return
    flowError.value = error instanceof ApiError && error.status === 404
      ? '当前后端尚未提供排障流程接口，请核对后端版本。'
      : error instanceof Error ? error.message : '无法运行排障步骤。'
  } finally {
    if (result.value === diagnosis) flowRunning.value = ''
  }
}

function handleLogEnter(event: KeyboardEvent) {
  if (event.shiftKey || event.isComposing || event.keyCode === 229) return
  event.preventDefault()
  if (!event.repeat) void run()
}

function clearForm() {
  generation += 1
  loading.value = false
  text.value = ''
  textSource.value = 'default'
  ldate.value = ''
  date.value = ''
  keyText.value = ''
  Object.keys(keyValues).forEach((key) => delete keyValues[key])
  escalate.value = false
  showReport.value = false
  result.value = null
  flow.value = undefined
  flowRunning.value = ''
  flowError.value = ''
  errorMsg.value = ''
  clearErrors()
}
</script>

<template>
  <div class="page-shell report-workspace">
    <section class="report-panel surface-card" aria-labelledby="workspace-title">
      <header class="report-toolbar">
        <h1 id="workspace-title">单条诊断报告</h1>
        <div v-if="result" class="report-actions">
          <a-button type="text" size="small" @click="showReport = true">预览文本</a-button>
          <a-button type="text" size="small" @click="copyReport">
            <CopyOutlined /> 复制报告
          </a-button>
        </div>
      </header>

      <div ref="resultSection" class="report-scroll" tabindex="0" aria-label="诊断报告正文">
        <a-alert
          v-if="errorMsg"
          class="report-notice"
          type="error"
          show-icon
          :message="result ? `${errorMsg}。下方保留上一次诊断报告。` : errorMsg"
        />
        <p v-else-if="loading" class="report-notice report-empty" role="status">
          {{ result ? '正在生成新报告，下方暂时保留上一次诊断报告。' : '正在生成诊断报告…' }}
        </p>
        <DiagnosisReportView
          v-if="result"
          :key="reportRevision"
          :result="result"
          :flow="flow"
          :flow-running="flowRunning"
          :flow-error="flowError"
          @inspect="loadWorkflow()"
          @query="loadWorkflow"
        />
        <p v-else-if="!loading && !errorMsg" class="report-empty">粘贴报错并发送后，诊断报告会显示在这里。</p>
      </div>
    </section>

    <a-form class="composer surface-card" layout="vertical" @submit.prevent="run">
      <div v-if="mode === 'text'" class="composer-input">
        <a-textarea
          v-model:value="text"
          :auto-size="{ minRows: 2, maxRows: 7 }"
          :bordered="false"
          aria-label="报错文本"
          :aria-invalid="!!errors.text"
          :placeholder="textSource === 'iquant_log' ? '粘贴一条 ERROR 及堆栈，可附同次 INFO…' : '粘贴报错日志…'"
          @keydown.enter="handleLogEnter"
          @input="delete errors.text"
        />
        <p v-if="errors.text || errors.ldate" class="input-error" role="alert">{{ errors.text || errors.ldate }}</p>
      </div>
      <div v-else class="record-fields">
        <a-form-item label="错误来源" required>
          <a-select v-model:value="source" :options="DIAGNOSE_SOURCES.map((item) => ({ value: item.id, label: `${item.label}（${item.id}）` }))" />
          <p class="field-hint">这里仅展示支持单条取数的历史错误来源。</p>
        </a-form-item>
        <a-form-item label="业务日期" required :validate-status="errors.date ? 'error' : ''" :help="errors.date">
          <a-date-picker
            v-model:value="date"
            value-format="YYYYMMDD"
            format="YYYY-MM-DD"
            placeholder="选择记录日期"
            class="full-width"
          />
        </a-form-item>

        <div class="key-heading">
          <span>记录主键</span>
          <a-radio-group v-model:value="keyMode" size="small">
            <a-radio-button value="fields">逐项填写</a-radio-button>
            <a-radio-button value="json">JSON</a-radio-button>
          </a-radio-group>
        </div>
        <a-form-item :validate-status="errors.key ? 'error' : ''" :help="errors.key">
          <div v-if="keyMode === 'fields'" class="key-fields">
            <label v-for="field in keyMeta.requiredKeys" :key="field" class="key-field">
              <span>{{ keyLabels[field] ?? field }} <code>{{ field }}</code></span>
              <a-input
                v-model:value="keyValues[field]"
                :placeholder="keyMeta.sample[field] ? `示例：${keyMeta.sample[field]}` : `请输入 ${field}`"
                @input="delete errors.key"
              />
            </label>
          </div>
          <a-textarea
            v-else
            v-model:value="keyText"
            :rows="6"
            placeholder='{"trader_no":"trader1","local_no":"0001"}'
            @input="delete errors.key"
          />
          <div class="key-help">
            <span>日期字段 {{ keyMeta.dateCol }} 由上方日期自动补全</span>
            <a-button type="link" size="small" @click="fillSample">填充示例</a-button>
          </div>
        </a-form-item>
      </div>

      <div class="composer-toolbar">
        <div class="composer-options">
          <template v-if="mode === 'text'">
            <label class="sr-only" for="diagnosis-log-source">日志来源</label>
            <a-select
              id="diagnosis-log-source"
              v-model:value="textSource"
              class="source-control"
              size="small"
              :options="[
                { value: 'default', label: '自动识别' },
                { value: 'iquant_log', label: 'iQuant 技术日志' },
              ]"
            />
            <a-date-picker
              v-model:value="ldate"
              class="date-control"
              size="small"
              aria-label="业务日期（可选）"
              value-format="YYYYMMDD"
              format="YYYY-MM-DD"
              placeholder="业务日期"
              @change="delete errors.ldate"
            />
          </template>
          <a-button
            type="text"
            size="small"
            @click="mode = mode === 'text' ? 'record' : 'text'"
          >{{ mode === 'text' ? '从来源取数' : '粘贴报错' }}</a-button>
          <a-popover trigger="click" placement="topLeft" title="诊断选项">
            <template #content>
              <div class="composer-menu">
                <a-checkbox v-model:checked="escalate">允许使用大模型升级诊断</a-checkbox>
                <a-button type="text" size="small" @click="clearForm">清空输入和报告</a-button>
              </div>
            </template>
            <a-button type="text" size="small" aria-label="诊断选项" title="诊断选项">
              <SettingOutlined />
            </a-button>
          </a-popover>
        </div>

        <a-button
          class="send-diagnosis"
          type="primary"
          shape="circle"
          html-type="submit"
          aria-label="发送"
          title="发送"
          :loading="loading"
        >
          <template #icon>
            <svg class="send-arrow" viewBox="0 0 20 20" fill="none" aria-hidden="true">
              <path
                d="M5 10 10 5 15 10 M10 5v10"
                stroke="currentColor"
                stroke-width="1.75"
                stroke-linecap="round"
                stroke-linejoin="round"
              />
            </svg>
          </template>
        </a-button>
      </div>
    </a-form>

    <a-modal v-model:open="showReport" title="诊断报告文本" :width="760">
      <pre class="report-preview">{{ reportText }}</pre>
      <template #footer>
        <a-button @click="showReport = false">关闭</a-button>
        <a-button type="primary" @click="copyReport">复制报告</a-button>
      </template>
    </a-modal>
  </div>
</template>

<style scoped>
.report-workspace {
  display: grid;
  grid-template-rows: minmax(0, 1fr) auto;
  gap: 12px;
  max-width: 1120px;
  /* Shared shell: 64px header plus 28px padding above and below. */
  height: calc(100dvh - 120px);
}

.report-panel {
  display: flex;
  min-width: 0;
  min-height: 0;
  flex-direction: column;
}

.report-toolbar {
  display: flex;
  flex: none;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 14px 28px;
  border-bottom: 1px solid var(--border-soft);
}

.report-toolbar h1 {
  margin: 0;
  font-size: 17px;
  font-weight: 600;
}

.report-actions {
  display: flex;
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: 4px;
}

.report-notice {
  margin-bottom: 12px;
}

.report-preview {
  max-height: 60dvh;
  margin: 0;
  padding: 12px;
  overflow: auto;
  overflow-wrap: anywhere;
  white-space: pre-wrap;
  background: var(--surface-subtle);
  border: 1px solid var(--border-soft);
  border-radius: var(--radius-sm);
  line-height: 1.65;
}

.report-scroll {
  min-height: 0;
  flex: 1;
  overflow: auto;
  overscroll-behavior-y: contain;
  scrollbar-gutter: stable;
  padding: 20px 28px;
}

.report-empty {
  margin: 0;
  color: var(--text-muted);
  font-size: 14px;
  line-height: 1.7;
}

.source-references {
  margin-bottom: 10px;
  overflow-wrap: anywhere;
}

.source-references summary {
  cursor: pointer;
}

.composer {
  min-width: 0;
  padding: 8px 12px 10px;
}

.composer:focus-within {
  border-color: var(--brand);
}

.composer-input :deep(textarea) {
  display: block;
  width: 100%;
  resize: none;
  box-shadow: none;
  outline: none;
  padding: 6px 8px;
  font-size: 14px;
  line-height: 1.6;
}

.input-error {
  margin: 0 8px 6px;
  color: var(--danger);
  font-size: 12px;
}

.composer-toolbar,
.composer-options {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px 8px;
}

.composer-toolbar {
  flex-wrap: nowrap;
  justify-content: space-between;
}

.composer-options {
  min-width: 0;
}

.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip-path: inset(50%);
}

.source-control { width: 130px; }
.date-control { width: 116px; }
.send-diagnosis {
  display: inline-grid;
  width: 42px;
  height: 42px;
  flex: none;
  padding: 0;
  place-items: center;
  line-height: 1;
}

.send-arrow {
  display: block;
  width: 24px;
  height: 24px;
}

.composer-menu {
  display: grid;
  justify-items: start;
  gap: 8px;
}

.record-fields {
  max-height: min(32dvh, 300px);
  overflow: auto;
  padding: 4px 8px;
}

.record-fields :deep(.ant-form-item) {
  margin-bottom: 12px;
}

.full-width { width: 100%; }

.field-hint,
.key-help,
.key-field > span {
  color: var(--text-muted);
  font-size: 12px;
}

.field-hint { margin: 6px 0 0; }

.key-heading,
.key-help {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 8px;
}

.key-fields {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 180px), 1fr));
  gap: 8px;
}

.key-field > span {
  display: block;
  margin-bottom: 4px;
}

@media (max-width: 992px) {
  .report-workspace { height: calc(100dvh - 100px); }
}

@media (max-width: 640px) {
  .report-workspace { height: calc(100dvh - 92px); }
  .report-toolbar,
  .report-scroll { padding-inline: 14px; }
}

@media (max-height: 540px) {
  .report-workspace {
    height: auto;
    grid-template-rows: minmax(280px, auto) auto;
  }

  .report-scroll {
    overflow: visible;
  }
}
</style>
