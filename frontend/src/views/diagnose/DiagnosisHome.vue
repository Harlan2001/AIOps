<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { FileTextOutlined, MonitorOutlined, HistoryOutlined } from '@ant-design/icons-vue'
import { getDiagnoses, getDiagnosisDetail } from '@/api/diagnoses'
import { getRealtimeAlarms } from '@/api/realtime'
import { usePlatformStore } from '@/stores/platform'
import { SOURCE_LABELS, REALTIME_SOURCE_LABELS, isPlatformSource } from '@/constants/sources'
import { formatDateTime, parseDiagnosisResult } from '@/utils/diagnosis'
import type { DiagLogItem, DiagnosisResult } from '@/types/contract'

const props = defineProps<{ hasInput: boolean }>()
const emit = defineEmits<{
  fill: [text: string, date?: string]
  review: [id: number, result: DiagnosisResult]
}>()
const router = useRouter()
const platform = usePlatformStore()
const recent = ref<DiagLogItem>()
const recentSource = computed(() => {
  const id = recent.value?.source || ''
  return REALTIME_SOURCE_LABELS[id] || SOURCE_LABELS[id] || id || platform.current.name
})
const alarms = ref<DiagLogItem[]>([])
const ALARM_PAGE_SIZE = 5
const alarmPage = ref(1)
const alarmRows = computed(() => alarms.value.slice((alarmPage.value - 1) * ALARM_PAGE_SIZE, alarmPage.value * ALARM_PAGE_SIZE))
const picker = ref(false)
const loading = ref(false)
const loadError = ref(false)
const recentError = ref('')
const opening = ref<number>()
let disposed = false
onBeforeUnmount(() => { disposed = true })
onMounted(loadRecent)

async function loadRecent() {
  recentError.value = ''
  try {
    const response = await getDiagnoses({ line: platform.line, limit: 1, anomaly_only: true })
    recent.value = response.items.find(row => isPlatformSource(row.source, platform.platform))
  } catch {
    recentError.value = '最近诊断暂不可用'
  }
}

async function chooseAlarm() {
  alarmPage.value = 1
  picker.value = true
  loading.value = true
  loadError.value = false
  try {
    const response = await getRealtimeAlarms(0, 20, true, { line: platform.line })
    alarms.value = response.items.filter(row => row.error_text && isPlatformSource(row.source, platform.platform))
  } catch {
    loadError.value = true
  } finally {
    loading.value = false
  }
}

function fillAlarm(row: DiagLogItem) {
  picker.value = false
  emit('fill', row.error_text!, row.business_date || undefined)
}

function example() {
  emit('fill', platform.isIquant
    ? '风控项 在市报价市场偏离'
    : '[合约=>Au(T+D)]结算价不存在')
}

function showHistory(id?: number) {
  void router.push({ name:'realtime', query:{ view:'history', id:id?.toString() },
    state:{ originLabel:'诊断会话', originPlatform:platform.platform } })
}

async function review(id: number) {
  if (opening.value) return
  recentError.value = ''
  opening.value = id
  try {
    const row = await getDiagnosisDetail(id, platform.platform)
    if (disposed || router.currentRoute.value.name !== 'diagnose' || props.hasInput || !isPlatformSource(row.source, platform.platform)) return
    const { result } = parseDiagnosisResult(row.result_json)
    if (result?.text && (result.rule_res || result.answer)) {
      emit('review', id, result)
    } else {
      showHistory(id)
    }
  } catch {
    recentError.value = '无法打开诊断记录'
  } finally {
    opening.value = undefined
  }
}
</script>

<template>
  <div class="home-tools">
    <div class="shortcuts">
      <template v-if="!hasInput">
        <a-button size="small" :disabled="!!opening" @click="chooseAlarm"><MonitorOutlined /> 从实时监控选择</a-button>
        <a-button size="small" :disabled="!!opening" @click="example"><FileTextOutlined /> 填入示例日志</a-button>
      </template>
      <a-button v-if="hasInput || !recent" class="history-link" size="small" :disabled="!!opening" @click="showHistory()">
        <HistoryOutlined /> 诊断历史
      </a-button>
    </div>
    <div v-if="recent && !hasInput" class="recent">
      <div class="recent-head">
        <span>最近诊断</span>
        <button type="button" class="history-link" :disabled="!!opening" @click="showHistory()">诊断历史</button>
      </div>
      <button type="button" class="recent-card" :disabled="!!opening" :aria-busy="!!opening"
        :title="recent.root_cause || recent.error_text || undefined" @click="review(recent.id)">
        <strong>{{ opening ? '正在打开历史记录…' : recent.root_cause || recent.error_text || '诊断记录 #' + recent.id }}</strong>
        <small><span>{{ recentSource }}</span><time>{{ formatDateTime(recent.created_at) }}</time></small>
      </button>
    </div>
    <p v-if="recentError && !hasInput" class="note">{{ recentError }}
      <a-button type="link" size="small" @click="recent ? review(recent.id) : loadRecent()">重试</a-button>
    </p>
    <a-modal v-model:open="picker" :footer="null" :title="platform.current.name + ' · 选择实时异常'" :width="620">
      <a-spin v-if="loading" />
      <a-alert v-else-if="loadError" type="error" message="实时异常加载失败">
        <template #action><a-button size="small" @click="chooseAlarm">重试</a-button></template>
      </a-alert>
      <a-empty v-else-if="!alarms.length" description="暂无可以填入的异常" />
      <div v-else :key="alarmPage" class="alarms">
        <button v-for="row in alarmRows" :key="row.id" type="button" @click="fillAlarm(row)">
          <small>{{ SOURCE_LABELS[row.source || ''] || row.source }} · {{ formatDateTime(row.created_at) }}</small>
          <strong>{{ row.error_text }}</strong>
        </button>
      </div>
      <a-pagination v-if="!loading && !loadError && alarms.length > ALARM_PAGE_SIZE" v-model:current="alarmPage"
        size="small" :total="alarms.length" :page-size="ALARM_PAGE_SIZE" :show-size-changer="false" />
    </a-modal>
  </div>
</template>

<style scoped>
/* 保留辅助区高度，加载快照、输入和清空时不移动光标所在的输入框。 */
.home-tools { min-height:148px; min-width:0; }
@media (max-height:540px) { .home-tools { min-height:0; } }
.shortcuts { display: flex; justify-content: center; gap: 10px; flex-wrap: wrap; }
.shortcuts :deep(.ant-btn) { background: transparent; color: var(--text-secondary); height: 32px; border-radius: 16px; padding-inline: 12px; font-size: 13px; }
.shortcuts :deep(.ant-btn:disabled) { opacity: .5; }
.note { font-size: 12px; font-weight: 400; color: var(--text-secondary); margin: 22px 0 9px; text-align: center; }
.alarms button { display: flex; align-items: center; gap: 8px; border-radius: 10px; border: 1px solid var(--border); padding: 8px 13px;
  background: var(--surface); color: var(--text-primary); cursor: pointer; text-align: left; }
.recent { width:min(100%, 400px); margin:20px auto 0; }
.recent-head,.recent-card small { display:flex; align-items:center; justify-content:space-between; gap:12px; }
.recent-head { margin-bottom:6px; color:var(--text-muted); font-size:12px; }
.recent-head button { color:var(--text-secondary); background:none; padding:2px 0; border:0; cursor:pointer; }
.recent-head button:enabled:hover { color:var(--text-primary); text-decoration:underline; }
.recent-card { display:block; width:100%; padding:11px 14px; border:1px solid var(--border); border-radius:8px;
  text-align:left; color:var(--text-primary); background:var(--surface); cursor:pointer; }
.recent-card:enabled:hover { background:var(--surface-hover); border-color:var(--border-strong); }
.recent-card small { margin-top:4px; color:var(--text-muted); }
.recent-card small span { min-width:0; overflow:hidden; text-overflow:ellipsis; }
.recent-card time { flex:none; }
.alarms button:hover { background: var(--surface-hover); }
strong, small { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 100%; }
strong { font-size: 13px; font-weight: 500; line-height: 20px; }
small { font-size: 12px; color: var(--text-secondary); line-height: 17px; }
.alarms { max-height: 60dvh; overflow-y: auto; }
.alarms button { width: 100%; align-items: start; flex-direction: column; gap: 3px; margin-bottom: 6px; }
@media (max-width: 530px) {
  .shortcuts { gap: 6px; }
  .shortcuts :deep(.ant-btn) { font-size: 12px; padding-inline: 9px; }
}
</style>
