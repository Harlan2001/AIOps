import { http } from './client'

export interface PreopenService {
  name: string
  host: string
  http_base: string
  health: string
  components: Record<string, string>
  all_components: Record<string, string>
  health_reason: string
}

/** 单个维度的门禁结果 */
export interface DimensionResult {
  state: 'pass' | 'fail' | 'skip'
  blockers?: BlockerItem[]
  // 维度一：bis 初始化任务
  tasks?: Record<string, { status: string; name: string; taskName?: string }>
  // 维度二：核心服务
  services?: PreopenService[]
  // 维度三：交易通道
  channels?: ChannelItem[]
  note?: string
}

export interface ChannelSession {
  service_id: string
  role: string
  required: boolean
  address: string
  status: boolean
}

export interface ChannelItem {
  id: string
  market: string
  state: string
  network: string
  session_status: string
  reason: string
  sessions?: ChannelSession[]
}

export interface BlockerItem {
  dimension: string
  object: string
  reason: string
}

export interface PreopenSnapshot {
  status: string
  source?: string
  checked_at?: string
  calendar?: {
    datetime: string
    market: string
    is_trading_day: boolean
    session: string
    market_open: boolean
  }
  preopen_state?: string
  /** 三维度聚合后的所有阻断项 */
  blockers?: BlockerItem[]
  /** 三维度明细 */
  dimensions?: Record<string, DimensionResult>
  /** @deprecated 向后兼容，建议使用 dimensions.core_services.services */
  services?: PreopenService[]
  summary?: {
    total: number
    health: Record<string, number>
  }
  message?: string
}

function get(params: Record<string, unknown>): Promise<PreopenSnapshot> {
  return http
    .get<PreopenSnapshot>('/v1/iquant/preopen/status', { params })
    .then((res) => res.data)
}

// 读取最近一次检查的最新快照。
export function getPreopenStatus(): Promise<PreopenSnapshot> {
  return get({})
}

// 立即执行三维度并发检查并更新快照。
export function refreshPreopen(): Promise<PreopenSnapshot> {
  return get({ refresh: true })
}