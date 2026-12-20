import type { DiagLogItem } from '@/types/contract'

export const categories = [
  { value: 'biz', label: '业务异常' },
  { value: 'technical', label: '技术异常' },
  { value: 'noise', label: '噪音' },
  { value: 'other', label: '其他' },
  { value: 'unknown', label: '未识别' },
]

export function categoryLabel(key?: string | null) {
  return categories.find(item => item.value === key)?.label ?? (key || '未识别')
}

export function recordCategory(row: DiagLogItem) {
  return row.diag_class === 'ora' || row.source === 'iquant_log' || row.source?.startsWith('iquant_log_')
    ? 'technical' : row.diag_class || 'unknown'
}

export function localDay(date = new Date()) {
  return [date.getFullYear(), String(date.getMonth() + 1).padStart(2, '0'), String(date.getDate()).padStart(2, '0')].join('')
}

export function lastDays(count: number): [string, string] {
  const first = new Date()
  const end = localDay(first)
  first.setDate(first.getDate() - count + 1)
  return [localDay(first), end]
}

export function precedingPeriod([start, end]: [string, string]): [string, string] {
  const day = 86400000
  const utc = (key: string) => Date.UTC(+key.slice(0, 4), +key.slice(4, 6) - 1, +key.slice(6))
  const key = (ms: number) => new Date(ms).toISOString().slice(0, 10).replace(/-/g, '')
  const first = utc(start)
  return [key(first - (utc(end) - first + day)), key(first - day)]
}
