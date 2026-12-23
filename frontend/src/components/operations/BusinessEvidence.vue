<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { useOperations } from './useOperations'
interface Check {name:string;key:string;phase:string;state:string;source:string;note:string;value?:number|string}
interface Series { name:string;source:string;state:string;today?:number;history:{day:string;count?:number}[];average?:number;difference?:number;percent?:number }
export interface Business {checked_at:string;checks:Check[];series:Series[];failed:string[]}
defineProps<{phase:string}>()
const report=ref<Business>()
const {call,busy,error}=useOperations()
const labels:Record<string,string>={normal:'符合条件',alert:'有异常',review:'待复核',unknown:'证据不足',missing:'暂无当日记录',day_mismatch:'业务日不符',unavailable:'读取失败'}
async function load(){report.value=await call<Business>('business')}
onMounted(load)
</script>
<template>
  <section class="op-card">
    <header><h3>现场业务核对</h3><small>{{ report?.checked_at.replace('T',' ').slice(0,19) }} · 最多缓存 30 秒</small>
      <a-button :loading="busy" @click="load">更新数据</a-button></header>
    <p v-if="error || report?.failed.length" role="alert">{{ error||'读取失败 · '+report?.failed.join('、') }}</p>
    <template v-if="report">
      <div v-for="item in report.checks.filter(c=>c.phase===phase)" :key="item.key">
        <b :class="{bad:item.state==='alert'}">{{ item.name }} · {{ labels[item.state] }} · {{ item.value??'—' }}</b>
        <p>{{ item.source }} · {{ item.note }}</p>
      </div>
      <template v-if="phase!=='pre'">
        <p>分品种统计明细，不代表全平台总量。比较最近一个有记录的历史日和此前 7 个有记录的历史日，缺失日期不补零，盘中累计不与全天直接比较。</p>
        <details v-for="s in report.series" :key="s.name" open>
          <summary>{{ s.name }} · 今日 {{ s.today!=null?s.today+' 条':labels[s.state] }} · {{ s.source }}</summary>
          <div class="op-tags"><span v-for="p in [...s.history].reverse()" :key="p.day">{{ p.day }} · {{ p.count??'待核对' }}</span></div>
          <p v-if="s.percent!=null">前七日均值 {{ s.average }} · 最近历史日相差 {{ s.difference }} 条（{{ s.percent }}%） · 未配置波动阈值</p>
          <p v-else>有效历史不足或有订正、重复记录，暂不计算差值。</p>
        </details>
        <p v-if="!report.checks.some(c=>c.phase===phase)">当前阶段仅展示可核对的成交明细，其他业务状态待核实。</p>
      </template>
    </template>
  </section>
</template>
