// 业务日期提取统一使用 diagnosis.ts 的 extractBusinessDate，避免把无效日期传给后端。
// 拆分为多条：有空行按空行分段（段内换行属同一条）；否则每个非空行一条。
export function splitRecords(text: string): string[] {
  const t = (text || '').trim()
  if (!t) return []
  if (/\n\s*\n/.test(t)) {
    return t.split(/\n\s*\n/).map((s) => s.trim()).filter(Boolean)
  }
  return t.split(/\n/).map((s) => s.trim()).filter(Boolean)
}
