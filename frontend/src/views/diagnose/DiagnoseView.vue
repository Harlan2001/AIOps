<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { CopyOutlined } from '@ant-design/icons-vue'
import { message } from 'ant-design-vue'

import { diagnose, runInvestigationWorkflow } from '@/api/diagnose'
import { ApiError } from '@/api/client'
import { useConversations } from '@/stores/conversations'
import DiagnosisHome from './DiagnosisHome.vue'
import DiagnosisReportView from './DiagnosisReportView.vue'
import { diagnoseSourcesForPlatform } from '@/constants/sources'
import { SOURCE_KEYS } from '@/constants/sourceKeys'
import { usePlatformStore } from '@/stores/platform'
import type { DiagnosisResult, InvestigationWorkflowResult } from '@/types/contract'
import { writeClipboard } from '@/utils/clipboard'
import { extractBusinessDate } from '@/utils/diagnosis'
import { diagnosisReport, workflowStepStatus } from './diagnosisReport'
import { followUp, supplement, type ReportPart } from './conversation'
import MarkedText from './MarkedText.vue'

const platform = usePlatformStore()
const mode = ref<'text' | 'record'>('text')
const text = ref('')
const date = ref('')
const selectedAlarm = ref<{ text: string; businessDate: string }>()
const policy = ref<'auto' | 'rules' | 'deep'>('auto')
const policies = [
  { value: 'auto', label: '自动诊断' },
  { value: 'rules', label: '仅用规则' },
  { value: 'deep', label: '模型深度分析' },
]
// 单条取数/批量回放仅后端 error_records.SOURCES 支持（Dimple 历史错误表）；iQuant 走粘贴日志。
const recordSources = computed(() => diagnoseSourcesForPlatform(platform.platform))
const source = ref(recordSources.value[0]?.id ?? '')
const keyMode = ref<'fields' | 'json'>('fields')
const keyValues = reactive<Record<string, string>>({})
const keyText = ref('')
const loading = ref(false)
const errorMsg = ref('')
const sessions = useConversations()
// 切换会话时路由视图按会话 ID 重建，异步回调始终绑定原会话。
const thread = sessions.current
if (thread.draft) {
  text.value = thread.draft.text
  if (thread.draft.businessDate) selectedAlarm.value = { text: thread.draft.text, businessDate: thread.draft.businessDate }
  delete thread.draft
}
const turns = thread.turns
const active = ref(thread.active)
const current = computed(() => turns[active.value])
const result = ref<DiagnosisResult | null>(current.value?.result ?? null)
const flow = ref<InvestigationWorkflowResult | undefined>(current.value?.flow)
const landing = computed(() => !result.value && !loading.value && !errorMsg.value && mode.value === 'text')
const flowRunning = ref('')
const flowError = ref('')
const reportRevision = ref(current.value?.revision ?? 0)
const showReport = ref(false)
const reportText = computed(() => result.value
  ? diagnosisReport(result.value, flow.value)
  : '')
const errors = reactive<Record<string, string>>({})
let generation = turns[turns.length - 1]?.revision ?? 0
onBeforeUnmount(() => {
  generation += 1
  result.value = null
})
const supplementMode = ref(false)
const pendingText = ref('')
const reportPane = ref<HTMLElement>()
const conversation = ref<HTMLElement>()
const busy = computed(() => loading.value || !!flowRunning.value)
const analysis = computed(() => flow.value?.analysis ?? result.value?.rule_res?.analysis)
const questions = computed(() => ['为什么报错？','参数从哪里来？','影响范围',...(flow.value?.kind==='bis' ? ['关联订单与组合'] : []),'如何恢复？'])
const guide = computed(() => supplementMode.value ? '粘贴同一次请求的 INFO 日志，重新关联证据…'
  : result.value ? '询问原因、影响或恢复方法，也可以直接粘贴新的 ERROR…' : '粘贴报错日志或异常堆栈，按 Enter 发送…')
function selectTurn(index:number) {
  if (busy.value) return
  active.value=index
  thread.active = index
  const turn = turns[index]
  result.value=turn.result
  flow.value=turn.flow
  reportRevision.value=turn.revision
  supplementMode.value=false
  flowError.value=''
  errorMsg.value=''
  void scrollToResult()
}
async function locate(part:ReportPart) {
  await nextTick()
  const panel=reportPane.value
  const el=panel?.querySelector<HTMLElement>('[data-part="'+part+'"]') ?? panel?.querySelector<HTMLElement>('[data-part="steps"]')
  if (!el) return
  if (el instanceof HTMLDetailsElement) el.open=true
  el.scrollIntoView({block:'nearest'})
  if (!matchMedia('(prefers-reduced-motion: reduce)').matches)
    el.animate([{backgroundColor:'#193654'},{backgroundColor:'transparent'}],{duration:1000})
}
async function ask(question:string) {
  if (busy.value || !result.value || !current.value) return
  const answer=followUp(question,result.value,flow.value)
  current.value.replies.push({question,...answer})
  sessions.save(thread)
  await nextTick()
  conversation.value?.scrollTo({top:conversation.value.scrollHeight})
}
function answerOrRun() {
  const question=text.value.trim()
  if (busy.value) return
  if (result.value && mode.value==='text' && !supplementMode.value && question && !/ERROR|Exception|异常堆栈|\[\s*WARN\]|\n/i.test(question) && /[？?]|影响|原因|为什么|查询|订单|字段|参数|复测|恢复|下一步|怎么|如何|建议|定位|SQL/i.test(question)) {
    text.value=''
    void ask(question)
    return
  }
  void run()
}


const keyMeta = computed(() => SOURCE_KEYS[source.value] ?? {
  id: '',
  dateCol: '',
  requiredKeys: [],
  sample: {},
})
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

watch(recordSources, (options) => {
  if (!options.some((item) => item.id === source.value)) source.value = options[0]?.id ?? ''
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
    return !Object.keys(errors).length
  }

  if (!source.value) {
    errors.key = '当前平台暂无可用的历史错误来源'
    return false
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
  reportPane.value?.scrollTo({top:0})
  conversation.value?.scrollTo({ top: 0, behavior: 'auto' })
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
  const originalInput = text.value
  let submittedText = mode.value === 'text' ? text.value : null
  if (submittedText && supplementMode.value && result.value) {
    try { submittedText=supplement(result.value.text, submittedText) }
    catch(error) { errors.text=(error as Error).message; return }
  }
  pendingText.value = submittedText || source.value
  loading.value = true
  errorMsg.value = ''
  if (submittedText !== null) text.value = ''
  void scrollToResult()
  try {
    const options = {
      platform: platform.platform,
      auto_fallback: policy.value === 'auto',
      escalate: policy.value === 'deep',
    }
    let response: DiagnosisResult
    if (submittedText !== null) {
      response = await diagnose({
        text: submittedText.trim(),
        ...options,
        ldate: selectedAlarm.value?.text === submittedText
          ? selectedAlarm.value.businessDate
          : extractBusinessDate(submittedText),
      })
    } else {
      response = await diagnose({
        record: { source: source.value, date: date.value, key: buildKey() ?? {} },
        ...options,
      })
    }
    if (requestGeneration !== generation || thread.id !== sessions.current.id) return
    selectedAlarm.value = undefined
    if (policy.value === 'deep') policy.value = 'auto'
    reportRevision.value = requestGeneration
    flow.value = undefined
    flowError.value = ''
    flowRunning.value = ''
    turns.push({ input: submittedText ?? response.text, result: response, revision: requestGeneration, replies: [] })
    active.value = thread.active = turns.length - 1
    sessions.save(thread)
    result.value = response
    supplementMode.value=false
    if (platform.isIquant && (response.rule_res?.call_analysis || response.rule_res?.core_investigation)) void loadWorkflow()
    await scrollToResult()
  } catch (error) {
    if (requestGeneration !== generation || thread.id !== sessions.current.id) return
    if (submittedText !== null && !text.value) text.value = originalInput
    if (error instanceof ApiError) {
      errorMsg.value = error.status === 409
        ? '当前部署未启用模型，切换到自动诊断或仅用规则后重试。'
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
    if (result.value === diagnosis) {
      flow.value = response
      current.value.flow = response
      if (stepId) {
        const step=response.steps.find(s=>s.id===stepId)
        if (step) current.value.replies.push({question:step.title,part:'steps',reply:'报告 v'+response.revision+' · '+step.detail+' '+(step.interpretation ?? '')})
      }
      sessions.save(thread)
    }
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
  if (!event.repeat) answerOrRun()
}

function fillLog(value: string, businessDate?: string) {
  text.value = value
  selectedAlarm.value = businessDate ? { text: value, businessDate } : undefined
  delete errors.text
}

function reviewSnapshot(id: number, snapshot: DiagnosisResult) {
  sessions.openRecord(id, snapshot.text, snapshot.ldate, snapshot)
}
</script>

<template>
  <div class="page-shell report-workspace" :class="{ landing }">
    <header v-if="!landing" class="report-toolbar">
      <h1 id="workspace-title">诊断会话 <small v-if="thread.originId && active === 0">历史快照 #{{ thread.originId }}</small></h1>
      <div v-if="result" class="report-actions">
        <a-button type="text" size="small" @click="showReport = true">预览文本</a-button>
        <a-button type="text" size="small" @click="copyReport"><CopyOutlined /> 复制报告</a-button>
      </div>
    </header>
    <div v-if="landing" class="intro">
      <h1>遇到了什么报错？</h1>
    </div>
    <section v-else class="report-panel" aria-labelledby="workspace-title">
      <div ref="conversation" class="report-scroll" tabindex="0" aria-label="诊断对话">
        <div v-if="turns.length>1" class="history">
          <button v-for="(t,i) in turns" :key="t.revision" :disabled="busy" :class="{ selected:i===active }" @click="selectTurn(i)">
            {{ i+1 }} · {{ t.result.rule_res?.type?.title || '诊断记录' }}
          </button>
        </div>
        <a-alert v-if="errorMsg" class="report-notice" type="error" show-icon :message="errorMsg" />
        <template v-if="loading">
          <pre class="bubble">{{ pendingText }}</pre>
          <div class="executing" role="status">正在识别异常并匹配排查规则…</div>
        </template>
        <template v-else-if="result && current">
          <details class="prompt" :open="current.input.length<280">
            <summary>提交内容 · {{ current.input.length }} 字符</summary>
            <pre><MarkedText :text="current.input" /></pre>
          </details>
          <div class="assistant">诊断助手</div>
          <div v-if="flowRunning" class="executing" role="status">{{ flowRunning==='inspect' ? '正在关联现场日志与业务键' : '正在执行 · '+flow?.steps.find(s=>s.id===flowRunning)?.title }}</div>
          <details v-if="flow" class="progress-list">
            <summary>{{ flow.steps.filter(s=>s.state==='completed').length }} / {{ flow.steps.length }} 项已取得结果 · 报告 v{{ flow.revision }}</summary>
            <button v-for="s in flow.steps" :key="s.id" @click="locate('steps')">{{ s.title }} · {{ workflowStepStatus(s) }}</button>
          </details>
          <div ref="reportPane">
            <DiagnosisReportView :key="reportRevision" :show-input="false" :result="result" :flow="flow"
              :flow-running="flowRunning" :flow-error="flowError" @inspect="loadWorkflow()" @query="loadWorkflow" />
          </div>
          <div v-for="(pair,i) in current.replies" :key="i" class="reply">
            <p class="bubble">{{ pair.question }}</p>
            <p>{{ pair.reply }}</p>
            <button class="link" @click="locate(pair.part)">查看报告依据 ↗</button>
          </div>
          <div class="suggestions">
            <button v-for="q in questions" :key="q" :disabled="busy" @click="ask(q)">{{ q }}</button>
            <button v-if="analysis && mode==='text'" :disabled="busy" @click="supplementMode=!supplementMode">{{ supplementMode?'取消补充':'＋ 补充日志' }}</button>
          </div>
        </template>
        <p v-else-if="mode==='record'" class="report-empty">选择错误来源、业务日期并填写记录主键。</p>
      </div>
    </section>
    <a-form class="composer surface-card" layout="vertical" @submit.prevent="answerOrRun">
      <div v-if="supplementMode" class="supplement">补充同次日志将生成新版诊断，原报告保留。 <button type="button" class="link" @click="supplementMode=false">取消</button></div>
      <div v-if="mode === 'text'" class="composer-input">
        <a-textarea
          v-model:value="text"
          :auto-size="{ minRows: 2, maxRows: 7 }"
          :bordered="false"
          aria-label="报错文本"
          writingsuggestions="false"
          spellcheck="false"
          autocorrect="off"
          autocapitalize="off"
          autocomplete="off"
          :aria-invalid="!!errors.text"
          :placeholder="guide"
          @keydown.enter="handleLogEnter"
          @input="delete errors.text"
        />
        <p v-if="errors.text" class="input-error" role="alert">{{ errors.text }}</p>
      </div>
      <div v-else class="record-fields">
        <a-empty v-if="!recordSources.length" description="当前平台暂未接入历史错误表取数，请切换为粘贴报错。" />
        <template v-else>
        <a-form-item label="错误来源" required>
          <a-select v-model:value="source" :options="recordSources.map((item) => ({ value: item.id, label: `${item.label}（${item.id}）` }))" />
          <p class="field-hint">当前平台支持单条取数的历史错误来源。</p>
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
        </template>
      </div>

      <div class="composer-toolbar">
        <div class="composer-options">
          <a-select v-model:value="policy" size="small" class="source-control" popup-class-name="diagnosis-policy-menu" :options="policies"
            :disabled="busy" aria-label="诊断方式" title="自动诊断优先使用规则，证据不足且部署允许时使用模型" />
          <a-button
            type="text"
            size="small"
            v-if="recordSources.length"
            :disabled="busy"
            @click="mode = mode === 'text' ? 'record' : 'text'"
          >{{ mode === 'text' ? '从来源取数' : '粘贴报错' }}</a-button>
        </div>

        <a-button
          class="send-diagnosis"
          type="primary"
          shape="circle"
          html-type="submit"
          aria-label="发送"
          title="发送"
          :loading="busy"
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

    <DiagnosisHome v-if="landing" :has-input="!!text.trim()" @fill="fillLog" @review="reviewSnapshot" />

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
.report-workspace.page-shell { grid-template-rows: auto minmax(0, 1fr) auto; max-width: 880px; min-width: 0; }
.report-workspace.landing {
  grid-template-rows: auto auto auto;
  align-content: safe center;
  max-width: 780px;
  gap: 14px;
  height: auto;
  min-height: calc(100dvh - var(--context-bar-height) - 56px);
}
.intro h1 { text-align: center; margin: 0 0 8px; font-size: clamp(21px, 2vw, 26px); font-weight: 600; }
.report-toolbar h1 small,.prompt summary { font-size: 12px; color: var(--text-secondary); font-weight: 400; }
.report-workspace .report-toolbar { padding: 0; flex-wrap: wrap; border: none; }
.report-workspace .composer{border-radius:18px;box-shadow:0 4px 18px rgba(0,0,0,.25);max-height:46dvh;overflow:auto}
.landing .composer{box-shadow:0 12px 42px rgba(0,0,0,.3);padding:15px 16px}
.assistant{color:var(--text-secondary);font-size:12px;margin:24px 0 8px}
.reply p{line-height:1.75;white-space:pre-wrap;overflow-wrap:anywhere}
.bubble,.prompt{margin:16px 0 12px auto;max-width:90%;width:fit-content;border-radius:14px 14px 3px 14px;background:var(--surface-selected);padding:11px 15px;overflow-wrap:anywhere;white-space:pre-wrap}
.prompt pre,.bubble{font-size:13px;line-height:1.65;max-height:180px;overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere}
.prompt pre{margin:6px 0}
summary,.link,.progress-list button,.history button,.suggestions button{cursor:pointer}
.suggestions,.history{display:flex;gap:6px;flex-wrap:wrap;margin:12px 0}
.suggestions button,.history button,.link,.progress-list button{border:0;color:var(--blue-text);background:transparent;font-size:13px;text-align:left;padding:5px 8px;border-radius:6px}
.suggestions button,.history button{border:1px solid var(--border);border-radius:16px;padding:6px 12px}
button.selected,.suggestions button:hover,.history button:hover,.link:hover{background:var(--surface-2)}
button:disabled{opacity:.55;cursor:default}
.executing,.progress-list,.supplement{font-size:13px;margin:10px 0;color:var(--text-secondary)}
.progress-list button{display:block}
.executing:before{content:'';display:inline-block;width:9px;height:9px;border-radius:50%;background:var(--brand);margin-right:9px}
@media(prefers-reduced-motion:no-preference){
  .executing:before{animation:pulse 1s infinite alternate}
  .reply,.report-panel{animation:arrive .22s ease-out}
  .composer{animation:arrive .25s ease-out}
}
@keyframes arrive{from{opacity:.35;transform:translateY(8px)}}
@keyframes pulse{to{opacity:.4;box-shadow:0 0 0 4px #3477fa33}}
@media (max-width: 992px) {
  .report-workspace.landing { min-height: calc(100dvh - var(--context-bar-height) - 96px); }
}
@media (max-width: 640px) {
  .report-workspace.landing { min-height: calc(100dvh - var(--context-bar-height) - 88px); }
  .report-workspace .composer { max-height: 42dvh; }
}

.report-workspace {
  display: grid;
  grid-template-rows: minmax(0, 1fr) auto;
  gap: 12px;
  max-width: 1120px;
  /* 诊断会话页扣除内容区上下 28px 内边距与顶部固定路径条。 */
  height: calc(100dvh - 56px - var(--context-bar-height));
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
  border-color: var(--border-strong);
}

.composer :deep(.ant-input:not(.ant-input-status-error):is(:hover, :focus)) {
  border-color: var(--border-strong);
  box-shadow: none;
  outline: none;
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
.source-control:is(:hover, :focus-within, .ant-select-focused, .ant-select-open) :deep(.ant-select-selector) {
  border-color: var(--border-strong) !important;
  box-shadow: none !important;
}
.source-control :deep(input:focus-visible) { outline: none; }
:global(.diagnosis-policy-menu .ant-select-item-option-active:not(.ant-select-item-option-disabled)) {
  background: var(--surface-hover);
}
:global(.diagnosis-policy-menu .ant-select-item-option-selected:not(.ant-select-item-option-disabled)) {
  color: var(--text-primary);
  background: var(--surface-selected);
}
:global(.diagnosis-policy-menu .ant-select-item-option-state) { color: var(--text-secondary); }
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
  /* 移动端顶栏 56px + 内容区上下 20px 内边距 + 顶部固定路径条。 */
  .report-workspace { height: calc(100dvh - 96px - var(--context-bar-height)); }
}

@media (max-width: 640px) {
  /* 移动端顶栏 56px + 内容区上下 16px 内边距 + 顶部固定路径条。 */
  .report-workspace { height: calc(100dvh - 88px - var(--context-bar-height)); }
  .report-toolbar,
  .report-scroll { padding-inline: 14px; }
}

@media (max-height: 540px) {
  .report-workspace.page-shell:not(.landing) {
    height: auto;
    grid-template-rows: auto minmax(200px, auto) auto;
  }

  .report-scroll {
    overflow: visible;
  }
}
</style>
