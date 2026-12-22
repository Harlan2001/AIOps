<script setup lang="ts">
import type { distribution } from './distribution'

defineProps<{ data: ReturnType<typeof distribution>; total: number; label: string; active: string; disabled: boolean }>()
const emit = defineEmits<{ select:[key:string] }>()
</script>

<template>
  <section class="charts surface-card" :aria-label="label+'分布'">
    <div class="scopes">
      <div class="ring" aria-hidden="true">
        <svg viewBox="0 0 80 80">
          <circle v-for="s in data.segments" :key="s.key" cx="40" cy="40" r="34" fill="none" stroke-width="7"
            pathLength="100" :stroke="s.color" :stroke-dashoffset="-s.start"
            :stroke-dasharray="(s.share===100?100:Math.max(s.share*.7,s.share-1.5))+' 100'"
            :opacity="active.startsWith('scope-') && active!==s.key ? .3 : 1"/>
        </svg>
        <span>{{ total }}<small>条{{ label }}</small></span>
      </div>
      <div class="legend">
        <h3>适用条件分布</h3>
        <button v-for="s in data.segments" :key="s.key" :aria-pressed="active===s.key" :disabled="disabled"
          :title="'按适用条件筛选 · '+s.label" @click="emit('select',s.key)">
          <i :style="{background:s.color}"></i>{{ s.label }}<b>{{ s.ids.size }} 条</b>
        </button>
      </div>
    </div>
    <div class="steps">
      <div class="heading">
        <h3>核对步骤分布</h3>
        <span>平均 {{ data.average }} 步 / 条</span>
      </div>
      <div class="plot">
        <button v-for="b in data.bars" :key="b.key" :aria-pressed="active===b.key"
          :title="b.label+' · '+b.ids.size+' 条'+label" :aria-label="b.label+'，'+b.ids.size+' 条'+label"
          :disabled="disabled || !b.ids.size" @click="emit('select',b.key)">
          <b>{{ b.ids.size }}</b>
          <i :style="{height:b.ids.size?Math.max(3,42*b.ids.size/data.peak)+'px':'0'}"></i>
          <span>{{ b.label }}</span>
        </button>
      </div>
    </div>
  </section>
</template>

<style scoped>
.charts { min-height:128px; display:grid; grid-template-columns:minmax(288px,36%) 1fr; padding:14px 0; font-size:12px; font-variant-numeric:tabular-nums; background:linear-gradient(105deg,#1b1c1b,#171717 45%) }
.scopes,.steps { display:flex; align-items:center; gap:clamp(14px,2vw,36px); padding:0 clamp(18px,2vw,36px) }
.scopes { border-right:1px solid var(--border) }
.ring { position:relative; width:80px; flex:none; display:grid; place-items:center }
svg { width:100%; transform:rotate(-90deg) }
.ring span { position:absolute; text-align:center; font-size:17px; line-height:1.3 }
small { display:block; font-size:10px; color:var(--text-secondary) }
.legend { flex:1 }
h3 { font-size:13px; margin:0; font-weight:550; color:var(--text-primary) }
.legend h3 { margin:0 0 4px 5px }
button { background:none; border:none; cursor:pointer; font:inherit; color:var(--text-secondary); border-radius:5px; padding:0 }
button:not(:disabled):is(:hover,[aria-pressed=true]) { background:#2c2c2c; color:#fff }
button:disabled { cursor:default }
.legend button { width:100%; display:flex; align-items:center; gap:7px; padding:3px 5px; white-space:nowrap }
.legend i { width:7px; height:7px; border-radius:50% }
b { font-weight:400; color:#e0e0e0 }
.legend b { margin-left:auto }
.heading { flex:none; display:grid; gap:8px }
.heading span { color:var(--text-secondary) }
.plot { flex:1; display:flex; gap:3px; height:84px; position:relative; justify-content:center }
.plot::before { content:''; position:absolute; bottom:19px; height:1px; width:100%; background:var(--border); pointer-events:none }
.plot button { flex:1; max-width:110px; display:flex; flex-direction:column; align-items:center; justify-content:flex-end; font-size:11px }
.plot b { line-height:18px; font-size:12px }
.plot i { background:linear-gradient(#a2d5c9,#639d91); width:56%; max-width:38px; border-radius:3px 3px 0 0 }
.plot [aria-pressed=true] i { background:#ebc78d }
.plot span { height:19px; line-height:23px }
@media(max-width:1160px) {
 .steps { display:block }
 .heading { display:flex; justify-content:space-between }
 .plot { height:80px }
}
@media(max-width:760px) {
 .charts { grid-template-columns:1fr; padding:12px 14px; gap:12px }
 .scopes,.steps { border:0; padding:0 }
 .ring { width:70px }
 .legend { display:flex; flex-wrap:wrap; gap:4px 8px }
 .legend h3 { width:100%; margin:0 }
 .legend button { width:auto; padding:2px 0; gap:4px; font-size:11px }
 .plot { gap:0 }
 .plot span { white-space:nowrap; font-size:10px }
}
</style>
