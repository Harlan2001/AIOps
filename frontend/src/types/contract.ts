// 与后端 pydantic 契约（DiagnosisResult 等）对齐的前端类型定义。

export interface Answer {
  root?: string | null
  actions: string[]
  confidence?: number | null
  secondary: Array<Record<string, unknown>>
  evidence_note?: string | null
  // 语义召回方式：keyword 精确 / synonym 口语同义词 / fuzzy 字符模糊
  match_kind?: string | null
}

export interface EvidenceRow {
  id?: string
  title?: string
  kind?: string
  primary?: boolean
  r?: {
    status?: string
    missing?: string[]
    error?: string
    message?: string
    rows?: unknown[][]
    cols?: string[]
  }
}

export interface MissingParam {
  step?: string
  missing?: string[]
}

export interface SqlError {
  step?: string
  error?: string
}

export interface TechnicalFinding {
  status: 'observed' | 'partial'
  fields: Array<{ label: string; value: string }>
  pending: string[]
  recovery: string[]
}

export interface CallAnalysis {
  trace: string
  account: string | null
  impact?: string
  calls: Array<{ service: string; request: string; time: string; source: string; detail: string }>
  findings: Array<{ status: 'observed' | 'inferred' | 'pending'; title: string; detail: string; source: string }>
  actions: Array<{ title: string; detail: string }>
}

interface RiskResultSnapshot {
  result_id: string
  order_id: string
  trade_id?: string
  state: string
  trade_part: string | null
}

export interface ReadonlySql {
  sql: string
  missing: string[]
}

export interface InvestigationRun {
  trace: string
  risk_response_source?: string | null
  cause: {
    status: 'localized' | 'partial' | 'pending'
    title: string
    detail: string
    team: string
  }
  handoff: string
  steps: Array<{ title: string; status: 'ok' | 'not_run' | 'error'; detail: string }>
  risk_lookup?: {
    status: 'ok' | 'not_run' | 'error'
    detail: string
    sql: string
  } | null
  institution_lookup?: { detail: string; query: ReadonlySql } | null
  retest_query?: { page: number; page_size: number; filters: Record<string, string>; source: string } | null
  candidates: Array<{ result_id: string; order_id: string; trade_id?: string }>
  snapshot: RiskResultSnapshot[]
  confirmed_snapshot?: RiskResultSnapshot | null
  record?: { result_id: string; order_id: string; trade_id?: string; source: string } | null
  caller?: string | null
  parameter_evidence?: Array<{
    label: string
    state: 'unknown' | 'null' | 'empty' | 'value' | 'missing' | 'ambiguous'
    value: string | null
    source: string
  }>
  institution?: {
    inst_id: string
    order_source: string
    lookup_field: string
    lookup_value: string
    source: string
  } | null
  next_action?: string
}

export interface RuleResult {
  class?: string
  verdict?: string
  type?: { id?: string; title?: string } | null
  evidence?: EvidenceRow[]
  evidence_complete?: boolean
  primary_evidence_ok?: boolean
  missing_params?: MissingParam[]
  sql_errors?: SqlError[]
  finding?: TechnicalFinding
  call_analysis?: CallAnalysis
  core_investigation?: boolean
  [key: string]: unknown
}

export interface CoreInvestigationRun {
  title: string
  detail: string
  status: 'partial' | 'observed'
  service: string
  team: string
  action: string
  facts: Array<{ label: string; value: string }>
  evidence: Array<{ label: string; source: string; time: string; detail: string }>
  pending: string[]
  recovery: string[]
  snapshot?: {
    status: string
    message?: string
    error?: string
    cols?: string[]
    rows?: unknown[][]
    query?: ReadonlySql
  } | null
  handoff: string
}

export interface KbCard {
  cards?: Array<{
    title?: string
    required_facts?: string[]
    readonly_queries?: Array<Record<string, unknown>>
  }>
  [key: string]: unknown
}

export interface DiagnosisResult {
  text: string
  errcode: number
  ldate: string
  loc: string
  rule_res: RuleResult | null
  kb_card: KbCard | null
  answer: Answer | null
  source: string
  escalated: boolean
  telemetry?: Record<string, unknown> | null
  report?: string | null
}

export interface RecordSummary {
  text: string
  ldate: string
  source?: string
  source_label?: string
  errcode: number
  key?: Record<string, unknown> | null
}

export interface BatchItem {
  record: RecordSummary
  result?: DiagnosisResult | null
  error?: string | null
}

export interface BatchResponse {
  count: number
  truncated: boolean
  max_batch: number
  results: BatchItem[]
}

export interface HealthStatus {
  status: 'ok' | 'degraded'
  service: string
  gauss: { ok: boolean; msg: string }
  rules_count: number
  noise_keywords: number
  time: string
}

export interface RuleItem {
  id: string
  title: string
  runbook: string
  keywords: string[]
  err_codes: number[]
}

export interface RulesResponse {
  total: number
  noise_keywords: string[]
  rules: RuleItem[]
  coverage: string
}

export interface RecordsResponse {
  count: number
  limit: number
  records: RecordSummary[]
}

// M2：历史诊断与统计

// 业务条线一级分类：all 全部 / metal 贵金属 / ficc 固收
export type BusinessLine = 'all' | 'metal' | 'ficc'

export interface NameCount {
  key: string | null
  count: number
}

export interface DiagStats {
  total: number
  by_date: NameCount[]
  top_types: NameCount[]
  by_class: NameCount[]
  escalated: number
  abnormal: number
  abnormal_rate: number
  annotated: number
}

export interface DiagLogItem {
  id: number
  batch_id?: string | null
  trigger_type: string
  input_mode: string
  source?: string | null
  business_date?: string | null
  error_text?: string | null
  diag_class?: string | null
  diag_type?: string | null
  root_cause?: string | null
  confidence?: number | null
  diag_path?: string | null
  escalated: boolean
  evidence_count: number
  diag_status: string
  annot_status?: string | null
  correct_answer?: string | null
  annotator?: string | null
  annotated_at?: string | null
  created_at?: string | null
  // 完整诊断快照（JSON 字符串），详情页解析后展示根因、处理建议与取证证据。
  result_json?: string | null
}

export interface DiagListResponse {
  total: number
  items: DiagLogItem[]
}
