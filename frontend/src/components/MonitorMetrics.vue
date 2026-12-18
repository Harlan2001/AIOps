<script setup lang="ts">
import { RightOutlined } from '@ant-design/icons-vue'
import type { Component } from 'vue'

defineProps<{
  metrics: { key: string; label: string; value?: number | string; icon: Component; color: string; hint: string; note?: string }[]
  loading: boolean
}>()
defineEmits<{ select: [key: string] }>()
</script>

<template>
  <div class="metrics" :aria-busy="loading">
    <button v-for="item in metrics" :key="item.key" type="button" :style="{ '--accent': item.color }"
      :disabled="loading || item.value == null" :title="item.hint" @click="$emit('select', item.key)">
      <span class="metric-label"><component :is="item.icon" />{{ item.label }}</span>
      <strong>{{ item.value?.toLocaleString('zh-CN') ?? '—' }}</strong>
      <small v-if="item.note" :title="item.note">{{ item.note }}</small>
      <RightOutlined class="chevron" />
    </button>
  </div>
</template>

<style scoped>
.metrics { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:14px; margin-bottom:18px; }
button { position:relative; text-align:left; padding:16px 20px; border:1px solid var(--border);
  background:linear-gradient(116deg,color-mix(in srgb,var(--accent) 9%,var(--surface)),var(--surface) 82%);
  color:#fff; border-radius:16px; cursor:pointer; transition:border-color .18s; }
button:disabled { cursor:default; }
button:enabled:hover, button:focus-visible { border-color:color-mix(in srgb,var(--accent) 55%,transparent); }
.metric-label { display:flex; align-items:center; gap:9px; color:#f2f3f9; font-size:14px; }
.metric-label :deep(.anticon) { font-size:17px; color:var(--accent); }
small { display:block; max-width:100%; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; font-size:12px; color:#c7cad3; margin-top:6px; }
button { min-width:0; }
button:has(small) .metric-label :deep(.anticon) { padding:6px; border-radius:9px; background:color-mix(in srgb,var(--accent) 12%,transparent); }
button:has(small) .chevron {top:24px;}
strong { display:block; margin-top:9px; font-size:clamp(23px,2.2vw,32px); font-weight:600; line-height:1.2; font-variant-numeric:tabular-nums; }
.chevron { position:absolute; right:16px; top:20px; color:#c3c4ce; font-size:11px; }
button:hover .chevron { color:var(--accent); }
@media(max-width:800px){.metrics { grid-template-columns:repeat(2,minmax(0,1fr)); gap:10px; } button {padding:13px 15px;} .chevron {right:12px;top:17px;} }
@media(max-width:420px){.chevron {display:none;} .metric-label {font-size:12px;gap:6px;} }
</style>
