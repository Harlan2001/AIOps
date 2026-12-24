<script setup lang="ts">
import { computed } from 'vue'
import type { EChartsOption, ECElementEvent } from 'echarts'
import EChartBox from '@/components/EChartBox.vue'
import type { PlatformId } from '@/constants/platforms'
import type { Experience } from '@/stores/experience'
import type { RuleItem } from '@/types/contract'
import { buildKnowledgeRelations } from './knowledgeGraph'

const props = defineProps<{
  platform: PlatformId
  platformName: string
  rules: RuleItem[]
  experiences: Experience[]
  activeDomain: string
  selectedRuleId?: string
}>()

const emit = defineEmits<{
  selectDomain: [domainId: string]
  selectRule: [ruleId: string]
  openExperience: []
}>()

const model = computed(() => buildKnowledgeRelations(props.platform, props.rules, props.experiences))

const activeDomains = computed(() =>
  model.value.domains.filter(d => (model.value.domainRules.get(d.id)?.length ?? 0) > 0),
)

const focusDomainId = computed(() => {
  if (props.activeDomain && activeDomains.value.some(d => d.id === props.activeDomain)) {
    return props.activeDomain
  }
  if (props.selectedRuleId && model.value.domainOf.has(props.selectedRuleId)) {
    return model.value.domainOf.get(props.selectedRuleId)!
  }
  return activeDomains.value[0]?.id ?? ''
})

const focusDomainMeta = computed(
  () => activeDomains.value.find(d => d.id === focusDomainId.value) ?? activeDomains.value[0],
)

// 将聚焦域主题色转为 CSS RGB 三元组，供深空背景星云微光平滑过渡
function hexToRgb(hex: string): string {
  const clean = hex.replace('#', '')
  if (clean.length !== 6) return '255, 159, 67'
  const n = Number.parseInt(clean, 16)
  return `${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}`
}

const focusRgb = computed(() => hexToRgb(focusDomainMeta.value?.color ?? '#ff9f43'))

// 焦点星系主舞台中心 + 外围非对称安全星带（无论点选哪个业务域，始终保持 >=240 逻辑单位净空）
const FOCUS_CENTER: [number, number] = [420, 195]
const OUTER_BELT_IQUANT: Array<[number, number]> = [
  [818, 92],
  [908, 224],
  [765, 326],
  [106, 92],
  [122, 312],
]
const OUTER_BELT_DIMPLE: Array<[number, number]> = [
  [825, 108],
  [848, 286],
  [116, 268],
  [114, 102],
]

// 聚焦域卫星固定非对称轨道位：左右独立纵带错开，标签严格向外指，从几何上杜绝任何文字与行星重叠
const SATELLITE_SLOTS: Array<{ pos: [number, number]; labelPos: 'left' | 'right'; curve: number }> = [
  { pos: [548, 294], labelPos: 'right', curve: 0.16 },
  { pos: [562, 98], labelPos: 'right', curve: -0.18 },
  { pos: [588, 196], labelPos: 'right', curve: 0.08 },
  { pos: [292, 124], labelPos: 'left', curve: 0.18 },
  { pos: [278, 248], labelPos: 'left', curve: -0.16 },
]

// 关联经验薄荷菱形专属上轨位（独立于所有规则卫星与外围行星）
const EXP_ORBIT_POS: [number, number] = [448, 54]

const graphOption = computed<EChartsOption>(() => {
  const { domainRules, relations, expByDomain } = model.value
  const focus = focusDomainId.value
  const nodes: Array<Record<string, unknown>> = []
  const links: Array<Record<string, unknown>> = []

  const focusedRuleIds = new Set<string>()
  const belt = props.platform === 'iquant' ? OUTER_BELT_IQUANT : OUTER_BELT_DIMPLE
  const domainNodePos = new Map<string, [number, number]>()

  let outerIdx = 0
  for (const dom of activeDomains.value) {
    const count = domainRules.get(dom.id)?.length ?? 0
    const isFocus = dom.id === focus
    const [x, y] = isFocus ? FOCUS_CENTER : (belt[outerIdx++ % belt.length] ?? [dom.x, dom.y])
    domainNodePos.set(dom.id, [x, y])

    const size = Math.max(28, Math.min(40, 24 + count * 1.15))
    nodes.push({
      id: `dom:${dom.id}`,
      name: `${dom.label} (${count})`,
      value: [x, y],
      symbolSize: isFocus ? size + 14 : size,
      kind: 'domain',
      domainId: dom.id,
      itemStyle: {
        color: dom.color,
        borderColor: isFocus ? '#f6fbff' : 'rgba(255,255,255,0.22)',
        borderWidth: isFocus ? 2.5 : 1.2,
        shadowBlur: isFocus ? 28 : 12,
        shadowColor: isFocus ? dom.color : 'rgba(0,0,0,0.48)',
      },
      label: {
        show: true,
        position: 'bottom',
        distance: isFocus ? 9 : 7,
        formatter: `{name|${dom.label}} {cnt|${count}}`,
        backgroundColor: 'rgba(13, 15, 19, 0.88)',
        borderRadius: 5,
        padding: isFocus ? [3, 8] : [2, 6],
        rich: {
          name: {
            color: isFocus ? '#f8f8f8' : '#c6c6c6',
            fontWeight: isFocus ? 600 : 500,
            fontSize: isFocus ? 12 : 11,
          },
          cnt: {
            color: dom.color,
            fontWeight: 700,
            fontSize: isFocus ? 12 : 11,
          },
        },
      },
    })

    if (isFocus) {
      // 优先把当前右侧选中的规则放在第一颗最显眼卫星位
      const rawRules = domainRules.get(dom.id) ?? []
      const sorted = props.selectedRuleId && rawRules.some(r => r.id === props.selectedRuleId)
        ? [
            rawRules.find(r => r.id === props.selectedRuleId)!,
            ...rawRules.filter(r => r.id !== props.selectedRuleId),
          ]
        : rawRules
      const childRules = sorted.slice(0, SATELLITE_SLOTS.length)

      childRules.forEach((rule, idx) => {
        const slot = SATELLITE_SLOTS[idx]
        focusedRuleIds.add(rule.id)
        const isSelected = rule.id === props.selectedRuleId
        const shortName = rule.title.length > 13 ? `${rule.title.slice(0, 13)}…` : rule.title
        nodes.push({
          id: `rule:${rule.id}`,
          name: shortName,
          fullTitle: rule.title,
          ruleId: rule.id,
          kind: 'rule',
          value: slot.pos,
          symbolSize: isSelected ? 14 : 10,
          itemStyle: {
            color: isSelected ? '#ff9f43' : dom.color,
            borderColor: isSelected ? '#ffffff' : '#101216',
            borderWidth: 2,
            shadowBlur: isSelected ? 14 : 6,
            shadowColor: isSelected ? '#ff9f43' : dom.color,
          },
          label: {
            show: true,
            position: slot.labelPos,
            distance: 8,
            color: isSelected ? '#ffffff' : '#d2d6dc',
            fontSize: isSelected ? 11.5 : 11,
            fontWeight: isSelected ? 600 : 400,
          },
        })
        links.push({
          source: `dom:${dom.id}`,
          target: `rule:${rule.id}`,
          lineStyle: {
            color: isSelected ? '#ff9f43' : dom.color,
            width: isSelected ? 2 : 1.2,
            opacity: isSelected ? 0.92 : 0.52,
            curveness: slot.curve,
          },
        })
      })

      // 挂接的排障经验薄荷菱形卫星
      const expCount = expByDomain.get(dom.id)?.length ?? 0
      if (expCount > 0) {
        nodes.push({
          id: `exp:${dom.id}`,
          name: `${expCount} 条关联经验`,
          kind: 'experience',
          value: EXP_ORBIT_POS,
          symbol: 'diamond',
          symbolSize: 14,
          itemStyle: {
            color: '#4be3b5',
            borderColor: '#101216',
            borderWidth: 1.6,
            shadowBlur: 14,
            shadowColor: '#4be3b5',
          },
          label: {
            show: true,
            position: 'right',
            distance: 8,
            color: '#4be3b5',
            fontSize: 11,
            fontWeight: 600,
          },
        })
        links.push({
          source: `dom:${dom.id}`,
          target: `exp:${dom.id}`,
          lineStyle: { color: '#4be3b5', width: 1.4, opacity: 0.78, curveness: -0.18 },
        })
      }
    }
  }

  // 域间 / 规则间真实串联虚线弧桥（共享错误码或同故障链路，悬停显示依据）
  const bridged = new Set<string>()
  for (const [ruleId, rels] of relations.entries()) {
    const domA = model.value.domainOf.get(ruleId)
    for (const rel of rels) {
      const domB = model.value.domainOf.get(rel.targetId)
      if (!domA || !domB) continue
      if (focusedRuleIds.has(ruleId) && focusedRuleIds.has(rel.targetId)) {
        const pair = [ruleId, rel.targetId].sort().join('|')
        if (!bridged.has(pair)) {
          bridged.add(pair)
          links.push({
            source: `rule:${ruleId}`,
            target: `rule:${rel.targetId}`,
            relationReason: rel.reason,
            lineStyle: { color: '#ff9f43', width: 1.15, type: 'dashed', opacity: 0.62, curveness: 0.28 },
          })
        }
      } else if (domA !== domB && domainNodePos.has(domA) && domainNodePos.has(domB)) {
        const pair = [domA, domB].sort().join('|')
        if (!bridged.has(pair)) {
          bridged.add(pair)
          const involvesFocus = domA === focus || domB === focus
          links.push({
            source: `dom:${domA}`,
            target: `dom:${domB}`,
            relationReason: rel.reason,
            lineStyle: {
              color: '#ff9f43',
              width: 1.15,
              type: 'dashed',
              opacity: involvesFocus ? 0.28 : 0.42,
              curveness: 0.22,
            },
          })
        }
      }
    }
  }

  return {
    animationDuration: 420,
    animationDurationUpdate: 520,
    animationEasingUpdate: 'cubicInOut',
    grid: { left: 28, right: 28, top: 20, bottom: 26 },
    xAxis: { type: 'value', min: 0, max: 1000, show: false },
    yAxis: { type: 'value', min: 0, max: 390, inverse: true, show: false },
    tooltip: {
      trigger: 'item',
      backgroundColor: 'rgba(24, 26, 30, 0.94)',
      borderColor: '#363940',
      textStyle: { color: '#f3f3f3', fontSize: 12 },
      extraCssText: 'backdrop-filter: blur(8px); box-shadow: 0 8px 24px rgba(0,0,0,0.45); border-radius: 8px;',
      formatter: (params: unknown) => {
        const p = params as { dataType?: string; data?: { fullTitle?: string; name?: string; kind?: string; relationReason?: string } }
        if (p.dataType === 'edge' && p.data?.relationReason) {
          return `关联依据：<b>${p.data.relationReason}</b>`
        }
        if (p.data?.kind === 'rule') return `${p.data.fullTitle}<br/><small style="color:#9a9a9a">点击直达下方手册详情</small>`
        if (p.data?.kind === 'experience') return `${p.data.name}<br/><small style="color:#9a9a9a">点击切换至排障经验</small>`
        return `${String(p.data?.name || '')}<br/><small style="color:#9a9a9a">点击居中展开该业务域并筛选目录</small>`
      },
    },
    series: [{
      type: 'graph',
      coordinateSystem: 'cartesian2d',
      layout: 'none',
      emphasis: { focus: 'adjacency' },
      data: nodes,
      links,
    }],
  }
})

function toggleDomain(domainId: string) {
  emit('selectDomain', props.activeDomain === domainId ? '' : domainId)
}

function onGraphClick(params: ECElementEvent) {
  const data = params.data as { kind?: string; domainId?: string; ruleId?: string } | undefined
  if (!data) return
  if (data.kind === 'domain' && data.domainId) {
    toggleDomain(data.domainId)
  } else if (data.kind === 'rule' && data.ruleId) {
    emit('selectRule', data.ruleId)
  } else if (data.kind === 'experience') {
    emit('openExperience')
  }
}
</script>

<template>
  <section class="graph-shell surface-card" aria-label="知识关联星系拓扑图">
    <div class="graph-head">
      <div class="graph-title">
        <h3>{{ platformName }} 知识关联拓扑</h3>
        <div class="graph-legend" aria-hidden="true">
          <span><i class="dot" :style="{ background: focusDomainMeta?.color || '#ff9f43' }" />当前聚焦域</span>
          <span><i class="dot blue" />规则手册</span>
          <span><i class="diamond mint" />关联经验</span>
          <span><i class="dash" />同链路 / 共享错误码</span>
        </div>
      </div>
      <div class="graph-tools">
        <button
          v-if="activeDomain"
          type="button"
          class="clear-btn"
          @click="emit('selectDomain', '')"
        >
          重置默认焦点
        </button>
        <slot name="switch" />
      </div>
    </div>

    <div
      class="graph-canvas"
      :style="{ '--focus-rgb': focusRgb, '--focus-color': focusDomainMeta?.color || '#ff9f43' }"
    >
      <!-- 深空星轨与微星尘装饰层：克制呼吸感，不喧宾夺主 -->
      <svg class="cosmos-backdrop" viewBox="0 0 1160 288" preserveAspectRatio="none" aria-hidden="true">
        <ellipse
          cx="486"
          cy="144"
          rx="186"
          ry="100"
          fill="none"
          :stroke="`rgba(${focusRgb}, 0.16)`"
          stroke-width="1"
          stroke-dasharray="3 5"
          transform="rotate(-7 486 144)"
        />
        <ellipse
          cx="496"
          cy="146"
          rx="288"
          ry="134"
          fill="none"
          stroke="rgba(255,255,255,0.045)"
          stroke-width="1"
          stroke-dasharray="2 7"
          transform="rotate(-4 496 146)"
        />
        <ellipse cx="590" cy="148" rx="492" ry="154" fill="none" stroke="rgba(255,255,255,0.03)" stroke-width="1" />
        <g class="stars" fill="#ffffff">
          <circle cx="54" cy="34" r="1.1" opacity="0.28" />
          <circle cx="118" cy="162" r="0.9" opacity="0.18" />
          <circle cx="215" cy="36" r="1.3" opacity="0.22" />
          <circle cx="288" cy="256" r="1.0" opacity="0.20" />
          <circle cx="342" cy="50" r="0.9" opacity="0.18" />
          <circle cx="388" cy="268" r="1.4" opacity="0.24" />
          <circle cx="578" cy="22" r="1.1" opacity="0.26" />
          <circle cx="654" cy="62" r="0.8" opacity="0.18" />
          <circle cx="712" cy="252" r="1.2" opacity="0.22" />
          <circle cx="786" cy="38" r="1.0" opacity="0.24" />
          <circle cx="848" cy="172" r="0.9" opacity="0.16" />
          <circle cx="912" cy="30" r="1.3" opacity="0.26" />
          <circle cx="984" cy="106" r="1.0" opacity="0.20" />
          <circle cx="1056" cy="238" r="1.2" opacity="0.25" />
          <circle cx="1108" cy="66" r="0.9" opacity="0.20" />
          <circle cx="1028" cy="46" r="0.8" opacity="0.16" />
          <circle cx="176" cy="234" r="0.9" opacity="0.18" />
          <circle cx="628" cy="188" r="0.8" opacity="0.15" />
          <circle cx="446" cy="28" r="0.9" opacity="0.20" />
          <circle cx="744" cy="126" r="0.9" opacity="0.17" />
        </g>
        <circle cx="268" cy="98" r="1.4" :fill="focusDomainMeta?.color || '#ff9f43'" opacity="0.34" />
        <circle cx="688" cy="94" r="1.5" fill="#ff9f43" opacity="0.30" />
        <circle cx="822" cy="256" r="1.2" fill="#ff9f43" opacity="0.26" />
        <circle cx="1012" cy="178" r="1.4" fill="#4be3b5" opacity="0.26" />
      </svg>

      <div class="chart-layer">
        <EChartBox :option="graphOption" :height="288" aria-label="非对称有机知识拓扑图" @select="onGraphClick" />
      </div>
    </div>

    <div class="graph-foot">
      <div class="domain-pills" role="group" aria-label="快速切换业务域">
        <button
          v-for="dom in activeDomains"
          :key="dom.id"
          type="button"
          class="dpill"
          :class="{ active: focusDomainId === dom.id }"
          :style="focusDomainId === dom.id ? { borderColor: dom.color, background: `rgba(${hexToRgb(dom.color)}, 0.12)` } : undefined"
          @click="toggleDomain(dom.id)"
        >
          <i :style="{ background: dom.color }" />
          <span>{{ dom.label }}</span>
          <b>{{ model.domainRules.get(dom.id)?.length ?? 0 }}</b>
        </button>
      </div>
      <span class="foot-hint">焦点星系自动居中展开 · 点击外围行星或胶囊切换 · 悬停虚线查看关联依据</span>
    </div>
  </section>
</template>

<style scoped>
.graph-shell {
  padding: 12px 14px 11px;
  margin-bottom: 12px;
}

.graph-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 9px;
  flex-wrap: wrap;
}

.graph-title {
  display: flex;
  align-items: center;
  gap: 14px;
  flex-wrap: wrap;
}

.graph-title h3 {
  margin: 0;
  font-size: 13px;
  font-weight: 600;
  color: var(--text-primary);
}

.graph-legend {
  display: flex;
  align-items: center;
  gap: 12px;
  font-size: 11px;
  color: var(--text-muted);
  flex-wrap: wrap;
}

.graph-legend span {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

.dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
}

.dot.blue { background: var(--blue-text); }

.diamond {
  width: 7px;
  height: 7px;
  transform: rotate(45deg);
}

.diamond.mint { background: var(--success); }

.dash {
  width: 14px;
  border-top: 1.5px dashed var(--accent);
}

.graph-tools {
  display: flex;
  align-items: center;
  gap: 8px;
}

.clear-btn {
  border: 1px solid var(--brand-border);
  background: var(--accent-soft);
  color: var(--accent);
  border-radius: 6px;
  height: 24px;
  padding: 0 9px;
  font-size: 11.5px;
  cursor: pointer;
  transition: background 160ms ease, transform 120ms ease;
}

.clear-btn:hover {
  background: rgba(255, 159, 67, 0.2);
}

.clear-btn:active {
  transform: scale(0.97);
}

.graph-canvas {
  position: relative;
  border-radius: 9px;
  border: 1px solid #262930;
  overflow: hidden;
  background:
    radial-gradient(460px 250px at 42% 52%, rgba(var(--focus-rgb), 0.12), rgba(var(--focus-rgb), 0.025) 54%, transparent 78%),
    radial-gradient(300px 200px at 84% 28%, rgba(255, 159, 67, 0.07), transparent 72%),
    radial-gradient(240px 180px at 14% 78%, rgba(75, 227, 181, 0.05), transparent 74%),
    linear-gradient(180deg, #101216 0%, #0c0d10 100%);
  transition: background 360ms ease;
}

.cosmos-backdrop {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  pointer-events: none;
  z-index: 1;
}

.stars {
  animation: star-breathe 6.5s ease-in-out infinite alternate;
}

@keyframes star-breathe {
  from { opacity: 0.72; }
  to { opacity: 1; }
}

.chart-layer {
  position: relative;
  z-index: 2;
}

.graph-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-top: 9px;
  flex-wrap: wrap;
}

.domain-pills {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.dpill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 24px;
  padding: 0 9px;
  border-radius: 99px;
  background: #1a1a1a;
  border: 1px solid #2a2a2a;
  color: #a8a8a8;
  font-size: 11px;
  cursor: pointer;
  transition: border-color 160ms ease, background 160ms ease, color 160ms ease, transform 120ms ease;
}

.dpill:hover {
  border-color: #3d3d3d;
  color: var(--text-primary);
  background: #202020;
}

.dpill:active {
  transform: scale(0.97);
}

.dpill.active {
  color: #f4f4f4;
  font-weight: 500;
}

.dpill i {
  width: 6px;
  height: 6px;
  border-radius: 50%;
}

.dpill b {
  font-weight: 600;
  opacity: 0.85;
  font-variant-numeric: tabular-nums;
}

.foot-hint {
  font-size: 11px;
  color: var(--text-muted);
}

@media (prefers-reduced-motion: reduce) {
  .stars {
    animation: none;
  }
}
</style>
