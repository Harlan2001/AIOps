import type { Experience } from '@/stores/experience'

export const conditionsOf = (text: string) => text.split(/\s+·\s+/).map(part=>part.trim()).filter(Boolean)
export const methodsOf = (text: string) => text.split(/\r?\n/).filter(line=>line.trim())

// 按当前目录的可见版本统计，每个条目在两张图中各计一次。本地修订替代同名规则。
export function distribution(rows: Experience[]) {
  const conditions = ['1 项','2–3 项','4 项及以上','未限定'].map((label,index)=>({
    label, key:'scope-'+index, color:['#89ccba','#c2addf','#e3b579','#888888'][index], ids:new Set<string>(),
  }))
  const steps = new Map<number,Set<string>>()
  let totalSteps = 0
  for (const row of rows) {
    const count = conditionsOf(row.scope).length
    conditions[count===0?3:count===1?0:count<=3?1:2].ids.add(row.id)
    const length = methodsOf(row.method).length
    totalSteps += length
    const bucket = Math.min(length,8)
    if (!steps.has(bucket)) steps.set(bucket,new Set())
    steps.get(bucket)!.add(row.id)
  }
  let offset = 0
  const segments = conditions.filter(group=>group.ids.size).map(group=>{
    const share = 100*group.ids.size/rows.length
    const start = offset
    offset += share
    return {...group, start, share}
  })
  // 保留中间缺失的步数，避免柱间距暗示错误的数值差。
  const first = steps.has(0)?0:1
  const bars = Array.from({length:Math.max(0,...steps.keys())-first+1},(_,i)=>{
    const n = i+first
    return {key:'steps-'+n,label:(n===8?'8+':String(n))+' 步',ids:steps.get(n)??new Set<string>()}
  })
  return { segments,bars,peak:Math.max(1,...bars.map(b=>b.ids.size)),
    average:rows.length?(totalSteps/rows.length).toFixed(1):'0' }
}
