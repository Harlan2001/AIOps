import { http } from './client'

export interface PreopenJob {
  job_id: number | null
  handler: string
  state: string
  message: string | null
}

export interface PreopenService {
  name: string
  host: string
  http_base: string
  expected_ports: number[]
  process: { pid: number; etime: string; age_seconds: number | null } | null
  listening_ports: number[]
  health: string
  components: Record<string, string>
  all_components: Record<string, string>
  health_reason: string
  init_state: string
  jobs: PreopenJob[]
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
  blockers?: { service: string; reason: string }[]
  services?: PreopenService[]
  summary?: {
    total: number
    health: Record<string, number>
    init_state: Record<string, number>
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

// 立即执行一次开盘前检查并更新快照。
export function refreshPreopen(): Promise<PreopenSnapshot> {
  return get({ refresh: true })
}
