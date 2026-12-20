import type { DiagnosisResult } from '@/types/contract'

export interface ParsedDiagnosis {
  result: DiagnosisResult | null
  error: string
}

export function parseDiagnosisResult(raw?: string | null): ParsedDiagnosis {
  if (!raw) return { result: null, error: '该记录没有完整诊断快照' }
  try {
    const parsed: unknown = JSON.parse(raw)
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      return { result: null, error: '诊断快照格式不完整' }
    }
    return { result: parsed as DiagnosisResult, error: '' }
  } catch {
    return { result: null, error: '诊断快照无法解析，当前仅展示已保存的摘要' }
  }
}

export function formatPercent(value?: number | null, digits = 1): string {
  if (value === null || value === undefined || !Number.isFinite(value) || value < 0 || value > 1) {
    return '—'
  }
  return `${(value * 100).toFixed(digits)}%`
}

export function formatConfidence(value?: number | null): string {
  return formatPercent(value, 0)
}

export function formatBusinessDate(value?: string | null): string {
  if (!value) return '—'
  const match = /^(\d{4})(\d{2})(\d{2})$/.exec(value)
  return match ? `${match[1]}-${match[2]}-${match[3]}` : value
}

export function formatDateTime(value?: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime())
    ? value
    : date.toLocaleString('zh-CN', { hour12: false })
}

function compactDate(year: number, month: number, day: number): string | null {
  if (year < 2000 || year > 2099 || month < 1 || month > 12 || day < 1 || day > 31) return null
  const parsed = new Date(Date.UTC(year, month - 1, day))
  if (parsed.getUTCFullYear() !== year || parsed.getUTCMonth() !== month - 1 || parsed.getUTCDate() !== day) {
    return null
  }
  return `${String(year)}${String(month).padStart(2, '0')}${String(day).padStart(2, '0')}`
}

// 从报错文本中提取业务日期（YYYYMMDD），移除日期选择控件后仍为后端提供日期参数。
export function extractBusinessDate(text?: string | null): string | undefined {
  if (!text) return undefined
  const separated = /(?:^|[^\d])(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})(?!\d)/.exec(text)
  if (separated) {
    const date = compactDate(Number(separated[1]), Number(separated[2]), Number(separated[3]))
    if (date) return date
  }
  const compact = /(?:^|[^\d])(20\d{2})(\d{2})(\d{2})(?!\d)/.exec(text)
  if (compact) {
    const date = compactDate(Number(compact[1]), Number(compact[2]), Number(compact[3]))
    if (date) return date
  }
  return undefined
}
