<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ReloadOutlined } from '@ant-design/icons-vue'
import { message } from 'ant-design-vue'

import {
  getPreopenStatus,
  refreshPreopen,
  type PreopenService,
  type PreopenSnapshot,
} from '@/api/preopen'
import PageHeader from '@/components/PageHeader.vue'

interface Tone {
  color: string
  text: string
}

const HEALTH_MAP: Record<string, Tone> = {
  up: { color: 'success', text: '正常' },
  degraded: { color: 'warning', text: '降级' },
  down: { color: 'error', text: '异常' },
  unknown: { color: 'default', text: '未知' },
}
const INIT_MAP: Record<string, Tone> = {
  stopped: { color: 'default', text: '未启动' },
  initializing: { color: 'processing', text: '初始化中' },
  ready: { color: 'success', text: '就绪' },
  failed: { color: 'error', text: '失败' },
  unknown: { color: 'default', text: '未知' },
}
const JOB_MAP: Record<string, Tone> = {
  succeeded: { color: 'success', text: '成功' },
  failed: { color: 'error', text: '失败' },
  unknown: { color: 'default', text: '未知' },
}
const STATE_MAP: Record<string, Tone> = {
  tradable: { color: 'success', text: '可以交易' },
  not_ready: { color: 'error', text: '暂不可交易' },
  outside_hours: { color: 'default', text: '非交易时段' },
}
const SESSION_MAP: Record<string, string> = {
  trading: '交易时段',
  pre_open: '开盘前',
  lunch_break: '午间休市',
  closed: '已收盘',
  holiday: '非交易日',
}

const snapshot = ref<PreopenSnapshot | null>(null)
const loading = ref(false)
const refreshing = ref(false)
const errorMsg = ref('')

const services = computed<PreopenService[]>(
  () => snapshot.value?.services ?? [],
)
const hasData = computed(() => snapshot.value?.status === 'ok')
const stateTone = computed<Tone>(
  () => STATE_MAP[snapshot.value?.preopen_state ?? ''] ?? {
    color: 'default', text: '未知',
  },
)
const sessionText = computed(
  () => SESSION_MAP[snapshot.value?.calendar?.session ?? ''] ?? '—',
)

function toneOf(map: Record<string, Tone>, value: string): Tone {
  return map[value] ?? { color: 'default', text: value || '未知' }
}

async function load() {
  loading.value = true
  errorMsg.value = ''
  try {
    snapshot.value = await getPreopenStatus()
  } catch (e) {
    errorMsg.value = e instanceof Error ? e.message : String(e)
  } finally {
    loading.value = false
  }
}

async function manualRefresh() {
  refreshing.value = true
  try {
    snapshot.value = await refreshPreopen()
    message.success('检查已完成')
  } catch (e) {
    message.error(e instanceof Error ? e.message : '检查失败')
  } finally {
    refreshing.value = false
  }
}

const POLL_INTERVAL = 30000
let timer: ReturnType<typeof setInterval> | null = null
onMounted(() => {
  void load()
  timer = setInterval(() => void load(), POLL_INTERVAL)
})
onBeforeUnmount(() => {
  if (timer !== null) clearInterval(timer)
})
</script>

<template>
  <PageHeader
    title="开盘前健康检查"
    description="交易日开盘前自动判断 iQuant 能否交易；聚焦 bis / commons / front / risk，结合 actuator 健康与 xxl-job 初始化结果，也可手动立即检查。"
  >
    <template #extra>
      <a-button
        type="primary"
        :loading="refreshing"
        @click="manualRefresh"
      >
        <template #icon><ReloadOutlined /></template>
        立即检查
      </a-button>
    </template>
  </PageHeader>

  <a-alert
    v-if="errorMsg"
    type="error"
    show-icon
    :message="errorMsg"
    style="margin-bottom: 16px"
  />

  <a-empty
    v-if="!loading && !errorMsg && !hasData"
    :description="snapshot?.message || '尚未完成首次检查'"
    style="padding: 60px 0"
  />

  <template v-if="hasData">
    <a-card :class="['gate-card', `gate-${stateTone.color}`]">
      <div class="gate-main">
        <a-tag :color="stateTone.color" class="gate-tag">
          {{ stateTone.text }}
        </a-tag>
        <div class="gate-meta">
          <span>检查时间：{{ snapshot?.checked_at }}</span>
          <span>交易日：{{ snapshot?.calendar?.is_trading_day ? '是' : '否' }}
            （{{ sessionText }}）</span>
        </div>
      </div>
      <div v-if="snapshot?.blockers?.length" class="gate-blockers">
        <p v-for="b in snapshot.blockers" :key="b.service">
          <strong>{{ b.service }}</strong>：{{ b.reason }}
        </p>
      </div>
    </a-card>

    <a-row :gutter="16" class="svc-grid">
      <a-col v-for="svc in services" :key="svc.name" :xs="24" :md="12">
        <a-card :class="['svc-card', { 'svc-bad': svc.health !== 'up' || svc.init_state !== 'ready' }]">
          <div class="svc-head">
            <div>
              <strong class="svc-name">{{ svc.name }}</strong>
              <span class="muted">{{ svc.host }}</span>
            </div>
            <div class="svc-tags">
              <a-tag :color="toneOf(HEALTH_MAP, svc.health).color">
                健康 {{ toneOf(HEALTH_MAP, svc.health).text }}
              </a-tag>
              <a-tag :color="toneOf(INIT_MAP, svc.init_state).color">
                初始化 {{ toneOf(INIT_MAP, svc.init_state).text }}
              </a-tag>
            </div>
          </div>

          <p v-if="svc.health_reason" class="svc-reason">{{ svc.health_reason }}</p>

          <div v-if="Object.keys(svc.components).length" class="svc-line">
            <span class="line-label">关键组件：</span>
            <a-tag
              v-for="(st, key) in svc.components"
              :key="key"
              :color="st === 'UP' ? 'success' : 'error'"
              class="comp-tag"
            >
              {{ key }} {{ st }}
            </a-tag>
          </div>

          <div v-if="svc.jobs.length" class="job-list">
            <div v-for="(job, idx) in svc.jobs" :key="idx" class="job-item">
              <a-tag :color="toneOf(JOB_MAP, job.state).color" class="job-tag">
                {{ toneOf(JOB_MAP, job.state).text }}
              </a-tag>
              <span class="job-handler">{{ job.handler || '任务#' + job.job_id }}</span>
              <span v-if="job.message" class="job-msg">{{ job.message }}</span>
            </div>
          </div>
        </a-card>
      </a-col>
    </a-row>
  </template>
</template>

<style scoped>
.gate-card {
  margin-bottom: 16px;
}

.gate-main {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  align-items: center;
  justify-content: space-between;
}

.gate-tag {
  margin: 0;
  font-size: 18px;
  padding: 6px 16px;
}

.gate-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 18px;
  color: var(--text-muted);
  font-size: 13px;
}

.gate-blockers {
  margin-top: 14px;
  padding-top: 12px;
  border-top: 1px solid var(--border-soft);
}

.gate-blockers p {
  margin: 4px 0;
  color: #cf1322;
}

.svc-grid {
  row-gap: 16px;
}

.svc-card.svc-bad {
  border-color: rgba(207, 19, 34, 0.35);
}

.svc-head {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: flex-start;
  justify-content: space-between;
}

.svc-name {
  margin-right: 10px;
  font-size: 15px;
}

.muted {
  color: var(--text-muted);
  font-size: 12px;
}

.svc-tags {
  display: flex;
  gap: 6px;
}

.svc-reason {
  margin: 12px 0 0;
  color: #d46b08;
  font-size: 13px;
}

.svc-line {
  margin-top: 14px;
}

.line-label {
  color: var(--text-muted);
  font-size: 13px;
}

.comp-tag {
  margin-bottom: 4px;
}

.job-list {
  margin-top: 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.job-item {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  font-size: 13px;
}

.job-tag {
  margin: 0;
}

.job-handler {
  color: var(--text-primary);
}

.job-msg {
  flex-basis: 100%;
  color: #cf1322;
}
</style>
