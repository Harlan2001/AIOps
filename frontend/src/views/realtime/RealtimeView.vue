<script setup lang="ts">
import { recordBrief } from './recordBrief'
import { provideWatchlist } from '@/components/operations/useWatchlist'
import WatchStar from '@/components/operations/WatchStar.vue'
import LiveSamples from '@/components/operations/LiveSamples.vue'
import { account } from '@/stores/account'
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  CloudDownloadOutlined,
  DownOutlined,
  EditOutlined,
  FilterOutlined,
  PlusOutlined,
  ReloadOutlined,
  ThunderboltOutlined,
  UpOutlined,
} from '@ant-design/icons-vue'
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
import {
  SOURCE_LABELS,
  REALTIME_SOURCE_LABELS,
  logSourcesForPlatform,
  realtimeSourceLabelsForPlatform,
} from '@/constants/sources'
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
const liveSamplesRef = ref<InstanceType<typeof LiveSamples>>()
const sampleState = reactive({ checked: '', busy: false, collecting: false })

const following = computed(() => route.query.tab === 'following')
const { snapshot: watchSnapshot, reload: reloadWatchlist, pending: watchPending } = provideWatchlist()

const scope = ref<'live' | 'history'>('live')
const grouped = computed(() => route.query.group === '1')
const selectedGroup = computed(() => (grouped.value ? route.query.cluster : undefined))
const historyMode = computed(() => scope.value === 'history')
const anomalyOnly = ref(true)
const diagType = ref<string>()
const dates = ref<[string, string]>()
const status = ref<'success' | 'error'>()
const escalated = ref(false)
const expanded = ref(false)

const activeTopTab = computed<'following' | 'live' | 'history'>(() => {
  if (following.value) return 'following'
  return historyMode.value ? 'history' : 'live'
})

function switchTopTab(next: 'following' | 'live' | 'history') {
  if (next === activeTopTab.value) return
  refreshMenu.value = false
  if (next === 'following') {
    void router.replace({ name: 'realtime', query: { ...route.query, tab: 'following', id: undefined } })
    return
  }
  const history = next === 'history'
  void router.replace({
    name: 'realtime',
    query: {
      ...route.query,
      tab: undefined,
      group: history ? undefined : route.query.group,
      cluster: undefined,
      view: history ? 'history' : historyMode.value ? 'anomaly' : route.query.view,
      source: history !== historyMode.value ? undefined : source.value,
      page: history !== historyMode.value ? undefined : route.query.page,
      anomaly_only: history && historyMode.value ? route.query.anomaly_only : undefined,
      id: undefined,
    },
  })
}

const { summary, summaryDay, summaryError, summaryLoading, collectionWarning, loadSummary } =
  useMonitorSummary(platform.line)
const sessions = useConversations()

const metrics = computed(() => [
  { key: 'total', label: '今日异常', color: '#ff9f43', value: summary.value?.total, hint: '查看今天的实时异常记录' },
  { key: 'biz', label: '业务异常', color: '#78beff', value: summary.value?.biz, hint: '查看今天的业务异常' },
  { key: 'technical', label: '技术异常', color: '#4be3b5', value: summary.value?.technical, hint: '查看今天的数据库和技术日志异常' },
  { key: 'failed', label: '诊断失败', color: '#ff7b8e', value: summary.value?.failed, hint: '查看今天诊断执行失败的异常' },
].map(item => {
  const totalCount = summary.value?.total
  const ratio = totalCount && item.key !== 'total' && item.value != null ? item.value / totalCount : undefined
  return {
    ...item,
    ratio,
    note: item.key === 'total'
      ? `${formatBusinessDate(summaryDay.value)} · 实时诊断`
      : ratio == null ? '暂无占比' : `占今日异常 ${(ratio * 100).toFixed(1)}%`,
  }
}))

function refresh(background = false) {
  if (following.value) {
    void reloadWatchlist()
    return
  }
  if (account.enabled && !historyMode.value && !background) {
    void liveSamplesRef.value?.refresh(false)
  }
  void loadSummary()
  void load(background)
}

function collectSite() {
  void liveSamplesRef.value?.refresh(true)
}

function showToday(key: string) {
  const day = summaryDay.value
  void router.replace({
    name: 'realtime',
    query: {
      start_date: day,
      end_date: day,
      category: ['biz', 'technical'].includes(key) ? key : undefined,
      diag_status: key === 'failed' ? 'error' : undefined,
    },
  })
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
function trackReading(active: boolean) {
  readers.value += active ? 1 : -1
}
const refreshMenu = ref(false)
const refreshState = computed(() => {
  if (following.value) return '每 30 秒自动刷新已保存结果'
  if (historyMode.value) return '历史记录仅手动刷新'
  if (!autoRefresh.value) return '自动刷新已关闭'
  if (readers.value || cluster.value || page.value > 1 || detailOpen.value || annotModalOpen.value) return '自动刷新已暂停'
  return errorMsg.value ? '暂不可用 · 每分钟重试' : '每 10 秒自动刷新'
})

const headerSyncLabel = computed(() => {
  if (following.value) return sampleState.checked ? `${sampleState.checked} 采集 · 自动` : '等待采集'
  if (historyMode.value) return lastUpdated.value ? `${lastUpdated.value} 更新` : '历史查询'
  if (account.enabled && sampleState.checked) return `${sampleState.checked} 采样 · 自动`
  return lastUpdated.value ? `${lastUpdated.value} 更新 · 自动` : '尚未更新'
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
const hasFilters = computed(() =>
  Boolean(historyMode.value || source.value || diagClass.value || dates.value || extraCount.value || !anomalyOnly.value),
)
const emptyDescription = computed(() => (hasFilters.value ? '没有符合筛选条件的记录' : '当前平台暂无实时异常'))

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

const displayRows = computed(() =>
  (cluster.value?.records ?? items.value).map(item => ({
    item,
    brief: recordBrief(item.error_text, item.root_cause, ruleTypeLabel(item.diag_type, rules.value)),
  })),
)

function enterConversation(restart = false) {
  const row = detail.value
  if (!row || !rawText.value) return
  const snapshot = parsedResult.value
  sessions.openRecord(
    row.id,
    rawText.value,
    row.business_date || undefined,
    !restart && snapshot ? { ...snapshot, text: rawText.value, ldate: snapshot.ldate || row.business_date || '' } : undefined,
  )
  void router.push({
    name: 'diagnose',
    state: {
      originLabel: historyMode.value ? '诊断历史' : '实时监控',
      originPlatform: platform.platform,
      originThread: sessions.current.id,
    },
  })
}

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
  const field = (key: string) => (typeof q[key] === 'string' && q[key] ? (q[key] as string) : undefined)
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
  void router.replace({
    name: 'realtime',
    query: {
      group: grouped.value ? '1' : undefined,
      view: historyMode.value ? 'history' : anomalyOnly.value ? 'anomaly' : 'all',
      source: source.value,
      category: diagClass.value,
      diag_type: diagType.value,
      diag_status: status.value,
      escalated: escalated.value ? 'true' : undefined,
      annot_status: annotFilter.value,
      start_date: dates.value?.[0],
      end_date: dates.value?.[1],
      anomaly_only: historyMode.value && anomalyOnly.value ? 'true' : undefined,
      page: page.value > 1 ? String(page.value) : undefined,
    },
  })
}

const filterKey = computed(() => {
  const query = { ...route.query }
  delete query.id
  delete query.tab
  delete query.cluster
  delete query.group
  return JSON.stringify(query)
})

watch(
  filterKey,
  () => {
    if (route.name !== 'realtime') return
    readQuery()
    items.value = []
    total.value = 0
    lastUpdated.value = ''
    if (!following.value) void load(false)
  },
  { immediate: true },
)

watch(following, personal => {
  if (route.name !== 'realtime') return
  if (personal) void reloadWatchlist()
  else refresh()
})

watch(
  () => route.query.id,
  value => {
    if (route.name !== 'realtime') return
    const id = Number(value)
    if (Number.isSafeInteger(id) && id > 0) {
      detailOpen.value = true
      void loadDetail(id)
    } else if (detailOpen.value) {
      closeDetail()
    }
  },
  { immediate: true },
)

onMounted(() => {
  if (!following.value) void loadSummary()
  void loadRules()
  startTimer()
})

async function loadRules() {
  try {
    rules.value = (await getRules(platform.platform)).rules
  } catch {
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
        source: source.value,
        category: diagClass.value,
        diag_status: status.value,
        escalated: escalated.value || undefined,
        missing_type: diagType.value === '__missing__',
        annot_status: annotFilter.value,
        line: platform.line,
        history: historyMode.value,
        diag_type: diagType.value === '__missing__' ? undefined : diagType.value,
        start_date: dates.value?.[0],
        end_date: dates.value?.[1],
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
    if (
      !following.value &&
      !historyMode.value &&
      !readers.value &&
      !cluster.value &&
      !detailOpen.value &&
      !annotModalOpen.value &&
      autoRefresh.value &&
      page.value === 1 &&
      !loading.value &&
      !document.hidden &&
      Date.now() >= retryAfter
    ) {
      refresh(true)
    }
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

function toggleGrouped(enable: boolean) {
  void router.replace({
    name: 'realtime',
    query: { ...route.query, group: enable ? '1' : undefined, cluster: undefined },
  })
}

function openBatch() {
  const day = dates.value && dates.value[0] === dates.value[1] ? dates.value[0] : undefined
  void router.push({
    name: 'batch',
    query: { date: day, source: source.value },
    state: { originLabel: '诊断历史', originPlatform: platform.platform },
  })
}

const groups = computed(() => {
  const map = new Map<string, DiagLogItem[]>()
  for (const item of items.value) {
    const key = item.source && item.diag_type ? JSON.stringify([item.source, item.diag_type]) : String(item.id)
    const records = map.get(key) ?? []
    records.push(item)
    map.set(key, records)
  }
  return Array.from(map.values(), records => {
    const times = records.map(r => r.created_at).filter((t): t is string => !!t).sort()
    return { records, first: times[0], last: times[times.length - 1], id: String(records[0].id) }
  }).sort((a, b) => b.records.length - a.records.length)
})

const cluster = computed(() => groups.value.find(g => g.id === selectedGroup.value))

function chooseGroup(clusterId?: string) {
  void router.replace({ name: 'realtime', query: { ...route.query, cluster: clusterId } })
}

function resetFilters() {
  expanded.value = false
  void router.replace({
    name: 'realtime',
    query: {
      view: historyMode.value ? 'history' : undefined,
      group: grouped.value ? '1' : undefined,
    },
  })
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
    items.value = items.value.map(item => (item.id === target.id ? { ...item, ...changes } : item))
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
        <span class="sync-time">{{ headerSyncLabel }}</span>
        <!-- 全页唯一刷新控制位 -->
        <div class="refresh-control" role="group" aria-label="刷新控制" @keydown.esc="refreshMenu = false">
          <button
            type="button"
            class="monitor-refresh"
            :disabled="loading || summaryLoading || watchPending || (sampleState.busy && !sampleState.collecting)"
            aria-label="刷新实时监控"
            :title="refreshState"
            @click="refresh()"
          >
            <ReloadOutlined :spin="(loading && !backgroundLoading) || watchPending" />
          </button>
          <a-popover v-if="!following" v-model:open="refreshMenu" trigger="click" placement="bottomRight">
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
            <button
              type="button"
              class="refresh-settings"
              :aria-expanded="refreshMenu"
              :aria-label="'刷新设置，' + refreshState"
              :title="refreshState"
            >
              <i
                v-if="!historyMode"
                :class="{
                  active: autoRefresh && page === 1 && !cluster && !readers,
                  paused: autoRefresh && (page > 1 || !!cluster || readers > 0),
                }"
              />
              <DownOutlined />
            </button>
          </a-popover>
        </div>

        <a-button
          v-if="account.enabled && !historyMode"
          type="primary"
          size="small"
          :loading="sampleState.busy && sampleState.collecting"
          @click="collectSite"
        >
          <CloudDownloadOutlined />只读采集
        </a-button>

        <a-button
          v-if="historyMode && platform.current.features.includes('batch')"
          size="small"
          @click="openBatch"
        >
          按来源批量回放
        </a-button>
      </template>
    </PageHeader>

    <!-- 单排 3 Tab，彻底取消双排 Tab 叠罗汉 -->
    <nav class="view-tabs monitor-tabs" aria-label="监控范围">
      <button :aria-pressed="activeTopTab === 'following'" @click="switchTopTab('following')">
        我的关注<span v-if="watchSnapshot?.items.length" class="tab-badge">{{ watchSnapshot.items.length }}</span>
      </button>
      <button :aria-pressed="activeTopTab === 'live'" @click="switchTopTab('live')">异常监控</button>
      <button :aria-pressed="activeTopTab === 'history'" @click="switchTopTab('history')">诊断历史</button>

      <a-button
        v-if="following && account.enabled"
        size="small"
        class="tab-right-btn"
        :disabled="!watchSnapshot"
        @click="liveSamplesRef?.openAddWatch('service')"
      >
        <PlusOutlined />添加关注
      </a-button>
    </nav>

    <LiveSamples
      v-if="account.enabled && (!historyMode || following)"
      ref="liveSamplesRef"
      :following="following"
      @state="s => Object.assign(sampleState, s)"
    />

    <div v-else-if="following" class="surface-card offline-watch-tip">
      请在已登录的工作台中使用个人关注。离线模式不保存关注列表。
    </div>

    <template v-if="!following">
      <MonitorMetrics v-if="!historyMode" :metrics="metrics" :loading="summaryLoading && !summary" @select="showToday" />

      <a-alert
        v-if="summaryError && summaryError !== errorMsg"
        class="list-alert"
        type="warning"
        show-icon
        :message="summary ? summaryError + '，仍显示上次数据' : summaryError"
      >
        <template #action><a-button size="small" @click="loadSummary">重试</a-button></template>
      </a-alert>
      <a-alert v-else-if="collectionWarning" class="list-alert" type="warning" show-icon :message="collectionWarning" />

      <section class="monitor-panel">
        <div class="panel-title">
          <div class="panel-heading">
            <h2>
              {{ historyMode ? '诊断历史记录' : grouped ? '本页同类统计' : '实时诊断明细' }}
              <small>{{ (loading && !items.length) || (errorMsg && !items.length) ? '—' : `共 ${(grouped ? items.length : total).toLocaleString()} 条` }}</small>
            </h2>
            <div v-if="!historyMode" class="seg-pills" aria-label="列表展示方式">
              <button type="button" :aria-pressed="!grouped" @click="toggleGrouped(false)">明细列表</button>
              <button type="button" :aria-pressed="grouped" @click="toggleGrouped(true)">同类统计</button>
            </div>
          </div>

          <div class="filter-shortcuts">
            <button
              type="button"
              :aria-pressed="dates?.[0] === summaryDay && dates?.[1] === summaryDay"
              @click="dates = [summaryDay, summaryDay]; onFilterChange()"
            >
              今日
            </button>
            <a-checkbox v-model:checked="anomalyOnly" @change="onFilterChange">仅看异常</a-checkbox>
          </div>
        </div>

        <div class="filter-row">
          <a-select
            v-model:value="source"
            allow-clear
            show-search
            option-filter-prop="label"
            :options="sourceOptions"
            placeholder="全部来源"
            aria-label="来源"
            @change="onFilterChange"
          />
          <a-select
            v-model:value="diagClass"
            allow-clear
            :options="categories"
            placeholder="全部分类"
            aria-label="异常分类"
            @change="onFilterChange"
          />
          <a-range-picker
            v-model:value="dates"
            popup-class-name="monitor-calendar"
            value-format="YYYYMMDD"
            format="YYYY-MM-DD"
            :placeholder="['起始业务日期', '结束业务日期']"
            @change="onFilterChange"
          />
          <div class="filter-buttons">
            <a-button type="text" size="small" :aria-expanded="expanded" @click="expanded = !expanded">
              <FilterOutlined />更多筛选{{ extraCount ? ` (${extraCount})` : '' }}<UpOutlined v-if="expanded" /><DownOutlined v-else />
            </a-button>
            <a-button v-if="hasFilters" type="text" size="small" @click="resetFilters">重置</a-button>
          </div>
        </div>

        <div v-if="expanded" class="filter-row secondary">
          <a-select
            v-model:value="diagType"
            allow-clear
            show-search
            option-filter-prop="label"
            :options="ruleOptions"
            placeholder="全部诊断类型"
            aria-label="诊断类型"
            @change="onFilterChange"
          />
          <a-select
            v-model:value="status"
            allow-clear
            :options="[{ value: 'success', label: '诊断完成' }, { value: 'error', label: '诊断失败' }]"
            placeholder="全部诊断状态"
            aria-label="诊断状态"
            @change="onFilterChange"
          />
          <a-select
            v-model:value="annotFilter"
            allow-clear
            :options="annotOptions"
            placeholder="全部标注状态"
            aria-label="标注状态"
            @change="onFilterChange"
          />
          <a-checkbox v-model:checked="escalated" @change="onFilterChange">仅模型升级</a-checkbox>
        </div>

        <p v-if="historyMode" class="scope-note">包含当前平台的实时采集、手动诊断{{ platform.isIquant ? '' : '和批量回放' }}，按业务日期查询。</p>
        <p v-else-if="page > 1 && autoRefresh" class="scope-note">翻页时暂停自动刷新，返回第一页后恢复。</p>

        <a-alert
          v-if="errorMsg && items.length"
          type="warning"
          show-icon
          :message="errorMsg + '，仍显示上次成功获取的记录'"
          class="list-alert"
        />

        <StateBlock v-if="loading && !items.length && !errorMsg" loading :loading-rows="6" />
        <StateBlock
          v-else-if="errorMsg && !items.length"
          :error-title="summaryError === errorMsg ? '今日统计与诊断列表暂不可用' : '暂时无法加载列表'"
          :error="errorMsg"
          @retry="refresh()"
        />
        <a-empty v-else-if="!items.length" :description="emptyDescription">
          <a-button v-if="hasFilters" size="small" @click="resetFilters">清除筛选</a-button>
        </a-empty>

        <template v-else>
          <template v-if="grouped && !cluster">
            <p class="scope-note">按本页来源与诊断类型分组，各条记录保留独立结论。</p>
            <div class="group-list">
              <div class="group-row column-labels">
                <span>诊断类型</span><span>来源</span><span>记录数</span><span>首次记录</span><span>最近记录</span><span>操作</span>
              </div>
              <div v-for="group in groups" :key="group.id" class="group-row">
                <OverflowText
                  :text="ruleTypeLabel(group.records[0].diag_type, rules) || '未识别类型'"
                  @reading="trackReading"
                  @keydown.enter="chooseGroup(group.id)"
                />
                <OverflowText
                  :text="sourceLabel(group.records[0].source)"
                  @reading="trackReading"
                  @keydown.enter="chooseGroup(group.id)"
                />
                <span class="numeric-cell">{{ group.records.length }} 条</span>
                <span class="group-time"><small>首次 </small>{{ formatDateTime(group.first) }}</span>
                <span class="group-time"><small>最近 </small>{{ formatDateTime(group.last) }}</span>
                <button type="button" @click="chooseGroup(group.id)">查看明细</button>
              </div>
            </div>
            <p v-if="groups.length" class="group-insight">
              本页 {{ groups.length }} 组，共 {{ items.length }} 条。{{ ruleTypeLabel(groups[0].records[0].diag_type, rules) || '未识别类型' }} 组有 {{ groups[0].records.length }} 条，占本页 {{ ((groups[0].records.length / items.length) * 100).toFixed(1) }}%。
            </p>
          </template>

          <template v-else>
            <a-button v-if="cluster" size="small" style="margin-bottom: 10px" @click="chooseGroup()">返回同类统计</a-button>
            <div class="record-list">
              <div class="record-row column-labels" aria-hidden="true">
                <span>诊断时间</span>
                <span>来源</span>
                <span>服务与异常摘要</span>
                <span>分类</span>
                <span>标注</span>
                <span>操作</span>
              </div>
              <article
                v-for="{ item, brief } in displayRows"
                :key="item.id"
                class="record-row record"
                :class="{ active: detail?.id === item.id }"
                @click="openDetail(item)"
              >
                <div class="time">
                  <strong>{{ formatDateTime(item.created_at).split(' ').pop() }}</strong>
                  <small :title="'业务日期 ' + formatBusinessDate(item.business_date)">
                    {{ formatDateTime(item.created_at).split(' ')[0].slice(5) }}
                  </small>
                </div>

                <div class="origin">
                  <strong><OverflowText :text="sourceLabel(item.source)" @reading="trackReading" @keydown.enter="openDetail(item)" /></strong>
                  <small>{{ triggerLabels[item.trigger_type] || item.trigger_type }}</small>
                </div>

                <div class="summary" :title="[item.error_text, item.root_cause].filter(Boolean).join('\n')">
                  <div class="headline">
                    <WatchStar v-if="account.enabled && brief.service" :target="{ service: brief.service }" />
                    <span v-if="brief.service" class="service cell-text">{{ brief.service }}</span>
                    <strong class="cell-text">{{ brief.title }}</strong>
                  </div>
                  <small v-if="brief.note" class="cell-text">{{ brief.note }}</small>
                </div>

                <div class="kind">
                  <span class="kind-dot-wrap" :class="recordCategory(item)">
                    <i class="kind-dot" />{{ categoryLabel(recordCategory(item)) }}
                  </span>
                  <small v-if="item.escalated" class="esc-pill">模型</small>
                  <small v-if="item.diag_status === 'error'" class="failure">失败</small>
                </div>

                <div class="annot-col">
                  <span v-if="item.annot_status === 'correct'" class="annot-pill ok">已标正确</span>
                  <span v-else-if="item.annot_status === 'wrong'" class="annot-pill bad">已标错误</span>
                  <span v-else class="annot-muted">未标注</span>
                </div>

                <div class="actions">
                  <button type="button" @click.stop="openDetail(item)">详情</button>
                  <button type="button" @click.stop="openAnnot(item)">{{ item.annot_status ? '改标' : '标注' }}</button>
                </div>
              </article>
            </div>
          </template>

          <a-pagination
            v-if="!cluster && total > PAGE_SIZE"
            :current="page"
            :total="total"
            :page-size="PAGE_SIZE"
            :show-size-changer="false"
            show-less-items
            size="small"
            @change="changePage"
          />
        </template>
      </section>
    </template>

    <ResponsiveDrawer :open="detailOpen" title="诊断详情" :width="760" @close="closeDetail">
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
          <p v-if="detail.annot_status === 'wrong' && detail.correct_answer" class="correct-answer">
            <strong>人工正确答案：</strong>{{ detail.correct_answer }}
          </p>

          <div class="detail-actions">
            <a-button type="primary" size="small" :disabled="!rawText" @click="enterConversation()">
              {{ parsedResult ? '进入诊断会话' : '带入日志诊断' }}
            </a-button>
            <a-button v-if="parsedResult" size="small" :disabled="!rawText" @click="enterConversation(true)">重新诊断</a-button>
            <a-button size="small" type="text" @click="scrollToLlm"><ThunderboltOutlined />模型分析预览</a-button>
          </div>

          <div v-if="rawText" class="raw-log-box">
            <div class="raw-log-head">
              <span>原始报错</span>
              <a-button size="small" type="text" @click="copyLog">复制</a-button>
            </div>
            <pre>{{ rawText }}</pre>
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
              size="small"
              :loading="llmLoading"
              @click="onLlmToggle(true)"
            >
              <ThunderboltOutlined /> {{ llmEnabled ? '正在分析' : '使用大模型分析' }}
            </a-button>
            <a-button v-else size="small" @click="onLlmToggle(false)">关闭预览</a-button>
          </div>
          <p class="llm-description">仅在你点击后调用，可能耗时较长并消耗模型额度。结果只用于当前预览，不新增事件，也不覆盖历史诊断。</p>
          <a-alert v-if="llmNotice" type="info" show-icon :message="llmNotice" class="llm-alert" />
          <a-alert v-if="llmError" type="error" show-icon :message="llmError" class="llm-alert" />
          <a-skeleton v-if="llmLoading" active :paragraph="{ rows: 3 }" />
          <div v-if="llmAnswer" class="llm-result">
            <div class="llm-result-head">
              <h4>大模型判断</h4>
              <a-tag color="orange">置信度 {{ formatConfidence(llmAnswer.confidence) }}</a-tag>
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
.monitor-panel {
  background: var(--surface);
  border-radius: 10px;
  border: 1px solid var(--border);
  padding: 13px 15px;
}

.panel-title,
.panel-heading,
.filter-buttons,
.detail-actions,
.actions {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.panel-title {
  justify-content: space-between;
  margin-bottom: 12px;
}

.panel-title h2 {
  font-size: 13.5px;
  font-weight: 600;
  margin: 0;
}

.panel-title small {
  font-size: 11.5px;
  font-weight: 400;
  color: var(--text-muted);
  margin-left: 7px;
}

.scope-note {
  font-size: 12px;
  color: var(--text-secondary);
  margin: 0 0 10px;
}

.offline-watch-tip {
  padding: 20px;
  font-size: 12.5px;
  color: var(--text-secondary);
}

.tab-badge {
  display: inline-grid;
  place-items: center;
  min-width: 18px;
  height: 17px;
  padding: 0 5px;
  margin-left: 6px;
  border-radius: 99px;
  background: var(--accent-soft);
  color: var(--accent);
  font-size: 11px;
  font-weight: 600;
}

.tab-right-btn {
  margin-left: auto;
}

.sync-time {
  font-size: 11.5px;
  color: var(--text-muted);
}

.refresh-control {
  display: inline-flex;
  align-items: center;
  border-radius: 7px;
  background: var(--surface);
  border: 1px solid var(--border);
  overflow: hidden;
}

.refresh-control .monitor-refresh {
  border: 0;
  border-radius: 0;
  width: 28px;
  height: 27px;
}

.refresh-settings {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 27px;
  padding: 0 7px;
  border: 0;
  border-left: 1px solid var(--border-soft);
  background: transparent;
  color: var(--text-secondary);
  font-size: 10px;
  cursor: pointer;
}

.refresh-settings:hover {
  background: var(--surface-hover);
  color: var(--text-primary);
}

.refresh-settings i {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--text-muted);
}

.refresh-settings .active {
  background: var(--success);
}

.refresh-settings .paused {
  background: var(--accent);
}

.refresh-popover {
  width: 184px;
  font-size: 12.5px;
}

.refresh-popover div {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.refresh-popover small {
  display: block;
  margin-top: 7px;
  color: var(--text-muted);
  font-size: 11.5px;
}

.filter-shortcuts {
  display: flex;
  align-items: center;
  gap: 12px;
}

.filter-shortcuts button {
  color: var(--text-secondary);
  border: 1px solid var(--border);
  background: var(--surface-subtle);
  border-radius: 6px;
  height: 25px;
  padding: 0 9px;
  font-size: 12px;
  cursor: pointer;
}

.filter-shortcuts button:hover,
.filter-shortcuts button[aria-pressed="true"] {
  background: var(--surface-hover);
  border-color: var(--border-strong);
  color: var(--text-primary);
}

.filter-row {
  display: grid;
  grid-template-columns: minmax(120px, 1.25fr) minmax(110px, 0.9fr) minmax(220px, 1.7fr) auto;
  align-items: center;
  gap: 8px;
  margin-bottom: 11px;
}

.filter-row > * {
  min-width: 0;
}

.secondary {
  grid-template-columns: 2fr 1fr 1fr auto;
}

.list-alert {
  margin-bottom: 12px;
}

.record-list {
  border: 1px solid var(--border-soft);
  border-radius: 8px;
  overflow: hidden;
}

.record-row {
  display: grid;
  align-items: center;
  grid-template-columns: 80px 118px minmax(0, 1fr) 86px 76px 78px;
  gap: 12px;
  padding: 9px 12px;
  font-size: 12px;
}

.record-row > div {
  min-width: 0;
}

.column-labels {
  background: var(--surface-subtle);
  color: var(--text-muted);
  font-size: 11.5px;
  padding-block: 7px;
}

.record {
  cursor: pointer;
  border-top: 1px solid var(--border-soft);
  transition: background 120ms ease;
}

.record:hover,
.record.active {
  background: var(--surface-subtle);
}

.record strong,
.record small {
  display: block;
  line-height: 18px;
  white-space: nowrap;
}

.record strong {
  font-weight: 500;
  color: var(--text-primary);
}

.record small {
  margin-top: 2px;
  font-size: 11px;
  color: var(--text-muted);
}

.time {
  font-variant-numeric: tabular-nums;
}

.headline {
  display: flex;
  align-items: center;
  gap: 7px;
  min-width: 0;
}

.service {
  max-width: 34%;
  flex: none;
  color: var(--text-secondary);
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: 99px;
  padding: 0 7px;
  font-size: 11px;
  line-height: 18px;
}

.record .summary strong {
  font-weight: 550;
  font-size: 12.5px;
}

.kind {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 3px;
}

.kind-dot-wrap {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 12px;
  color: var(--text-secondary);
}

.kind-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--text-muted);
}

.kind-dot-wrap.biz .kind-dot { background: var(--danger); }
.kind-dot-wrap.technical .kind-dot { background: var(--success); }
.kind-dot-wrap.other .kind-dot { background: var(--blue-text); }

.esc-pill {
  display: inline-block !important;
  margin-top: 0 !important;
  padding: 0 5px;
  border-radius: 4px;
  background: var(--accent-soft);
  color: var(--accent) !important;
  font-size: 10px !important;
  line-height: 15px !important;
}

.failure {
  color: var(--danger) !important;
}

.annot-pill {
  display: inline-block;
  padding: 1px 7px;
  border-radius: 5px;
  font-size: 11px;
  font-weight: 500;
}

.annot-pill.ok {
  background: var(--success-soft);
  color: var(--success);
}

.annot-pill.bad {
  background: var(--danger-soft);
  color: var(--danger);
}

.annot-muted {
  color: var(--text-muted);
  font-size: 11.5px;
}

.actions,
.record-row.column-labels span:last-child {
  justify-content: flex-end;
  text-align: right;
}

.actions {
  flex-wrap: nowrap;
  gap: 10px;
}

.actions button {
  padding: 2px 0;
  color: var(--blue-text);
  background: none;
  border: 0;
  cursor: pointer;
  font-size: 12px;
}

.actions button:last-child {
  color: var(--text-secondary);
}

.actions button:hover {
  color: var(--accent);
}

.monitor-panel :deep(.ant-pagination) {
  display: flex;
  justify-content: flex-end;
  margin: 14px 0 0;
}

.group-list {
  border: 1px solid var(--border-soft);
  border-radius: 8px;
  overflow: hidden;
}

.group-row {
  display: grid;
  align-items: center;
  grid-template-columns: minmax(0, 1.3fr) minmax(0, 1fr) 68px 124px 124px 72px;
  gap: 10px;
  padding: 8px 12px;
  font-size: 12px;
  border-top: 1px solid var(--border-soft);
}

.group-row.column-labels {
  border-top: 0;
}

.group-row button {
  border: 0;
  background: none;
  cursor: pointer;
  color: var(--blue-text);
  text-align: right;
}

.group-row button:hover {
  color: var(--accent);
}

.group-insight {
  margin: 10px 0 0;
  font-size: 12px;
  color: var(--text-secondary);
}

.detail-summary {
  margin-bottom: 16px;
  padding: 14px 16px;
  background: var(--surface-subtle);
  border: 1px solid var(--border);
  border-radius: 10px;
}

.detail-title-row {
  display: flex;
  gap: 10px;
  align-items: flex-start;
  justify-content: space-between;
}

.detail-source {
  color: var(--text-muted);
  font-size: 11.5px;
}

.detail-title-row h2 {
  margin: 3px 0 10px;
  font-size: 16px;
  font-weight: 600;
}

.detail-meta {
  display: grid;
  margin: 0 0 10px;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
  font-size: 12px;
}

.detail-meta dt,
.report-fallback dt {
  margin-bottom: 2px;
  color: var(--text-muted);
  font-size: 11px;
}

.detail-meta dd,
.report-fallback dd {
  margin: 0;
  color: var(--text-primary);
  overflow-wrap: anywhere;
}

.annotation-summary {
  display: flex;
  padding-top: 10px;
  gap: 8px;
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
  margin: 10px 0 0 !important;
  padding: 8px 10px;
  background: var(--accent-soft);
  border-radius: 7px;
  font-size: 12px;
}

.detail-actions {
  margin-top: 12px;
}

.raw-log-box {
  margin-top: 12px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--code-bg);
  overflow: hidden;
}

.raw-log-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 5px 10px;
  border-bottom: 1px solid var(--border-soft);
  font-size: 11.5px;
  color: var(--text-muted);
}

.raw-log-box pre {
  margin: 0;
  padding: 10px;
  font-size: 12px;
  line-height: 1.55;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  max-height: 180px;
  overflow: auto;
}

.snapshot-alert,
.annot-alert,
.llm-alert {
  margin-bottom: 12px;
}

.annot-help {
  margin: 6px 0 0;
  color: var(--text-muted);
  font-size: 12px;
}

.fallback-detail {
  padding: 14px 0;
  border-bottom: 1px solid var(--border-soft);
}

.report-fallback {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.llm-section {
  margin-top: 16px;
  padding: 14px 16px;
  background: var(--surface-subtle);
  border: 1px solid var(--border);
  border-radius: 10px;
}

.llm-heading {
  display: flex;
  gap: 10px;
  align-items: flex-start;
  justify-content: space-between;
}

.section-eyebrow {
  color: var(--text-muted);
  font-size: 10.5px;
}

.llm-heading h3 {
  margin: 2px 0 0;
  font-size: 14px;
}

.llm-description {
  margin: 10px 0 12px;
  color: var(--text-secondary);
  font-size: 12px;
  line-height: 1.55;
}

.llm-result {
  padding: 12px 14px;
  background: var(--surface);
  border: 1px solid var(--border-soft);
  border-radius: 8px;
}

.llm-result-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.llm-result h4 {
  margin: 0;
  font-size: 13px;
}

.llm-root {
  margin: 10px 0;
  font-size: 13.5px;
  line-height: 1.6;
}

.llm-actions {
  padding-left: 20px;
  line-height: 1.7;
  font-size: 12.5px;
}

.llm-note {
  color: var(--text-secondary);
  font-size: 12px;
}

@media (max-width: 960px) {
  .filter-row:not(.secondary) {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .column-labels {
    display: none;
  }

  .record-row {
    grid-template-columns: minmax(0, 1fr) auto;
    gap: 6px 10px;
  }

  .summary {
    grid-column: 1 / -1;
  }
}

@media (max-width: 620px) {
  .sync-time {
    display: none;
  }
}
</style>
