<script setup lang="ts">
import { computed } from 'vue'
import type { CallAnalysis } from '@/types/contract'
import { callRoute, isCallFailure } from './diagnosisReport'

const props = defineProps<{
  analysis: CallAnalysis
  timeline: NonNullable<CallAnalysis['timeline']>
}>()

const nodes = computed(() => callRoute(props.analysis, props.timeline))
</script>

<template>
  <div class="call-chain">
    <div class="chain-meta">
      <span v-if="analysis.trace">Trace <code>{{ analysis.trace }}</code></span>
      <span v-if="analysis.account">账号 <code>{{ analysis.account }}</code></span>
    </div>

    <ol class="chain-route" aria-label="同 Trace 服务的调用方向">
      <li v-for="(node, index) in nodes" :key="index" class="chain-hop">
        <div v-if="index" class="chain-edge" :class="{ unverified: node.unverified }">
          <svg viewBox="0 0 34 14" fill="none" aria-hidden="true">
            <path class="edge-shaft" d="M2 7h28" />
            <path d="m25 2 5 5-5 5" />
          </svg>
          <span>{{ node.linkLabel }}</span>
        </div>

        <details class="chain-node" :class="{ failure: node.failure }"><summary>
          <div class="node-header">
            <strong>{{ node.service }}</strong>
            <span v-if="node.failure" class="failure-label">报错点</span>
          </div>
          <code v-if="node.request" class="node-request">{{ node.request }}</code>
          </summary>
          <p v-if="node.detail">{{ node.detail }}</p>
          <small>{{ node.time }} · {{ node.source }}</small>
        </details>
      </li>
    </ol>

    <p v-if="analysis.impact" class="chain-impact">{{ analysis.impact }}</p>

    <details v-if="timeline.length" class="chain-timeline">
      <summary>查看日志时间线（{{ timeline.length }} 条）</summary>
      <ol aria-label="按发生时间排列的日志事件">
        <li v-for="(event, index) in timeline" :key="index" :class="{ failure: isCallFailure(event) }">
          <div class="event-title">
            <time>{{ event.time }}</time>
            <strong>{{ event.phase }}</strong>
          </div>
          <p v-if="event.detail">{{ event.detail }}</p>
          <small v-if="event.source">{{ event.source }}</small>
        </li>
      </ol>
    </details>
  </div>
</template>

<style scoped>
.chain-node summary { cursor: pointer; list-style: none; }
.chain-node summary::-webkit-details-marker { display: none; }
.chain-node summary::after {
  content: '展开证据 ﹀';
  display: block;
  margin-top: 6px;
  font-size: 11px;
  color: var(--text-muted);
}
.chain-node[open] summary::after{content:'收起证据'}
@media(prefers-reduced-motion:no-preference){.chain-edge path{animation:draw .65s ease-out}}
@keyframes draw{from{stroke-dasharray:0 50}to{stroke-dasharray:50 0}}
.call-chain { container-type: inline-size; min-width: 0; }
.chain-meta { display: flex; flex-wrap: wrap; gap: 4px 14px; color: var(--text-secondary); font-size: 12px; }
.chain-meta:not(:empty) { margin-bottom: 10px; }
.chain-meta code { color: var(--text-primary); overflow-wrap: anywhere; }
.chain-route { display: flex; margin: 0; padding: 0; list-style: none; }
.chain-hop { display: grid; flex: 1 1 0; min-width: 0; }
.chain-hop + .chain-hop { grid-template-columns: 76px minmax(0, 1fr); flex-basis: 76px; }
.chain-edge {
  display: grid; place-content: center; justify-items: center; gap: 3px;
  color: var(--brand-hover); font-size: 11px; white-space: nowrap;
}
.chain-edge svg { width: 34px; height: 14px; stroke: currentColor; stroke-width: 1.6; stroke-linecap: round; stroke-linejoin: round; }
.chain-edge.unverified { color: var(--warning); }
.chain-edge.unverified .edge-shaft { stroke-dasharray: 3 3; }
.chain-node {
  display: grid; align-content: start; gap: 6px;
  min-width: 0; padding: 12px; color: var(--text-secondary);
  background: var(--brand-soft); border: 1px solid var(--border-soft); border-radius: var(--radius-sm);
  overflow-wrap: anywhere;
}
.chain-node.failure { background: var(--danger-soft); border-color: color-mix(in srgb, var(--danger) 23%, var(--border-soft)); }
.node-header { display: flex; justify-content: space-between; align-items: baseline; flex-wrap: wrap; gap: 2px 6px; }
.node-header strong { color: var(--brand-hover); font-size: 14px; }
.failure .node-header strong, .failure-label { color: var(--danger); }
.failure-label { font-size: 11px; font-weight: 600; }
.node-request { font-size: 12px; line-height: 1.5; color: var(--text-primary); }
.chain-node p, .chain-impact { margin: 0; font-size: 12px; }
.chain-node small, .chain-timeline small { color: var(--text-secondary); font-size: 11px; overflow-wrap: anywhere; }
.chain-impact { margin-top: 9px; color: var(--text-secondary); }
.chain-timeline { margin-top: 8px; }
.chain-timeline summary { width: fit-content; color: var(--brand-hover); cursor: pointer; font-size: 12px; }
.chain-timeline ol { list-style: none; margin: 8px 0 0 4px; padding: 0; }
.chain-timeline li { position: relative; padding: 0 0 10px 12px; }
.chain-timeline li:not(:last-child) { box-shadow: inset 1px 0 var(--border); }
.chain-timeline li::before {
  content: ''; position: absolute; inset: .56em auto auto -3px;
  width: 7px; height: 7px; border-radius: 50%; background: var(--brand);
}
.chain-timeline .failure::before { background: var(--danger); }
.event-title { display: flex; flex-wrap: wrap; align-items: baseline; gap: 2px 10px; }
.event-title time { font: 11px ui-monospace, monospace; color: var(--text-secondary); }
.event-title strong { font-size: 12px; }
.failure .event-title strong { color: var(--danger); }
.chain-timeline p { margin: 0; font-size: 12px; }

@container (max-width: 625px) {
  .chain-route { display: grid; }
  .chain-hop + .chain-hop { grid-template-columns: minmax(0, 1fr); }
  .chain-edge { justify-content: start; grid-auto-flow: column; align-items: center; gap: 6px; padding: 4px 10px; }
  .chain-edge svg { transform: rotate(90deg); height: 16px; width: 26px; }
}
</style>
