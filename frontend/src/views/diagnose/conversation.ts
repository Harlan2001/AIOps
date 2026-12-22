import type { DiagnosisResult, InvestigationWorkflowResult } from '@/types/contract'

export type ReportPart = 'path' | 'steps' | 'impact' | 'orders' | 'recovery'
export function followUp(question: string, result: DiagnosisResult, flow?: InvestigationWorkflowResult) {
  const analysis = flow?.analysis ?? result.rule_res?.analysis
  const impact = analysis?.impact.map(i => i.text).join(' ') ?? ''
  const respond = (part: ReportPart, reply: string) => ({ part, reply })
  if (/订单|组合|候选|成交/.test(question)) {
    if (flow?.kind !== 'bis' || !flow.evidence.candidates.length)
      return respond('steps', '尚无可绑定的候选记录。请补充同次请求的回包日志或业务标识。')
    const rows = flow.evidence.candidates
    const orders = [...new Set(rows.map(x=>x.order_id).filter(Boolean))]
    const names = [...new Set(rows.map(x=>x.portfolio).filter(Boolean))]
    const values = [orders.length ? orders.length+' 个关联订单（'+orders.slice(0,12).join('、')+(orders.length>12?'…':'')+'）':'未取得订单号',
      names.length ? names.length+' 个组合名称（'+names.slice(0,8).join('、')+(names.length>8?'…':'')+'）':'未取得组合名称']
    return respond('orders', values.join('，')+'。这是查询范围，实际业务影响仍需核对。')
  }
  if (/影响|范围|波及/.test(question)) return respond('impact',impact || '暂无业务影响证据，请查看原始报错。')
  if (/怎么处理|解决|复测|下一步|恢复|怎么办|建议/.test(question))
    return respond('recovery', [analysis?.next_action,...(analysis?.recovery ?? result.answer?.actions ?? [])].filter(Boolean).join(' ') || '请补充原业务请求和预期结果。')
  if (/参数|字段|来源|调用链|源码/.test(question))
    return respond('path', analysis ? [analysis.path.join(' → '), ...analysis.fields.map(x=>x.name+' · '+x.meaning)].join('\n') : '这条记录暂无参数来源信息。')
  if (/怎么查|SQL|查询|执行|查库/i.test(question))
    return respond('steps',flow?.steps.filter(s=>s.snapshot).map(s=>s.title+' · '+(s.interpretation || s.detail)).join('\n') || '当前没有可用的数据库查询步骤。')
  if (/为什么|原因|根因|定位/.test(question))
    return respond('steps', [analysis?.conclusion || result.answer?.root,...(analysis?.checks.map(c=>c.text) ?? []), analysis?.next_action].filter(Boolean).join(' ') || '还没有足够的定位证据。')
  return respond('steps','当前可根据本次证据说明原因、参数、订单、影响或恢复方法。可选择下方快捷问题，或补充同次日志。')
}

export function supplement(original: string, extra: string) {
  const identity = /^\[\d{4}-\d\d-\d\d [^\]]+\] \[([^\]]*)\] \[([\w-]+)\] \[\d+\] \[[^\]]*\] \[[^\]]*\] \[([^\]]*)\]/gm
  const base = original.split('\n').find(line=>/\[\s*(ERROR|WARN)\]/.test(line))
  const anchor = base?.matchAll(identity).next().value
  const rows = [...extra.matchAll(identity)]
  if (!anchor || !rows.length || /\[\s*ERROR\]/.test(extra) ||
      rows.some(row=>row[1]!==anchor[1] || (anchor[3] ? row[3]!==anchor[3] && !(row[2]==='ks-gateway' && extra.split('\n').find(l=>l.startsWith(row[0]))?.includes(anchor[3])) : row[2]!==anchor[2])))
    throw new Error('请补充同环境、同链路的完整 INFO 日志。其他错误请作为新报错发送。')
  return original.trimEnd()+'\n'+extra.trim()
}
