<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { InfoCircleOutlined } from '@ant-design/icons-vue'
import WatchStar from './WatchStar.vue'
import WatchPanel, { type WatchOption } from './WatchPanel.vue'
import MonitorCharts from './MonitorCharts.vue'
import { useWatchlist, type HourlyBucket, type Target } from './useWatchlist'
import { useOperations } from './useOperations'

interface Service {
  service: string
  total: number
  last_at?: string
}

interface Group extends Service {
  group_key: string
  example: string
  first_at?: string
}

interface Source {
  name: string
  state: string
  count?: number
}

interface Summary {
  day: string
  groups: Group[]
  services: Service[]
  hourly?: HourlyBucket[]
  sample?: { checked: string; added: number; details: Source[] }
}

interface Observation {
  id: number
  service: string
  occurred?: string
  summary: string
  related?: string
  collected: string
}

const props = defineProps<{ following: boolean }>()
const emit = defineEmits<{
  state: [payload: { checked?: string; busy: boolean; collecting: boolean }]
}>()

const { busy, error, call, diagnose, platform } = useOperations()
const list = useWatchlist()
const report = ref<Summary>()
const watchPanelRef = ref<InstanceType<typeof WatchPanel>>()
const activeService = ref('')
const sourceDrawerOpen = ref(false)
const collecting = ref(false)
const group = ref<Target & { total: number }>()
const rows = ref<Observation[]>([])
const offset = ref(0)

const serviceLabel = computed(() => (platform === 'iquant' ? '微服务' : '业务模块'))

function isSource(source: Source) {
  return source.count != null || (source.state === '读取失败' && source.name !== '采集连接')
}

const candidates = computed<WatchOption[]>(() => {
  const byName = new Map<string, number | undefined>()
  for (const s of report.value?.services ?? []) byName.set(s.service, s.total)
  for (const source of report.value?.sample?.details ?? []) {
    if (isSource(source) && !byName.has(source.name)) byName.set(source.name, source.count)
  }
  const serviceItems: WatchOption[] = Array.from(byName.entries(), ([service, total]) => ({ service, total }))
  const groupItems: WatchOption[] = (report.value?.groups ?? []).map(g => ({
    service: g.service,
    group_key: g.group_key,
    example: g.example,
    total: g.total,
  }))
  return [...serviceItems, ...groupItems]
})

const total = computed(() => {
  const count = report.value?.services.reduce((n, s) => n + s.total, 0)
  // 最近一次所有来源都不可用时，不能将本日未知展示成零条异常。
  return count || report.value?.sample?.details.some(s => s.count != null) ? count : undefined
})

const limited = computed(
  () => report.value?.sample?.details.filter(d => !['已读取', '尾部采样'].includes(d.state)).length ?? 0,
)

const filteredGroups = computed(() => {
  const all = report.value?.groups ?? []
  if (!activeService.value) return all
  return all.filter(g => g.service === activeService.value)
})

function syncParentState() {
  emit('state', {
    checked: props.following ? list.snapshot.value?.checked?.slice(11, 19) : report.value?.sample?.checked?.slice(11, 19),
    busy: busy.value || (props.following && list.pending.value),
    collecting: collecting.value,
  })
}

watch([busy, collecting, () => report.value?.sample?.checked, () => list.snapshot.value?.checked, () => list.pending.value], syncParentState, { immediate: true })

async function refresh(collect = false) {
  if (busy.value) return
  collecting.value = collect
  group.value = undefined
  report.value = await call<Summary>('sample', collect ? {} : undefined)
  if (report.value && (collect || props.following)) void list.reload()
  collecting.value = false
}

async function show(item: Target & { total: number }, start = 0) {
  group.value = item
  offset.value = start
  rows.value = []
  rows.value = (await call<Observation[]>('events', undefined, {
    service: item.service,
    group: item.group_key || undefined,
    offset: start,
  })) ?? []
}

function openAddWatch(tab: 'service' | 'group' = 'service') {
  watchPanelRef.value?.openAdd(tab)
}

// 关注页只刷新已归档的采样，不自动触发现场采集。
let timer: ReturnType<typeof setInterval>
onMounted(() => {
  if (!props.following) void refresh()
  timer = setInterval(() => {
    if (props.following && !document.hidden && !group.value && !list.pending.value && !list.saving.value) {
      void list.reload()
    }
  }, 30000)
})

watch(
  () => props.following,
  following => {
    group.value = undefined
    activeService.value = ''
    if (!following) void refresh()
  },
)

onBeforeUnmount(() => clearInterval(timer))

defineExpose({ refresh, openAddWatch })
</script>

<template>
  <WatchPanel
    v-if="following"
    ref="watchPanelRef"
    :options="candidates"
    :loading="busy"
    :sample-error="error"
    @refresh="refresh()"
    @show="show"
  />

  <section v-else class="live-samples">
    <p v-if="error" class="sample-alert" role="alert">{{ error }}</p>

    <template v-if="report?.sample">
      <!-- 紧凑采样概览条（无卡片独立刷新按钮，统一由页面右上角控制） -->
      <div class="sample-strip surface-card">
        <div class="strip-facts">
          <div class="fact">
            <span>今日采到</span>
            <strong class="num-orange">{{ total?.toLocaleString('zh-CN') ?? '—' }}</strong>
          </div>
          <div class="fact">
            <span>最近新增</span>
            <strong class="num-mint">{{ total == null ? '—' : `+${report.sample.added}` }}</strong>
          </div>
          <div class="fact">
            <span>涉及{{ serviceLabel }}</span>
            <strong>{{ total == null ? '—' : report.services.length }}</strong>
          </div>
          <div class="fact">
            <span>相似报错组</span>
            <strong>{{ report.groups.length }}{{ report.groups.length === 200 ? '+' : '' }}</strong>
          </div>
        </div>

        <div class="strip-meta">
          <button type="button" class="meta-btn" @click="sourceDrawerOpen = true">
            采集来源 {{ report.sample.details.length }}
            <span v-if="limited" class="warn-tag">{{ limited }} 受限</span>
          </button>
          <a-popover placement="bottomRight">
            <template #content>
              <div style="max-width: 248px; font-size: 12px">
                {{ platform === 'iquant' ? '每文件最多读取末尾 128 KiB，按日志位置去重' : '按当日业务主键去重，每类最多读取最近 500 条' }}。仅统计采到的记录，不计手工诊断与回放。
              </div>
            </template>
            <button type="button" class="meta-btn icon"><InfoCircleOutlined />说明</button>
          </a-popover>
        </div>
      </div>

      <!-- 现代可视化双图：双环旭日图 + 微服务 × 时段热力脉冲矩阵 -->
      <MonitorCharts
        :services="report.services"
        :groups="report.groups"
        :hourly="report.hourly ?? []"
        :service-label="serviceLabel"
        :active-service="activeService"
        :left-title="`采样分布 · 双环旭日图`"
        :right-title="`今日时段异常热力脉冲 · ${serviceLabel} × 时段`"
        @select-service="svc => (activeService = svc)"
      />

      <!-- 现场采样聚合报错表（支持直接关注服务或关注该报错） -->
      <div v-if="report.groups.length" class="surface-card groups-card">
        <div class="groups-head">
          <div class="groups-title">
            <h3>现场相似报错聚合 <small>{{ filteredGroups.length }} 组</small></h3>
            <span v-if="activeService" class="active-filter">
              已按 {{ activeService }} 筛选
              <button type="button" @click="activeService = ''">清除</button>
            </span>
          </div>
          <span class="groups-hint">点亮报错星标追踪特定报错 · 点击{{ serviceLabel }}胶囊可筛选或关注服务</span>
        </div>

        <div class="groups-scroll">
          <div class="g-row g-head">
            <span>报错特征与脱敏摘要</span>
            <span>所属{{ serviceLabel }}</span>
            <span>首次 / 最近</span>
            <span>采到次数</span>
            <span>操作</span>
          </div>
          <div
            v-for="g in filteredGroups.slice(0, 60)"
            :key="JSON.stringify([g.service, g.group_key])"
            class="g-row"
          >
            <div class="g-main">
              <WatchStar :target="g" />
              <span class="cell-text g-example" :title="g.example">{{ g.example }}</span>
            </div>
            <div class="g-svc">
              <WatchStar :target="{ service: g.service }" />
              <button
                type="button"
                class="svc-pill"
                :class="{ active: activeService === g.service }"
                @click="activeService = activeService === g.service ? '' : g.service"
              >
                {{ g.service }}
              </button>
            </div>
            <div class="g-time">{{ g.first_at || '未知' }} / {{ g.last_at || '未知' }}</div>
            <div class="g-count"><strong>{{ g.total }}</strong></div>
            <div class="g-act">
              <button type="button" class="act-link" :disabled="busy" @click="show(g)">明细</button>
            </div>
          </div>
        </div>
      </div>

      <p v-else class="empty-sample-note">
        {{ total == null ? '未取得有效采样，请查看采集来源核对读取状态。' : '今日暂无已采到的现场异常。' }}
      </p>
    </template>

    <div v-else-if="!busy && !error" class="surface-card empty-sample-card">
      <span>今日尚未执行现场只读采样。点击右上角「只读采集」获取当日现场异常。</span>
    </div>
  </section>

  <!-- 采集来源详情抽屉（取代原生 details 折叠框） -->
  <a-drawer title="采集来源状态" width="min(520px, 96vw)" :open="sourceDrawerOpen" @close="sourceDrawerOpen = false">
    <div v-if="report?.sample" class="source-list">
      <div class="s-row s-head"><span>{{ serviceLabel }}</span><span>采集状态</span><span>记录数</span><span>关注</span></div>
      <div v-for="(s, i) in report.sample.details" :key="i" class="s-row">
        <span class="cell-text" :title="s.name">{{ s.name }}</span>
        <span :class="{ 'warn-text': !['已读取', '尾部采样'].includes(s.state) }">{{ s.state }}</span>
        <span class="numeric-cell">{{ s.count ?? '—' }}</span>
        <span><WatchStar v-if="isSource(s)" :target="{ service: s.name }" /></span>
      </div>
    </div>
  </a-drawer>

  <!-- 单条脱敏明细抽屉 -->
  <a-drawer :open="!!group" title="单条采样明细 · 已脱敏" width="min(600px, 96vw)" @close="group = undefined">
    <p v-if="error" class="sample-alert">{{ error }}</p>
    <div v-if="group" class="drawer-pager">
      <span class="svc-pill">{{ group.service }}</span>
      <a-pagination
        simple
        :current="offset / 50 + 1"
        :total="group.total"
        :page-size="50"
        :disabled="busy"
        @change="(page: number) => group && show(group, (page - 1) * 50)"
      />
    </div>
    <article v-for="r in rows" :key="r.id" class="obs-item">
      <div class="obs-head">
        <strong>{{ r.service }}</strong>
        <small>{{ r.occurred || '时间未知' }}</small>
        <a-button
          size="small"
          type="primary"
          @click="diagnose(`${r.service} ${r.occurred || ''} ${r.summary}`, following ? list.snapshot.value?.day ?? '' : report?.day ?? '')"
        >
          带入排障
        </a-button>
      </div>
      <p class="obs-summary">{{ r.summary }}</p>
      <p v-if="r.related" class="obs-related">同一请求涉及：{{ r.related }}</p>
      <small class="obs-time">采集于 {{ r.collected.replace('T', ' ') }}</small>
    </article>
  </a-drawer>
</template>

<style scoped>
.live-samples {
  display: flex;
  flex-direction: column;
  gap: 12px;
  margin-bottom: 14px;
}

.sample-alert {
  margin: 0;
  padding: 9px 12px;
  border-radius: 8px;
  background: var(--danger-soft);
  color: var(--danger);
  font-size: 12px;
}

.sample-strip {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  padding: 10px 14px;
  flex-wrap: wrap;
}

.strip-facts {
  display: flex;
  align-items: center;
  gap: 22px;
  flex-wrap: wrap;
}

.fact {
  display: flex;
  align-items: baseline;
  gap: 7px;
}

.fact span {
  font-size: 11.5px;
  color: var(--text-muted);
}

.fact strong {
  font-size: 16px;
  font-weight: 700;
  color: var(--text-primary);
  font-variant-numeric: tabular-nums;
}

.fact .num-orange { color: var(--accent); }
.fact .num-mint { color: var(--success); }

.strip-meta {
  display: flex;
  align-items: center;
  gap: 8px;
}

.meta-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 25px;
  padding: 0 9px;
  border: 1px solid var(--border);
  border-radius: 6px;
  background: var(--surface-subtle);
  color: var(--text-secondary);
  font-size: 11.5px;
  cursor: pointer;
}

.meta-btn:hover {
  background: var(--surface-hover);
  color: var(--text-primary);
}

.warn-tag {
  padding: 0 5px;
  border-radius: 4px;
  background: var(--warning-soft);
  color: var(--warning);
  font-size: 10.5px;
}

.groups-card {
  overflow: hidden;
}

.groups-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 10px 14px;
  border-bottom: 1px solid var(--border-soft);
  flex-wrap: wrap;
}

.groups-title {
  display: flex;
  align-items: center;
  gap: 10px;
}

.groups-title h3 {
  margin: 0;
  font-size: 13px;
  font-weight: 600;
}

.groups-title small {
  margin-left: 5px;
  font-weight: 400;
  color: var(--text-muted);
}

.active-filter {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 2px 8px;
  border-radius: 99px;
  background: var(--accent-soft);
  color: var(--accent);
  font-size: 11px;
}

.active-filter button {
  border: 0;
  background: none;
  color: var(--text-primary);
  cursor: pointer;
  padding: 0;
  font-size: 11px;
}

.groups-hint {
  font-size: 11px;
  color: var(--text-muted);
}

.groups-scroll {
  max-height: 270px;
  overflow: auto;
}

.g-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 168px 132px 68px 56px;
  gap: 10px;
  align-items: center;
  padding: 8px 14px;
  border-top: 1px solid var(--border-soft);
  font-size: 12px;
}

.g-head {
  position: sticky;
  top: 0;
  z-index: 1;
  border-top: 0;
  background: var(--surface-subtle);
  color: var(--text-muted);
  font-size: 11.5px;
  padding-block: 7px;
}

.g-row:not(.g-head):hover {
  background: var(--surface-subtle);
}

.g-main,
.g-svc {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.g-example {
  color: var(--text-primary);
  font-weight: 500;
}

.svc-pill {
  display: inline-block;
  max-width: 100%;
  padding: 1px 8px;
  border-radius: 99px;
  border: 1px solid var(--border);
  background: var(--surface-2);
  color: var(--text-secondary);
  font-size: 11px;
  cursor: pointer;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.svc-pill:hover,
.svc-pill.active {
  border-color: var(--brand-border);
  color: var(--accent);
  background: var(--accent-soft);
}

.g-time {
  color: var(--text-secondary);
  font-variant-numeric: tabular-nums;
  font-size: 11.5px;
}

.g-count {
  text-align: right;
  font-variant-numeric: tabular-nums;
  color: var(--accent);
}

.g-act,
.g-head span:last-child,
.g-head span:nth-child(4) {
  text-align: right;
}

.act-link {
  border: 0;
  background: transparent;
  color: var(--blue-text);
  cursor: pointer;
  padding: 0;
  font-size: 11.5px;
}

.act-link:hover {
  color: var(--accent);
}

.empty-sample-card {
  padding: 14px 16px;
  font-size: 12px;
  color: var(--text-secondary);
}

.empty-sample-note {
  margin: 0;
  font-size: 12px;
  color: var(--text-secondary);
}

.source-list {
  display: flex;
  flex-direction: column;
}

.s-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 92px 64px 44px;
  gap: 8px;
  align-items: center;
  padding: 8px 6px;
  border-bottom: 1px solid var(--border-soft);
  font-size: 12px;
}

.s-head {
  color: var(--text-muted);
  font-size: 11.5px;
  background: var(--surface-subtle);
  border-radius: 6px;
}

.warn-text {
  color: var(--warning);
}

.drawer-pager {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 12px;
}

.obs-item {
  padding: 11px 13px;
  margin-bottom: 10px;
  border-radius: 9px;
  background: var(--surface-subtle);
  border: 1px solid var(--border);
  font-size: 12.5px;
}

.obs-head {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
}

.obs-head small {
  color: var(--text-muted);
  margin-right: auto;
}

.obs-summary {
  margin: 0 0 6px;
  color: var(--text-primary);
  line-height: 1.55;
  overflow-wrap: anywhere;
}

.obs-related {
  margin: 0 0 4px;
  color: var(--blue-text);
  font-size: 11.5px;
}

.obs-time {
  color: var(--text-muted);
  font-size: 11px;
}

@media (max-width: 820px) {
  .g-row {
    grid-template-columns: minmax(0, 1fr) auto auto;
    gap: 6px 8px;
  }

  .g-head {
    display: none;
  }

  .g-main {
    grid-column: 1 / -1;
  }
}
</style>
