<script setup lang="ts">
import { computed } from 'vue'
import type { EChartsOption, ECElementEvent } from 'echarts'
import EChartBox from '@/components/EChartBox.vue'
import type { PlatformId } from '@/constants/platforms'
import type { Experience } from '@/stores/experience'
import type { RuleItem } from '@/types/contract'
import { buildMemoryFlowData } from './knowledgeGraph'

const props = defineProps<{
  platform: PlatformId
  rules: RuleItem[]
  experiences: Experience[]
  activeDomain: string
}>()

const emit = defineEmits<{
  selectDomain: [domainId: string]
}>()

const flow = computed(() => buildMemoryFlowData(props.platform, props.rules, props.experiences))

const sankeyOption = computed<EChartsOption>(() => ({
  animationDuration: 420,
  animationEasing: 'cubicOut',
  tooltip: {
    trigger: 'item',
    backgroundColor: 'rgba(24, 26, 30, 0.94)',
    borderColor: '#363940',
    textStyle: { color: '#f3f3f3', fontSize: 12 },
    extraCssText: 'backdrop-filter: blur(8px); box-shadow: 0 8px 24px rgba(0,0,0,0.45); border-radius: 8px;',
  },
  series: [{
    type: 'sankey',
    left: 16,
    right: 102,
    top: 12,
    bottom: 12,
    nodeWidth: 10,
    nodeGap: 14,
    emphasis: { focus: 'adjacency' },
    lineStyle: {
      color: 'gradient',
      curveness: 0.5,
      opacity: 0.36,
    },
    label: {
      color: '#d8d8d8',
      fontSize: 11.5,
      distance: 8,
    },
    data: flow.value.nodes,
    links: flow.value.links,
  }],
}))

const roseOption = computed<EChartsOption>(() => ({
  animationDuration: 380,
  tooltip: {
    trigger: 'item',
    backgroundColor: '#1f1f1f',
    borderColor: '#363636',
    textStyle: { color: '#f3f3f3', fontSize: 12 },
    formatter: '{b}：<b>{c}</b> 条经验 ({d}%)',
  },
  series: [{
    type: 'pie',
    roseType: 'radius',
    radius: ['28%', '86%'],
    center: ['50%', '50%'],
    itemStyle: {
      borderRadius: 4,
      borderColor: '#161616',
      borderWidth: 2,
    },
    label: { show: false },
    data: flow.value.rose.map(item => ({
      value: item.value,
      name: item.name,
      domainId: item.id,
      itemStyle: { color: item.color },
    })),
  }],
}))

function onRoseClick(params: ECElementEvent) {
  const data = params.data as { domainId?: string } | undefined
  if (data?.domainId) {
    emit('selectDomain', props.activeDomain === data.domainId ? '' : data.domainId)
  }
}
</script>

<template>
  <section v-if="experiences.length" class="mem-vis" aria-label="排障经验流向与分布">
    <div class="vis-card">
      <div class="vis-head">
        <h3>记忆沉淀与生效流向 <small>来源 → 业务域 → 当前状态</small></h3>
      </div>
      <EChartBox :option="sankeyOption" :height="156" aria-label="记忆沉淀桑基流向图" />
    </div>

    <div class="vis-card">
      <div class="vis-head">
        <h3>各业务域记忆覆盖 <small>极坐标玫瑰图</small></h3>
        <button v-if="activeDomain" type="button" class="clear-btn" @click="emit('selectDomain', '')">清除域筛选</button>
      </div>
      <div class="rose-layout">
        <div class="rose-wrap">
          <EChartBox :option="roseOption" :height="156" aria-label="各业务域记忆极坐标玫瑰图" @select="onRoseClick" />
        </div>
        <div class="mem-kpis">
          <div><span>累计记忆</span><strong>{{ flow.total }}</strong></div>
          <div><span>使用中</span><strong class="mint">{{ flow.activeCount }}</strong></div>
          <div><span>试验期内</span><strong class="orange">{{ flow.trialCount }}</strong></div>
          <div><span>关联知识</span><strong class="blue">{{ flow.linkedCount }}</strong></div>
        </div>
      </div>
    </div>
  </section>
</template>

<style scoped>
.mem-vis {
  display: grid;
  grid-template-columns: minmax(0, 1.48fr) minmax(0, 1fr);
  gap: 12px;
  margin-bottom: 12px;
}

.vis-card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 11px 14px;
  min-width: 0;
}

.vis-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 4px;
}

.vis-head h3 {
  margin: 0;
  font-size: 12.5px;
  font-weight: 600;
}

.vis-head small {
  margin-left: 6px;
  font-weight: 400;
  font-size: 11px;
  color: var(--text-muted);
}

.clear-btn {
  border: 1px solid var(--brand-border);
  background: var(--accent-soft);
  color: var(--accent);
  border-radius: 5px;
  height: 22px;
  padding: 0 7px;
  font-size: 11px;
  cursor: pointer;
}

.rose-layout {
  display: flex;
  align-items: center;
  gap: 14px;
}

.rose-wrap {
  width: 162px;
  flex: none;
}

.mem-kpis {
  flex: 1;
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px 12px;
}

.mem-kpis span {
  display: block;
  font-size: 11px;
  color: var(--text-muted);
}

.mem-kpis strong {
  display: block;
  font-size: 18px;
  font-weight: 700;
  color: var(--text-primary);
  margin-top: 2px;
  font-variant-numeric: tabular-nums;
}

.mem-kpis .mint { color: var(--success); }
.mem-kpis .orange { color: var(--accent); }
.mem-kpis .blue { color: var(--blue-text); }

@media (max-width: 960px) {
  .mem-vis {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
