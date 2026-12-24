<script setup lang="ts">
import { monitoringError } from '@/api/client'
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  BarChartOutlined,
  CheckCircleOutlined,
  CloseCircleOutlined,
  ReloadOutlined,
  TableOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons-vue'
import * as echarts from 'echarts'
import type { EChartsOption } from 'echarts'
import { getRules } from '@/api/meta'
import { getDiagnosisStats } from '@/api/diagnoses'
import OperationsSummary from '@/components/operations/OperationsSummary.vue'
import { account } from '@/stores/account'
import BusinessOverview from './BusinessOverview.vue'
import InspectionPanel from './InspectionPanel.vue'
import BaseChart from '@/components/BaseChart.vue'
import PageHeader from '@/components/PageHeader.vue'
import MonitorMetrics from '@/components/MonitorMetrics.vue'
import { REALTIME_SOURCE_LABELS, SOURCE_LABELS } from '@/constants/sources'
import { formatBusinessDate, formatPercent } from '@/utils/diagnosis'
import { categoryLabel, lastDays, localDay, precedingPeriod } from '@/utils/monitoring'
import { ruleTypeLabel } from '@/utils/label'
import { usePlatformStore } from '@/stores/platform'
import type { DiagStats, RuleItem } from '@/types/contract'

const route = useRoute()
const router = useRouter()
const platform = usePlatformStore()
const opsSummaryRef = ref<InstanceType<typeof OperationsSummary>>()
const bizOverviewRef = ref<InstanceType<typeof BusinessOverview>>()
const inspPanelRef = ref<InstanceType<typeof InspectionPanel>>()
const opsState = reactive({ checked: '', busy: false })

const rules = ref<RuleItem[]>([])
const stats = ref<DiagStats>()
const loading = ref(false)
const error = ref('')
const lastUpdated = ref('')
const colors = ['#ff9f43', '#78beff', '#4be3b5', '#ff7b8e', '#b99cff', '#8e99a8']
const showStats = computed(() => route.query.tab === 'stats' || !!route.query.start_date)

function switchView(nextStats: boolean) {
  if (nextStats === showStats.value) return
  void router.replace({ name: 'dashboard', query: nextStats ? { tab: 'stats' } : {} })
}

const custom = computed<[string, string] | undefined>(() => {
  const { start_date: start, end_date: end } = route.query
  if (typeof start === 'string' && typeof end === 'string' && /^\d{8}$/.test(start) && /^\d{8}$/.test(end) && start <= end) {
    return [start, end]
  }
  return undefined
})
const interval = ref<[string, string]>(lastDays(7))
const previous = ref<DiagStats>()
const comparison = computed(() => precedingPeriod(interval.value))
const dayCount = computed(() => {
  const [first, last] = interval.value.map(day => Date.parse(formatBusinessDate(day)))
  return Math.round((last - first) / 86400000) + 1
})
const dailyAverage = computed(() => (stats.value && dayCount.value ? stats.value.total / dayCount.value : 0))
const lastRecorded = computed(() => stats.value?.by_date.filter(row => row.key && row.count > 0).slice(-1)[0]?.key)
const rankTable = ref(!!history.state?.rankTable)
watch(rankTable, value => history.replaceState({ ...history.state, rankTable: value }, ''))
const incomplete = computed(() => interval.value[1] >= localDay())
const number = (count: number) => count.toLocaleString('zh-CN')
const signed = (count: number) => (count > 0 ? '+' : '') + number(count)
let generation = 0

function chooseDates(value?: [string, string] | null) {
  void router.replace({ name: 'dashboard', query: { tab: 'stats', start_date: value?.[0], end_date: value?.[1] } })
}

async function refresh() {
  if (!showStats.value) {
    void opsSummaryRef.value?.load()
    void bizOverviewRef.value?.reload()
    void inspPanelRef.value?.refresh()
    return
  }
  const request = ++generation
  const dates = custom.value ?? lastDays(7)
  if (dates.join() !== interval.value.join()) {
    stats.value = undefined
    previous.value = undefined
    lastUpdated.value = ''
  }
  interval.value = dates
  loading.value = true
  error.value = ''
  try {
    const [response, prior] = await Promise.all([
      getDiagnosisStats(...dates, platform.line),
      getDiagnosisStats(...comparison.value, platform.line).catch(() => undefined),
    ])
    if (request !== generation) return
    stats.value = response
    previous.value = prior
    lastUpdated.value = new Date().toLocaleTimeString('zh-CN', { hour12: false })
  } catch (cause) {
    if (request === generation) {
      error.value = monitoringError(cause, '统计数据加载失败，请稍后重试。') + (stats.value ? '仍显示上次统计结果。' : '')
    }
  } finally {
    if (request === generation) loading.value = false
  }
}

watch(
  () => route.fullPath,
  () => {
    if (route.name === 'dashboard' && showStats.value) void refresh()
  },
  { immediate: true },
)

onMounted(async () => {
  try {
    rules.value = (await getRules(platform.platform)).rules
  } catch {
    rules.value = []
  }
})

function drill(filters: Record<string, string | undefined> = {}) {
  if (!stats.value || loading.value) return
  void router.push({
    name: 'realtime',
    state: { originLabel: '运维总览', originPlatform: platform.platform },
    query: {
      view: 'history',
      anomaly_only: 'true',
      start_date: interval.value?.[0],
      end_date: interval.value?.[1],
      ...filters,
    },
  })
}

const peak = computed(() =>
  stats.value?.by_date
    .filter(row => row.key)
    .reduce<{ key?: string | null; count: number } | undefined>((best, row) => (!best || row.count > best.count ? row : best), undefined),
)
const topShare = computed(() => {
  if (!stats.value?.total || !types.value.length) return ''
  const top = types.value.slice(0, 3)
  const count = top.reduce((sum, row) => sum + row.count, 0)
  return `前 ${top.length} 类共 ${number(count)} 条，占全部记录的 ${formatPercent(count / stats.value.total)}。`
})
const comparisonNote = computed(() => {
  if (incomplete.value) return '含未结束日期，暂不计算增幅'
  if (!previous.value || !stats.value) return loading.value ? '正在比较' : '前期数据不可用'
  if (!previous.value.total) return `前期 0 条 · 相差 ${number(stats.value.total)} 条`
  const diff = stats.value.total - previous.value.total
  const percent = Math.abs((diff / previous.value.total) * 100).toFixed(1)
  return `前期 ${number(previous.value.total)} 条 · ${diff === 0 ? '持平' : (diff > 0 ? '↑ ' : '↓ ') + percent + '%'}`
})

const metrics = computed(() => {
  const top = rankRows.value[0]
  const focus = sources.value[0]
  const totalCount = stats.value?.total
  return [
    {
      key: 'total',
      label: '异常诊断',
      value: totalCount,
      color: colors[0],
      hint: '查看本期异常诊断记录',
      note: comparisonNote.value,
      points: days.value.length <= 14 ? days.value.map(d => d.count) : undefined,
    },
    {
      key: 'peak',
      label: '单日峰值',
      value: peak.value?.count,
      color: colors[1],
      hint: '查看峰值当天的记录',
      points: days.value.length <= 14 ? days.value.map(d => d.count) : undefined,
      note: peak.value?.key ? formatBusinessDate(peak.value.key) : '暂无记录',
    },
    {
      key: 'first',
      label: '最高频问题',
      value: top?.value,
      color: colors[3],
      hint: top?.label || '暂无记录',
      ratio: top && totalCount ? top.value / totalCount : undefined,
      note: top && totalCount ? `${top.label} · ${formatPercent(top.value / totalCount)}` : '暂无记录',
    },
    {
      key: 'source',
      label: '首要来源占比',
      value: focus && totalCount ? formatPercent(focus.value / totalCount) : undefined,
      color: colors[2],
      hint: focus?.label || '暂无来源统计',
      ratio: focus && totalCount ? focus.value / totalCount : undefined,
      note: focus ? `${focus.label} · ${focus.value} 条` : '暂无来源统计',
    },
  ]
})

function metricClick(key: string) {
  if (key === 'first') selectType(0)
  else if (key === 'peak' && peak.value?.key) drill({ start_date: peak.value.key, end_date: peak.value.key })
  else if (key === 'source' && sources.value[0]) drill({ source: sources.value[0].key })
  else drill()
}

const days = computed(() => {
  const rows = (stats.value?.by_date ?? []).filter(row => row.key && /^\d{8}$/.test(row.key))
  if (!interval.value || !rows.length) return rows
  const [start, end] = interval.value
  const cursor = new Date(formatBusinessDate(start) + 'T12:00:00')
  const counts = new Map(rows.map(row => [row.key, row.count]))
  const result = []
  while (localDay(cursor) <= end) {
    if (result.length >= 366) return rows
    const key = localDay(cursor)
    result.push({ key, count: counts.get(key) ?? null })
    cursor.setDate(cursor.getDate() + 1)
  }
  return result
})

const trendRows = computed(() => {
  const prior = new Map(previous.value?.by_date.map(row => [row.key, row.count]))
  return days.value.map(row => {
    const date = new Date(formatBusinessDate(row.key) + 'T12:00:00')
    date.setDate(date.getDate() - dayCount.value)
    const key = localDay(date)
    return {
      label: formatBusinessDate(row.key),
      value: row.count,
      prior: !row.key || row.key >= localDay() ? undefined : prior.get(key),
      priorLabel: formatBusinessDate(key),
    }
  })
})

const types = computed(() => stats.value?.top_types ?? [])
const rankRows = computed(() => types.value.map(row => ({ label: ruleTypeLabel(row.key, rules.value), value: row.count })))
const categoryColors: Record<string, string> = {
  biz: colors[0],
  technical: colors[2],
  other: colors[1],
  noise: colors[5],
  unknown: colors[3],
}
const groups = computed(() => {
  const rows = stats.value?.by_category ?? stats.value?.by_class ?? []
  if (!rows.length) return []
  const counts = new Map<string, number>()
  for (const row of rows) {
    const key = row.key === 'ora' ? 'technical' : row.key || 'unknown'
    counts.set(key, (counts.get(key) ?? 0) + row.count)
  }
  const keys = new Set(['biz', 'technical', 'other', ...counts.keys()])
  return Array.from(keys, key => {
    const value = counts.get(key) ?? 0
    const share = value / (stats.value?.total || 1)
    return {
      key,
      value,
      label: categoryLabel(key),
      color: categoryColors[key] ?? colors[5],
      percent: formatPercent(share, share === 0 || share === 1 ? 0 : 1),
    }
  })
})
const priorSources = computed(() => new Map(previous.value?.by_source?.map(row => [row.key, row.count])))
const sources = computed(() =>
  (stats.value?.by_source ?? []).map((row, i) => ({
    delta: !incomplete.value && previous.value?.total && previous.value.by_source
      ? row.count - (priorSources.value.get(row.key) ?? 0)
      : undefined,
    key: row.key || '',
    value: row.count,
    color: colors[i % colors.length],
    label: REALTIME_SOURCE_LABELS[row.key ?? ''] ?? SOURCE_LABELS[row.key ?? ''] ?? ruleTypeLabel(row.key, rules.value),
  })),
)

function selectDay(index: number) {
  const day = days.value[index]?.key
  if (day) drill({ start_date: day, end_date: day })
}

function selectType(index: number) {
  if (types.value[index]) drill({ diag_type: types.value[index].key || '__missing__' })
}

const base = {
  animation: !window.matchMedia('(prefers-reduced-motion: reduce)').matches,
  animationDuration: 350,
  textStyle: { color: '#d6d6d6', fontFamily: 'Segoe UI, Microsoft YaHei, sans-serif' },
  tooltip: {
    trigger: 'axis' as const,
    confine: true,
    renderMode: 'richText' as const,
    backgroundColor: '#1f1f1f',
    borderColor: '#363636',
    textStyle: { color: '#f3f3f3' },
  },
}

const trend = computed<EChartsOption>(() => ({
  ...base,
  grid: { top: 40, left: 42, right: 24, bottom: 28 },
  xAxis: {
    type: 'category',
    boundaryGap: false,
    data: trendRows.value.map(row => row.label),
    axisLabel: {
      color: '#9c9c9c',
      hideOverlap: true,
      formatter: (label: string) => (interval.value && days.value.length <= 31 ? label.slice(5).replace('-', '/') : label),
    },
    axisLine: { show: false },
    axisTick: { show: false },
  },
  yAxis: {
    type: 'value',
    minInterval: 1,
    splitNumber: 4,
    axisLabel: { color: '#7b7b7b' },
    splitLine: { lineStyle: { type: 'dashed', color: '#242424' } },
  },
  legend: { show: !!previous.value, top: 0, left: 16, textStyle: { color: '#9c9c9c', fontSize: 11.5 }, selectedMode: false },
  series: [
    {
      type: 'line',
      name: '本期（条）',
      smooth: 0.4,
      z: 3,
      symbol: 'circle',
      symbolSize: 6,
      showAllSymbol: days.value.length <= 14,
      itemStyle: { color: '#ff9f43', borderColor: '#161616', borderWidth: 2 },
      lineStyle: { width: 2.2, color: '#ff9f43' },
      areaStyle: {
        color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
          { offset: 0, color: 'rgba(255, 159, 67, 0.28)' },
          { offset: 1, color: 'rgba(255, 159, 67, 0)' },
        ]),
      },
      label: { show: days.value.length <= 10, position: 'top', color: '#e3e3e3', fontSize: 11 },
      data: trendRows.value.map(row => row.value),
    },
    {
      type: 'line',
      name: '前期（条）',
      smooth: 0.4,
      silent: true,
      symbol: 'none',
      lineStyle: { width: 1.4, type: 'dashed', color: 'rgba(120, 190, 255, 0.5)' },
      data: trendRows.value.map(row => row.prior ?? null),
    },
  ],
}))
</script>

<template>
  <div class="page-shell overview monitor-view">
    <PageHeader title="运维总览">
      <template #extra>
        <template v-if="!showStats">
          <a-button
            v-if="bizOverviewRef?.hasSummary"
            size="small"
            :loading="bizOverviewRef?.reading"
            @click="bizOverviewRef?.preview('text')"
          >
            巡检日报与复盘
          </a-button>
          <a-button
            v-if="bizOverviewRef?.hasSummary"
            size="small"
            :loading="bizOverviewRef?.reading"
            @click="bizOverviewRef?.preview('handover')"
          >
            交接班清单
          </a-button>
          <span v-if="opsState.checked" class="sync-note">{{ opsState.checked }} 更新</span>
        </template>
        <a-range-picker
          v-else
          :value="interval"
          :allow-clear="!!custom"
          popup-class-name="monitor-calendar"
          value-format="YYYYMMDD"
          format="YYYY-MM-DD"
          size="small"
          title="按业务日期筛选，清除自定义日期恢复近 7 天"
          @change="chooseDates"
        />
        <!-- 全页唯一刷新控制 -->
        <button
          type="button"
          class="monitor-refresh"
          :disabled="loading || opsState.busy || bizOverviewRef?.loading"
          aria-label="刷新总览"
          title="刷新当前总览视图"
          @click="refresh"
        >
          <ReloadOutlined :spin="loading || opsState.busy" />
        </button>
      </template>
    </PageHeader>

    <nav class="view-tabs" aria-label="总览视图">
      <button :aria-pressed="!showStats" @click="switchView(false)">今日态势</button>
      <button :aria-pressed="showStats" @click="switchView(true)">历史统计分析</button>
    </nav>

    <template v-if="!showStats">
      <OperationsSummary v-if="account.enabled" ref="opsSummaryRef" @state="s => Object.assign(opsState, s)" />
      <!-- 真实登录模式下仅当模拟快照生效时才展开旧离线业务面板，避免 3 块重复堆叠 -->
      <BusinessOverview ref="bizOverviewRef" :hide-in-live="account.enabled" />
      <InspectionPanel v-if="!account.enabled" ref="inspPanelRef" />
    </template>

    <template v-else>
      <div class="scope">
        <span>{{ custom ? '自定义业务日期' : '近 7 天' }} · 含手动诊断{{ platform.isIquant ? '' : '和回放' }} · 对比 {{ formatBusinessDate(comparison[0]) }} 至 {{ formatBusinessDate(comparison[1]) }}</span>
        <span v-if="lastUpdated">{{ interval[0] <= localDay() && interval[1] >= localDay() ? '含今日未完数据 · ' : '' }}更新于 {{ lastUpdated }}</span>
      </div>
      <a-alert v-if="error" type="warning" show-icon :message="error">
        <template #action><a-button size="small" @click="refresh">重试</a-button></template>
      </a-alert>
      <MonitorMetrics :metrics="metrics" :loading="loading" @select="metricClick" />
      <div v-if="stats || loading" class="charts">
        <section>
          <h2>异常趋势 <small v-if="days.length > 1 && days.every(d => d.count != null)" class="mean">日均 {{ dailyAverage.toFixed(1) }} 条</small></h2>
          <BaseChart
            :option="trend"
            :rows="trendRows"
            title="异常趋势"
            :loading="loading"
            :height="214"
            empty-text="当前范围暂无带业务日期的异常"
            @select="selectDay"
          />
          <p v-if="stats" class="panel-note">
            本期 {{ number(stats.total) }} 条<span v-if="previous && !incomplete">，较前期{{ stats.total === previous.total ? '持平' : (stats.total > previous.total ? '多 ' : '少 ') + number(Math.abs(stats.total - previous.total)) + ' 条' }}</span>。{{ comparisonNote }}。<span v-if="days.some(d => d.count == null)">缺少日值的日期留空。</span>
          </p>
          <p v-if="lastRecorded && lastRecorded < interval[1]" class="gap-warning">最近有记录的业务日为 {{ formatBusinessDate(lastRecorded) }}，之后未收到异常记录。</p>
        </section>

        <section>
          <h2>高频问题</h2>
          <button v-if="rankRows.length" class="rank-toggle" @click="rankTable = !rankTable">
            <TableOutlined v-if="!rankTable" /><BarChartOutlined v-else />{{ rankTable ? '查看图表' : '数据表' }}
          </button>
          <a-skeleton v-if="!stats && loading" active />
          <a-empty v-else-if="!rankRows.length" description="当前范围暂无诊断类型" />
          <div v-else class="ranking" :class="{ 'as-table': rankTable }">
            <div v-if="rankTable" class="rank-head"><span>排名</span><span>问题类型</span><span>记录数</span><span>占比</span></div>
            <button
              v-for="(row, i) in rankTable ? rankRows : rankRows.slice(0, 4)"
              :key="i"
              type="button"
              :title="row.label"
              :style="{ '--rank': i === 0 ? '#ff7b8e' : '#ff9f43' }"
              @click="selectType(i)"
            >
              <b>{{ String(i + 1).padStart(2, '0') }}</b>
              <span class="rank-name">{{ row.label }}</span>
              <strong>{{ number(row.value) }}</strong>
              <small>{{ formatPercent(row.value / (stats?.total || 1)) }}</small>
              <span v-if="!rankTable" class="rank-line"><i :style="{ width: (row.value / rankRows[0].value) * 100 + '%' }"></i></span>
            </button>
          </div>
          <p v-if="topShare" class="panel-note">{{ topShare }}</p>
        </section>

        <section>
          <h2>异常分类</h2>
          <a-skeleton v-if="!stats && loading" active />
          <a-empty v-else-if="!groups.length" description="当前范围暂无分类数据" />
          <div v-else class="category-panel">
            <div class="composition" aria-label="各类异常占比">
              <button
                v-for="row in groups.filter(group => group.value)"
                :key="row.key"
                type="button"
                :title="row.label + ' · ' + row.percent"
                :aria-label="row.label + ' ' + row.percent"
                :style="{ flex: row.value, background: row.color }"
                @click="drill({ category: row.key })"
              />
            </div>
            <div class="legend">
              <button
                v-for="row in groups"
                :key="row.key"
                type="button"
                :disabled="!row.value"
                :style="{ '--category': row.color }"
                @click="drill({ category: row.key })"
              >
                <span><i></i>{{ row.label }}</span>
                <strong>{{ row.percent }}</strong>
                <small>{{ row.value.toLocaleString('zh-CN') }} 条</small>
              </button>
            </div>
          </div>
        </section>

        <section>
          <h2>异常来源 <small>{{ platform.isIquant ? '按采集时的日志类型或事件来源' : '按记录来源' }}</small></h2>
          <a-skeleton v-if="!stats && loading" active />
          <a-empty v-else-if="!sources.length" :description="stats?.by_source ? '当前范围暂无来源数据' : '后端未返回来源分布，请检查服务版本'" />
          <div v-else class="sources">
            <div class="source-head"><span>来源</span><span>本期</span><span>占比</span><span>较前期</span></div>
            <button v-for="row in sources" :key="row.key" type="button" :title="row.label" @click="drill({ source: row.key })">
              <span class="source-name"><i :style="{ background: row.color }"></i>{{ row.label }}</span>
              <strong>{{ row.value.toLocaleString('zh-CN') }}</strong>
              <small>{{ formatPercent(row.value / (stats?.total || 1)) }}</small>
              <span class="delta" :class="{ more: (row.delta ?? 0) > 0, less: (row.delta ?? 0) < 0 }">
                {{ row.delta == null ? '—' : signed(row.delta) }}
              </span>
            </button>
          </div>
        </section>
      </div>

      <div v-if="stats" class="quality">
        <h2>诊断执行</h2>
        <button type="button" :disabled="!stats.total" @click="drill({ diag_status: 'success' })">
          <CheckCircleOutlined />诊断成功率 <strong>{{ stats.total ? formatPercent(1 - stats.abnormal_rate) : '—' }}</strong>
        </button>
        <button type="button" @click="drill({ diag_status: 'error' })">
          <CloseCircleOutlined />诊断失败 <strong>{{ number(stats.abnormal) }}</strong>
        </button>
        <button type="button" @click="drill({ escalated: 'true' })">
          <ThunderboltOutlined />模型升级 <strong>{{ number(stats.escalated) }}</strong>
        </button>
      </div>
    </template>
  </div>
</template>

<style scoped>
.sync-note {
  font-size: 11.5px;
  color: var(--text-muted);
}

.scope,
.quality,
.quality button {
  display: flex;
  gap: 10px;
  align-items: center;
  flex-wrap: wrap;
}

:is(.charts, .quality) button {
  color: var(--text-secondary);
  cursor: pointer;
  background: transparent;
  border: 0;
  border-radius: 6px;
}

:is(.charts, .quality) button:hover {
  background: var(--surface-hover);
  color: var(--text-primary);
}

.scope {
  justify-content: space-between;
  margin-bottom: 12px;
  gap: 5px 14px;
  font-size: 11.5px;
  color: var(--text-muted);
}

.ant-alert {
  margin-bottom: 12px;
}

.charts {
  display: grid;
  grid-template-columns: minmax(0, 1.15fr) minmax(0, 1fr);
  gap: 12px;
}

.charts > section {
  background: var(--surface);
  border: 1px solid var(--border);
  padding: 13px 15px;
  border-radius: 10px;
  min-width: 0;
  position: relative;
}

h2 {
  font-size: 13.5px;
  font-weight: 600;
  margin: 0 0 11px;
  line-height: 22px;
}

h2 small {
  font-size: 11.5px;
  margin-left: 6px;
  font-weight: 400;
  color: var(--text-muted);
}

.gap-warning {
  color: var(--accent);
  font-size: 11.5px;
  margin: 6px 0 0;
}

.rank-toggle {
  position: absolute;
  right: 14px;
  top: 12px;
  padding: 3px 7px;
  display: flex;
  gap: 5px;
  align-items: center;
  font-size: 12px;
}

.ranking {
  max-height: 240px;
  overflow: auto;
  scrollbar-width: thin;
}

.ranking button,
.rank-head {
  display: grid;
  grid-template-columns: 28px minmax(0, 1fr) 50px 52px;
  align-items: center;
  gap: 4px 10px;
  width: 100%;
  min-height: 46px;
  padding: 6px 6px 6px 0;
  text-align: left;
  color: var(--text-primary);
  font-size: 12.5px;
}

.ranking b {
  font-size: 11.5px;
  font-variant-numeric: tabular-nums;
  color: var(--rank);
  background: var(--surface-subtle);
  border-radius: 6px;
  padding: 4px 0;
  text-align: center;
  grid-row: span 2;
}

.rank-name {
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

.ranking small {
  text-align: right;
  font-size: 11.5px;
  color: var(--text-muted);
}

.rank-line {
  grid-column: 2 / -1;
  display: block;
  height: 4px;
  background: #262626;
  border-radius: 99px;
}

.rank-line i {
  display: block;
  min-width: 3px;
  border-radius: inherit;
  height: 100%;
  background: var(--rank);
}

.rank-head {
  min-height: 28px;
  font-size: 11.5px;
  color: var(--text-muted);
  border-bottom: 1px solid var(--border);
}

.rank-head span:nth-last-child(-n + 2) {
  text-align: right;
}

.as-table button {
  min-height: 34px;
}

.as-table b {
  grid-row: auto;
  background: none;
  color: var(--text-muted);
}

.as-table .rank-name {
  white-space: normal;
  overflow-wrap: anywhere;
}

.quality {
  margin: 12px 0 0;
  padding: 10px 15px;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--surface);
  gap: 8px 22px;
}

.quality h2 {
  font-size: 13px;
  margin: 0 auto 0 0;
}

.quality button {
  padding: 5px 8px;
  font-size: 12.5px;
}

.quality strong {
  color: var(--text-primary);
}

.quality :deep(.anticon) {
  color: var(--success);
}

.quality button:nth-of-type(2) :deep(.anticon) {
  color: var(--danger);
}

.quality button:last-child :deep(.anticon) {
  color: var(--accent);
}

.category-panel {
  display: flex;
  flex-direction: column;
  justify-content: center;
  min-height: 174px;
  gap: 18px;
}

.composition {
  display: flex;
  gap: 4px;
  overflow: hidden;
  border-radius: 99px;
}

.composition button {
  min-width: 3px;
  height: 12px;
  padding: 0;
  border-radius: 2px;
}

.legend {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
}

.legend button {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  padding: 10px;
  gap: 5px;
  border: 1px solid var(--border-soft);
  background: var(--surface-subtle);
  color: var(--text-primary);
}

.legend button:enabled:hover {
  background: var(--surface-hover);
  border-color: var(--border-strong);
}

.legend button:disabled {
  cursor: default;
  opacity: 0.6;
}

.legend span {
  display: flex;
  align-items: center;
  gap: 7px;
  font-size: 12.5px;
}

.legend i {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--category);
}

.legend strong {
  color: var(--category);
  font-size: 15px;
  font-weight: 600;
}

.legend small,
.sources small {
  font-size: 11.5px;
  color: var(--text-muted);
}

.sources {
  max-height: 210px;
  overflow: auto;
}

.sources button,
.source-head {
  display: grid;
  width: 100%;
  align-items: center;
  gap: 8px;
  min-height: 34px;
  text-align: right;
  padding: 4px 6px;
  font-size: 12.5px;
  color: var(--text-primary);
  grid-template-columns: minmax(90px, 1fr) 50px 52px 62px;
  font-variant-numeric: tabular-nums;
}

.source-head {
  min-height: 28px;
  color: var(--text-muted);
  font-size: 11.5px;
  border-bottom: 1px solid var(--border);
}

.source-head span:first-child,
.source-name {
  text-align: left;
}

.source-name {
  display: flex;
  gap: 8px;
  align-items: center;
  overflow-wrap: anywhere;
}

.source-name i {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  flex: none;
}

.delta { color: var(--text-secondary); }
.more { color: var(--danger); }
.less { color: var(--success); }

strong {
  text-align: right;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

@media (max-width: 900px) {
  .charts {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
