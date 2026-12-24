<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { CopyOutlined } from '@ant-design/icons-vue'
import { message } from 'ant-design-vue'

import { diagnose, runInvestigationWorkflow } from '@/api/diagnose'
import { useExperience, findCase } from '@/stores/experience'
import { ApiError, http } from '@/api/client'
import { useConversations } from '@/stores/conversations'
import InspectionNotice from './InspectionNotice.vue'
import DiagnosisHome from './DiagnosisHome.vue'
import DiagnosisReportView from './DiagnosisReportView.vue'
import { diagnoseSourcesForPlatform } from '@/constants/sources'
import { SOURCE_KEYS } from '@/constants/sourceKeys'
import { usePlatformStore } from '@/stores/platform'
import type { DiagnosisResult, InvestigationWorkflowResult } from '@/types/contract'
import { writeClipboard } from '@/utils/clipboard'
import { extractBusinessDate } from '@/utils/diagnosis'
import { diagnosisReport } from './diagnosisReport'
import type { ReportPart } from '@/types/conversation'
import { followUp, supplement } from './conversation'
import MarkedText from './MarkedText.vue'

const router = useRouter()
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
const supplementMode = ref(false)
if (thread.draft) {
  const saved = thread.draft
  policy.value = saved.policy ?? 'auto'
  supplementMode.value = !!saved.supplement
  if (saved.record && recordSources.value.some(item => item.id === saved.record?.source)) {
    mode.value = 'record'
    source.value = saved.record.source
    date.value = saved.record.date
    keyMode.value = saved.record.keyMode
    keyText.value = saved.record.keyText
    Object.assign(keyValues, saved.record.fields)
  }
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
  ? current.value?.inspection ? [result.value.report,current.value.inspection.outcome].filter(Boolean).join('\n')
    : diagnosisReport(result.value, flow.value)
  : '')
const logNames:Record<string,string> = {
  board_missing:'模拟生成与发布统计',volume:'模拟成交编号去重统计',clearing:'模拟清算阶段耗时统计',
}
const library = useExperience()
const candidate = computed(()=>current.value?.inspection?.candidate)
const caseNow = ref(Date.now())
let caseTimer:ReturnType<typeof setInterval>
onMounted(()=>{ caseTimer=setInterval(()=>{caseNow.value=Date.now()},30000) })
onBeforeUnmount(()=>clearInterval(caseTimer))
const storedCase = computed(()=>library.libraries[platform.platform].experience.find(item=>item.id===candidate.value?.id))
const related = computed(()=>{
  const step = current.value?.inspection
  if (step?.source!=='mock' || step.workflow?.stage!=='matched' || !candidate.value?.caseKey) return
  return findCase(library.libraries[platform.platform].experience,candidate.value.caseKey,caseNow.value)
})
function saveCandidate() {
  if (!candidate.value || storedCase.value || thread!==sessions.current ||
    !candidate.value.expiresAt || !(Date.parse(candidate.value.expiresAt)>Date.now())) return
  try {
    library.update(platform.platform,'experience',candidate.value)
    message.success('已保存到当前标签页的排障经验')
  } catch { message.error('浏览器存储不可用，经验未保存') }
}
const rating = computed(()=>current.value?.inspection?.feedback)
const sendingRating = ref(false)
async function rateReport() {
  const row=rating.value
  if (!row || sendingRating.value || thread!==sessions.current) return
  sendingRating.value=true
  try {
    const {data}=await http.post('/v1/inspections/feedback',{platform:platform.platform,report_id:row.id,
      revision:row.revision,verdict:row.verdict,adopted:row.adopted,effect:row.adopted==='yes'?row.effect:'unknown'})
    if (data.revision!==row.revision+1) throw new Error()
    row.revision=data.revision
    row.effect=data.effect
    message.success('评价已记录，未改变故障处置状态')
  } catch { message.warning('评价未确认，请核对报告版本和有效期') }
  finally { sendingRating.value=false }
}
const reviewing = ref(false)
async function requestRetry() {
  const step=current.value?.inspection
  if (!step?.workflow?.can_retry || busy.value || thread!==sessions.current) return
  reviewing.value=true
  try {
    const {data}=await http.post('/v1/inspections/action',{platform:platform.platform,event_id:step.event,
      context_id:step.contextId,action:'retry'})
    step.token=data.token
    step.workflow=data.workflow
    step.outcome='已重新申请，等待确认。'
    sessions.save(thread)
  } catch { message.warning('无法重新申请，请刷新巡检') }
  finally { reviewing.value=false }
}
async function decideInspection(decision:'confirm'|'reject') {
  const step = current.value?.inspection
  if (!step?.token || reviewing.value || thread !== sessions.current) return
  reviewing.value = true
  try {
    const {data} = await http.post('/v1/inspections/review',
      {platform:platform.platform,token:step.token,decision,include_log:decision==='confirm'},{timeout:5000})
    if (decision==='reject' && data.status==='rejected') {
      step.outcome='已拒绝，未读取快照或模拟日志。'
      step.workflow=undefined
    }
    else if (decision==='confirm' && data.status==='verified' && data.source==='mock' && data.metric===step.metric) {
      step.workflow=data.workflow
      if (data.report_id) step.feedback={id:data.report_id,revision:0,verdict:'unknown',adopted:'unknown',effect:'unknown'}
      const evidence = data.evidence
      const labels = {matched:'数据吻合', conflict:'数据冲突', missing:'证据缺失', invalid:'证据无效'}
      const label = labels[evidence?.status as keyof typeof labels]
      const log = label && evidence?.source==='mock_log' && evidence.summary && evidence.next_step
        ? '模拟日志 · '+label+'\n'+evidence.summary+'\n下一步 · '+evidence.next_step
        : '未取得模拟日志证据，原因待核实。'
      if (evidence?.status==='matched' && evidence.source==='mock_log' && data.experience?.caseKey) {
        step.candidate={...data.experience,id:'mock-inspection-'+data.experience.caseKey,disabled:false,revision:0,reason:'手动保存模拟取证方法'}
      }
      step.outcome='模拟快照复核一致 · '+data.metric+' '+data.value+' > '+data.limit+' · '+data.checked_at+'\n'+log
    } else throw new Error()
  } catch {
    step.workflow=undefined
    step.outcome='复核请求失败、超时或已失效，结果未知。请刷新巡检。'
  } finally {
    delete step.token
    reviewing.value=false
    sessions.save(thread)
  }
}
const errors = reactive<Record<string, string>>({})
let generation = turns[turns.length - 1]?.revision ?? 0
onBeforeUnmount(() => {
  generation += 1
  if (text.value || mode.value === 'record' || policy.value !== 'auto' || supplementMode.value) {
    thread.draft = {
      text:text.value, policy:policy.value, supplement:supplementMode.value,
      businessDate:selectedAlarm.value?.text === text.value ? selectedAlarm.value.businessDate : undefined,
      record:mode.value === 'record' ? {
        source:source.value, date:date.value, keyMode:keyMode.value, keyText:keyText.value, fields:{ ...keyValues },
      } : undefined,
    }
  }
  result.value = null
})
const pendingText = ref('')
const reportPane = ref<HTMLElement>()
const conversation = ref<HTMLElement>()
onMounted(() => {
  const state = history.state ?? {}
  const scroll = state.chatThread === thread.id ? state.chatScroll ?? 0 : 0
  history.replaceState({ ...state, chatThread:thread.id, chatPlatform:platform.platform, chatScroll:scroll }, '')
  if (scroll) void nextTick(() => conversation.value?.scrollTo({ top:scroll }))
})
const asking = ref(false)
const busy = computed(() => loading.value || !!flowRunning.value || asking.value || reviewing.value)
// 确认只绑定当前报告的一步。切换报告、重新取证或发送新内容都会使旧卡失效。
const pending = ref<{ stepId:string; runId:string; revision:number }>()
const requested = computed(() => {
  const request = pending.value
  const plan = flow.value
  if (!request || !plan || current.value?.stopped || plan.run_id !== request.runId || plan.revision !== request.revision) return
  return plan.steps.find(step => step.id === request.stepId && step.can_query)
})
const target = computed(() => {
  const scope = requested.value?.snapshot?.target
  return [platform.current.name, scope?.environment || '环境未提供', scope?.database, scope?.table, requested.value?.source]
    .filter(Boolean).join(' · ')
})
function requestQuery(stepId:string) {
  if (!flow.value || busy.value || requested.value || current.value?.stopped) return
  pending.value = { stepId, runId:flow.value.run_id, revision:flow.value.revision }
}
function resolveQuery(choice:'allow'|'reject'|'stop') {
  const step = requested.value
  if (!step || busy.value || thread !== sessions.current || !current.value) return
  pending.value = undefined
  void loadWorkflow(step.id,choice==='allow'?'query':choice)
}
function viewRule(id:string) {
  history.replaceState({ ...history.state, chatScroll:conversation.value?.scrollTop, chatThread:thread.id }, '')
  void router.push({ name:'knowledge', query:{ rule:id },
    state:{ originLabel:'诊断会话', originPlatform:platform.platform, originThread:thread.id } })
}
watch([active, mode, supplementMode], () => { pending.value = undefined }, { flush:'sync' })
const analysis = computed(() => flow.value?.analysis ?? result.value?.rule_res?.analysis)
const questions = computed(() => ['为什么报错？','参数从哪里来？','影响范围',...(flow.value?.kind==='bis' ? ['关联订单与组合'] : []),'如何恢复？'])
const guide = computed(() => current.value?.inspection ? '追问依据、影响或恢复条件。诊断其他日志请新建会话。'
  : supplementMode.value ? '粘贴同一次请求的 INFO 日志，重新关联证据…'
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
    el.animate([{backgroundColor:'#353535'},{backgroundColor:'transparent'}],{duration:1000})
}
async function ask(question:string) {
  if (busy.value || !result.value || !current.value) return
  pending.value = undefined
  const turn = current.value
  if (turn.inspection) {
    const step = turn.inspection
    if (!step.contextId || question.length > 300) {
      message.warning(!step.contextId ? '旧报告缺少上下文，请重新打开巡检。' : '巡检追问限 300 字。')
      return
    }
    asking.value = true
    try {
      const {data} = await http.post('/v1/inspections/ask',
        {platform:platform.platform, context_id:step.contextId, question},{timeout:5000})
      if (thread !== sessions.current || turn !== current.value) return
      if (data.metric!==step.metric || data.source!==step.source || typeof data.reply!=='string') throw new Error()
      step.workflow=data.workflow
      if (data.stage!=='pending') delete step.token
      turn.replies.push({question,part:'steps',reply:data.reply})
      if (turn.replies.length>20) turn.replies.shift()
    } catch (err) {
      if (thread !== sessions.current) return
      if (err instanceof ApiError && err.status===409) delete step.token
      message.warning(err instanceof ApiError && err.status===409 ? '上下文已失效，请刷新巡检。' : '巡检追问暂不可用。')
    } finally { asking.value=false }
  } else turn.replies.push({question,...followUp(question,result.value,flow.value)})
  sessions.save(thread)
  await nextTick()
  conversation.value?.scrollTo({top:conversation.value.scrollHeight})
}
function answerOrRun() {
  pending.value = undefined
  const question=text.value.trim()
  if (busy.value) return
  if (current.value?.inspection) {
    if (!question || question.length>300) return message.warning('请输入 1 至 300 字的巡检问题。')
    if (current.value.inspection.contextId) text.value=''
    void ask(question)
    return
  }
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

const nodeLabels:Record<string,string> = {
  plan:'生成计划',approval:'接收决定',recheck:'复核范围',execute:'单步取证',verify:'核对结果',
}
async function loadWorkflow(stepId?: string, action:'query'|'reject'|'stop'='query') {
  pending.value = undefined
  const diagnosis = result.value
  if (current.value?.stopped || !diagnosis || flowRunning.value || (stepId && !flow.value)) return
  flowRunning.value = action==='query' ? stepId || 'inspect' : 'decision'
  flowError.value = ''
  try {
    const selection = stepId && flow.value ? { runId: flow.value.run_id, stepId, revision:flow.value.revision, action } : undefined
    const response = await runInvestigationWorkflow(diagnosis.text, selection)
    if (result.value === diagnosis && thread === sessions.current) {
      flow.value = response
      current.value.flow = response
      if (stepId) {
        const step=response.steps.find(s=>s.id===stepId)
        if (action==='stop') current.value.stopped=true
        const detail = action==='stop' ? '已停止本轮排查，未执行本次读取。'
          : action==='reject' ? '已拒绝本次读取，后续步骤仍需单独确认。'
          : [step?.detail,step?.interpretation].filter(Boolean).join(' ')
        if (step) current.value.replies.push({question:step.title,part:'steps',reply:'报告 v'+response.revision+' · '+detail})
      }
      sessions.save(thread)
    }
  } catch (error) {
    if (result.value !== diagnosis || thread !== sessions.current) return
    if (stepId) {
      current.value.replies.push({ question:flow.value?.steps.find(step => step.id === stepId)?.title || '只读查询',
        part:'steps', reply:action==='query'?'本次结果未知，请重新关联证据后核对。':'未能确认审批状态，本次没有发起查询。请重新关联证据。' })
      sessions.save(thread)
    }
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

const composerInput = ref<{ focus: () => void }>()
function fillLog(value: string, businessDate?: string) {
  text.value = value
  selectedAlarm.value = businessDate ? { text: value, businessDate } : undefined
  delete errors.text
  void nextTick(() => composerInput.value?.focus())
}

async function reviewSnapshot(id: number, snapshot: DiagnosisResult) {
  if (text.value.trim() || thread.id !== sessions.current.id) return
  // 首页和历史快照共用聊天页面，但需要两个独立的返回位置。
  const failed = await router.push({ name:'diagnose', force:true,
    state:{ originLabel:'诊断首页', originPlatform:platform.platform } })
  if (failed || thread.id !== sessions.current.id) return
  sessions.openRecord(id, snapshot.text, snapshot.ldate, snapshot)
  history.replaceState({ ...history.state, originThread:sessions.current.id }, '')
}
</script>

<template>
  <div class="page-shell report-workspace" :class="{ landing }">
    <header v-if="!landing" class="report-toolbar">
      <h1 id="workspace-title">{{ result?.rule_res?.type?.title || '诊断会话' }} <small v-if="thread.originId && active === 0">历史快照 #{{ thread.originId }}</small></h1>
      <div v-if="result" class="report-actions">
        <a-button type="text" size="small" @click="showReport = true">预览文本</a-button>
        <a-button type="text" size="small" @click="copyReport"><CopyOutlined /> 复制报告</a-button>
      </div>
    </header>
    <div v-if="landing" class="intro">
      <h1>遇到了什么报错？</h1>
      <InspectionNotice />
    </div>
    <section v-else class="report-panel" aria-labelledby="workspace-title">
      <div ref="conversation" class="report-scroll" tabindex="0" aria-label="诊断对话">
        <div v-if="turns.length > 3" class="history">
          <a-select :value="active" size="small" aria-label="切换诊断记录" :disabled="busy"
            :options="turns.map((t,i) => ({ value:i, label:(i+1) + ' / ' + turns.length + ' · ' + (t.result.rule_res?.type?.title || '诊断记录') }))"
            @change="selectTurn" />
        </div>
        <div v-else-if="turns.length > 1" class="history">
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
          <div class="prompt"><pre><MarkedText :text="current.input" /></pre></div>
          <div class="assistant">诊断助手 <span v-if="flow">已取得 {{ flow.steps.filter(s=>s.state==='completed').length }} / {{ flow.steps.length }} 项结果 · v{{ flow.revision }}</span></div>
          <p v-if="flow?.nodes?.length" aria-label="技术排障进度">
            {{ flow.nodes.map(node=>nodeLabels[node] || node).join(' → ') }}
            · {{ flow.decision==='stop'?'已停止':flow.decision==='reject'?'本步已拒绝':flow.awaiting_approval?'下一次读取需确认':'当前计划已结束' }}
          </p>
          <div v-if="flowRunning" class="executing" role="status">{{ flowRunning==='decision' ? '正在提交审批决定…' : flowRunning==='inspect' ? '正在关联现场日志与业务键' : '正在执行 · '+flow?.steps.find(s=>s.id===flowRunning)?.title }}</div>
          <div v-if="current.inspection" class="approval surface-card">
            <p v-if="current.inspection.workflow" aria-label="排障进度">{{ current.inspection.workflow.steps.join(' → ') }}</p>
            <a-button v-if="current.inspection.workflow?.can_retry" :disabled="busy" @click="requestRetry">重新申请一次复核</a-button>
            <pre class="report-preview">{{ reportText }}</pre>
            <details v-if="rating" :key="rating.id" class="rating">
              <summary>评价模拟报告{{ rating.revision?' · 已提交 v'+rating.revision:'' }}</summary>
              <p>仅评价本次报告。效果未知时请保留未知，提交不会关闭故障。</p>
              <fieldset :disabled="sendingRating">
                <label>判断 <select v-model="rating.verdict" aria-label="报告判断">
                  <option value="unknown">未知</option><option value="correct">正确</option>
                  <option value="partial">部分正确</option><option value="wrong">错误</option>
                </select></label>
                <label>建议采用 <select v-model="rating.adopted" aria-label="建议采用" @change="rating.effect='unknown'">
                  <option value="unknown">未知</option><option value="yes">已采用</option><option value="no">未采用</option>
                </select></label>
                <label>采用效果 <select v-model="rating.effect" aria-label="采用效果" :disabled="rating.adopted!=='yes'">
                  <option value="unknown">未知</option><option value="yes">有效</option><option value="no">无效</option>
                </select></label>
                <a-button size="small" :loading="sendingRating" @click="rateReport">{{ rating.revision?'提交纠正':'提交评价' }}</a-button>
              </fieldset>
            </details>
            <template v-if="related && !related.disabled">
              <p>本地模拟经验 · {{ related.title }} · v{{ related.revision }}</p>
              <p>{{ related.method }} {{ related.limit }}</p>
              <button class="link" @click="router.push({name:'knowledge',query:{tab:'experience',rule:related.id}})">查看经验来源</button>
            </template>
            <details v-else-if="candidate && !storedCase && candidate.expiresAt && Date.parse(candidate.expiresAt)>caseNow">
              <summary>查看可保存的模拟排障经验</summary>
              <p>{{ candidate.method }} {{ candidate.limit }}</p>
              <p>{{ candidate.source }}</p>
              <a-button size="small" @click="saveCandidate">保存到本标签页</a-button>
            </details>
            <template v-if="current.inspection.token">
              <p>仅核对此平台的模拟快照与同一采集时点的{{ logNames[current.inspection.metric] }}。不读取原始日志。首次发现后 5 分钟内有效。</p>
              <a-button :disabled="busy" @click="decideInspection('confirm')">{{ reviewing ? '正在核对模拟日志…' : '确认复核一次' }}</a-button>
              <a-button :disabled="busy" @click="decideInspection('reject')">拒绝</a-button>
            </template>
          </div>
          <div v-else ref="reportPane">
            <DiagnosisReportView :key="reportRevision" inline :show-input="false" :result="result" :flow="flow"
              :flow-running="flowRunning" :flow-error="flowError" :locked="!!requested || !!current.stopped" :pending-id="requested?.id" @inspect="loadWorkflow()" @query="requestQuery" />
          </div>
          <button v-if="result.rule_res?.type?.id" class="link" @click="viewRule(result.rule_res.type.id)">
            查看规则依据 · {{ result.rule_res.type.title || result.rule_res.type.id }}
          </button>
          <div v-for="(pair,i) in current.replies" :key="i" class="reply">
            <p class="bubble">{{ pair.question }}</p>
            <p>{{ pair.reply }}</p>
            <button v-if="!current.inspection" class="link" @click="locate(pair.part)">查看报告依据</button>
          </div>
          <div v-if="current.inspection" class="suggestions">
            <button v-for="q in ['为什么告警？','影响范围','规则依据','下一步查什么？','如何判断恢复？']" :key="q"
              class="link" :disabled="busy" @click="ask(q)">{{ q }}</button>
          </div>
          <div v-else class="suggestions">
            <button v-for="q in questions.slice(0, 2)" :key="q" :disabled="busy" @click="ask(q)">{{ q }}</button>
            <a-dropdown :trigger="['click']" :disabled="busy" placement="topLeft">
              <button type="button" :disabled="busy">更多追问</button>
              <template #overlay>
                <a-menu>
                  <a-menu-item v-for="q in questions.slice(2)" :key="q" @click="ask(q)">{{ q }}</a-menu-item>
                </a-menu>
              </template>
            </a-dropdown>
            <button v-if="analysis && mode==='text'" :disabled="busy" @click="supplementMode=!supplementMode">{{ supplementMode?'取消补充':'＋ 补充日志' }}</button>
          </div>
        </template>
        <p v-else-if="mode==='record'" class="report-empty">选择错误来源、业务日期并填写记录主键。</p>
      </div>
    </section>
    <div class="input-area">
    <section v-if="requested" class="approval surface-card" aria-label="确认只读查询">
      <strong>{{ requested.title }} · 等待确认，尚未执行</strong>
      <p>{{ target }} · 仅限本步骤</p>
      <p v-if="requested.inputs?.length">{{ requested.inputs.map(field => field.label + ' ' + field.value).join(' · ') }}</p>
      <div class="decision">
        <span>{{ requested.purpose || '补充排查证据' }}</span>
        <a-button size="small" @click="resolveQuery('stop')">停止排查</a-button>
        <a-button danger size="small" @click="resolveQuery('reject')">拒绝本次</a-button>
        <a-button class="allow" size="small" @click="resolveQuery('allow')">允许本次读取</a-button>
      </div>
    </section>
    <a-form class="composer surface-card" layout="vertical" @submit.prevent="answerOrRun">
      <div v-if="supplementMode" class="supplement">补充同次日志将生成新版诊断，原报告保留。 <button type="button" class="link" @click="supplementMode=false">取消</button></div>
      <div v-if="mode === 'text'" class="composer-input">
        <a-textarea
          ref="composerInput"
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
        <div v-if="!current?.inspection" class="composer-options">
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
          class="send-diagnosis send-button"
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
    </div>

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
.report-workspace.page-shell { grid-template-rows: auto minmax(0, 1fr) auto; max-width: 820px; min-width: 0; }
.report-workspace.landing {
  grid-template-rows: auto auto auto;
  align-content: safe center;
  max-width: 780px;
  gap: 14px;
  height: auto;
  min-height: calc(100dvh - var(--context-bar-height) - 56px);
}
.intro { min-width:0 }
.intro h1 { text-align: center; margin: 0 0 8px; font-size: 21px; font-weight: 600; }
.report-toolbar h1 small { font-size: 12px; color: var(--text-secondary); font-weight: 400; }
.report-workspace .report-toolbar { padding: 0; flex-wrap: wrap; border: none; }
.report-workspace .composer{border-radius:10px;box-shadow:0 4px 18px rgba(0,0,0,.25);max-height:46dvh;overflow:auto}
.landing .composer{box-shadow:0 12px 42px rgba(0,0,0,.3);padding:15px 16px}
.assistant{display:flex;align-items:center;gap:10px;color:var(--text-primary);font-size:14px;font-weight:550;margin:20px 0 10px}
.assistant span { color:var(--text-muted);font-weight:400;font-size:12px; }
.reply p{line-height:1.75;white-space:pre-wrap;overflow-wrap:anywhere}
.bubble,.prompt{margin:16px 0 12px auto;max-width:90%;width:fit-content;border-radius:14px 14px 3px 14px;background:var(--surface-selected);padding:11px 15px;overflow-wrap:anywhere;white-space:pre-wrap}
.prompt pre,.bubble{font-size:13px;line-height:1.65;max-height:180px;overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere}
.prompt pre{margin:6px 0}
.link,.history button,.suggestions button{cursor:pointer}
.suggestions,.history{display:flex;gap:6px;flex-wrap:wrap;margin:12px 0}
.suggestions button,.history button,.link{border:0;color:var(--blue-text);background:transparent;font-size:13px;text-align:left;padding:5px 8px;border-radius:6px}
.history .ant-select { width:min(100%, 300px); }
.history button { max-width:100%; white-space:nowrap; text-overflow:ellipsis; overflow:hidden; }
.suggestions button,.history button{border:1px solid var(--border);border-radius:16px;padding:6px 12px}
button.selected,.suggestions button:hover,.history button:hover,.link:hover{background:var(--surface-2)}
button:disabled{opacity:.55;cursor:default}
.executing,.supplement{font-size:13px;margin:10px 0;color:var(--text-secondary)}
.input-area { min-width:0; }
.rating summary { cursor:pointer }
.rating fieldset { display:flex; gap:12px; flex-wrap:wrap; border:0; padding:6px 0 }
.rating select { background:#252525; color:#eee; padding:3px }
.approval { border:1px solid #395986; background:var(--surface); padding:14px 16px; margin-bottom:10px; font-size:13px; overflow-wrap:anywhere; max-height:28dvh; overflow:auto; }
.approval p { color:var(--text-secondary); margin:4px 0; }
.decision { display:flex; align-items:center; flex-wrap:wrap; gap:6px; margin-top:8px; }
.decision span { flex:1 1 160px; }
.approval .allow { color:#102a22; background:#86d2b3; border-color:transparent; }
.approval .allow:hover { background:#a5e2c9; }
.send-diagnosis.ant-btn-primary:enabled { color:white; background:#3268a8; border-color:transparent; }
.send-diagnosis.ant-btn-primary:enabled:hover { background:#4179b8; }
.executing:before{content:'';display:inline-block;width:9px;height:9px;border-radius:50%;background:var(--brand);margin-right:9px}
@media(prefers-reduced-motion:no-preference){
  .executing:before{animation:pulse 1s infinite alternate}
  .reply,.report-panel{animation:arrive .22s ease-out}
  .composer{animation:arrive .25s ease-out}
}
@keyframes arrive{from{opacity:.35;transform:translateY(8px)}}
@keyframes pulse{to{opacity:.4;box-shadow:0 0 0 4px #ffffff22}}
@media (max-width: 1023px) {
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
  padding: 8px 11px 9px;
  border-radius: 10px;
}

.composer:focus-within {
  border-color: var(--brand-border);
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
  width: 30px;
  height: 30px;
  flex: none;
  padding: 0;
  place-items: center;
  line-height: 1;
  border-radius: 8px;
}

.send-diagnosis:not(:disabled) {
  background: var(--accent) !important;
  border-color: var(--accent) !important;
  color: #111111 !important;
}

.send-diagnosis:not(:disabled):hover {
  background: var(--brand-hover) !important;
}

.send-arrow {
  display: block;
  width: 20px;
  height: 20px;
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

@media (max-width: 1023px) {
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
