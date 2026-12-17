<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ArrowUpOutlined, FileTextOutlined, MonitorOutlined } from '@ant-design/icons-vue'
import { getDiagnoses, getDiagnosisDetail } from '@/api/diagnoses'
import { getRealtimeAlarms } from '@/api/realtime'
import { usePlatformStore } from '@/stores/platform'
import { SOURCE_LABELS, isPlatformSource } from '@/constants/sources'
import { formatDateTime, parseDiagnosisResult } from '@/utils/diagnosis'
import type { DiagLogItem, DiagnosisResult } from '@/types/contract'

defineProps<{ hasInput: boolean }>()
const emit = defineEmits<{
  fill: [text: string, date?: string]
  review: [id: number, result: DiagnosisResult]
}>()
const router = useRouter()
const platform = usePlatformStore()
const recent = ref<DiagLogItem[]>([])
const alarms = ref<DiagLogItem[]>([])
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
    const response = await getDiagnoses({ line: platform.line, limit: 2, anomaly_only: true })
    recent.value = response.items.filter(row => isPlatformSource(row.source, platform.platform))
  } catch {
    recentError.value = '最近诊断暂不可用'
  }
}

async function chooseAlarm() {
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

async function review(id: number) {
  if (opening.value) return
  opening.value = id
  try {
    const row = await getDiagnosisDetail(id, platform.platform)
    if (disposed || !isPlatformSource(row.source, platform.platform)) return
    const { result } = parseDiagnosisResult(row.result_json)
    if (result?.text && (result.rule_res || result.answer)) {
      emit('review', id, result)
    } else {
      void router.push({ name: 'realtime', query: { view: 'history', id: String(id) } })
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
      <a-button size="small" :disabled="hasInput" @click="chooseAlarm"><MonitorOutlined /> 从实时监控选择</a-button>
      <a-button size="small" :disabled="hasInput" @click="example"><FileTextOutlined /> 填入示例日志</a-button>
    </div>
    <p v-if="recentError" class="note">{{ recentError }} <a-button type="link" size="small" @click="loadRecent">重试</a-button></p>
    <section v-if="recent.length" aria-label="最近诊断">
      <h3>最近诊断</h3>
      <div class="recent">
        <button v-for="row in recent" :key="row.id" type="button" :disabled="!!opening || hasInput"
          :title="row.root_cause || row.error_text || undefined" @click="review(row.id)">
          <span>
            <strong>{{ row.root_cause || row.error_text || '诊断记录 #' + row.id }}</strong>
            <small>{{ opening === row.id ? '正在打开…' : formatDateTime(row.created_at) }}</small>
          </span>
          <ArrowUpOutlined class="arrow" />
        </button>
      </div>
    </section>
    <a-modal v-model:open="picker" :footer="null" :title="platform.current.name + ' · 选择实时异常'" :width="620">
      <a-spin v-if="loading" />
      <a-alert v-else-if="loadError" type="error" message="实时异常加载失败">
        <template #action><a-button size="small" @click="chooseAlarm">重试</a-button></template>
      </a-alert>
      <a-empty v-else-if="!alarms.length" description="暂无可以填入的异常" />
      <div v-else class="alarms">
        <button v-for="row in alarms" :key="row.id" type="button" @click="fillAlarm(row)">
          <small>{{ SOURCE_LABELS[row.source || ''] || row.source }} · {{ formatDateTime(row.created_at) }}</small>
          <strong>{{ row.error_text }}</strong>
        </button>
      </div>
    </a-modal>
  </div>
</template>

<style scoped>
@media (min-width: 993px) {
  .home-tools { padding-inline-end: 32px; }
}
.shortcuts, .recent { display: flex; justify-content: center; gap: 10px; flex-wrap: wrap; }
.shortcuts :deep(.ant-btn) { background: transparent; color: var(--text-secondary); height: 32px; border-radius: 16px; padding-inline: 12px; font-size: 13px; }
.shortcuts :deep(.ant-btn:disabled) { opacity: .5; }
h3, .note { font-size: 12px; font-weight: 400; color: var(--text-secondary); margin: 22px 0 9px; text-align: center; }
.recent button, .alarms button { display: flex; align-items: center; gap: 8px; border-radius: 10px; border: 1px solid var(--border); padding: 8px 13px;
  background: var(--surface); color: var(--text-primary); cursor: pointer; text-align: left; }
.recent button { flex: 1 1 0; max-width: 268px; min-width: 0; height: 56px; }
.recent button > span:first-child { min-width: 0; flex: 1; }
.recent button:hover, .alarms button:hover { background: var(--surface-hover); }
.arrow { transform: rotate(45deg); color: var(--text-secondary); }
strong, small { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 100%; }
strong { font-size: 13px; font-weight: 500; line-height: 20px; }
small { font-size: 12px; color: var(--text-secondary); line-height: 17px; }
.alarms { max-height: 60dvh; overflow-y: auto; }
.alarms button { width: 100%; align-items: start; flex-direction: column; gap: 3px; margin-bottom: 6px; }
@media (max-width: 530px) {
  .recent button { flex-basis: 100%; max-width: 340px; }
  .shortcuts { gap: 6px; }
  .shortcuts :deep(.ant-btn) { font-size: 12px; padding-inline: 9px; }
}
</style>
