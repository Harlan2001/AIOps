import { http } from './client'

export interface ServiceStatus {
  name: string
  host: string
  group: string
  trade_critical: boolean
  expected_ports: number[]
  process: { pid: number; etime: string; age_seconds: number | null } | null
  listening_ports: number[]
  log_marker: string | null
  init_state: string
  health: string
  error?: string
}

export interface ProbeSnapshot {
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
  tradable_state?: string
  tradable_blockers?: string[]
  services?: ServiceStatus[]
  summary?: {
    total: number
    init_state: Record<string, number>
    health: Record<string, number>
  }
  message?: string
}

function get(params: Record<string, unknown>): Promise<ProbeSnapshot> {
  return http
    .get<ProbeSnapshot>('/v1/iquant/status', { params })
    .then((res) => res.data)
}

// 读取最近一次调度的最新快照。
export function getProbeStatus(): Promise<ProbeSnapshot> {
  return get({})
}

// 立即触发一次探测并更新快照。
export function refreshProbe(): Promise<ProbeSnapshot> {
  return get({ refresh: true })
}
