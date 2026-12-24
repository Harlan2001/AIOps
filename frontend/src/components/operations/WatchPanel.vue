<script setup lang="ts">
import { computed, ref } from 'vue'
import { PlusOutlined, SearchOutlined, StarOutlined } from '@ant-design/icons-vue'
import { usePlatformStore } from '@/stores/platform'
import { useWatchlist, type Target, type WatchRow } from './useWatchlist'
import WatchStar from './WatchStar.vue'
import MonitorCharts from './MonitorCharts.vue'

export interface WatchOption extends Target {
  example?: string
  total?: number
}

const props = defineProps<{
  options: WatchOption[]
  loading: boolean
  sampleError: string
}>()
const emit = defineEmits<{
  show: [target: Target & { total: number }]
  refresh: []
}>()

const platform = usePlatformStore()
const { snapshot, error, includes, saving, toggle } = useWatchlist()
const open = ref(false)
const pickerTab = ref<'service' | 'group'>('service')
const search = ref('')
const serviceFilter = ref<string>()
const errorKeyword = ref('')

const serviceName = computed(() => (platform.platform === 'iquant' ? '微服务' : '业务模块'))
const rows = computed(() => snapshot.value?.items ?? [])
const serviceRows = computed(() => rows.value.filter(row => !row.group_key))
const groupRows = computed(() => rows.value.filter(row => Boolean(row.group_key)))

const serviceFilterOptions = computed(() => {
  const names = new Set<string>()
  for (const r of rows.value) names.add(r.service)
  return Array.from(names, value => ({ value, label: value }))
})

const filteredGroups = computed(() =>
  groupRows.value.filter(row => {
    if (serviceFilter.value && row.service !== serviceFilter.value) return false
    const kw = errorKeyword.value.trim().toLowerCase()
    if (!kw) return true
    return `${row.service} ${row.example || ''} ${row.group_key || ''}`.toLowerCase().includes(kw)
  }),
)

const chartServices = computed(() => {
  const map = new Map<string, number>()
  for (const row of serviceRows.value) {
    map.set(row.service, row.total ?? 0)
  }
  for (const row of groupRows.value) {
    if (!map.has(row.service)) {
      map.set(row.service, (map.get(row.service) ?? 0) + (row.total ?? 0))
    }
  }
  return Array.from(map.entries(), ([service, total]) => ({ service, total }))
})

const chartGroups = computed(() =>
  groupRows.value.map(r => ({
    service: r.service,
    group_key: r.group_key,
    example: r.example,
    total: r.total ?? 0,
  })),
)

const serviceCandidates = computed(() =>
  props.options
    .filter(item => !item.group_key)
    .filter(item => item.service.toLowerCase().includes(search.value.trim().toLowerCase())),
)

const groupCandidates = computed(() =>
  props.options
    .filter(item => Boolean(item.group_key))
    .filter(item => `${item.service} ${item.example || ''}`.toLowerCase().includes(search.value.trim().toLowerCase())),
)

const customService = computed(() => {
  const val = search.value.trim()
  if (pickerTab.value !== 'service' || !val) return undefined
  if (serviceCandidates.value.some(c => c.service === val)) return undefined
  return { service: val }
})

function openAdd(defaultTab: 'service' | 'group' = 'service') {
  pickerTab.value = defaultTab
  search.value = ''
  open.value = true
  emit('refresh')
}

function show(row: WatchRow) {
  if (row.total) emit('show', { service: row.service, group_key: row.group_key, total: row.total })
}

function toggleServiceSelect(service: string) {
  serviceFilter.value = serviceFilter.value === service ? undefined : service
}

function cardTone(row: WatchRow) {
  if (!row.available && row.total == null) return 'muted'
  if ((row.total ?? 0) >= 10) return 'danger'
  if ((row.total ?? 0) > 0) return 'warning'
  return 'success'
}

defineExpose({ openAdd })
</script>

<template>
  <div class="watch-page">
    <p v-if="error" class="watch-alert" role="alert">{{ error }}</p>
    <div v-else-if="!snapshot" class="surface-card watch-loading">正在读取个人关注…</div>
    <div v-else-if="!rows.length" class="surface-card watch-empty">
      <StarOutlined class="empty-icon" />
      <strong>还没有关注的{{ serviceName }}或特定报错</strong>
      <p>可分别关注核心{{ serviceName }}追踪异常总量，或精准关注某类报错指纹追踪今日命中。</p>
      <div class="empty-actions">
        <a-button type="primary" size="small" @click="openAdd('service')"><PlusOutlined />关注{{ serviceName }}</a-button>
        <a-button size="small" @click="openAdd('group')"><PlusOutlined />关注特定报错</a-button>
      </div>
    </div>

    <template v-else>
      <MonitorCharts
        :services="chartServices"
        :groups="chartGroups"
        :hourly="snapshot.hourly ?? []"
        :service-label="serviceName"
        :active-service="serviceFilter || ''"
        left-title="关注维度构成 · 双环旭日图"
        :right-title="`今日时段异常热力脉冲 · ${serviceName} × 时段`"
        @select-service="svc => (serviceFilter = svc || undefined)"
      />

      <!-- 上半区：关注的微服务 / 业务模块（独立卡片矩阵） -->
      <section class="watch-section" aria-label="关注的微服务">
        <div class="section-head">
          <div class="head-left">
            <h2>关注的{{ serviceName }} <span class="count-pill">{{ serviceRows.length }}</span></h2>
            <small>按{{ serviceName }}维度追踪健康状态与当日异常总量，点击卡片可联动下方报错</small>
          </div>
          <a-button size="small" @click="openAdd('service')"><PlusOutlined />添加{{ serviceName }}</a-button>
        </div>

        <div v-if="serviceRows.length" class="service-grid">
          <article
            v-for="row in serviceRows"
            :key="row.service"
            class="svc-card"
            :class="{ selected: serviceFilter === row.service }"
            @click="toggleServiceSelect(row.service)"
          >
            <div class="svc-top">
              <span class="svc-name">
                <i class="status-dot" :class="cardTone(row)" />
                <strong class="cell-text" :title="row.service">{{ row.service }}</strong>
              </span>
              <WatchStar :target="{ service: row.service }" />
            </div>

            <div class="svc-num-row">
              <strong class="svc-num" :class="cardTone(row)">
                {{ row.total != null ? row.total.toLocaleString('zh-CN') : '—' }}
              </strong>
              <span>今日异常</span>
            </div>

            <div class="svc-foot">
              <small v-if="!row.available">{{ row.total ? '采集受限' : '采集待核对' }}</small>
              <small v-else-if="row.total">{{ row.last_at ? `最近 ${row.last_at}` : '今日已命中' }}</small>
              <small v-else>今日无异常 · 正常</small>
              <button
                v-if="row.total"
                type="button"
                class="mini-link"
                :disabled="loading"
                @click.stop="show(row)"
              >
                明细
              </button>
            </div>
          </article>
        </div>
        <div v-else class="surface-card mini-empty">
          <span>尚未关注任何{{ serviceName }}，可点击右上角添加。</span>
        </div>
      </section>

      <!-- 下半区：关注的特定报错（报错特征为主标题、微服务为胶囊标签） -->
      <section class="watch-section" aria-label="关注的特定报错">
        <div class="section-head">
          <div class="head-left">
            <h2>关注的特定报错 <span class="count-pill">{{ groupRows.length }}</span></h2>
            <small>按异常特征精准追踪，与{{ serviceName }}维度物理分离</small>
          </div>
          <div class="table-tools">
            <a-select
              v-model:value="serviceFilter"
              allow-clear
              size="small"
              class="svc-select"
              :placeholder="`全部${serviceName}`"
              :options="serviceFilterOptions"
            />
            <a-input
              v-model:value="errorKeyword"
              allow-clear
              size="small"
              class="kw-input"
              placeholder="筛选报错关键词"
            >
              <template #prefix><SearchOutlined /></template>
            </a-input>
            <a-button size="small" @click="openAdd('group')"><PlusOutlined />添加报错</a-button>
          </div>
        </div>

        <div class="surface-card error-table-card">
          <template v-if="filteredGroups.length">
            <div class="err-row err-head">
              <span>报错特征与摘要</span>
              <span>所属{{ serviceName }}</span>
              <span>今日命中</span>
              <span>最近触发</span>
              <span>操作</span>
            </div>
            <article
              v-for="row in filteredGroups"
              :key="JSON.stringify([row.service, row.group_key])"
              class="err-row"
            >
              <div class="err-main">
                <WatchStar :target="row" />
                <div class="err-copy">
                  <strong class="cell-text" :title="row.example || row.group_key">
                    {{ row.example || `异常分组 ${row.group_key?.slice(0, 12)}` }}
                  </strong>
                  <small v-if="!row.available" class="review-note">
                    {{ row.total ? '部分来源采集受限' : '当前来源采集待核对' }}
                  </small>
                </div>
              </div>
              <div>
                <button type="button" class="svc-pill" @click="toggleServiceSelect(row.service)">
                  {{ row.service }}
                </button>
              </div>
              <div class="hit-cell">
                <strong :class="cardTone(row)">
                  {{ row.total != null ? `${row.total.toLocaleString('zh-CN')} 次` : '—' }}
                </strong>
              </div>
              <div class="time-cell">{{ row.last_at || '—' }}</div>
              <div class="act-cell">
                <button
                  type="button"
                  class="act-link"
                  :disabled="!row.total || loading"
                  @click="show(row)"
                >
                  查看明细
                </button>
              </div>
            </article>
          </template>
          <div v-else class="mini-empty-inner">
            {{ groupRows.length ? '当前筛选条件下暂无匹配的特定报错' : '尚未关注特定报错，可在「异常监控」中点亮报错星标或点击右上角添加。' }}
          </div>
        </div>
      </section>

      <p class="watch-foot">
        仅统计今日现场采样 · 点击暖橙星标取消关注 · 仅作用于当前账号在 {{ platform.current.name }} 的个人看板
        <template v-if="snapshot.checked"> · 上次采集 {{ snapshot.checked.slice(11, 19) }}</template>
      </p>
    </template>
  </div>

  <!-- 添加关注抽屉：明确拆分为「关注微服务」与「关注特定报错」两个 Tab -->
  <a-drawer title="添加个人关注" width="min(490px, 96vw)" :open="open" @close="open = false">
    <div class="chooser">
      <div class="seg-pills chooser-tabs" role="tablist" aria-label="关注对象类型">
        <button type="button" :aria-pressed="pickerTab === 'service'" @click="pickerTab = 'service'">
          关注{{ serviceName }} ({{ serviceCandidates.length }})
        </button>
        <button type="button" :aria-pressed="pickerTab === 'group'" @click="pickerTab = 'group'">
          关注特定报错 ({{ groupCandidates.length }})
        </button>
      </div>

      <a-input
        v-model:value="search"
        allow-clear
        :maxlength="128"
        :placeholder="pickerTab === 'service' ? `搜索或输入完整${serviceName}名` : '搜索报错特征摘要或服务名'"
      >
        <template #prefix><SearchOutlined /></template>
      </a-input>

      <p v-if="error || sampleError" class="watch-alert" role="alert">{{ error || sampleError }}</p>
      <p v-if="loading" class="chooser-note">正在读取当日采样候选项…</p>

      <template v-else-if="pickerTab === 'service'">
        <div v-if="customService" class="choice custom-choice">
          <div>
            <strong>按完整{{ serviceName }}名提前关注「{{ customService.service }}」</strong>
            <small>今日尚未采集到此{{ serviceName }}时也可提前订阅</small>
          </div>
          <a-button
            size="small"
            type="primary"
            :disabled="saving || includes(customService) || !snapshot"
            @click="toggle(customService)"
          >
            {{ includes(customService) ? '已关注' : '关注' }}
          </a-button>
        </div>

        <div v-for="item in serviceCandidates" :key="item.service" class="choice">
          <div class="choice-copy">
            <strong>{{ item.service }}</strong>
            <small>{{ item.total != null ? `今日已采到 ${item.total} 条异常` : '当日采集来源' }}</small>
          </div>
          <WatchStar :target="{ service: item.service }" text="关注" />
        </div>
        <p v-if="!serviceCandidates.length && !customService" class="chooser-note">
          今日暂无采样{{ serviceName }}，可直接输入完整{{ serviceName }}名提前关注。
        </p>
      </template>

      <template v-else>
        <p class="chooser-note">以下为今日采样聚合出的相似报错分组，点亮星标即可精准追踪该报错。</p>
        <div
          v-for="item in groupCandidates"
          :key="JSON.stringify([item.service, item.group_key])"
          class="choice"
        >
          <div class="choice-copy">
            <strong class="choice-err">{{ item.example || `异常分组 ${item.group_key?.slice(0, 12)}` }}</strong>
            <div class="choice-meta">
              <span class="svc-pill">{{ item.service }}</span>
              <small v-if="item.total != null">今日 {{ item.total }} 次</small>
            </div>
          </div>
          <WatchStar :target="item" text="关注" />
        </div>
        <p v-if="!groupCandidates.length" class="chooser-note">
          今日暂无已聚合的相似报错分组，请先执行一次「只读采集」。
        </p>
      </template>
    </div>
  </a-drawer>
</template>

<style scoped>
.watch-page {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.watch-alert {
  margin: 0;
  padding: 9px 12px;
  border-radius: 8px;
  background: var(--danger-soft);
  color: var(--danger);
  font-size: 12px;
}

.watch-loading,
.watch-empty {
  padding: 40px 20px;
  text-align: center;
}

.watch-empty .empty-icon {
  display: block;
  font-size: 24px;
  color: var(--accent);
  margin-bottom: 10px;
}

.watch-empty strong {
  display: block;
  font-size: 14px;
  margin-bottom: 6px;
}

.watch-empty p {
  margin: 0 0 14px;
  font-size: 12px;
  color: var(--text-secondary);
}

.empty-actions {
  display: inline-flex;
  gap: 8px;
}

.watch-section {
  display: flex;
  flex-direction: column;
  gap: 9px;
}

.section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.head-left h2 {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  margin: 0;
  font-size: 13.5px;
  font-weight: 600;
  color: var(--text-primary);
}

.head-left small {
  display: block;
  margin-top: 2px;
  font-size: 11.5px;
  color: var(--text-muted);
}

.count-pill {
  padding: 0 6px;
  min-width: 19px;
  height: 18px;
  border-radius: 99px;
  background: var(--surface-2);
  border: 1px solid var(--border);
  color: var(--text-secondary);
  font-size: 11px;
  display: inline-grid;
  place-items: center;
}

.service-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
}

.svc-card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 11px 13px;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 8px;
  transition: background 160ms ease, border-color 160ms ease, transform 180ms cubic-bezier(0.22, 1, 0.36, 1), box-shadow 200ms ease;
}

.svc-card:hover {
  background: var(--surface-subtle);
  border-color: var(--border-strong);
  transform: translateY(-2px);
  box-shadow: 0 6px 18px rgba(0, 0, 0, 0.32);
}

.svc-card.selected {
  background: linear-gradient(180deg, rgba(255, 159, 67, 0.08), var(--surface-subtle));
  border-color: var(--accent);
  box-shadow: 0 0 0 1px rgba(255, 159, 67, 0.25), 0 6px 18px rgba(0, 0, 0, 0.35);
}

.svc-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.svc-name {
  display: flex;
  align-items: center;
  gap: 7px;
  min-width: 0;
  font-size: 12.5px;
}

.status-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  flex: none;
}

.status-dot.danger { background: var(--danger); }
.status-dot.warning { background: var(--accent); }
.status-dot.success { background: var(--success); }
.status-dot.muted { background: var(--text-muted); }

.svc-num-row {
  display: flex;
  align-items: baseline;
  gap: 7px;
}

.svc-num {
  font-size: 21px;
  font-weight: 700;
  line-height: 1.1;
  font-variant-numeric: tabular-nums;
}

.svc-num.danger { color: var(--danger); }
.svc-num.warning { color: var(--accent); }
.svc-num.success,
.svc-num.muted { color: var(--text-secondary); }

.svc-num-row span {
  font-size: 11px;
  color: var(--text-muted);
}

.svc-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.svc-foot small {
  font-size: 11px;
  color: var(--text-muted);
}

.mini-link,
.act-link {
  border: 0;
  background: transparent;
  color: var(--blue-text);
  font-size: 11.5px;
  padding: 0;
  cursor: pointer;
}

.mini-link:hover:not(:disabled),
.act-link:hover:not(:disabled) {
  color: var(--accent);
}

.act-link:disabled {
  color: var(--text-muted);
  cursor: not-allowed;
}

.table-tools {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
}

.svc-select {
  width: 140px;
}

.kw-input {
  width: 176px;
}

.error-table-card {
  overflow: hidden;
}

.err-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 142px 86px 92px 82px;
  gap: 12px;
  padding: 9px 13px;
  align-items: center;
  border-top: 1px solid var(--border-soft);
  font-size: 12.5px;
}

.err-head {
  border-top: 0;
  background: var(--surface-subtle);
  color: var(--text-muted);
  font-size: 11.5px;
  padding-block: 8px;
}

.err-row:not(.err-head):hover {
  background: var(--surface-subtle);
}

.err-main {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.err-copy {
  min-width: 0;
  flex: 1;
}

.err-copy strong {
  font-weight: 550;
  color: var(--text-primary);
}

.review-note {
  display: block;
  margin-top: 2px;
  font-size: 11px;
  color: var(--warning);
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

.svc-pill:hover {
  border-color: var(--border-strong);
  color: var(--text-primary);
}

.hit-cell strong {
  font-variant-numeric: tabular-nums;
  font-weight: 600;
}

.hit-cell strong.danger { color: var(--danger); }
.hit-cell strong.warning { color: var(--accent); }
.hit-cell strong.success,
.hit-cell strong.muted { color: var(--text-muted); }

.time-cell {
  color: var(--text-secondary);
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}

.act-cell,
.err-head span:last-child {
  text-align: right;
}

.mini-empty,
.mini-empty-inner {
  padding: 20px 14px;
  text-align: center;
  color: var(--text-muted);
  font-size: 12px;
}

.watch-foot {
  margin: 0;
  font-size: 11.5px;
  color: var(--text-muted);
}

.chooser {
  display: flex;
  flex-direction: column;
  gap: 11px;
}

.chooser-tabs {
  align-self: flex-start;
}

.chooser-note {
  margin: 0;
  font-size: 12px;
  color: var(--text-secondary);
}

.choice {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 10px 0;
  border-bottom: 1px solid var(--border-soft);
}

.custom-choice {
  padding: 10px 12px;
  border: 1px solid var(--brand-border);
  border-radius: 8px;
  background: var(--accent-soft);
}

.custom-choice small {
  display: block;
  margin-top: 2px;
  font-size: 11.5px;
  color: var(--text-secondary);
}

.choice-copy {
  min-width: 0;
  flex: 1;
}

.choice-copy strong {
  display: block;
  font-size: 12.5px;
  font-weight: 550;
  color: var(--text-primary);
  overflow-wrap: anywhere;
}

.choice-copy small {
  font-size: 11.5px;
  color: var(--text-muted);
}

.choice-meta {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 4px;
}

@media (max-width: 1120px) {
  .service-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 760px) {
  .err-row {
    grid-template-columns: minmax(0, 1fr) auto auto;
    gap: 6px 10px;
  }

  .err-head {
    display: none;
  }

  .err-main {
    grid-column: 1 / -1;
  }
}

@media (max-width: 520px) {
  .service-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
