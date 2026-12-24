<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import * as echarts from 'echarts'
import type { EChartsOption } from 'echarts'
import EChartBox from '@/components/EChartBox.vue'
import type { Business } from './BusinessEvidence.vue'
import { useOperations } from './useOperations'

interface Report {
  business: Business
  latest?: { checked: string; details: { state: string }[] }
  health?: { at: string; counts: Record<string, number> }
  trend: { day: string; total: number | null }[]
  services: { service: string; total: number; last_at?: string }[]
  top: { service: string; total: number; example: string; last_at?: string }[]
  runs: Record<string, number>
  work: Record<string, number>
}

const emit = defineEmits<{
  state: [payload: { checked?: string; busy: boolean }]
}>()

const { busy, error, call, diagnose } = useOperations()
const report = ref<Report>()
const days = ref(7)

const health = computed(() => {
  const counts = report.value?.health?.counts
  if (!counts) return undefined
  const up = counts.up ?? 0
  const down = counts.down ?? 0
  const total = Object.values(counts).reduce((sum, n) => sum + n, 0)
  return { up, down, other: total - up - down, total }
})

const progress = computed(() => {
  const runs = report.value?.runs
  return runs?.due ? Math.round((runs.finished / runs.due) * 100) : null
})

const todayObserved = computed(() =>
  report.value?.services.reduce((sum, s) => sum + s.total, 0) ?? 0,
)

const totalServiceHits = computed(() =>
  Math.max(1, report.value?.services.reduce((sum, s) => sum + s.total, 0) ?? 0),
)

const bentoServices = computed(() => {
  const list = report.value?.services ?? []
  const top3 = list.slice(0, 3)
  const rest = list.slice(3)
  const restSum = rest.reduce((s, item) => s + item.total, 0)
  return { top3, restCount: rest.length, restSum }
})

const miniRingOption = computed<EChartsOption>(() => ({
  animationDuration: 360,
  polar: { radius: ['64%', '98%'] },
  angleAxis: { max: 100, startAngle: 90, show: false },
  radiusAxis: { type: 'category', data: ['p'], show: false },
  series: [{
    type: 'bar',
    coordinateSystem: 'polar',
    roundCap: true,
    showBackground: true,
    backgroundStyle: { color: '#282828' },
    data: [{ value: progress.value ?? 0, itemStyle: { color: '#ff9f43' } }],
  }],
}))

const miniWaveOption = computed<EChartsOption>(() => {
  const vals = (report.value?.trend ?? []).slice(-7).map(t => t.total ?? 0)
  return {
    animationDuration: 300,
    grid: { left: 2, right: 2, top: 4, bottom: 2 },
    xAxis: { type: 'category', show: false, data: vals.map((_, i) => i) },
    yAxis: { type: 'value', show: false },
    series: [{
      type: 'line',
      smooth: 0.45,
      symbol: 'none',
      lineStyle: { width: 1.8, color: '#ff9f43' },
      areaStyle: {
        color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
          { offset: 0, color: 'rgba(255, 159, 67, 0.34)' },
          { offset: 1, color: 'rgba(255, 159, 67, 0)' },
        ]),
      },
      data: vals,
    }],
  }
})

const waveOption = computed<EChartsOption>(() => {
  const trend = report.value?.trend ?? []
  const labels = trend.map(t => t.day.slice(5))
  const values = trend.map(t => t.total)

  // 将连续未采样日标记为淡虚线区，严格区分未采样与零异常。
  const gaps: Array<[{ name: string; xAxis: string }, { xAxis: string }]> = []
  let gapStart = -1
  for (let i = 0; i <= trend.length; i++) {
    const isMissing = i < trend.length && trend[i].total === null
    if (isMissing && gapStart < 0) gapStart = i
    if (!isMissing && gapStart >= 0) {
      const from = Math.max(0, gapStart - 1)
      const to = Math.min(trend.length - 1, i)
      gaps.push([{ name: '未采样', xAxis: labels[from] }, { xAxis: labels[to] }])
      gapStart = -1
    }
  }

  return {
    animationDuration: 380,
    grid: { left: 36, right: 18, top: 24, bottom: 24 },
    tooltip: {
      trigger: 'axis',
      backgroundColor: '#1f1f1f',
      borderColor: '#363636',
      textStyle: { color: '#f3f3f3', fontSize: 12 },
      formatter: (params: unknown) => {
        const list = Array.isArray(params) ? params : [params]
        const first = list[0] as { dataIndex?: number } | undefined
        const idx = first?.dataIndex ?? 0
        const row = trend[idx]
        if (!row) return ''
        return `${row.day}<br/>异常采样：<b>${row.total == null ? '未采样' : `${row.total.toLocaleString('zh-CN')} 条`}</b>`
      },
    },
    xAxis: {
      type: 'category',
      boundaryGap: false,
      data: labels,
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: { color: '#8f8f8f', fontSize: 11, hideOverlap: true },
    },
    yAxis: {
      type: 'value',
      minInterval: 1,
      splitNumber: 4,
      axisLabel: { color: '#707070', fontSize: 11 },
      splitLine: { lineStyle: { color: '#222222', type: 'dashed' } },
    },
    series: [{
      name: '异常采样',
      type: 'line',
      smooth: 0.42,
      connectNulls: false,
      symbol: 'circle',
      symbolSize: trend.length <= 14 ? 7 : 4,
      itemStyle: { color: '#ff9f43', borderColor: '#161616', borderWidth: 2 },
      lineStyle: { width: 2.3, color: '#ff9f43', shadowBlur: 10, shadowColor: 'rgba(255, 159, 67, 0.35)' },
      areaStyle: {
        color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
          { offset: 0, color: 'rgba(255, 159, 67, 0.32)' },
          { offset: 0.78, color: 'rgba(255, 159, 67, 0.05)' },
          { offset: 1, color: 'rgba(255, 159, 67, 0)' },
        ]),
      },
      label: { show: trend.length <= 10, position: 'top', color: '#e0e0e0', fontSize: 10.5, distance: 5 },
      data: values,
      markArea: gaps.length
        ? {
            silent: true,
            itemStyle: { color: 'rgba(255, 255, 255, 0.025)', borderColor: '#303030', borderWidth: 1, borderType: 'dashed' },
            label: { show: true, position: 'insideTop', color: '#808080', fontSize: 10.5, distance: 8 },
            data: gaps,
          }
        : undefined,
    }],
  }
})

async function load(n = days.value) {
  days.value = n
  emit('state', { checked: report.value?.latest?.checked?.slice(11, 19), busy: true })
  report.value = await call<Report>('dashboard', undefined, { days: n })
  emit('state', { checked: report.value?.latest?.checked?.slice(11, 19), busy: false })
}

onMounted(() => void load(7))
defineExpose({ load, busy })
</script>

<template>
  <section class="ops-overview" aria-label="今日现场态势">
    <p v-if="error" class="ov-alert" role="alert">{{ error }}</p>

    <template v-if="report">
      <!-- 顶部 4 张紧凑 KPI 卡（带 ECharts 迷你环 & 波浪微图，零左竖条） -->
      <div class="kpi-grid">
        <router-link to="/preopen#patrol" class="kpi-card">
          <div class="kpi-label">
            <span>今日巡检进度</span>
            <small class="accent">{{ report.runs.due ? `${report.runs.finished} / ${report.runs.due}` : '暂无到期' }}</small>
          </div>
          <div class="kpi-mid">
            <strong>{{ progress === null ? '—' : `${progress}%` }}</strong>
            <div class="mini-ring">
              <EChartBox :option="miniRingOption" :height="36" aria-label="巡检完成率" />
            </div>
          </div>
          <div class="kpi-sub">
            异常 {{ report.runs.abnormal ?? 0 }} · 待复核 {{ report.runs.review_count ?? 0 }} · 未执行 {{ report.runs.missed ?? 0 }}
          </div>
        </router-link>

        <router-link to="/preopen#patrol" class="kpi-card">
          <div class="kpi-label">
            <span>待处理告警</span>
            <span v-if="report.work.unresolved" class="micro-pill bad">需关注</span>
            <span v-else class="micro-pill good">平稳</span>
          </div>
          <div class="kpi-mid">
            <strong :class="report.work.unresolved ? 'bad' : ''">{{ report.work.unresolved ?? 0 }}</strong>
            <small class="muted">平均恢复 {{ report.work.recovery_seconds == null ? '—' : `${Math.round(report.work.recovery_seconds)}s` }}</small>
          </div>
          <div class="kpi-sub">
            未确认 {{ report.work.pending ?? 0 }} · 今日处置 {{ report.work.handled ?? 0 }} · 恢复 {{ report.work.recovered ?? 0 }}
          </div>
        </router-link>

        <router-link to="/realtime" class="kpi-card">
          <div class="kpi-label">
            <span>今日异常采样</span>
            <small class="good">{{ report.latest ? report.latest.checked.slice(11, 16) : '未采样' }}</small>
          </div>
          <div class="kpi-mid">
            <strong class="accent">{{ todayObserved.toLocaleString('zh-CN') }}</strong>
            <div class="mini-wave">
              <EChartBox :option="miniWaveOption" :height="28" aria-label="近7日采样趋势微图" />
            </div>
          </div>
          <div class="kpi-sub">
            涉及 {{ report.services.length }} 个来源 · 高频 {{ report.top.length }} 组
          </div>
        </router-link>

        <router-link to="/preopen" class="kpi-card">
          <div class="kpi-label">
            <span>核心服务健康</span>
            <i class="dot" :class="health?.down ? 'bad' : health?.other ? 'accent' : 'good'" />
          </div>
          <div class="kpi-mid">
            <strong class="good">
              <template v-if="health?.total">
                {{ health.up }} <span class="denom">/ {{ health.total }}</span>
              </template>
              <template v-else>—</template>
            </strong>
            <div v-if="health?.total" class="meter-pills">
              <i v-if="health.up" :style="{ flex: health.up, background: 'var(--success)' }" />
              <i v-if="health.down" :style="{ flex: health.down, background: 'var(--danger)' }" />
              <i v-if="health.other" :style="{ flex: health.other, background: 'var(--accent)' }" />
            </div>
          </div>
          <div class="kpi-sub">
            <template v-if="health?.total">正常 {{ health.up }} · 异常 {{ health.down }} · 其他 {{ health.other }}</template>
            <template v-else>暂无今日服务健康快照</template>
          </div>
        </router-link>
      </div>

      <!-- 中段：左平滑渐变面积波浪趋势 + 右 Bento 占比矩阵 -->
      <div class="mid-grid">
        <div class="surface-card panel-card">
          <div class="panel-head">
            <div>
              <h3>现场异常采样趋势 <small>按采样日统计，虚线框表示未采样</small></h3>
            </div>
            <div class="seg-pills">
              <button v-for="n in [7, 30]" :key="n" type="button" :aria-pressed="days === n" :disabled="busy" @click="load(n)">
                {{ n }} 天
              </button>
            </div>
          </div>
          <p v-if="report.latest?.details.some(s => !['已读取', '尾部采样'].includes(s.state))" class="limited-note">
            部分来源采集受限或缺失，请在实时监控核对采集详情。
          </p>
          <EChartBox :option="waveOption" :height="214" aria-label="现场异常采样趋势波浪图" />
        </div>

        <div class="surface-card panel-card">
          <div class="panel-head">
            <h3>今日异常来源占比 <small>矩阵分布</small></h3>
            <router-link to="/realtime" class="panel-link">全部监控 →</router-link>
          </div>

          <div v-if="bentoServices.top3.length" class="bento-tree">
            <router-link
              v-if="bentoServices.top3[0]"
              to="/realtime"
              class="bento-tile span-v"
            >
              <div class="bt-top">
                <span class="cell-text" :title="bentoServices.top3[0].service">{{ bentoServices.top3[0].service }}</span>
                <i class="dot bad" />
              </div>
              <div>
                <div class="bt-num bad">{{ bentoServices.top3[0].total.toLocaleString('zh-CN') }}</div>
                <div class="bt-share">占比 {{ ((bentoServices.top3[0].total / totalServiceHits) * 100).toFixed(1) }}%</div>
              </div>
              <div class="bt-bar"><i :style="{ width: `${Math.max(8, (bentoServices.top3[0].total / totalServiceHits) * 100)}%`, background: 'var(--danger)' }" /></div>
            </router-link>

            <router-link
              v-if="bentoServices.top3[1]"
              to="/realtime"
              class="bento-tile"
            >
              <div class="bt-top">
                <span class="cell-text" :title="bentoServices.top3[1].service">{{ bentoServices.top3[1].service }}</span>
                <i class="dot accent" />
              </div>
              <div class="bt-inline">
                <span class="bt-num accent sm">{{ bentoServices.top3[1].total.toLocaleString('zh-CN') }}</span>
                <span class="bt-share">{{ ((bentoServices.top3[1].total / totalServiceHits) * 100).toFixed(1) }}%</span>
              </div>
            </router-link>

            <div class="bento-subgrid">
              <router-link
                v-if="bentoServices.top3[2]"
                to="/realtime"
                class="bento-tile compact"
              >
                <div class="bt-top">
                  <span class="cell-text" :title="bentoServices.top3[2].service">{{ bentoServices.top3[2].service }}</span>
                  <i class="dot blue" />
                </div>
                <div class="bt-inline">
                  <span class="bt-num blue xs">{{ bentoServices.top3[2].total.toLocaleString('zh-CN') }}</span>
                  <span class="bt-share">{{ ((bentoServices.top3[2].total / totalServiceHits) * 100).toFixed(1) }}%</span>
                </div>
              </router-link>
              <router-link
                v-if="bentoServices.restCount"
                to="/realtime"
                class="bento-tile compact"
              >
                <div class="bt-top">
                  <span>其他 {{ bentoServices.restCount }} 项</span>
                  <i class="dot good" />
                </div>
                <div class="bt-inline">
                  <span class="bt-num muted xs">{{ bentoServices.restSum.toLocaleString('zh-CN') }}</span>
                  <span class="bt-share">{{ ((bentoServices.restSum / totalServiceHits) * 100).toFixed(1) }}%</span>
                </div>
              </router-link>
            </div>
          </div>
          <div v-else class="panel-empty">今日暂无可统计的异常来源记录</div>
        </div>
      </div>

      <!-- 底段：左现场业务核对与告警跟进 + 右高频异常 Top 4 -->
      <div class="bottom-grid">
        <div class="surface-card panel-card">
          <div class="panel-head">
            <h3>业务核对与告警跟进</h3>
            <router-link to="/preopen#patrol" class="panel-link">巡检与交接 →</router-link>
          </div>
          <div class="follow-list">
            <div class="follow-row">
              <span>告警处置</span>
              <div class="follow-pills">
                <span>未确认 <b :class="{ bad: report.work.pending }">{{ report.work.pending ?? 0 }}</b></span>
                <span>未恢复 <b :class="{ bad: report.work.unresolved }">{{ report.work.unresolved ?? 0 }}</b></span>
                <span>重复命中 <b>{{ report.work.repeated ?? 0 }}</b></span>
                <span>今日恢复 <b class="good">{{ report.work.recovered ?? 0 }}</b></span>
              </div>
            </div>
            <div v-for="s in report.business.series" :key="s.name" class="follow-row">
              <span>{{ s.name }}</span>
              <b>{{ s.today != null ? `${s.today} 笔` : '待核对' }}</b>
            </div>
            <div v-for="c in report.business.checks.filter(c => c.phase === 'live')" :key="c.key" class="follow-row">
              <span>{{ c.name }}</span>
              <b :class="{ bad: c.state === 'alert' }">{{ c.value ?? '待核对' }}</b>
            </div>
            <p v-if="report.business.failed.length" class="limited-note">
              未能读取：{{ report.business.failed.join('、') }}
            </p>
          </div>
        </div>

        <div class="surface-card panel-card">
          <div class="panel-head">
            <h3>今日高频报错 Top {{ Math.min(4, report.top.length || 4) }}</h3>
            <router-link to="/realtime" class="panel-link">查看全部 →</router-link>
          </div>
          <div v-if="report.top.length" class="top-errors">
            <div v-for="(g, i) in report.top.slice(0, 4)" :key="i" class="top-row">
              <span class="cell-text top-msg" :title="g.example">{{ g.example }}</span>
              <span class="svc-pill">{{ g.service }}</span>
              <strong class="top-hits" :class="i === 0 ? 'bad' : 'accent'">{{ g.total }} 次</strong>
              <button
                type="button"
                class="diag-link"
                @click="diagnose(`${g.service} ${g.last_at || ''} ${g.example}`, report.latest?.checked?.slice(0, 10) ?? '')"
              >
                排障
              </button>
            </div>
          </div>
          <div v-else class="panel-empty">今日暂无高频异常分组</div>
        </div>
      </div>
    </template>
  </section>
</template>

<style scoped>
.ops-overview {
  display: flex;
  flex-direction: column;
  gap: 12px;
  margin-bottom: 12px;
}

.ov-alert {
  margin: 0;
  padding: 9px 12px;
  border-radius: 8px;
  background: var(--danger-soft);
  color: var(--danger);
  font-size: 12px;
}

.kpi-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
}

.kpi-card {
  display: flex;
  flex-direction: column;
  gap: 5px;
  padding: 11px 13px;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 10px;
  color: inherit;
  text-decoration: none;
  transition: background 160ms ease, border-color 160ms ease, transform 180ms cubic-bezier(0.22, 1, 0.36, 1), box-shadow 200ms ease;
}

.kpi-card:hover {
  background: var(--surface-subtle);
  border-color: var(--border-strong);
  transform: translateY(-2px);
  box-shadow: 0 6px 18px rgba(0, 0, 0, 0.32);
}

.kpi-label {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  font-size: 11.5px;
  color: var(--text-secondary);
}

.kpi-mid {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  min-height: 36px;
}

.kpi-mid strong {
  font-size: 22px;
  font-weight: 700;
  line-height: 1.1;
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

.denom {
  font-size: 14px;
  font-weight: 500;
  color: var(--text-muted);
}

.kpi-sub {
  font-size: 11px;
  color: var(--text-muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.mini-ring {
  width: 36px;
  flex: none;
}

.mini-wave {
  width: 78px;
  flex: none;
}

.meter-pills {
  display: flex;
  gap: 3px;
  width: 88px;
}

.meter-pills i {
  height: 5px;
  border-radius: 99px;
}

.micro-pill {
  padding: 1px 6px;
  border-radius: 99px;
  font-size: 10px;
  font-weight: 500;
}

.micro-pill.bad { background: var(--danger-soft); color: var(--danger); }
.micro-pill.good { background: var(--success-soft); color: var(--success); }

.accent { color: var(--accent) !important; }
.good { color: var(--success) !important; }
.bad { color: var(--danger) !important; }
.blue { color: var(--blue-text) !important; }
.muted { color: var(--text-muted) !important; }

.dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  display: inline-block;
  flex: none;
}

.dot.bad { background: var(--danger); }
.dot.accent { background: var(--accent); }
.dot.blue { background: var(--blue-text); }
.dot.good { background: var(--success); }

.mid-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.48fr) minmax(0, 1fr);
  gap: 12px;
}

.bottom-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.panel-card {
  padding: 12px 14px;
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.panel-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 8px;
  flex-wrap: wrap;
}

.panel-head h3 {
  margin: 0;
  font-size: 13px;
  font-weight: 600;
  color: var(--text-primary);
}

.panel-head small {
  margin-left: 6px;
  font-weight: 400;
  font-size: 11px;
  color: var(--text-muted);
}

.panel-link {
  font-size: 11.5px;
  color: var(--blue-text);
}

.panel-link:hover {
  color: var(--accent);
}

.limited-note {
  margin: 0 0 6px;
  font-size: 11.5px;
  color: var(--danger);
}

.bento-tree {
  display: grid;
  grid-template-columns: 1.32fr 1fr;
  grid-template-rows: 1.1fr 1fr;
  gap: 8px;
  flex: 1;
  min-height: 214px;
}

.bento-tile {
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  padding: 10px 12px;
  border-radius: 8px;
  background: var(--surface-subtle);
  border: 1px solid var(--border);
  color: inherit;
  text-decoration: none;
  min-width: 0;
  transition: background 160ms ease, border-color 160ms ease, transform 180ms cubic-bezier(0.22, 1, 0.36, 1);
}

.bento-tile:hover {
  background: var(--surface-hover);
  border-color: var(--border-strong);
  transform: translateY(-1px);
}

.bento-tile.span-v {
  grid-row: span 2;
}

.bento-tile.compact {
  padding: 8px 10px;
}

.bento-subgrid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}

.bt-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 5px;
  font-size: 12px;
  font-weight: 600;
  color: var(--text-primary);
}

.bt-inline {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 4px;
}

.bt-num {
  font-size: 22px;
  font-weight: 700;
  line-height: 1.1;
  font-variant-numeric: tabular-nums;
}

.bt-num.sm { font-size: 18px; }
.bt-num.xs { font-size: 15px; }

.bt-share {
  font-size: 11px;
  color: var(--text-muted);
  margin-top: 3px;
}

.bt-bar {
  height: 4px;
  border-radius: 99px;
  background: #262626;
  overflow: hidden;
}

.bt-bar i {
  display: block;
  height: 100%;
  border-radius: inherit;
}

.follow-list,
.top-errors {
  display: flex;
  flex-direction: column;
}

.follow-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 8px 2px;
  border-top: 1px solid var(--border-soft);
  font-size: 12px;
  color: var(--text-secondary);
  flex-wrap: wrap;
}

.follow-pills {
  display: flex;
  gap: 12px;
  flex-wrap: wrap;
}

.follow-row b {
  color: var(--text-primary);
  font-weight: 600;
  margin-left: 3px;
}

.top-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto 52px 38px;
  gap: 10px;
  align-items: center;
  padding: 8px 2px;
  border-top: 1px solid var(--border-soft);
  font-size: 12px;
}

.top-msg {
  color: var(--text-primary);
  font-weight: 500;
}

.svc-pill {
  padding: 1px 8px;
  border-radius: 99px;
  background: var(--surface-2);
  border: 1px solid var(--border);
  color: var(--text-secondary);
  font-size: 11px;
  max-width: 124px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.top-hits {
  text-align: right;
  font-variant-numeric: tabular-nums;
}

.diag-link {
  border: 0;
  background: none;
  color: var(--accent);
  font-size: 11.5px;
  cursor: pointer;
  padding: 0;
  text-align: right;
}

.diag-link:hover {
  text-decoration: underline;
}

.panel-empty {
  min-height: 120px;
  display: grid;
  place-items: center;
  color: var(--text-muted);
  font-size: 12px;
}

@media (max-width: 1120px) {
  .kpi-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .mid-grid,
  .bottom-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 560px) {
  .kpi-grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .bento-tree {
    grid-template-columns: minmax(0, 1fr);
    grid-template-rows: auto;
  }

  .bento-tile.span-v {
    grid-row: auto;
  }
}
</style>
