<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import * as echarts from 'echarts'
import type { EChartsOption } from 'echarts'
import EChartBox from '@/components/EChartBox.vue'
import type { HistorySeries } from '@/components/operations/BusinessEvidence.vue'

const props = defineProps<{
  phase: 'pre' | 'live' | 'post'
  headline: string
  subtitle: string
  tone: 'success' | 'warning' | 'danger' | 'neutral'
  toneText: string
  passed: number
  review: number
  blocked: number
  ringValues: [number, number, number] // [post, live, pre] 0..100
  ringCenter: string
  ringLabel: string
  seriesList: HistorySeries[]
}>()

const activeSeriesName = ref('')

const usableSeries = computed(() => props.seriesList.filter(s => s.history.length > 0))

watch(
  usableSeries,
  list => {
    if (!list.length) {
      activeSeriesName.value = ''
    } else if (!list.some(s => s.name === activeSeriesName.value)) {
      activeSeriesName.value = list[0].name
    }
  },
  { immediate: true },
)

const currentSeries = computed(() =>
  usableSeries.value.find(s => s.name === activeSeriesName.value) ?? usableSeries.value[0],
)

const polarOption = computed<EChartsOption>(() => ({
  animationDuration: 460,
  animationEasing: 'cubicOut',
  polar: { radius: ['46%', '94%'] },
  angleAxis: { max: 100, startAngle: 90, show: false },
  radiusAxis: { type: 'category', data: ['盘后', '盘中', '盘前'], show: false },
  tooltip: {
    trigger: 'item',
    backgroundColor: 'rgba(24, 26, 30, 0.94)',
    borderColor: '#363940',
    textStyle: { color: '#f3f3f3', fontSize: 12 },
    extraCssText: 'backdrop-filter: blur(8px); box-shadow: 0 8px 24px rgba(0,0,0,0.45); border-radius: 8px;',
    formatter: (params: unknown) => {
      const p = params as { name?: string; value?: number }
      return `${p.name}就绪度：<b>${p.value ? `${p.value}%` : '待执行'}</b>`
    },
  },
  series: [{
    type: 'bar',
    coordinateSystem: 'polar',
    roundCap: true,
    barWidth: 7,
    barGap: '35%',
    showBackground: true,
    backgroundStyle: { color: '#242424' },
    data: [
      { value: props.ringValues[0], itemStyle: { color: '#78beff' } },
      { value: props.ringValues[1], itemStyle: { color: '#ff9f43' } },
      { value: props.ringValues[2], itemStyle: { color: '#4be3b5' } },
    ],
  }],
}))

const lollipopOption = computed<EChartsOption>(() => {
  const s = currentSeries.value
  if (!s) return {}
  const points = [...s.history].reverse()
  const days = points.map(p => p.day.slice(5))
  const vals = points.map(p => (typeof p.count === 'number' ? p.count : null))
  const numericVals = vals.filter((v): v is number => v != null)
  const avg = s.average ?? (numericVals.length ? Math.round(numericVals.reduce((a, b) => a + b, 0) / numericVals.length) : 0)
  const minVal = numericVals.length ? Math.min(...numericVals, avg) : 0
  const maxVal = numericVals.length ? Math.max(...numericVals, avg) : 10
  const pad = Math.max(1, Math.round((maxVal - minVal) * 0.28))

  return {
    animationDuration: 360,
    grid: { left: 38, right: 16, top: 22, bottom: 22 },
    tooltip: {
      trigger: 'axis',
      backgroundColor: '#1f1f1f',
      borderColor: '#363636',
      textStyle: { color: '#f3f3f3', fontSize: 12 },
      formatter: (params: unknown) => {
        const list = Array.isArray(params) ? params : [params]
        const first = list[0] as { dataIndex?: number } | undefined
        const idx = first?.dataIndex ?? 0
        const p = points[idx]
        if (!p) return ''
        return `${p.day}<br/>记录数：<b>${p.count ?? '待核对'}</b>${avg ? `<br/>7日均值：${avg}` : ''}`
      },
    },
    xAxis: {
      type: 'category',
      data: days,
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: { color: '#8a8a8a', fontSize: 11 },
    },
    yAxis: {
      type: 'value',
      min: Math.max(0, Math.floor(minVal - pad)),
      max: Math.ceil(maxVal + pad),
      splitNumber: 3,
      axisLabel: { color: '#6e6e6e', fontSize: 10.5 },
      splitLine: { lineStyle: { color: '#222222', type: 'dashed' } },
    },
    series: [
      {
        type: 'line',
        smooth: 0.38,
        symbol: 'none',
        silent: true,
        connectNulls: false,
        lineStyle: { width: 1.2, color: 'rgba(120, 190, 255, 0.3)' },
        areaStyle: {
          color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
            { offset: 0, color: 'rgba(255, 159, 67, 0.16)' },
            { offset: 1, color: 'rgba(255, 159, 67, 0)' },
          ]),
        },
        data: vals,
      },
      {
        type: 'custom',
        renderItem(_params, api) {
          const val = api.value(1) as number | null
          if (val == null || Number.isNaN(val)) return null
          const idx = api.value(0) as number
          const x = api.coord([idx, 0])[0]
          const yVal = api.coord([0, val])[1]
          const yAvg = api.coord([0, avg])[1]
          const isLatest = idx === points.length - 1
          const col = isLatest ? '#ff9f43' : val >= avg ? '#4be3b5' : '#78beff'
          return {
            type: 'group',
            children: [
              {
                type: 'line',
                shape: { x1: x, y1: yAvg, x2: x, y2: yVal },
                style: { stroke: col, lineWidth: 2, opacity: 0.85 },
              },
              {
                type: 'circle',
                shape: { cx: x, cy: yVal, r: isLatest ? 5 : 4 },
                style: { fill: col, shadowBlur: 8, shadowColor: col },
              },
            ],
          }
        },
        data: vals.map((v, i) => [i, v]),
        markLine: avg > 0
          ? {
              symbol: 'none',
              silent: true,
              lineStyle: { color: '#ff9f43', type: 'dashed', width: 1, opacity: 0.65 },
              label: {
                formatter: `均值 ${avg}`,
                position: 'insideStartTop',
                color: '#ff9f43',
                fontSize: 10.5,
                distance: 4,
              },
              data: [{ yAxis: avg }],
            }
          : undefined,
      },
    ],
  }
})
</script>

<template>
  <section class="patrol-vis" aria-label="巡检态势可视化">
    <!-- 左卡：三时段同心极坐标进度环 + 结论摘要（严禁左竖条） -->
    <div class="vis-card">
      <div class="vis-head">
        <h3>交易就绪态势 <small>三时段同心进度环</small></h3>
        <span class="tone-pill" :class="tone"><i class="dot" />{{ toneText }}</span>
      </div>
      <div class="readiness-body">
        <div class="ring-wrap">
          <EChartBox :option="polarOption" :height="130" aria-label="盘前盘中盘后三时段同心环" />
          <div class="ring-center" aria-hidden="true">
            <strong>{{ ringCenter }}</strong>
            <small>{{ ringLabel }}</small>
          </div>
        </div>
        <div class="readiness-copy">
          <div class="readiness-title">{{ headline }}</div>
          <p class="readiness-sub">{{ subtitle }}</p>
          <div class="readiness-nums">
            <div class="rnum"><span>通过</span><b class="mint">{{ passed }}</b></div>
            <div class="rnum"><span>待核实</span><b class="orange">{{ review }}</b></div>
            <div class="rnum"><span>异常/阻断</span><b :class="blocked ? 'coral' : 'muted'">{{ blocked }}</b></div>
          </div>
          <div class="ring-legend">
            <span><i style="background:#4be3b5" />外环·盘前 {{ ringValues[2] ? `${ringValues[2]}%` : '待执行' }}</span>
            <span><i style="background:#ff9f43" />中环·盘中 {{ ringValues[1] ? `${ringValues[1]}%` : '待执行' }}</span>
            <span><i style="background:#78beff" />内环·盘后 {{ ringValues[0] ? `${ringValues[0]}%` : '待执行' }}</span>
          </div>
        </div>
      </div>
    </div>

    <!-- 右卡：历史交易日核对基线偏差棒棒糖图 -->
    <div class="vis-card">
      <div class="vis-head baseline-head">
        <div class="vis-title-group">
          <h3>历史交易日业务核对基线</h3>
          <span
            v-if="currentSeries?.percent != null"
            class="tone-pill"
            :class="currentSeries.percent >= 0 ? 'success' : 'info'"
          >
            较均值 {{ currentSeries.percent > 0 ? '+' : '' }}{{ currentSeries.percent }}%
          </span>
        </div>
        <!-- 品种切换器固定在右上角锚点，避免动态较均值徽章变化导致按钮跳动 -->
        <div v-if="usableSeries.length > 1" class="seg-pills mini-seg series-tabs" role="tablist" aria-label="核对品种切换">
          <button
            v-for="s in usableSeries"
            :key="s.name"
            type="button"
            :aria-pressed="currentSeries?.name === s.name"
            @click="activeSeriesName = s.name"
          >
            {{ s.name }}
          </button>
        </div>
      </div>

      <EChartBox
        v-if="currentSeries"
        :option="lollipopOption"
        :height="130"
        aria-label="历史交易日核对基线偏差棒棒糖图"
      />
      <div v-else class="vis-empty">
        <strong>暂无历史交易日核对序列</strong>
        <small>接入有效历史交易日成交或业务明细后，自动渲染 7 日均值偏差曲线（缺失日不补零）</small>
      </div>
    </div>
  </section>
</template>

<style scoped>
.patrol-vis {
  display: grid;
  grid-template-columns: minmax(0, 1.15fr) minmax(0, 1fr);
  gap: 12px;
  margin-bottom: 12px;
}

.vis-card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 12px 14px;
  min-width: 0;
  display: flex;
  flex-direction: column;
}

.vis-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 6px;
  flex-wrap: wrap;
}

.vis-head h3 {
  margin: 0;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--text-primary);
}

.vis-head small {
  margin-left: 6px;
  font-weight: 400;
  font-size: 11px;
  color: var(--text-muted);
}

.baseline-head {
  flex-wrap: nowrap;
  min-height: 25px;
}

.vis-title-group {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  flex-wrap: wrap;
}

.series-tabs {
  margin-left: auto;
  flex-shrink: 0;
  white-space: nowrap;
}

.mini-seg button {
  height: 21px;
  padding: 0 8px;
  font-size: 11px;
}

.tone-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 8px;
  border-radius: 99px;
  font-size: 11px;
  font-weight: 500;
  white-space: nowrap;
}

.tone-pill .dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
}

.tone-pill.success { background: var(--success-soft); color: var(--success); }
.tone-pill.info { background: var(--blue-bg); color: var(--blue-text); }
.tone-pill.warning { background: var(--warning-soft); color: var(--warning); }
.tone-pill.danger { background: var(--danger-soft); color: var(--danger); }
.tone-pill.neutral { background: var(--surface-2); color: var(--text-secondary); }

.readiness-body {
  display: flex;
  align-items: center;
  gap: 16px;
  min-height: 130px;
}

.ring-wrap {
  position: relative;
  width: 132px;
  flex: none;
}

.ring-center {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  pointer-events: none;
}

.ring-center strong {
  font-size: 16px;
  font-weight: 700;
  color: var(--text-primary);
  line-height: 1.1;
}

.ring-center small {
  font-size: 10px;
  color: var(--text-muted);
  margin-top: 2px;
}

.readiness-copy {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.readiness-title {
  font-size: 13.5px;
  font-weight: 600;
  color: var(--text-primary);
}

.readiness-sub {
  margin: 0;
  font-size: 11.5px;
  color: var(--text-secondary);
  line-height: 1.45;
}

.readiness-nums {
  display: flex;
  align-items: center;
  gap: 20px;
  margin-top: 2px;
}

.rnum {
  display: flex;
  align-items: baseline;
  gap: 6px;
}

.rnum span {
  font-size: 11px;
  color: var(--text-muted);
}

.rnum b {
  font-size: 18px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}

.rnum .mint { color: var(--success); }
.rnum .orange { color: var(--accent); }
.rnum .coral { color: var(--danger); }
.rnum .muted { color: var(--text-muted); }

.ring-legend {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 12px;
  font-size: 11px;
  color: var(--text-muted);
}

.ring-legend span {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

.ring-legend i {
  width: 6px;
  height: 6px;
  border-radius: 50%;
}

.vis-empty {
  min-height: 130px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 4px;
  text-align: center;
  padding: 12px;
}

.vis-empty strong {
  font-size: 12.5px;
  font-weight: 500;
  color: var(--text-secondary);
}

.vis-empty small {
  font-size: 11px;
  color: var(--text-muted);
  max-width: 340px;
}

@media (max-width: 980px) {
  .patrol-vis {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 540px) {
  .baseline-head {
    flex-wrap: wrap;
  }

  .readiness-body {
    flex-direction: column;
    align-items: stretch;
  }

  .ring-wrap {
    margin: 0 auto;
  }
}
</style>
