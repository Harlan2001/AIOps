import { computed, ref } from 'vue'
import { ApiError, monitoringError } from '@/api/client'
import { getMonitorSummary, type MonitorSummary } from '@/api/realtime'
import type { BusinessLine } from '@/types/contract'
import { formatDateTime } from '@/utils/diagnosis'
import { localDay } from '@/utils/monitoring'

// 页面按平台重新挂载。只维护当前业务条线的今日统计，不受列表翻页或筛选影响。
export function useMonitorSummary(line: Exclude<BusinessLine, 'all'>) {
  const summary = ref<MonitorSummary>()
  const summaryDay = ref(localDay())
  const summaryError = ref('')
  const summaryLoading = ref(false)
  const collectionWarning = computed(() => {
    const collection = summary.value?.collection
    if (!collection) return ''
    if (collection.state === 'disabled') return '当前平台未开启实时采集，统计仅包含已入库的记录。'
    if (collection.state === 'pending') return '正在等待采集结果，当前统计仅包含已入库的记录。'
    if (collection.state === 'unavailable') return '采集状态暂不可用，当前统计可能不完整。'
    const time = formatDateTime(collection.time)
    if (collection.state === 'stale') return '采集状态已过期，上次采集于 ' + time + '，请检查采集服务。'
    if (collection.failed) return time + ' 有 ' + collection.failed + ' / ' + collection.total + ' 个采集端点失败，今日统计可能不完整。'
    return ''
  })

  async function loadSummary() {
    // 手动刷新与定时刷新可能同时触发，跨日时不能沿用昨日计数。
    if (summaryLoading.value) return
    const day = localDay()
    if (day !== summaryDay.value) {
      summary.value = undefined
      summaryDay.value = day
    }
    summaryLoading.value = true
    try {
      summary.value = await getMonitorSummary(line, day)
      summaryError.value = ''
    } catch (error) {
      summaryError.value = error instanceof ApiError && [404, 422].includes(error.status)
        ? '当前后端不支持今日统计，请检查服务版本'
        : monitoringError(error, '今日统计加载失败')
    } finally {
      summaryLoading.value = false
    }
  }

  return { summary, summaryDay, summaryError, summaryLoading, collectionWarning, loadSummary }
}
