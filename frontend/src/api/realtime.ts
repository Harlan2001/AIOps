import type { PlatformId } from '@/constants/platforms'
import { getDiagnoses, getDiagnosisDetail, type DiagListParams } from './diagnoses'
import { http } from './client'
import type { BusinessLine, DiagListResponse, DiagLogItem } from '@/types/contract'

export interface MonitorSummary {
  total: number
  biz: number
  technical: number
  failed: number
  collection?: {
    state: 'disabled' | 'pending' | 'unavailable' | 'stale' | 'finished'
    time?: string
    failed?: number
    total?: number
  }
}

export async function getMonitorSummary(line: BusinessLine, businessDate: string) {
  const response = await http.get<MonitorSummary>('/v1/diagnoses/monitor-summary', {
    params: { line, business_date: businessDate },
  })
  return response.data
}

// anomalyOnly=true（默认）：只看真实异常；false：含行情/持仓等业务数据的全部记录。
export interface RealtimeFilters extends Pick<DiagListParams, 'category' | 'diag_status' | 'escalated' | 'missing_type'> {
  diag_type?: string
  start_date?: string
  end_date?: string
  history?: boolean
  source?: string
  diag_class?: string
  annot_status?: string
  line?: BusinessLine
}

export function getRealtimeAlarms(
  offset = 0,
  limit = 20,
  anomalyOnly = true,
  filters: RealtimeFilters = {},
): Promise<DiagListResponse> {
  return getDiagnoses({
    offset,
    limit,
    anomaly_only: anomalyOnly,
    realtime_only: !filters.history,
    ...(filters.category ? { category: filters.category } : {}),
    ...(filters.diag_status ? { diag_status: filters.diag_status } : {}),
    ...(filters.escalated !== undefined ? { escalated: filters.escalated } : {}),
    ...(filters.missing_type ? { missing_type: true } : {}),
    ...(filters.diag_type ? { diag_type: filters.diag_type } : {}),
    ...(filters.start_date ? { start_date: filters.start_date } : {}),
    ...(filters.end_date ? { end_date: filters.end_date } : {}),
    ...(filters.source ? { source: filters.source } : {}),
    ...(filters.diag_class ? { diag_class: filters.diag_class } : {}),
    ...(filters.annot_status ? { annot_status: filters.annot_status } : {}),
    ...(filters.line ? { line: filters.line } : {}),
  })
}

// 单条实时预警详情（含完整结果快照）。
export function getRealtimeDetail(id: number, platform: PlatformId): Promise<DiagLogItem> {
  return getDiagnosisDetail(id, platform)
}
