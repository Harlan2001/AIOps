<script setup lang="ts">
defineProps<{
  metrics: { key: string; label: string; value?: number | string; color: string; hint: string; note?: string; ratio?: number; points?: (number | null)[] }[]
  loading: boolean
}>()
defineEmits<{ select: [key: string] }>()
</script>

<template>
  <div class="metrics surface-card" :aria-busy="loading">
    <button v-for="item in metrics" :key="item.key" type="button" :style="{ '--accent': item.color }"
      :disabled="loading || item.value == null" :title="item.hint" @click="$emit('select', item.key)">
      <span>{{ item.label }}</span>
      <div class="value">
        <strong>{{ item.value?.toLocaleString('zh-CN') ?? '—' }}</strong>
        <span v-if="item.ratio != null" class="ratio" aria-hidden="true"><i :style="{ width: item.ratio * 100 + '%' }" /></span>
        <span v-else-if="item.points && item.points.length > 1" class="spark" aria-hidden="true">
          <i v-for="(point,i) in item.points" :key="i"
            :style="{ opacity:item.key === 'peak' && point !== item.value ? .38 : 1, height: (point ?? 0) / Math.max(1, ...item.points.map(p => p ?? 0)) * 100 + '%' }" />
        </span>
      </div>
      <small v-if="item.note" :title="item.note">{{ item.note }}</small>
    </button>
  </div>
</template>

<style scoped>
.metrics { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); margin-bottom:16px; overflow:hidden; }
button { min-width:0; text-align:left; padding:13px 18px; color:var(--text-secondary); background:none; border:0; font-size:13px; cursor:pointer; }
button + button { border-left:1px solid var(--border); }
button:disabled { cursor:default; }
button:enabled:hover, button:focus-visible { background:var(--surface-hover); }
.value { display:flex; align-items:center; justify-content:space-between; gap:8px; margin:4px 0; }
strong { color:var(--text-primary); font-weight:500; font-size:20px; font-variant-numeric:tabular-nums; }
small { display:block; font-size:12px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.ratio,.spark { display:flex; width:min(38%,78px); overflow:hidden; align-items:end; }
.ratio { height:4px; background:#393939; border-radius:2px; }
.spark { height:21px; gap:3px; justify-content:flex-end; }
i { background:var(--accent); height:100%; }
.spark i { flex:1; max-width:7px; border-radius:1px; }
@media(max-width:760px) {
 .metrics { grid-template-columns:repeat(2,minmax(0,1fr)); }
 button { padding:10px 12px; }
 button:nth-child(3) { border-left:0; }
 button:nth-child(n+3) { border-top:1px solid var(--border); }
}
</style>
