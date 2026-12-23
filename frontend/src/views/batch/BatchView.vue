<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ClearOutlined, PlayCircleOutlined } from '@ant-design/icons-vue'

import { useRoute } from 'vue-router'
import { batchReplay } from '@/api/diagnose'
import { ApiError } from '@/api/client'
import PageHeader from '@/components/PageHeader.vue'
import ResponsiveDrawer from '@/components/ResponsiveDrawer.vue'
import ResultCard from '@/components/ResultCard.vue'
import StateBlock from '@/components/StateBlock.vue'
import StatusTag from '@/components/StatusTag.vue'
import { diagnoseSourcesForPlatform } from '@/constants/sources'
import { usePlatformStore } from '@/stores/platform'
import { classifyBatchItem, type BatchStatus } from './batchStatus'
import { formatConfidence } from '@/utils/diagnosis'
import { diagnosisClassLabel } from '@/utils/label'
import type { BatchItem, DiagnosisResult } from '@/types/contract'

const platform = usePlatformStore()
const recordSources = computed(() => diagnoseSourcesForPlatform(platform.platform))
const query = useRoute().query
const source = ref(recordSources.value.find(item => item.id === query.source)?.id ?? recordSources.value[0]?.id ?? '')
const date = ref(typeof query.date === 'string' && /^\d{8}$/.test(query.date) ? query.date : '')
const dateError = ref('')
const loading = ref(false)
const errorMsg = ref('')
const truncated = ref(false)
const maxBatch = ref(200)
const items = ref<BatchItem[]>([])
const hasRun = ref(false)
const batchScope = ref('')
let generation = 0

const keyword = ref('')
const classFilter = ref<string>()
const statusFilter = ref<BatchStatus>()
const mobilePage = ref(1)

interface Row {
  key: number
  text: string
  cls: string
  type: string
  confidence?: number | null
  status: BatchStatus
  item: BatchItem
}

const rows = computed<Row[]>(() => items.value.map((item, index) => {
  const result = item.result as DiagnosisResult | null | undefined
  return {
    key: index,
    text: item.record.text,
    cls: result?.rule_res?.class ?? '',
    type: result?.rule_res?.type?.title ?? (item.error ? '诊断失败' : '未识别'),
    confidence: result?.answer?.confidence,
    status: classifyBatchItem(item),
    item,
  }
}))

const counts = computed(() => ({
  normal: rows.value.filter((row) => row.status === 'normal').length,
  degraded: rows.value.filter((row) => row.status === 'degraded').length,
  error: rows.value.filter((row) => row.status === 'error').length,
}))

const classOptions = computed(() => [...new Set(rows.value.map((row) => row.cls).filter(Boolean))])
const filteredRows = computed(() => {
  const query = keyword.value.trim().toLocaleLowerCase()
  return rows.value.filter((row) => {
    const matchClass = !classFilter.value || row.cls === classFilter.value
    const matchStatus = !statusFilter.value || row.status === statusFilter.value
    const matchKeyword = !query || row.text.toLocaleLowerCase().includes(query) || row.type.toLocaleLowerCase().includes(query)
    return matchClass && matchStatus && matchKeyword
  })
})

const mobileRows = computed(() => filteredRows.value.slice((mobilePage.value - 1) * 10, mobilePage.value * 10))
watch([keyword, classFilter, statusFilter], () => {
  mobilePage.value = 1
})

function onMobilePageChange(nextPage: number) {
  mobilePage.value = nextPage
}

const columns = [
  { title: '序号', dataIndex:'key', key:'index', width:58 },
  { title: '报错文本', dataIndex:'text', key:'text', ellipsis:true },
  { title: '分类', dataIndex:'cls', key:'cls', width:84 },
  { title: '问题类型', dataIndex:'type', key:'type', width:'19%', ellipsis:true },
  { title: '置信度', dataIndex:'confidence', key:'confidence', width:78 },
  { title: '结果状态', dataIndex:'status', key:'status', width:87 },
  { title: '操作', key:'action', width:94 },
]

const drawerVisible = ref(false)
const current = ref<BatchItem | null>(null)

function openDetail(row: Row) {
  current.value = row.item
  drawerVisible.value = true
}

function toggleStatus(status: BatchStatus) {
  statusFilter.value = statusFilter.value === status ? undefined : status
}

async function run() {
  if (loading.value || !source.value) return
  dateError.value = date.value ? '' : '请选择要回放的业务日期'
  if (dateError.value) return

  const requestGeneration = ++generation
  hasRun.value = true
  loading.value = true
  errorMsg.value = ''
  try {
    const response = await batchReplay(source.value, date.value)
    if (requestGeneration !== generation) return
    batchScope.value = [recordSources.value.find(item => item.id === source.value)?.label, date.value].join(' · ')
    items.value = response.results
    truncated.value = response.truncated
    maxBatch.value = response.max_batch
    keyword.value = ''
    classFilter.value = undefined
    statusFilter.value = undefined
    mobilePage.value = 1
  } catch (error) {
    if (requestGeneration !== generation) return
    errorMsg.value = error instanceof ApiError
      ? error.status === 0
        ? `无法连接诊断服务：${error.message}`
        : `批量回放未完成（${error.status}）：${error.message}`
      : '批量回放异常，请稍后重试'
  } finally {
    if (requestGeneration === generation) loading.value = false
  }
}

function clearResults() {
  generation += 1
  items.value = []
  hasRun.value = false
  truncated.value = false
  loading.value = false
  errorMsg.value = ''
  keyword.value = ''
  classFilter.value = undefined
  statusFilter.value = undefined
}
</script>

<template>
  <div class="page-shell">
    <PageHeader
      title="批量回放"
      description="按来源和业务日期重新诊断。回放结果单独归类，不计入今日实时异常。"
    >
      <template #extra>
        <a-button v-if="rows.length" :disabled="loading" @click="clearResults"><ClearOutlined /> 清空结果</a-button>
      </template>
    </PageHeader>

    <a-card class="replay-form-card">
      <a-form v-if="recordSources.length" layout="vertical" @submit.prevent="run">
        <div class="replay-form">
          <a-form-item label="错误来源" required>
            <a-select :disabled="loading" v-model:value="source" :options="recordSources.map((item) => ({ value: item.id, label: `${item.label}（${item.id}）` }))" />
          </a-form-item>
          <a-form-item label="业务日期" required :validate-status="dateError ? 'error' : ''" :help="dateError">
            <a-date-picker
              v-model:value="date" :disabled="loading"
              value-format="YYYYMMDD"
              format="YYYY-MM-DD"
              placeholder="选择回放日期"
              class="full-width"
              @change="dateError = ''"
            />
          </a-form-item>
          <a-form-item label=" ">
            <a-button type="primary" html-type="submit" :loading="loading" block>
              <PlayCircleOutlined /> {{ rows.length ? '重新回放' : '开始回放' }}
            </a-button>
          </a-form-item>
        </div>
      </a-form>
      <a-alert
        v-else
        type="info"
        show-icon
        message="当前平台暂不支持历史错误表回放"
        description="后端批量回放目前仅支持 Dimple 的 7 张历史错误表；iQuant 平台可先在“诊断会话”粘贴报错日志，后续接入 iQuant 历史来源后会自动开放。"
      />
      <p v-if="recordSources.length" class="replay-hint">单次最多回放 {{ maxBatch }} 条，执行期间请保持页面打开。</p>
    </a-card>

    <a-alert
      v-if="loading && rows.length"
      type="info"
      show-icon
      message="新批次正在执行，下方暂时保留上次结果"
      class="result-alert"
    />
    <a-alert
      v-if="errorMsg && rows.length"
      type="error"
      show-icon
      :message="errorMsg"
      class="result-alert"
    />
    <a-alert
      v-if="truncated && rows.length"
      type="warning"
      show-icon
      :message="`记录超过 ${maxBatch} 条上限，结果已截断。请调整日期范围或分批核对。`"
      class="result-alert"
    />

    <a-card v-if="recordSources.length || rows.length || loading || errorMsg" class="results-card">
      <template #title>回放结果</template>
      <template v-if="rows.length" #extra><span class="result-total">{{ batchScope }} · 共 {{ rows.length }} 条</span></template>

      <StateBlock v-if="loading && !rows.length" loading :loading-rows="7" />
      <StateBlock v-else-if="errorMsg && !rows.length" :error="errorMsg" @retry="run" />
      <StateBlock
        v-else-if="!rows.length"
        empty
        :empty-text="hasRun ? '本批次没有返回诊断记录' : '选择来源和日期后开始回放，结果会显示在这里'"
      />
      <template v-else>
        <div class="summary-grid" aria-label="按结果状态筛选">
          <button type="button" class="summary-item" :aria-pressed="statusFilter === 'normal'" @click="toggleStatus('normal')">
            <span><i class="dot normal" />正常</span><strong>{{ counts.normal }}</strong><small>{{ (counts.normal / rows.length * 100).toFixed(1) }}%</small>
          </button>
          <button type="button" class="summary-item" :aria-pressed="statusFilter === 'degraded'" @click="toggleStatus('degraded')">
            <span><i class="dot degraded" />降级</span><strong>{{ counts.degraded }}</strong><small>{{ (counts.degraded / rows.length * 100).toFixed(1) }}%</small>
          </button>
          <button type="button" class="summary-item" :aria-pressed="statusFilter === 'error'" @click="toggleStatus('error')">
            <span><i class="dot error" />异常</span><strong>{{ counts.error }}</strong><small>{{ (counts.error / rows.length * 100).toFixed(1) }}%</small>
          </button>
        </div>

        <div class="result-filters">
          <a-input v-model:value="keyword" allow-clear placeholder="搜索报错文本或问题类型" class="keyword-input" />
          <a-select v-model:value="classFilter" allow-clear placeholder="全部分类" class="class-select">
            <a-select-option v-for="item in classOptions" :key="item" :value="item">{{ diagnosisClassLabel(item) }}</a-select-option>
          </a-select>
          <a-select v-model:value="statusFilter" allow-clear placeholder="全部状态" class="status-select">
            <a-select-option value="normal">正常</a-select-option>
            <a-select-option value="degraded">降级</a-select-option>
            <a-select-option value="error">异常</a-select-option>
          </a-select>
        </div>

        <div class="responsive-records" :class="{ 'is-refreshing': loading }">
          <div class="desktop-records">
            <a-table
              :columns="columns"
              :data-source="filteredRows"
              :pagination="{ pageSize: 10, hideOnSinglePage: true }"
              size="small" table-layout="fixed"
              :locale="{ emptyText: '没有符合当前筛选条件的结果，请调整筛选' }"
              row-key="key"
            >
              <template #bodyCell="{ column, record }">
                <span v-if="column.key === 'index'" class="result-total">{{ String(record.key + 1).padStart(3,'0') }}</span>
                <span v-else-if="column.key === 'text'" class="cell-text" :title="record.text">{{ record.text }}</span>
                <StatusTag v-else-if="column.key === 'cls'" :status="record.cls" />
                <span v-else-if="column.key === 'confidence'" class="numeric-cell">{{ formatConfidence(record.confidence) }}</span>
                <StatusTag
                  v-else-if="column.key === 'status'"
                  :status="record.status === 'normal' ? 'normal' : record.status === 'degraded' ? 'degraded' : 'error'"
                  :label="record.status === 'normal' ? '正常' : record.status === 'degraded' ? '降级' : '异常'"
                />
                <a-button v-else-if="column.key === 'action'" type="link" size="small" @click="openDetail(record)">{{ record.status === 'error' ? '查看原因' : '查看诊断' }}</a-button>
              </template>
            </a-table>
          </div>
          <div class="mobile-records">
            <a-empty v-if="!mobileRows.length" description="没有符合当前筛选条件的结果，请调整筛选" />
            <article v-for="row in mobileRows" :key="row.key" class="mobile-record-card">
              <div class="mobile-record-body">
                <div class="mobile-record-top">
                  <strong>{{ row.type }}</strong>
                  <StatusTag
                    :status="row.status === 'normal' ? 'normal' : row.status === 'degraded' ? 'degraded' : 'error'"
                    :label="row.status === 'normal' ? '正常' : row.status === 'degraded' ? '降级' : '异常'"
                  />
                </div>
                <p class="mobile-record-description">{{ row.text }}</p>
                <div class="mobile-record-meta">
                  <StatusTag :status="row.cls" />
                  <span>置信度 {{ formatConfidence(row.confidence) }}</span>
                </div>
              </div>
              <div class="mobile-record-actions">
                <a-button size="small" @click="openDetail(row)">查看完整诊断</a-button>
              </div>
            </article>
            <a-pagination
              v-if="filteredRows.length > 10"
              simple
              size="small"
              :current="mobilePage"
              :page-size="10"
              :total="filteredRows.length"
              :show-size-changer="false"
              @change="onMobilePageChange"
            />
          </div>
        </div>
      </template>
    </a-card>

    <ResponsiveDrawer v-model:open="drawerVisible" title="回放诊断详情" :width="780">
      <template v-if="current?.error">
        <a-result status="error" title="该记录诊断失败" :sub-title="current.error" />
        <h3>原始记录</h3><pre class="raw-record">{{ current.record.text }}</pre>
      </template>
      <ResultCard v-else-if="current?.result" :result="current.result" />
      <a-empty v-else description="该记录没有可展示的结果" />
    </ResponsiveDrawer>
  </div>
</template>

<style scoped>
.results-card :deep(.ant-table-cell) { padding:13px 10px; font-size:13px; }
.results-card :deep(.ant-table-thead th) { font-weight:400; color:var(--text-secondary); }
.replay-form-card :deep(.ant-form-item) { margin-bottom:14px; }
.replay-form-card {
  margin-bottom: 20px;
}

.replay-form {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(180px, 0.7fr) 130px;
  gap: 16px;
}

.full-width {
  width: 100%;
}

.replay-hint {
  margin: -4px 0 0;
  color: var(--text-muted);
  font-size: 12px;
  line-height: 1.6;
}

.result-alert {
  margin-bottom: 16px;
}

.result-total {
  color: var(--text-muted);
  font-size: 12px;
  font-weight: 400;
}

.summary-grid {
  display: grid;
  margin-bottom: 18px;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
}

.summary-item {
  display: flex;
  padding: 14px 16px;
  align-items: center;
  justify-content: space-between;
  color: var(--text-primary);
  background: var(--surface-subtle);
  border: 1px solid var(--border-soft);
  border-radius: 10px;
  cursor: pointer;
}

.summary-item:hover,
.summary-item[aria-pressed='true'] {
  background: var(--brand-soft);
  border-color: var(--brand-border);
}

.summary-item > span {
  display: flex;
  gap: 8px;
  align-items: center;
  color: var(--text-secondary);
}

.summary-item small { color:var(--text-secondary); font-size:12px; }
.summary-item strong { margin:0 8px 0 auto;
  font-size: 19px;
  font-weight: 500;
}

.dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
}

.dot.normal { background: var(--success); }
.dot.degraded { background: var(--warning); }
.dot.error { background: var(--danger); }

.result-filters {
  display: flex;
  margin-bottom: 16px;
  gap: 12px;
  flex-wrap: wrap;
}

.keyword-input {
  width: min(360px, 100%);
}

.class-select {
  width: 170px;
}

.status-select {
  width: 140px;
}

.is-refreshing {
  opacity: 0.62;
}

.mobile-records {
  display: none;
}

.raw-record {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

@media (max-width: 767px) {
  .summary-item small { display:none; }
  .results-card :deep(.ant-card-head-wrapper) { flex-wrap:wrap; padding-block:8px; }
  .desktop-records {
    display: none;
  }

  .mobile-records {
    display: flex;
    flex-direction: column;
    gap: 12px;
  }

  .mobile-record-card {
    overflow: hidden;
    border: 1px solid var(--border-soft);
    border-radius: 10px;
  }

  .mobile-record-body {
    padding: 15px;
  }

  .mobile-record-top,
  .mobile-record-meta {
    display: flex;
    gap: 10px;
    align-items: center;
    justify-content: space-between;
  }

  .mobile-record-description {
    display: -webkit-box;
    margin: 12px 0;
    overflow: hidden;
    color: var(--text-secondary);
    font-size: 13px;
    line-height: 1.65;
    -webkit-box-orient: vertical;
    -webkit-line-clamp: 3;
  }

  .mobile-record-meta {
    color: var(--text-muted);
    font-size: 11px;
  }

  .mobile-record-actions {
    display: flex;
    padding: 10px 15px;
    justify-content: flex-end;
    background: var(--surface-subtle);
    border-top: 1px solid var(--border-soft);
  }

  .mobile-records :deep(.ant-pagination) {
    justify-content: center;
    margin-top: 4px;
  }
}

@media (max-width: 800px) {
  .replay-form {
    grid-template-columns: minmax(0, 1fr);
    gap: 0;
  }

  .summary-grid {
    gap: 8px;
  }

  .summary-item {
    padding: 12px;
  }

  .class-select,
  .status-select {
    width: calc(50% - 6px);
  }
}

@media (max-width: 480px) {
  .summary-item strong { margin:0; }
  .summary-item {
    align-items: flex-start;
    flex-direction: column;
    gap: 6px;
  }
}
</style>
