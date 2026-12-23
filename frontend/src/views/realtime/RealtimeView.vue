<script setup lang="ts">
import LiveSamples from '@/components/operations/LiveSamples.vue'
import { account } from '@/stores/account'
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { DownOutlined, FilterOutlined, UpOutlined, EditOutlined, ReloadOutlined, ThunderboltOutlined } from '@ant-design/icons-vue'
import { message } from 'ant-design-vue'

import OverflowText from './OverflowText.vue'
import MonitorMetrics from '@/components/MonitorMetrics.vue'
import { useConversations } from '@/stores/conversations'
import { writeClipboard } from '@/utils/clipboard'
import { categories, categoryLabel, recordCategory } from '@/utils/monitoring'
import { getRealtimeAlarms, getRealtimeDetail } from '@/api/realtime'
import { annotateDiagnosis, escalateDiagnosis } from '@/api/diagnoses'
import { getRules } from '@/api/meta'
import { ApiError, monitoringError } from '@/api/client'
import PageHeader from '@/components/PageHeader.vue'
import ResultCard from '@/components/ResultCard.vue'
import ResponsiveDrawer from '@/components/ResponsiveDrawer.vue'
import StateBlock from '@/components/StateBlock.vue'
import StatusTag from '@/components/StatusTag.vue'
import { SOURCE_LABELS, REALTIME_SOURCE_LABELS, logSourcesForPlatform, realtimeSourceLabelsForPlatform } from '@/constants/sources'
import { usePlatformStore } from '@/stores/platform'
import { formatBusinessDate, formatConfidence, formatDateTime, parseDiagnosisResult } from '@/utils/diagnosis'
import { ruleTypeLabel } from '@/utils/label'
import type { DiagLogItem, RuleItem } from '@/types/contract'
import { useMonitorSummary } from './useMonitorSummary'
import { useRealtimeLlm } from './useRealtimeLlm'

const triggerLabels: Record<string, string> = { manual: '诊断会话', manual_batch: '批量回放', scheduled: '定时采集' }
const PAGE_SIZE = 10
const REFRESH_INTERVAL = 10000
const route = useRoute()
const router = useRouter()
const platform = usePlatformStore()
const scope = ref<'live' | 'history'>('live')
const grouped = computed(() => route.query.group === '1')
const selectedGroup = computed(() => grouped.value ? route.query.cluster : undefined)
const historyMode = computed(() => scope.value === 'history')
const anomalyOnly = ref(true)
const diagType = ref<string>()
const dates = ref<[string, string]>()
const status = ref<'success' | 'error'>()
const escalated = ref(false)
const expanded = ref(false)
const { summary, summaryDay, summaryError, summaryLoading, collectionWarning, loadSummary } =
  useMonitorSummary(platform.line)
const sessions = useConversations()
const metrics = computed(() => [
  { key: 'total', label: '今日异常', color: '#8bb8ef', value: summary.value?.total, hint: '查看今天的实时异常记录' },
  { key: 'biz', label: '业务异常', color: '#d6b584', value: summary.value?.biz, hint: '查看今天的业务异常' },
  { key: 'technical', label: '技术异常', color: '#86d2b3', value: summary.value?.technical, hint: '查看今天的数据库和技术日志异常' },
  { key: 'failed', label: '诊断失败', color: '#ff9292', value: summary.value?.failed, hint: '查看今天诊断执行失败的异常' },
].map(item => {
  const total = summary.value?.total
  const ratio = total && item.key !== 'total' && item.value != null ? item.value / total : undefined
  return { ...item, ratio, note:item.key === 'total' ? formatBusinessDate(summaryDay.value) + ' · 实时采集'
    : ratio == null ? '暂无占比' : '占今日异常 ' + (ratio * 100).toFixed(1) + '%' }
}))
function refresh(background = false) {
  void loadSummary()
  void load(background)
}
function showToday(key: string) {
  const day = summaryDay.value
  void router.replace({ name: 'realtime', query: {
    start_date: day, end_date: day, category: ['biz', 'technical'].includes(key) ? key : undefined,
    diag_status: key === 'failed' ? 'error' : undefined,
  } })
}
const source = ref<string>()
const diagClass = ref<string>()
const annotFilter = ref<string>()
const items = ref<DiagLogItem[]>([])
const total = ref(0)
const page = ref(1)
const loading = ref(false)
const backgroundLoading = ref(false)
const errorMsg = ref('')
const lastUpdated = ref('')
const autoRefresh = ref(true)
// 阅读被截短的文字时不替换当前页，避免刷新打断鼠标或键盘用户。
const readers = ref(0)
function trackReading(active:boolean) {
  readers.value += active ? 1 : -1
}
const refreshMenu = ref(false)
const refreshState = computed(() => {
  if (historyMode.value) return '历史记录仅手动刷新'
  if (!autoRefresh.value) return '自动刷新已关闭'
  if (readers.value || cluster.value || page.value > 1 || detailOpen.value || annotModalOpen.value) return '自动刷新已暂停'
  return errorMsg.value ? '暂不可用 · 每分钟重试' : '每 10 秒自动刷新'
})
let timer: ReturnType<typeof setInterval> | null = null
let retryAfter = 0
let listGeneration = 0
let detailGeneration = 0

const rules = ref<RuleItem[]>([])
const ruleOptions = computed(() => [
  { value: '__missing__', label: '未识别类型' },
  ...rules.value.map(rule => ({ value: rule.id, label: rule.title })),
])
const sourceOptions = computed(() => {
  const options = historyMode.value
    ? logSourcesForPlatform(platform.platform).map(item => ({ value: item.id, label: item.label }))
    : Object.entries(realtimeSourceLabelsForPlatform(platform.platform)).map(([value, label]) => ({ value, label }))
  for (const rule of rules.value) {
    if (rule.id.startsWith('iquant_log_')) options.push({ value: rule.id, label: rule.title })
  }
  return options
})
const annotOptions = [
  { value: 'correct', label: '已标正确' },
  { value: 'wrong', label: '已标错误' },
]
const extraCount = computed(() => [diagType.value, status.value, annotFilter.value, escalated.value].filter(Boolean).length)
const hasFilters = computed(() => Boolean(historyMode.value || source.value || diagClass.value || dates.value || extraCount.value || !anomalyOnly.value))
const emptyDescription = computed(() => hasFilters.value ? '没有符合筛选条件的记录' : '当前平台暂无实时异常')

const detailOpen = ref(false)
const detail = ref<DiagLogItem | null>(null)
const detailLoading = ref(false)
const detailError = ref('')
const activeDetailId = ref<number | null>(null)
const llmSection = ref<HTMLElement | null>(null)
const parsed = computed(() => parseDiagnosisResult(detail.value?.result_json))
const parsedResult = computed(() => {
  const result = parsed.value.result
  return result && typeof result.source === 'string' && (result.rule_res || result.answer) ? result : null
})
const rawText = computed(() => parsedResult.value?.text || detail.value?.error_text || '')
async function copyLog() {
  try {
    await writeClipboard(rawText.value)
    message.success('已复制原始报错')
  } catch {
    message.error('复制失败，请手动选择日志文本')
  }
}

function recordSummary(item: DiagLogItem) {
  const primary = (item.error_text || item.root_cause || '').trim()
  const root = item.root_cause?.trim()
  if (root && root !== primary) return root
  const type = item.diag_type ? ruleTypeLabel(item.diag_type, rules.value) : ''
  return primary && type !== primary ? type : ''
}
function enterConversation(restart = false) {
  const row = detail.value
  if (!row || !rawText.value) return
  const snapshot = parsedResult.value
  sessions.openRecord(row.id, rawText.value, row.business_date || undefined,
    !restart && snapshot ? { ...snapshot, text: rawText.value, ldate: snapshot.ldate || row.business_date || '' } : undefined)
  void router.push({ name: 'diagnose', state: {
    originLabel:historyMode.value ? '诊断历史' : '实时监控', originPlatform:platform.platform, originThread:sessions.current.id,
  } })
}

// 人工标注（原先只在历史诊断页提供，迁移到实时监控后保留在详情与列表中）。
const annotModalOpen = ref(false)
const annotTarget = ref<DiagLogItem | null>(null)
const annotStatus = ref<'correct' | 'wrong'>('correct')
const correctAnswer = ref('')
const annotator = ref('')
const submitLoading = ref(false)
const annotErrors = reactive({ annotator: '', correctAnswer: '', form: '' })

const {
  llmEnabled,
  llmLoading,
  llmAnswer,
  llmError,
  llmNotice,
  onLlmToggle,
  resetLlm,
} = useRealtimeLlm(detail, (id, config) =>
  escalateDiagnosis(id, { ...config, params: { platform: platform.platform } }),
)

function readQuery() {
  const q = route.query
  const field = (key: string) => typeof q[key] === 'string' && q[key] ? q[key] as string : undefined
  scope.value = q.view === 'history' ? 'history' : 'live'
  anomalyOnly.value = historyMode.value ? q.anomaly_only === 'true' : q.view !== 'all'
  status.value = q.diag_status === 'error' || q.diag_status === 'success' ? q.diag_status : undefined
  escalated.value = q.escalated === 'true'
  source.value = field('source')
  diagClass.value = field('category') ?? (q.diag_class === 'ora' ? 'technical' : field('diag_class'))
  diagType.value = field('diag_type')
  annotFilter.value = field('annot_status')
  if (extraCount.value) expanded.value = true
  const start = field('start_date')
  const end = field('end_date')
  dates.value = start && end && /^\d{8}$/.test(start) && /^\d{8}$/.test(end) && start <= end ? [start, end] : undefined
  const requested = Number(q.page)
  page.value = Number.isSafeInteger(requested) && requested > 0 ? requested : 1
}

function syncQuery() {
  void router.replace({ name: 'realtime', query: {
    group: grouped.value ? '1' : undefined,
    view: historyMode.value ? 'history' : anomalyOnly.value ? 'anomaly' : 'all',
    source: source.value, category: diagClass.value, diag_type: diagType.value,
    diag_status: status.value, escalated: escalated.value ? 'true' : undefined,
    annot_status: annotFilter.value, start_date: dates.value?.[0], end_date: dates.value?.[1],
    anomaly_only: historyMode.value && anomalyOnly.value ? 'true' : undefined,
    page: page.value > 1 ? String(page.value) : undefined,
  } })
}

// 详情链接的开关不重新拉取列表，保留分页、筛选和滚动位置。
const filterKey = computed(() => {
  const query = { ...route.query }
  delete query.id
  delete query.cluster
  delete query.group
  return JSON.stringify(query)
})
watch(filterKey, () => {
  if (route.name !== 'realtime') return
  readQuery()
  items.value = []
  total.value = 0
  lastUpdated.value = ''
  void load(false)
}, { immediate: true })

watch(() => route.query.id, value => {
  if (route.name !== 'realtime') return
  const id = Number(value)
  if (Number.isSafeInteger(id) && id > 0) {
    detailOpen.value = true
    void loadDetail(id)
  } else if (detailOpen.value) {
    closeDetail()
  }
}, { immediate: true })

onMounted(() => {
  void loadSummary()
  void loadRules()
  startTimer()
})

async function loadRules() {
  try {
    rules.value = (await getRules(platform.platform)).rules
  } catch {
    // 类型标题不可用时回退为 id，不阻塞实时监控主流程。
    rules.value = []
  }
}

onBeforeUnmount(() => {
  listGeneration += 1
  detailGeneration += 1
  stopTimer()
  resetLlm()
})

async function load(background = false) {
  const requestGeneration = ++listGeneration
  loading.value = true
  backgroundLoading.value = background
  if (!background && !items.value.length) errorMsg.value = ''
  try {
    const response = await getRealtimeAlarms(
      (page.value - 1) * PAGE_SIZE,
      PAGE_SIZE,
      anomalyOnly.value,
      {
        source: source.value, category: diagClass.value, diag_status: status.value,
        escalated: escalated.value || undefined, missing_type: diagType.value === '__missing__',
        annot_status: annotFilter.value, line: platform.line,
        history: historyMode.value, diag_type: diagType.value === '__missing__' ? undefined : diagType.value, start_date: dates.value?.[0], end_date: dates.value?.[1],
      },
    )
    if (requestGeneration !== listGeneration) return
    const lastPage = Math.max(1, Math.ceil(response.total / PAGE_SIZE))
    if (page.value > lastPage) {
      changePage(lastPage)
      return
    }
    retryAfter = 0
    items.value = response.items
    total.value = response.total
    errorMsg.value = ''
    lastUpdated.value = new Date().toLocaleTimeString('zh-CN', { hour12: false })
  } catch (error) {
    if (requestGeneration !== listGeneration) return
    // 自动重试降低频率，手动刷新和筛选仍然立即生效。
    retryAfter = Date.now() + 60000
    errorMsg.value = monitoringError(error, error instanceof ApiError ? error.message : '加载异常，请稍后重试')
  } finally {
    if (requestGeneration === listGeneration) {
      loading.value = false
      backgroundLoading.value = false
    }
  }
}

function startTimer() {
  stopTimer()
  timer = setInterval(() => {
    if (!historyMode.value && !readers.value && !cluster.value && !detailOpen.value && !annotModalOpen.value && autoRefresh.value && page.value === 1 && !loading.value && !document.hidden && Date.now() >= retryAfter) refresh(true)
  }, REFRESH_INTERVAL)
}

function stopTimer() {
  if (timer !== null) {
    clearInterval(timer)
    timer = null
  }
}

function onAutoRefreshChange(enabled: boolean) {
  autoRefresh.value = enabled
  if (enabled) startTimer()
  else stopTimer()
}

function onFilterChange() {
  page.value = 1
  syncQuery()
}

function changeScope(next: 'live' | 'groups' | 'history') {
  const history = next === 'history'
  void router.replace({ name:'realtime', query:{
    ...route.query, group:next === 'groups' ? '1' : undefined, cluster:undefined,
    view:history ? 'history' : historyMode.value ? 'anomaly' : route.query.view,
    source:history !== historyMode.value ? undefined : source.value,
    page:history !== historyMode.value ? undefined : route.query.page,
    anomaly_only:history && historyMode.value ? route.query.anomaly_only : undefined,
  } })
}
function openBatch() {
  const day = dates.value && dates.value[0] === dates.value[1] ? dates.value[0] : undefined
  void router.push({ name:'batch', query:{ date:day, source:source.value },
    state:{ originLabel:'诊断历史', originPlatform:platform.platform } })
}
// 只有当前页的明细，不能推断全量频次。未识别类型的记录各自保留。
const groups = computed(() => {
  const map = new Map<string, DiagLogItem[]>()
  for (const item of items.value) {
    const key = item.source && item.diag_type ? JSON.stringify([item.source,item.diag_type]) : String(item.id)
    const records = map.get(key) ?? []
    records.push(item)
    map.set(key, records)
  }
  return Array.from(map.values(), records => {
    const times = records.map(r => r.created_at).filter((t): t is string => !!t).sort()
    return { records, first:times[0], last:times[times.length - 1], id:String(records[0].id) }
  }).sort((a,b) => b.records.length - a.records.length)
})
const cluster = computed(() => groups.value.find(g => g.id === selectedGroup.value))
function chooseGroup(cluster?: string) {
  void router.replace({ name:'realtime', query:{ ...route.query, cluster } })
}

function resetFilters() {
  expanded.value = false
  void router.replace({ name: 'realtime', query: {
    view:historyMode.value ? 'history' : undefined, group:grouped.value ? '1' : undefined,
  } })
}

function changePage(nextPage: number) {
  page.value = nextPage
  syncQuery()
  document.querySelector('.monitor-panel')?.scrollIntoView({ block: 'start' })
}

function sourceLabel(value?: string | null) {
  if (!value) return '—'
  return REALTIME_SOURCE_LABELS[value] ?? SOURCE_LABELS[value] ?? rules.value.find(rule => rule.id === value)?.title ?? value
}

async function loadDetail(id: number) {
  const requestGeneration = ++detailGeneration
  activeDetailId.value = id
  detailLoading.value = true
  detailError.value = ''
  detail.value = null
  resetLlm()
  try {
    const response = await getRealtimeDetail(id, platform.platform)
    if (requestGeneration !== detailGeneration) return
    detail.value = response
  } catch (error) {
    if (requestGeneration !== detailGeneration) return
    detailError.value = error instanceof ApiError ? `详情加载失败：${error.message}` : '详情加载失败，请重试'
  } finally {
    if (requestGeneration === detailGeneration) detailLoading.value = false
  }
}

function openDetail(record: DiagLogItem) {
  void router.replace({ name: 'realtime', query: { ...route.query, id: String(record.id) } })
}

function openAnnot(record: DiagLogItem) {
  annotTarget.value = record
  annotStatus.value = record.annot_status === 'wrong' ? 'wrong' : 'correct'
  correctAnswer.value = record.correct_answer ?? ''
  annotator.value = platform.signature || record.annotator || ''
  annotErrors.annotator = ''
  annotErrors.correctAnswer = ''
  annotErrors.form = ''
  annotModalOpen.value = true
}

async function submitAnnot() {
  annotErrors.annotator = annotator.value.trim() ? '' : '请填写标注人'
  annotErrors.correctAnswer = annotStatus.value === 'wrong' && !correctAnswer.value.trim() ? '标记为错误时请填写正确答案' : ''
  annotErrors.form = ''
  if (annotErrors.annotator || annotErrors.correctAnswer || !annotTarget.value) return

  submitLoading.value = true
  const target = annotTarget.value
  const changes = {
    annot_status: annotStatus.value,
    correct_answer: annotStatus.value === 'wrong' ? correctAnswer.value.trim() : null,
    annotator: annotator.value.trim(),
  }
  try {
    await annotateDiagnosis(target.id, changes, platform.platform)
    message.success('标注已保存')
    annotModalOpen.value = false
    items.value = items.value.map((item) => item.id === target.id ? { ...item, ...changes } : item)
    if (detail.value?.id === target.id) detail.value = { ...detail.value, ...changes }
    void load(true)
  } catch (error) {
    annotErrors.form = error instanceof ApiError ? `标注保存失败：${error.message}` : '标注保存失败，请稍后重试'
  } finally {
    submitLoading.value = false
  }
}

function closeDetail() {
  detailOpen.value = false
  detailGeneration += 1
  detailLoading.value = false
  detail.value = null
  resetLlm()
  if (route.query.id !== undefined) {
    const query = { ...route.query }
    delete query.id
    void router.replace({ name: 'realtime', query })
  }
}

function retryDetail() {
  if (activeDetailId.value !== null) void loadDetail(activeDetailId.value)
}

function scrollToLlm() {
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  llmSection.value?.scrollIntoView({ behavior: reduceMotion ? 'auto' : 'smooth', block: 'start' })
}
</script>

<template>
  <div class="page-shell monitor-view">
    <PageHeader title="实时监控">
      <template #extra>
        <span class="sync-time">{{ lastUpdated ? lastUpdated + ' 更新' : '尚未更新' }}</span>
        <div class="refresh-control" role="group" aria-label="刷新控制" @keydown.esc="refreshMenu = false">
          <button type="button" class="monitor-refresh" :disabled="loading || summaryLoading"
            aria-label="刷新实时监控" :title="lastUpdated ? '立即刷新 · 上次更新 ' + lastUpdated : '立即刷新'" @click="refresh()">
            <ReloadOutlined :spin="loading && !backgroundLoading" /> 刷新
          </button>
          <a-popover v-model:open="refreshMenu" trigger="click" placement="bottomRight">
            <template #content>
              <div class="refresh-popover" @keydown.esc="refreshMenu = false">
                <div v-if="!historyMode">
                  <span>每 10 秒自动刷新</span>
                  <a-switch size="small" :checked="autoRefresh" aria-label="自动刷新" @change="onAutoRefreshChange" />
                </div>
                <span v-else>{{ refreshState }}</span>
                <small>{{ lastUpdated ? '上次更新 ' + lastUpdated : '尚未更新' }}</small>
              </div>
            </template>
            <button type="button" class="refresh-settings" :aria-expanded="refreshMenu" :aria-label="'刷新设置，' + refreshState" :title="refreshState">
              <i v-if="!historyMode" :class="{ active:autoRefresh && page === 1 && !cluster && !readers, paused:autoRefresh && (page > 1 || cluster || readers > 0) }"></i>
              <DownOutlined />
            </button>
          </a-popover>
        </div>
      </template>
    </PageHeader>
    <LiveSamples v-if="account.enabled && !historyMode" />
    <MonitorMetrics :metrics="metrics" :loading="summaryLoading && !summary" @select="showToday" />
    <a-alert v-if="summaryError && summaryError !== errorMsg" class="list-alert" type="warning" show-icon
      :message="summary ? summaryError + '，仍显示上次数据' : summaryError">
      <template #action><a-button size="small" @click="loadSummary">重试</a-button></template>
    </a-alert>
    <a-alert v-else-if="collectionWarning" class="list-alert" type="warning" show-icon :message="collectionWarning" />
    <p v-else-if="summary?.total === 0" class="scope-note">
      今日尚无实时异常记录。<template v-if="!hasFilters && page === 1 && items[0]?.business_date">最近一条异常的业务日期为 {{ formatBusinessDate(items[0].business_date) }}。</template>
    </p>
    <nav class="view-tabs" aria-label="记录视图">
      <button :aria-pressed="!historyMode && !grouped" @click="changeScope('live')">实时记录</button>
      <button :aria-pressed="grouped" @click="changeScope('groups')">同类统计</button>
      <button :aria-pressed="historyMode" @click="changeScope('history')">诊断历史</button>
      <small v-if="!historyMode" class="sync-time">{{ refreshState }}</small>
      <a-button v-if="historyMode && platform.current.features.includes('batch')" type="primary" @click="openBatch">按来源批量回放</a-button>
    </nav>
    <section class="monitor-panel">
      <div class="panel-title">
        <h2>{{ grouped ? '本页统计' : '符合条件' }} <small>{{ loading && !items.length || errorMsg && !items.length ? '—' : (grouped ? items.length : total).toLocaleString() + ' 条' }}</small></h2>
        <div class="filter-shortcuts">
          <button :aria-pressed="dates?.[0] === summaryDay && dates?.[1] === summaryDay" @click="dates = [summaryDay,summaryDay]; onFilterChange()">今日</button>
          <a-checkbox v-model:checked="anomalyOnly" @change="onFilterChange">仅看异常</a-checkbox>
        </div>
      </div>
      <div class="filter-row">
        <a-select v-model:value="source" allow-clear show-search option-filter-prop="label" :options="sourceOptions"
          placeholder="全部来源" aria-label="来源" @change="onFilterChange" />
        <a-select v-model:value="diagClass" allow-clear :options="categories" placeholder="全部分类" aria-label="异常分类" @change="onFilterChange" />
        <a-range-picker v-model:value="dates" popup-class-name="monitor-calendar" value-format="YYYYMMDD" format="YYYY-MM-DD"
          :placeholder="['起始业务日期','结束业务日期']" @change="onFilterChange" />
        <div class="filter-buttons">
          <a-button type="text" :aria-expanded="expanded" @click="expanded = !expanded">
            <FilterOutlined />更多{{ extraCount ? ' (' + extraCount + ')' : '' }}<UpOutlined v-if="expanded"/><DownOutlined v-else/>
          </a-button>
          <a-button v-if="hasFilters" type="text" @click="resetFilters">重置</a-button>
        </div>
      </div>
      <div v-if="expanded" class="filter-row secondary">
        <a-select v-model:value="diagType" allow-clear show-search option-filter-prop="label" :options="ruleOptions"
          placeholder="全部诊断类型" aria-label="诊断类型" @change="onFilterChange" />
        <a-select v-model:value="status" allow-clear :options="[{value:'success',label:'诊断完成'},{value:'error',label:'诊断失败'}]"
          placeholder="全部诊断状态" aria-label="诊断状态" @change="onFilterChange" />
        <a-select v-model:value="annotFilter" allow-clear :options="annotOptions" placeholder="全部标注状态" aria-label="标注状态" @change="onFilterChange" />
        <a-checkbox v-model:checked="escalated" @change="onFilterChange">仅模型升级</a-checkbox>
      </div>
      <p v-if="historyMode" class="scope-note">包含当前平台的实时采集、手动诊断{{ platform.isIquant ? '' : '和批量回放' }}，按业务日期查询。</p>
      <p v-else-if="page > 1 && autoRefresh" class="scope-note">翻页时暂停自动刷新，返回第一页后恢复。</p>
      <a-alert v-if="errorMsg && items.length" type="warning" show-icon :message="errorMsg + '，仍显示上次成功获取的记录'" class="list-alert" />
      <StateBlock v-if="loading && !items.length && !errorMsg" loading :loading-rows="6" />
      <StateBlock v-else-if="errorMsg && !items.length" :error-title="summaryError === errorMsg ? '今日统计与诊断列表暂不可用' : '暂时无法加载列表'" :error="errorMsg" @retry="refresh()" />
      <a-empty v-else-if="!items.length" :description="emptyDescription">
        <a-button v-if="hasFilters" @click="resetFilters">清除筛选</a-button>
      </a-empty>
      <template v-else>
        <template v-if="grouped && !cluster">
          <p class="scope-note">按本页来源与诊断类型分组，各条记录保留独立结论。</p>
          <div class="group-list">
            <div class="group-row column-labels"><span>诊断类型</span><span>来源</span><span>记录数</span><span>首次记录</span><span>最近记录</span><span>操作</span></div>
            <div v-for="group in groups" :key="group.id" class="group-row">
              <OverflowText :text="ruleTypeLabel(group.records[0].diag_type, rules) || '未识别类型'" @reading="trackReading" @keydown.enter="chooseGroup(group.id)" />
              <OverflowText :text="sourceLabel(group.records[0].source)" @reading="trackReading" @keydown.enter="chooseGroup(group.id)" />
              <span>{{ group.records.length }} 条</span>
              <span class="group-time"><small>首次 </small>{{ formatDateTime(group.first) }}</span>
              <span class="group-time"><small>最近 </small>{{ formatDateTime(group.last) }}</span>
              <button @click="chooseGroup(group.id)">查看明细</button>
            </div>
          </div>
          <p v-if="groups.length" class="group-insight">本页 {{ groups.length }} 组，共 {{ items.length }} 条。{{ ruleTypeLabel(groups[0].records[0].diag_type, rules) || "未识别类型" }} 组有 {{ groups[0].records.length }} 条，占本页 {{ (groups[0].records.length / items.length * 100).toFixed(1) }}%。</p>
        </template>
        <template v-else>
          <a-button v-if="cluster" size="small" @click="chooseGroup()">返回同类统计</a-button>
          <div class="record-list">
            <div class="record-row column-labels" aria-hidden="true">
              <span>诊断时间</span><span>来源</span><span>报错 / 诊断摘要</span><span>分类</span><span>操作</span>
            </div>
            <article v-for="item in cluster?.records ?? items" :key="item.id" class="record-row record" @click="openDetail(item)">
              <div class="time"><strong>{{ formatDateTime(item.created_at).split(' ').pop() }}</strong>
                <small :title="'业务日期 ' + formatBusinessDate(item.business_date)">{{ formatDateTime(item.created_at).split(' ')[0] }}</small></div>
              <div class="origin"><strong><OverflowText :text="sourceLabel(item.source)" @reading="trackReading" @keydown.enter="openDetail(item)" /></strong>
                <small>{{ triggerLabels[item.trigger_type] || item.trigger_type }}</small></div>
              <div class="summary">
                <strong><OverflowText :text="item.error_text || item.root_cause || ruleTypeLabel(item.diag_type, rules)"
                  @reading="trackReading" @keydown.enter="openDetail(item)" /></strong>
                <small v-if="recordSummary(item)"><OverflowText :text="recordSummary(item)"
                  @reading="trackReading" @keydown.enter="openDetail(item)" /></small>
              </div>
              <div class="kind">
                <span :class="recordCategory(item)">{{ categoryLabel(recordCategory(item)) }}</span>
                <small v-if="item.diag_status === 'error'" class="failure">诊断失败</small>
              </div>
              <div class="actions">
                <button type="button" @click.stop="openDetail(item)">详情</button>
                <button type="button" @click.stop="openAnnot(item)">{{ item.annot_status ? '已标注' : '标注' }}</button>
              </div>
            </article>
          </div>
        </template>
        <a-pagination v-if="!cluster && total > PAGE_SIZE" :current="page" :total="total" :page-size="PAGE_SIZE"
          :show-size-changer="false" show-less-items size="small" @change="changePage" />
      </template>
    </section>

    <ResponsiveDrawer :open="detailOpen" title="诊断详情" :width="810" @close="closeDetail">
      <StateBlock v-if="detailLoading" loading :loading-rows="8" />
      <StateBlock
        v-else-if="detailError"
        :error="detailError"
        error-title="无法打开诊断详情"
        @retry="retryDetail"
      />
      <template v-else-if="detail">
        <section class="detail-summary">
          <div class="detail-title-row">
            <div>
              <span class="detail-source">{{ sourceLabel(detail.source) }} · #{{ detail.id }}</span>
              <h2>{{ ruleTypeLabel(detail.diag_type, rules) }}</h2>
            </div>
            <StatusTag
              :status="detail.diag_status"
              :label="detail.diag_status === 'success' ? '诊断完成' : '诊断失败'"
              :tone="detail.diag_status === 'success' ? 'success' : 'error'"
            />
          </div>

          <dl class="detail-meta">
            <div><dt>业务日期</dt><dd>{{ formatBusinessDate(detail.business_date) }}</dd></div>
            <div><dt>诊断时间</dt><dd>{{ formatDateTime(detail.created_at) }}</dd></div>
            <div><dt>触发方式</dt><dd>{{ triggerLabels[detail.trigger_type] || detail.trigger_type }} · {{ detail.input_mode === 'text' ? '文本' : '记录取数' }}</dd></div>
            <div><dt>诊断路径</dt><dd>{{ detail.diag_path || '—' }}</dd></div>
            <div><dt>历史升级</dt><dd>{{ detail.escalated ? '实际升级过' : '未升级' }}</dd></div>
          </dl>
          <div class="annotation-summary">
            <StatusTag :status="detail.annot_status || 'unannotated'" />
            <span v-if="detail.annotator">{{ detail.annotator }}<template v-if="detail.annotated_at"> · {{ formatDateTime(detail.annotated_at) }}</template></span>
            <a-button size="small" @click="openAnnot(detail)"><EditOutlined /> {{ detail.annot_status ? '修改标注' : '添加标注' }}</a-button>
          </div>
          <p v-if="detail.annot_status === 'wrong' && detail.correct_answer" class="correct-answer"><strong>人工正确答案：</strong>{{ detail.correct_answer }}</p>
          <details v-if="rawText" class="raw-log">
            <summary>原始报错</summary>
            <pre>{{ rawText }}</pre>
            <a-button size="small" @click="copyLog">复制原始报错</a-button>
          </details>
          <div class="detail-actions">
            <a-button class="mint" :disabled="!rawText" @click="enterConversation()">{{ parsedResult ? '进入诊断会话' : '带入日志诊断' }}</a-button>
            <a-button v-if="parsedResult" :disabled="!rawText" @click="enterConversation(true)">重新诊断</a-button>
            <a-button type="text" @click="scrollToLlm"><ThunderboltOutlined />模型分析预览</a-button>
          </div>
        </section>

        <a-alert
          v-if="!parsedResult"
          type="warning"
          show-icon
          :message="parsed.error || '诊断快照不完整'"
          description="已保存的来源、日期、根因摘要仍可参考；完整动作与证据暂不可展示。"
          class="snapshot-alert"
        />
        <ResultCard v-if="parsedResult" :result="parsedResult" :show-input="false" />
        <section v-else class="fallback-detail">
          <h3>已保存的摘要</h3>
          <dl class="report-fallback">
            <div><dt>根因摘要</dt><dd>{{ detail.root_cause || '—' }}</dd></div>
            <div><dt>置信度</dt><dd>{{ formatConfidence(detail.confidence) }}</dd></div>

          </dl>
        </section>

        <section ref="llmSection" class="llm-section" aria-live="polite">
          <div class="llm-heading">
            <div>
              <span class="section-eyebrow">按需分析</span>
              <h3>大模型升级预览</h3>
            </div>
            <a-button
              v-if="!llmAnswer"
              type="primary"
              :loading="llmLoading"
              @click="onLlmToggle(true)"
            >
              <ThunderboltOutlined /> {{ llmEnabled ? '正在分析' : '使用大模型分析' }}
            </a-button>
            <a-button v-else @click="onLlmToggle(false)">关闭预览</a-button>
          </div>
          <p class="llm-description">仅在你点击后调用，可能耗时较长并消耗模型额度。结果只用于当前预览，不新增事件，也不覆盖历史诊断。</p>
          <a-alert v-if="llmNotice" type="info" show-icon :message="llmNotice" class="llm-alert" />
          <a-alert v-if="llmError" type="error" show-icon :message="llmError" class="llm-alert" />
          <a-skeleton v-if="llmLoading" active :paragraph="{ rows: 3 }" />
          <div v-if="llmAnswer" class="llm-result">
            <div class="llm-result-head">
              <h4>大模型判断</h4>
              <a-tag color="blue">置信度 {{ formatConfidence(llmAnswer.confidence) }}</a-tag>
            </div>
            <p class="llm-root">{{ llmAnswer.root || '大模型未返回明确根因' }}</p>
            <ol v-if="llmAnswer.actions.length" class="llm-actions">
              <li v-for="(action, index) in llmAnswer.actions" :key="index">{{ action }}</li>
            </ol>
            <p v-if="llmAnswer.evidence_note" class="llm-note">依据：{{ llmAnswer.evidence_note }}</p>
            <a-button size="small" :loading="llmLoading" @click="onLlmToggle(true)">重新生成预览</a-button>
          </div>
        </section>
      </template>
    </ResponsiveDrawer>

    <a-modal
      v-model:open="annotModalOpen"
      :title="annotTarget?.annot_status ? '修改人工标注' : '添加人工标注'"
      :confirm-loading="submitLoading"
      ok-text="保存标注"
      cancel-text="取消"
      @ok="submitAnnot"
    >
      <a-form layout="vertical" @submit.prevent="submitAnnot">
        <a-alert v-if="annotErrors.form" type="error" show-icon :message="annotErrors.form" class="annot-alert" />
        <a-form-item label="标注结论" required>
          <a-radio-group v-model:value="annotStatus" @change="annotErrors.correctAnswer = ''">
            <a-radio value="correct">标记为正确</a-radio>
            <a-radio value="wrong">标记为错误</a-radio>
          </a-radio-group>
          <p class="annot-help">这是你对诊断结论的人工评价，不会重新执行诊断。</p>
        </a-form-item>
        <a-form-item label="标注人" required :validate-status="annotErrors.annotator ? 'error' : ''" :help="annotErrors.annotator">
          <a-input v-model:value="annotator" placeholder="请输入姓名或工号" @input="annotErrors.annotator = ''" />
        </a-form-item>
        <a-form-item v-if="annotStatus === 'wrong'" label="正确答案" required :validate-status="annotErrors.correctAnswer ? 'error' : ''" :help="annotErrors.correctAnswer">
          <a-textarea v-model:value="correctAnswer" :rows="4" placeholder="请填写正确结论或建议处理方式" @input="annotErrors.correctAnswer = ''" />
        </a-form-item>
      </a-form>
    </a-modal>
  </div>
</template>

<style scoped>
.monitor-panel { background:var(--surface); border-radius:8px; border:1px solid var(--border); padding:14px 16px; }
.panel-title,.filter-buttons,.detail-actions,.actions { display:flex; align-items:center; gap:10px; flex-wrap:wrap; }
.scope-note { font-size:13px; color:var(--text-secondary); }
.monitor-view :deep(.page-header) { flex-direction:row; align-items:center; margin-bottom:18px; }
.monitor-view :deep(.page-actions) { width:auto; }
.monitor-view :deep(.page-heading h1) { margin:0; }
.filter-shortcuts { display:flex; align-items:center; gap:14px; }
.filter-shortcuts button { color:var(--text-secondary); border:1px solid var(--border); background:transparent; border-radius:6px; padding:3px 10px; font-size:13px; cursor:pointer; }
.filter-shortcuts button:hover,.filter-shortcuts button[aria-pressed=true] { background:var(--surface-hover); color:var(--text-primary); }
.group-insight { margin:14px 0 0; font-size:13px; color:var(--text-secondary); }
.sync-time { align-self:center; margin-left:auto; font-size:12px; color:var(--text-secondary); }
.monitor-view .refresh-control .monitor-refresh { width:auto; display:flex; gap:6px; padding:0 10px; font-size:13px; }
@media(max-width:620px) { .sync-time { display:none; } }
.refresh-control { display:flex; align-items:center; padding:1px 3px; border-radius:18px; background:var(--surface); border:1px solid var(--border); }
.refresh-settings { display:flex; align-items:center; padding:0 8px 0 4px; gap:7px; height:32px; border:0; background:transparent; color:#dddddd; font-size:11px; cursor:pointer; }
.refresh-settings i { width:6px; height:6px; border-radius:50%; background:#939393; }
.refresh-settings .active {background:var(--monitor-green); box-shadow:0 0 7px #50efac66;}
.refresh-settings .paused {background:#ffc369;}
.refresh-popover { width:184px; font-size:13px; }
.refresh-popover div { display:flex; align-items:center; justify-content:space-between; }
.refresh-popover small {display:block; margin-top:8px; color:#c1c1c1; font-size:12px;}
.refresh-popover :deep(.ant-switch-checked) {background:#15c981;}
.monitor-panel :deep(.ant-checkbox-checked .ant-checkbox-inner) { background:var(--monitor-green); border-color:var(--monitor-green); }
.monitor-panel :deep(.ant-checkbox-checked .ant-checkbox-inner::after) { border-color:#083321; }
.mint.ant-btn:enabled { background:#f3f3f3; color:#161616; font-weight:600; border-color:transparent; box-shadow:none; }
.mint.ant-btn:enabled:hover { background:#ddd; color:#111; }
.panel-title { justify-content:space-between; margin-bottom:16px; }
.panel-title h2 { font-size:15px; font-weight:600; margin:0; }
.panel-title small { font-size:13px; font-weight:400; color:var(--text-secondary); margin-left:8px; }
.filter-row { display:grid; grid-template-columns:minmax(130px,1.35fr) minmax(115px,.95fr) minmax(244px,1.9fr) auto; align-items:center; gap:10px; margin-bottom:16px; }
.filter-row > * { min-width:0; }
.filter-buttons {gap:2px;}
.filter-buttons .ant-btn { padding-inline:6px; }
.secondary { grid-template-columns:2fr 1fr 1fr auto; }
.scope-note { margin-bottom:16px; }
.list-alert { margin-bottom:14px; }
.record-row { display:grid; align-items:center; grid-template-columns:94px minmax(118px,1fr) minmax(0,3fr) 82px 86px; gap:14px; padding:10px 12px; }
.record-row > div { min-width:0; }
.record { cursor:pointer; border-bottom:1px solid var(--border-soft); }
.record:hover,.record:focus-within { background:var(--surface-subtle); }
.column-labels { background:var(--surface-2); border-radius:9px; color:#bdbdbd; font-size:13px; padding-block:10px; }
.record strong,.record small { display:block; line-height:20px; white-space:nowrap; }
.record .origin small { overflow:hidden; text-overflow:ellipsis; }
.record .actions,.record-row.column-labels span:nth-last-child(-n+2),.record .kind { text-align:center; justify-content:center; }
.record .actions { flex-wrap:nowrap; gap:12px; white-space:nowrap; }
.record .kind span { display:inline-block; line-height:18px; }
.record .summary,.record .origin { min-width:0; }
.record .summary strong { font-weight:400; }
.record .summary small,.record .origin small,.record .time small { line-height:17px; }
.record strong { font-weight:500; color:#fafafa; }
.record small { margin-top:4px; font-size:12px; color:#c7c7c7; }
.record .summary small { font-size:13px; }
.time { font-variant-numeric:tabular-nums; }
.kind span { font-size:12px; border-radius:6px; padding:4px 8px; color:#cccccc; background:var(--surface-hover); }
.kind .biz { color:#ffcf8e; background:#252525; }
.kind .technical { color:#a6c4e6; background:#252525; }
.record .failure { color:var(--danger); }
.actions button { padding:5px 0; color:var(--text-secondary); background:none; border:none; cursor:pointer; font-size:13px; }
.actions button:first-child { color:var(--monitor-green); }
.actions button:hover { text-decoration:underline; }
.monitor-panel :deep(.ant-pagination) { display:flex; justify-content:flex-end; margin:18px 0 0; flex-wrap:wrap; }
.detail-actions { margin-top:12px; }
.raw-log { margin-top:14px; }
.raw-log summary { cursor:pointer; }
.raw-log pre { margin-top:8px; white-space:pre-wrap; overflow-wrap:anywhere; max-height:210px; overflow:auto; }
@media(max-width:1170px){
  .filter-row:not(.secondary) { grid-template-columns:minmax(0,1fr) minmax(100px,.85fr) minmax(236px,1.4fr) auto; }
  .filter-row:not(.secondary) .ant-picker { padding-inline:7px; }
}
@media(max-width:820px){
  .monitor-panel { padding:16px; }
  .column-labels { display:none; }
  .record { grid-template-columns:minmax(0,1fr) auto; padding:14px 0; gap:10px; }
  .origin { grid-area:1 / 1; }
  .time { grid-area:1 / 2; text-align:right; }
  .summary { grid-column:1/-1; }
  .record .actions { justify-content:flex-end; gap:16px; }
  .record .kind { justify-content:flex-start; display:flex; align-items:center; gap:8px; }
  .filter-row:not(.secondary) { grid-template-columns:repeat(2,minmax(0,1fr)); }
  .filter-row .ant-picker,.filter-buttons { grid-column:1/-1; }
  .filter-row.secondary { grid-template-columns:1fr 1fr; }
  .filter-buttons { justify-content:flex-start; }
  .filter-buttons .ant-btn { padding-inline:3px; font-size:13px; }
}
@media(max-width:450px){
  .filter-row { gap:8px; }
  .filter-row > :nth-child(3):not(.ant-picker) { grid-column:1/-1; }
}
.detail-summary {
  margin-bottom: 20px;
  padding: 18px;
  background: var(--surface-subtle);
  border: 1px solid var(--border-soft);
  border-radius: 12px;
  scroll-margin-top: 16px;
}

.detail-title-row {
  display: flex;
  gap: 12px;
  align-items: flex-start;
  justify-content: space-between;
}

.detail-source {
  color: var(--text-muted);
  font-size: 12px;
}

.detail-title-row > div,.detail-source { min-width:0; overflow-wrap:anywhere; }
.detail-title-row h2 {
  overflow-wrap:anywhere;
  margin: 5px 0 10px;
  font-size: 20px;
}

.detail-summary > p {
  color: var(--text-secondary);
  line-height: 1.65;
}

.detail-meta {
  display: grid;
  margin: 0 0 8px;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.detail-meta dt,
.report-fallback dt {
  margin-bottom: 4px;
  color: var(--text-muted);
  font-size: 11px;
}

.detail-meta dd,
.report-fallback dd {
  margin: 0;
  overflow-wrap: anywhere;
}

.annotation-summary {
  display: flex;
  padding-top: 12px;
  gap: 10px;
  align-items: center;
  flex-wrap: wrap;
  border-top: 1px solid var(--border-soft);
  color: var(--text-secondary);
  font-size: 12px;
}

.annotation-summary .ant-btn {
  margin-left: auto;
}

.correct-answer {
  margin: 12px 0 0 !important;
  padding: 10px 12px;
  background: var(--warning-soft);
  border-radius: 8px;
}

.annot-alert {
  margin-bottom: 16px;
}

.annot-help {
  margin: 8px 0 0;
  color: var(--text-muted);
  font-size: 12px;
}



.snapshot-alert {
  margin-bottom: 16px;
}

.fallback-detail {
  padding: 20px 0;
  border-bottom: 1px solid var(--border-soft);
}

.report-fallback {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}

.report-fallback > div:last-child {
  grid-column: 1 / -1;
}

.llm-section {
  margin-top: 24px;
  padding: 20px;
  background: var(--surface-subtle);
  border: 1px solid var(--border-soft);
  border-radius: 12px;
  scroll-margin-top: 16px;
}

.llm-heading {
  display: flex;
  gap: 12px;
  align-items: flex-start;
  justify-content: space-between;
}

.section-eyebrow {
  color: var(--text-muted);
  font-size: 11px;
  letter-spacing: 0.06em;
}

.llm-heading h3 {
  margin: 5px 0 0;
  font-size: 17px;
}

.llm-description {
  margin: 14px 0 16px;
  color: var(--text-secondary);
  font-size: 12px;
  line-height: 1.65;
}

.llm-alert {
  margin-bottom: 12px;
}

.llm-result {
  padding: 16px;
  background: var(--surface);
  border: 1px solid var(--border-soft);
  border-radius: 10px;
}

.llm-result-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.llm-result h4 {
  margin: 0;
}

.llm-root {
  margin: 14px 0;
  font-size: 16px;
  line-height: 1.65;
}

.llm-actions {
  padding-left: 22px;
  line-height: 1.8;
}

.llm-note {
  color: var(--text-secondary);
  font-size: 12px;
  line-height: 1.6;
}

@media (max-width: 640px) {
  .detail-meta,
  .report-fallback {
    grid-template-columns: minmax(0, 1fr);
  }

  .report-fallback > div:last-child {
    grid-column: auto;
  }

  .llm-section {
    padding: 16px;
  }

  .llm-heading {
    flex-direction: column;
  }
}
.group-row { display:grid; align-items:center; grid-template-columns:minmax(0,1.2fr) minmax(0,1fr) 46px 124px 124px 70px; gap:10px; padding:10px 12px; font-size:13px; border-bottom:1px solid var(--border-soft); overflow-wrap:anywhere; }
.group-time { font-variant-numeric:tabular-nums; }
.group-time small { display:none; }
.group-row > :last-child { text-align:center; }
.group-row button { border:none; background:none; cursor:pointer; color:var(--blue-text); }
/* 同一页共用列宽。短列贴合最长值，日志与来源限制上限，多余空间等分到四处列间距。 */
@supports (grid-template-columns:subgrid) {
  @media (min-width:821px) {
    .record-list,.group-list {
      display:grid;
      justify-content:space-between;
      column-gap:clamp(14px,1.8vw,32px);
    }
    .record-list { grid-template-columns:max-content fit-content(20%) fit-content(54%) max-content max-content; }
    .group-list { grid-template-columns:fit-content(28%) fit-content(25%) max-content max-content max-content max-content; }
    .record-row,.group-row {
      grid-column:1/-1;
      grid-template-columns:subgrid;
      column-gap:normal;
    }
  }
}
@media(max-width:820px) {
  .group-row { grid-template-columns:repeat(2,minmax(0,1fr)); }
  .group-row.column-labels { display:none; }
  .group-time { grid-column:1/-1; color:var(--text-secondary); }
  .group-time small { display:inline; }
  .group-row button:last-child { grid-area:2/2; }
  .group-row button:last-child { text-align:left; padding:0; }
}
</style>
