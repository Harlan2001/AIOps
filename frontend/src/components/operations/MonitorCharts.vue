<script setup lang="ts">
import { computed } from 'vue'
import type { EChartsOption, ECElementEvent } from 'echarts'
import EChartBox from '@/components/EChartBox.vue'
import type { HourlyBucket } from './useWatchlist'

export interface ServiceMetric {
  service: string
  total: number
}

export interface GroupMetric {
  service: string
  group_key?: string
  example?: string | null
  total: number
}

const props = withDefaults(defineProps<{
  services: ServiceMetric[]
  groups: GroupMetric[]
  hourly: HourlyBucket[]
  serviceLabel?: string
  activeService?: string
  leftTitle?: string
  rightTitle?: string
}>(), {
  serviceLabel: '微服务',
  activeService: '',
  leftTitle: '维度构成 · 双环旭日图',
  rightTitle: '今日时段异常热力脉冲',
})

const emit = defineEmits<{
  selectService: [service: string]
}>()

const PALETTE = ['#ff7b8e', '#ff9f43', '#78beff', '#4be3b5', '#b99cff', '#7ad8ff']
const CHILD_PALETTE = ['#ff9aaa', '#ffb670', '#9ad0ff', '#74ecc8', '#ceb8ff', '#a2e4ff']

const topServices = computed(() =>
  [...props.services].sort((a, b) => b.total - a.total).slice(0, 6),
)

const totalHits = computed(() =>
  props.services.reduce((sum, item) => sum + (item.total || 0), 0),
)

const hasSunburstData = computed(() => topServices.value.some(item => item.total > 0))

const sunburstOption = computed<EChartsOption>(() => {
  const data = topServices.value
    .filter(item => item.total > 0)
    .map((svc, idx) => {
      const children = props.groups
        .filter(g => g.service === svc.service && g.total > 0)
        .slice(0, 5)
        .map((g, cIdx) => ({
          name: (g.example || g.group_key?.slice(0, 10) || '异常分组').slice(0, 26),
          value: g.total,
          service: svc.service,
          itemStyle: { color: CHILD_PALETTE[(idx + cIdx) % CHILD_PALETTE.length], borderColor: '#161616', borderWidth: 1.5 },
        }))
      const childSum = children.reduce((sum, c) => sum + c.value, 0)
      if (children.length && svc.total > childSum) {
        children.push({
          name: '其他报错',
          value: svc.total - childSum,
          service: svc.service,
          itemStyle: { color: '#3b3b3b', borderColor: '#161616', borderWidth: 1.5 },
        })
      }
      return {
        name: svc.service,
        value: svc.total,
        service: svc.service,
        itemStyle: { color: PALETTE[idx % PALETTE.length], borderColor: '#161616', borderWidth: 2 },
        children: children.length ? children : undefined,
      }
    })

  return {
    animationDuration: 420,
    animationEasing: 'cubicOut',
    tooltip: {
      trigger: 'item',
      backgroundColor: 'rgba(24, 26, 30, 0.94)',
      borderColor: '#363940',
      textStyle: { color: '#f3f3f3', fontSize: 12 },
      extraCssText: 'backdrop-filter: blur(8px); box-shadow: 0 8px 24px rgba(0,0,0,0.45); border-radius: 8px;',
      formatter: (params: unknown) => {
        const p = params as { name?: string; value?: number; treePathInfo?: Array<{ name?: string }> }
        const path = (p.treePathInfo ?? []).slice(1).map(n => n.name).filter(Boolean).join(' › ')
        return `${path || p.name}<br/>今日命中：<b>${p.value ?? 0}</b> 条`
      },
    },
    series: [{
      type: 'sunburst',
      radius: ['42%', '92%'],
      center: ['50%', '50%'],
      sort: undefined,
      nodeClick: false,
      label: { show: false },
      emphasis: { focus: 'ancestor' },
      levels: [
        {},
        { r0: '42%', r: '67%', itemStyle: { borderRadius: 4 } },
        { r0: '70%', r: '92%', itemStyle: { borderRadius: 4 } },
      ],
      data,
    }],
  }
})

const heatServices = computed(() => {
  const fromList = topServices.value.slice(0, 5).map(s => s.service)
  for (const b of props.hourly) {
    if (!fromList.includes(b.service) && fromList.length < 5) fromList.push(b.service)
  }
  return fromList
})

const heatHours = computed(() => {
  const base = ['08', '09', '10', '11', '13', '14', '15']
  const found = new Set(props.hourly.map(b => b.hour))
  const merged = new Set([...base, ...found])
  return Array.from(merged).sort().slice(-9)
})

const heatmapMax = computed(() =>
  Math.max(1, ...props.hourly.map(b => b.total)),
)

const hasHeatData = computed(() => heatServices.value.length > 0 && props.hourly.length > 0)

const heatmapOption = computed<EChartsOption>(() => {
  const rows = [...heatServices.value].reverse()
  const cols = heatHours.value
  const map = new Map<string, number>()
  for (const b of props.hourly) {
    map.set(`${b.service}__${b.hour}`, (map.get(`${b.service}__${b.hour}`) ?? 0) + b.total)
  }
  const matrix: Array<[number, number, number]> = []
  rows.forEach((svc, y) => {
    cols.forEach((hr, x) => {
      matrix.push([x, y, map.get(`${svc}__${hr}`) ?? 0])
    })
  })
  return {
    animationDuration: 300,
    grid: { top: 8, bottom: 22, left: 108, right: 12 },
    tooltip: {
      position: 'top',
      backgroundColor: '#1f1f1f',
      borderColor: '#363636',
      textStyle: { color: '#f3f3f3', fontSize: 12 },
      formatter: (params: unknown) => {
        const p = params as { value?: [number, number, number] }
        if (!p.value) return ''
        const [x, y, val] = p.value
        return `${rows[y]} · ${cols[x]}:00<br/>异常采样：<b>${val}</b> 条`
      },
    },
    xAxis: {
      type: 'category',
      data: cols.map(h => `${h}:00`),
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: { color: '#858585', fontSize: 11 },
      splitArea: { show: false },
    },
    yAxis: {
      type: 'category',
      data: rows,
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: {
        color: '#b6b6b6',
        fontSize: 11,
        width: 96,
        overflow: 'truncate',
      },
      splitArea: { show: false },
    },
    visualMap: {
      show: false,
      min: 0,
      max: heatmapMax.value,
      pieces: [
        { value: 0, color: '#212121' },
        { gt: 0, lte: Math.max(1, Math.ceil(heatmapMax.value * 0.25)), color: '#614122' },
        { gt: Math.max(1, Math.ceil(heatmapMax.value * 0.25)), lte: Math.max(2, Math.ceil(heatmapMax.value * 0.6)), color: '#c9772c' },
        { gt: Math.max(2, Math.ceil(heatmapMax.value * 0.6)), lte: Math.max(3, Math.ceil(heatmapMax.value * 0.85)), color: '#ff9f43' },
        { gt: Math.max(3, Math.ceil(heatmapMax.value * 0.85)), color: '#ff7b8e' },
      ],
    },
    series: [{
      type: 'heatmap',
      data: matrix,
      itemStyle: {
        borderRadius: 5,
        borderColor: '#161616',
        borderWidth: 3.5,
      },
      emphasis: {
        itemStyle: { borderColor: '#f3f3f3', borderWidth: 1.5 },
      },
    }],
  }
})

function onSunburstClick(params: ECElementEvent) {
  const data = params.data as { service?: string; name?: string } | undefined
  const target = data?.service || data?.name
  if (target) emit('selectService', target === props.activeService ? '' : target)
}

function onHeatClick(params: ECElementEvent) {
  const val = params.value as [number, number, number] | undefined
  if (!val) return
  const rows = [...heatServices.value].reverse()
  const svc = rows[val[1]]
  if (svc) emit('selectService', svc === props.activeService ? '' : svc)
}
</script>

<template>
  <section class="vis-grid" aria-label="监控分布可视化">
    <div class="vis-card">
      <div class="vis-head">
        <h3>{{ leftTitle }}</h3>
        <span class="vis-hint">内环 {{ serviceLabel }} · 外环报错</span>
      </div>
      <div v-if="hasSunburstData" class="sunburst-body">
        <div class="sunburst-wrap">
          <EChartBox :option="sunburstOption" :height="148" aria-label="微服务与报错双环旭日图" @select="onSunburstClick" />
          <div class="sunburst-center" aria-hidden="true">
            <strong>{{ totalHits.toLocaleString('zh-CN') }}</strong>
            <small>今日命中</small>
          </div>
        </div>
        <div class="sunburst-legend">
          <button
            v-for="(item, idx) in topServices.slice(0, 5)"
            :key="item.service"
            type="button"
            class="legend-item"
            :class="{ active: activeService === item.service }"
            @click="emit('selectService', activeService === item.service ? '' : item.service)"
          >
            <i :style="{ background: PALETTE[idx % PALETTE.length] }" />
            <span class="cell-text" :title="item.service">{{ item.service }}</span>
            <b>{{ item.total.toLocaleString('zh-CN') }}</b>
          </button>
        </div>
      </div>
      <div v-else class="vis-empty">今日暂无可汇总的采样分布</div>
    </div>

    <div class="vis-card">
      <div class="vis-head">
        <h3>{{ rightTitle }}</h3>
        <div class="heat-scale" aria-hidden="true">
          <span>低</span>
          <i style="background:#212121" />
          <i style="background:#614122" />
          <i style="background:#ff9f43" />
          <i style="background:#ff7b8e" />
          <span>高</span>
        </div>
      </div>
      <EChartBox
        v-if="hasHeatData"
        :option="heatmapOption"
        :height="148"
        aria-label="微服务时段异常热力脉冲矩阵"
        @select="onHeatClick"
      />
      <div v-else class="vis-empty">今日暂无带发生时间的采样记录</div>
    </div>
  </section>
</template>

<style scoped>
.vis-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.25fr);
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
}

.vis-head h3 {
  margin: 0;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--text-primary);
}

.vis-hint {
  font-size: 11px;
  color: var(--text-muted);
}

.sunburst-body {
  display: flex;
  align-items: center;
  gap: 14px;
  min-height: 148px;
}

.sunburst-wrap {
  position: relative;
  width: 152px;
  flex: none;
}

.sunburst-center {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  pointer-events: none;
}

.sunburst-center strong {
  font-size: 17px;
  font-weight: 700;
  color: var(--text-primary);
  line-height: 1.1;
}

.sunburst-center small {
  font-size: 10px;
  color: var(--text-muted);
  margin-top: 2px;
}

.sunburst-legend {
  flex: 1;
  min-width: 0;
  display: grid;
  gap: 4px;
}

.legend-item {
  display: flex;
  align-items: center;
  gap: 7px;
  width: 100%;
  padding: 4px 7px;
  border: 1px solid transparent;
  border-radius: 6px;
  background: transparent;
  color: var(--text-secondary);
  font-size: 12px;
  cursor: pointer;
  text-align: left;
}

.legend-item:hover,
.legend-item.active {
  background: var(--surface-hover);
  color: var(--text-primary);
  border-color: var(--border);
}

.legend-item i {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  flex: none;
}

.legend-item b {
  margin-left: auto;
  font-weight: 600;
  color: var(--text-primary);
  font-variant-numeric: tabular-nums;
}

.heat-scale {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 10.5px;
  color: var(--text-muted);
}

.heat-scale i {
  width: 9px;
  height: 9px;
  border-radius: 2px;
  display: inline-block;
}

.vis-empty {
  min-height: 148px;
  display: grid;
  place-items: center;
  color: var(--text-muted);
  font-size: 12px;
}

@media (max-width: 980px) {
  .vis-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 520px) {
  .sunburst-body {
    flex-direction: column;
    align-items: stretch;
  }

  .sunburst-wrap {
    margin: 0 auto;
  }
}
</style>
