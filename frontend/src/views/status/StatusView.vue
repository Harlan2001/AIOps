<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ReloadOutlined } from '@ant-design/icons-vue'
import { message } from 'ant-design-vue'

import {
  getProbeStatus,
  refreshProbe,
  type ProbeSnapshot,
  type ServiceStatus,
} from '@/api/probe'
import PageHeader from '@/components/PageHeader.vue'

interface Tone {
  color: string
  text: string
}

const INIT_MAP: Record<string, Tone> = {
  stopped: { color: 'default', text: '未启动' },
  initializing: { color: 'processing', text: '初始化中' },
  ready: { color: 'success', text: '就绪' },
  failed: { color: 'error', text: '失败' },
}
const HEALTH_MAP: Record<string, Tone> = {
  up: { color: 'success', text: '正常' },
  degraded: { color: 'warning', text: '降级' },
  down: { color: 'error', text: '异常' },
  unknown: { color: 'default', text: '未知' },
}
const TRADE_MAP: Record<string, Tone> = {
  tradable: { color: 'success', text: '可交易' },
  outside_hours: { color: 'default', text: '非交易时段' },
  not_ready: { color: 'error', text: '未就绪' },
}
const SESSION_MAP: Record<string, string> = {
  trading: '交易时段',
  pre_open: '开盘前',
  lunch_break: '午间休市',
  closed: '已收盘',
  holiday: '非交易日',
}

const snapshot = ref<ProbeSnapshot | null>(null)
const loading = ref(false)
const refreshing = ref(false)
const errorMsg = ref('')

const services = computed<ServiceStatus[]>(() => snapshot.value?.services ?? [])
const hasData = computed(() => snapshot.value?.status === 'ok')
const tradeInfo = computed<Tone>(
  () => TRADE_MAP[snapshot.value?.tradable_state ?? ''] ?? {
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
    snapshot.value = await getProbeStatus()
  } catch (e) {
    errorMsg.value = e instanceof Error ? e.message : String(e)
  } finally {
    loading.value = false
  }
}

async function manualRefresh() {
  refreshing.value = true
  try {
    snapshot.value = await refreshProbe()
    message.success('状态已刷新')
  } catch (e) {
    message.error(e instanceof Error ? e.message : '刷新失败')
  } finally {
    refreshing.value = false
  }
}

const columns = [
  { title: '服务', dataIndex: 'name', width: 210 },
  { title: '分组', dataIndex: 'group', width: 110, responsive: ['lg'] },
  { title: '主机', dataIndex: 'host', width: 140, responsive: ['xl'] },
  { title: '初始化状态', key: 'init', width: 120 },
  { title: 'Health', key: 'health', width: 100 },
  { title: '监听端口', key: 'ports', width: 170 },
  { title: '进程', key: 'process', width: 150 },
]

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
    title="服务状态"
    description="iQuant 各服务初始化状态、健康检查与可交易状态，按配置周期主动探测；推断模式（进程 + 监听端口 + 日志启动标志）。"
  >
    <template #extra>
      <a-button
        type="primary"
        :loading="refreshing"
        @click="manualRefresh"
      >
        <template #icon><ReloadOutlined /></template>
        立即探测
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
    :description="snapshot?.message || '尚未完成首次探测'"
    style="padding: 60px 0"
  />

  <template v-if="hasData">
    <a-row :gutter="16" class="status-overview">
      <a-col :xs="24" :sm="12" :lg="8">
        <a-card>
          <a-statistic
            :value-style="{ color: tradeInfo.color === 'error' ? '#cf1322' : undefined }"
            :title="tradeInfo.text"
            :value="snapshot?.tradable_state === 'tradable' ? '交易就绪' : ''"
          >
            <template #formatter>
              <a-tag :color="tradeInfo.color" class="state-tag">
                {{ tradeInfo.text }}
              </a-tag>
            </template>
          </a-statistic>
          <p v-if="snapshot?.tradable_blockers?.length" class="blockers">
            未就绪：{{ snapshot.tradable_blockers.join('、') }}
          </p>
        </a-card>
      </a-col>
      <a-col :xs="24" :sm="12" :lg="8">
        <a-card title="交易日历">
          <p>交易日：{{ snapshot?.calendar?.is_trading_day ? '是' : '否' }}</p>
          <p>当前：{{ sessionText }}</p>
          <p class="muted">{{ snapshot?.calendar?.datetime }}</p>
        </a-card>
      </a-col>
      <a-col :xs="24" :sm="24" :lg="8">
        <a-card title="Health 分布">
          <a-tag
            v-for="(count, key) in snapshot?.summary?.health"
            :key="key"
            :color="toneOf(HEALTH_MAP, key).color"
          >
            {{ toneOf(HEALTH_MAP, key).text }} {{ count }}
          </a-tag>
        </a-card>
      </a-col>
    </a-row>

    <a-card style="margin-top: 16px">
      <a-table
        :columns="columns"
        :data-source="services"
        :loading="loading"
        :pagination="false"
        row-key="name"
        size="middle"
        :scroll="{ x: 1000 }"
      >
        <template #bodyCell="{ column, record }">
          <template v-if="column.key === 'init'">
            <a-tag :color="toneOf(INIT_MAP, record.init_state).color">
              {{ toneOf(INIT_MAP, record.init_state).text }}
            </a-tag>
          </template>
          <template v-else-if="column.key === 'health'">
            <a-tag :color="toneOf(HEALTH_MAP, record.health).color">
              {{ toneOf(HEALTH_MAP, record.health).text }}
            </a-tag>
          </template>
          <template v-else-if="column.key === 'ports'">
            <span v-if="record.expected_ports.length">
              <span
                :class="{ 'port-missing': record.listening_ports.length < record.expected_ports.length }"
              >
                {{ record.listening_ports.join(',') || '无' }}
              </span>
              <span class="muted"> / {{ record.expected_ports.join(',') }}</span>
            </span>
            <span v-else class="muted">—</span>
          </template>
          <template v-else-if="column.key === 'process'">
            <span v-if="record.process">
              #{{ record.process.pid }}
              <span class="muted">{{ record.process.etime }}</span>
            </span>
            <span v-else class="muted">—</span>
          </template>
          <template v-else-if="column.dataIndex === 'name'">
            {{ record.name }}
            <a-tag v-if="record.trade_critical" color="blue" class="critical-tag">
              交易关键
            </a-tag>
          </template>
        </template>
      </a-table>
    </a-card>
  </template>
</template>

<style scoped>
.status-overview :deep(.ant-card) {
  height: 100%;
}

.state-tag {
  margin: 0;
  font-size: 16px;
  padding: 4px 12px;
}

.blockers {
  margin: 12px 0 0;
  color: #cf1322;
}

.muted {
  color: var(--text-muted);
}

.port-missing {
  color: #d46b08;
  font-weight: 600;
}

.critical-tag {
  margin-inline-start: 6px;
}
</style>
