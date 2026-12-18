<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ReloadOutlined } from '@ant-design/icons-vue'
import { message } from 'ant-design-vue'

import {
  getPreopenStatus,
  refreshPreopen,
  type BlockerItem,
  type DimensionResult,
  type PreopenSnapshot,
} from '@/api/preopen'
import PageHeader from '@/components/PageHeader.vue'

/* ---- 映射 ---- */
const STATE_MAP: Record<string, { color: string; text: string }> = {
  tradable: { color: 'success', text: '可以交易' },
  degraded: { color: 'warning', text: '待确认（部分通道无法验证）' },
  not_ready: { color: 'error', text: '暂不可交易' },
  outside_hours: { color: 'default', text: '非交易时段' },
}
const SESSION_MAP: Record<string, string> = {
  trading: '交易时段', pre_open: '开盘前', lunch_break: '午间休市',
  closed: '已收盘', holiday: '非交易日',
}
const DIM_LABELS: Record<string, string> = {
  bis_init: 'bis 基础信息就绪',
  core_services: '核心服务就绪',
  trade_channels: '交易通道连通',
}
const DIM_ICONS: Record<string, string> = {
  bis_init: '①',
  core_services: '②',
  trade_channels: '③',
}
const TASK_MARK: Record<string, { color: string; text: string }> = {
  '2': { color: 'success', text: '✓' },
  '-1': { color: 'error', text: '✗' },
  '0': { color: 'warning', text: '○' },
  '1': { color: 'processing', text: '◐' },
  missing: { color: 'default', text: '?' },
}
const CH_NET: Record<string, string> = {
  reachable: '可达', unreachable: '不通', unknown: '?',
}
const CH_SESS: Record<string, { color: string; text: string }> = {
  established: { color: 'success', text: '全部正常' },
  degraded: { color: 'warning', text: '部分降级' },
  disconnected: { color: 'error', text: '已断开' },
  evidence_unavailable: { color: 'warning', text: '心跳不可用' },
  error: { color: 'error', text: '错误' },
  unknown: { color: 'default', text: '未知' },
}

/* ---- 状态 ---- */
const snapshot = ref<PreopenSnapshot | null>(null)
const loading = ref(false)
const refreshing = ref(false)
const errorMsg = ref('')

const hasData = computed(() => snapshot.value?.status === 'ok')
const stateTone = computed(() =>
  STATE_MAP[snapshot.value?.preopen_state ?? ''] ?? { color: 'default', text: '未知' },
)
const sessionText = computed(() => SESSION_MAP[snapshot.value?.calendar?.session ?? ''] ?? '—')
const dimensions = computed<Record<string, DimensionResult>>(() => snapshot.value?.dimensions ?? {})
const dimKeys = computed(() => Object.keys(dimensions.value))

function block(dk: string): BlockerItem[] {
  return (dimensions.value[dk]?.blockers ?? []) as BlockerItem[]
}
function dimTag(state: string) {
  if (state === 'pass') return { color: 'success', text: '通过' }
  if (state === 'fail') return { color: 'error', text: '未通过' }
  return { color: 'default', text: '跳过' }
}

/* ---- 生命周期 ---- */
async function load() {
  loading.value = true; errorMsg.value = ''
  try { snapshot.value = await getPreopenStatus() }
  catch (e) { errorMsg.value = e instanceof Error ? e.message : String(e) }
  finally { loading.value = false }
}
async function manualRefresh() {
  refreshing.value = true
  try { snapshot.value = await refreshPreopen(); message.success('检查已完成') }
  catch (e) { message.error(e instanceof Error ? e.message : '检查失败') }
  finally { refreshing.value = false }
}
const POLL_INTERVAL = 30000
let timer: ReturnType<typeof setInterval> | null = null
onMounted(() => { void load(); timer = setInterval(() => void load(), POLL_INTERVAL) })
onBeforeUnmount(() => { if (timer !== null) clearInterval(timer) })
</script>

<template>
  <PageHeader
    title="开盘检查"
    description="交易日开盘前自动检查 bis 基础信息、盘前文件导入、核心服务与交易通道，判定能否交易。"
  >
    <template #extra>
      <a-button type="primary" :loading="refreshing" @click="manualRefresh">
        <template #icon><ReloadOutlined /></template> 立即检查
      </a-button>
    </template>
  </PageHeader>

  <a-alert v-if="errorMsg" type="error" show-icon :message="errorMsg" style="margin-bottom:16px" />
  <a-empty v-if="!loading && !errorMsg && !hasData"
    :description="snapshot?.message || '尚未完成首次检查'" style="padding:60px 0" />

  <template v-if="hasData">
    <!-- ====== 门禁结论条 ====== -->
    <a-card :class="['gate-card', `gate-${stateTone.color}`]">
      <div class="gate-main">
        <a-tag :color="stateTone.color" class="gate-tag">{{ stateTone.text }}</a-tag>
        <div class="gate-meta">
          <span>{{ snapshot?.checked_at }}</span>
          <span>{{ snapshot?.calendar?.is_trading_day ? '交易日' : '非交易日' }} · {{ sessionText }}</span>
        </div>
      </div>
      <div v-if="snapshot?.blockers?.length" class="gate-blockers">
        <p v-for="b in snapshot.blockers" :key="b.dimension + b.object">
          <strong>{{ b.object }}</strong> — {{ b.reason }}
        </p>
      </div>
    </a-card>

    <!-- ====== 三维度卡片 ====== -->
    <a-row :gutter="16" class="dim-grid">
      <a-col v-for="dk in dimKeys" :key="dk" :xs="24" :md="8">
        <a-card size="small"
          :class="['dim-card', {
            'dim-err': dimensions[dk]?.state === 'fail',
          }]"
        >
          <!-- 标题 -->
          <div class="dim-head">
            <span class="dim-icon">{{ DIM_ICONS[dk] }}</span>
            <span class="dim-title">{{ DIM_LABELS[dk] }}</span>
            <a-tag :color="dimTag(dimensions[dk]?.state).color" size="small">
              {{ dimTag(dimensions[dk]?.state).text }}
            </a-tag>
          </div>

          <!-- ① bis 基础信息就绪 -->
          <template v-if="dk === 'bis_init'">
            <div v-if="dimensions[dk]?.tasks && Object.keys(dimensions[dk].tasks).length" class="task-list">
              <div v-for="(info, tid) in dimensions[dk].tasks" :key="tid" class="task-row">
                <a-tag :color="(TASK_MARK[info.status]||{color:'default'}).color" class="task-dot">
                  {{ (TASK_MARK[info.status]||{text:info.status}).text }}
                </a-tag>
                <span class="task-name">{{ info.name || tid }}</span>
              </div>
            </div>
            <div v-if="block(dk).length" class="dim-err">
              <p v-for="b in block(dk)" :key="b.object">{{ b.object }}：{{ b.reason }}</p>
            </div>
          </template>

          <!-- ② 核心服务就绪 → 只给结论，不列服务 -->
          <template v-if="dk === 'core_services'">
            <div v-if="block(dk).length" class="dim-err">
              <p v-for="b in block(dk)" :key="b.object">{{ b.object }}：{{ b.reason }}</p>
            </div>
            <p v-else class="dim-ok-text">全部服务 actuator 健康，关键组件正常</p>
          </template>

          <!-- ③ 交易通道连通 -->
          <template v-if="dk === 'trade_channels'">
            <div v-if="dimensions[dk]?.channels?.length" class="ch-list">
              <div v-for="ch in dimensions[dk].channels" :key="ch.id"
                :class="['ch-row', { 'ch-bad': ch.state !== 'pass' }]"
              >
                <div class="ch-line1">
                  <strong>{{ ch.id }}</strong>
                  <span class="ch-market">{{ ch.market }}</span>
                  <a-tag :color="(CH_SESS[ch.session_status]||{color:'default'}).color" size="small">
                    {{ (CH_SESS[ch.session_status]||{text:ch.session_status}).text }}
                  </a-tag>
                </div>
                <div class="ch-line2">
                  <span>网络 {{ (CH_NET[ch.network]||ch.network) }}</span>
                </div>
                <!-- 会话明细 -->
                <div v-if="ch.sessions?.length" class="sess-list">
                  <div v-for="s in ch.sessions" :key="s.service_id" class="sess-row">
                    <a-tag :color="s.status ? 'success' : (s.required ? 'error' : 'warning')" size="small">
                      {{ s.status ? '✓' : '✗' }}
                    </a-tag>
                    <span class="sess-role">{{ s.role }}</span>
                    <span class="sess-addr">{{ s.address }}</span>
                  </div>
                </div>
                <p v-if="ch.reason"
                  :class="['ch-reason', { 'ch-reason-warn': ch.state === 'pass' }]">{{ ch.reason }}</p>
              </div>
            </div>
            <div v-if="block(dk).length && !dimensions[dk]?.channels?.length" class="dim-err">
              <p v-for="b in block(dk)" :key="b.object">{{ b.object }}：{{ b.reason }}</p>
            </div>
            <p v-if="dimensions[dk]?.note" class="dim-note">{{ dimensions[dk]?.note }}</p>
          </template>
        </a-card>
      </a-col>
    </a-row>
  </template>
</template>

<style scoped>
/* ---- 门禁 ---- */
.gate-card { margin-bottom: 16px; }
.gate-main { display: flex; flex-wrap: wrap; gap: 16px; align-items: center; justify-content: space-between; }
.gate-tag { margin: 0; font-size: 20px; padding: 8px 20px; }
.gate-meta { display: flex; flex-wrap: wrap; gap: 18px; color: var(--text-muted); font-size: 13px; }
.gate-blockers { margin-top: 14px; padding-top: 12px; border-top: 1px solid var(--border-soft); }
.gate-blockers p { margin: 4px 0; color: var(--danger); font-size: 13px; }

/* ---- 维度卡片 ---- */
.dim-grid { row-gap: 16px; }
.dim-card.dim-err { border-color: rgba(255, 143, 143, 0.3); background: rgba(255, 143, 143, 0.05); }
.dim-head { display: flex; align-items: center; gap: 8px; margin-bottom: 12px; }
.dim-icon { font-size: 14px; color: var(--blue-text); }
.dim-title { font-size: 14px; font-weight: 600; flex: 1; }
.dim-ok-text { font-size: 12px; color: var(--text-muted); margin: 0; }
.dim-note { margin: 8px 0 0; color: var(--text-muted); font-size: 12px; font-style: italic; }
.dim-err { margin-top: 8px; padding-top: 8px; border-top: 1px solid var(--border-soft); }
.dim-err p { margin: 3px 0; color: var(--danger); font-size: 12px; }

/* ---- ① bis 任务 ---- */
.task-list { display: flex; flex-direction: column; gap: 2px; }
.task-row { display: flex; align-items: center; gap: 6px; padding: 4px 0; }
.task-dot { min-width: 28px; padding: 0 6px; text-align: center; line-height: 20px; }
.task-name { font-size: 13px; }

/* ---- ③ 通道 ---- */
.ch-list { display: flex; flex-direction: column; gap: 6px; }
.ch-row { padding: 8px; border-radius: 6px; background: var(--surface-subtle); border: 1px solid var(--border-soft); }
.ch-bad { border-color: rgba(255, 143, 143, 0.25); background: rgba(255, 143, 143, 0.05); }
.ch-line1 { display: flex; align-items: center; gap: 6px; }
.ch-market { font-size: 11px; color: var(--text-muted); }
.ch-line2 { margin-top: 4px; font-size: 11px; color: var(--text-muted); display: flex; gap: 4px; }
.sess-list { margin-top: 6px; display: flex; flex-direction: column; gap: 3px; }
.sess-row { display: flex; align-items: center; gap: 6px; }
.sess-role { font-size: 12px; }
.sess-addr { font-size: 11px; color: var(--text-muted); margin-left: auto; }
.ch-reason { margin: 6px 0 0; font-size: 12px; color: var(--danger); }
.ch-reason-warn { color: var(--warning); }
</style>