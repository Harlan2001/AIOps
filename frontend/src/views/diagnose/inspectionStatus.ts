import type { PlatformId } from '@/constants/platforms'
import type { PreopenSnapshot } from '@/api/preopen'
import { isToday, type BusinessSnapshot, type Phase } from '@/views/preopen/business'

export interface StageRecord {
  state:'idle'|'running'|'failed'|'review'|'alert'|'normal'|'unknown'
  checked_at:string|null
  missed:number
  upcoming:string|null
}
export interface NoticeSummary {
  platform:PlatformId
  day:string
  automatic:boolean
  phases:Record<Phase,StageRecord>
  alerts:{id:number;title:string;phase:Phase;urgent:boolean;ack_at?:string;seen:string}[]
  observed:{total:number;collected:string|null}
}
interface StatusInput {
  stage?:StageRecord
  pending:number
  snapshot?:BusinessSnapshot
  technical?:PreopenSnapshot
  failed:boolean
  loading:boolean
}

function time(stamp?:string|null) {
  return stamp?.slice(11,16) || ''
}

// 只展示后端结论。技术快照、部分指标和完整巡检是不同范围的证据。
export function stageStatus(phase:Phase,input:StatusInput) {
  const {stage,pending,snapshot,technical,failed,loading}=input
  const point=snapshot?.phases[phase]
  const checks=Object.values(snapshot?.checks??{}).filter(check=>check.phase===phase)
  const mock=snapshot?.source==='mock'?'模拟 · ':''
  const gate=phase==='pre' && technical?.status==='ok' && isToday(technical.checked_at) ? technical : undefined
  const overdue=stage?.missed ? stage.missed+' 项到期未执行' : ''
  const next=stage?.upcoming ? time(stage.upcoming)+' 计划' : ''
  const stamp=time(stage?.checked_at)
  const status=(label:string,tone:string,detail:string)=>({phase,label,tone,detail})
  if (pending) return status('有告警','alert',pending+' 项待处理'+(overdue?' · '+overdue:''))
  if (checks.some(c=>c.status==='alert')) return status('有异常','alert',mock+time(point?.checked_at)+' 业务快照')
  if (gate?.blockers?.length) return status('有异常','alert',time(gate.checked_at)+' 技术检查')
  if (stage?.state==='failed') return status('检查失败','alert',stamp+' · 请重试')
  if (stage?.state==='running') return status('检查中','waiting',stamp+' 开始')
  if (overdue) return status('未执行','warn',overdue)
  if (stage?.state==='alert') return status('上次异常','alert',stamp+' · 查看记录')
  if (failed) return status('读取失败','warn','当前状态未知')
  if (stage?.state==='normal' && stamp) return status('检查通过','ok',stamp+' 完成')
  if (stage?.state==='review') return status('待复核','warn',stamp+' · 查看依据')
  if (stage?.state==='normal' || stage?.state==='unknown') return status('数据不足','warn','执行结果不完整')
  if (loading) return status('读取中','waiting','正在核对记录')
  if (next) return status('未到时间','waiting',next)
  if (gate) {
    const blocked=Object.values(gate.dimensions??{}).some(d=>d.state==='fail')
    return status(blocked?'技术异常':'尚未巡检',blocked?'alert':'idle',time(gate.checked_at)+' 技术快照')
  }
  if (point) {
    const detail=mock+time(point.checked_at)
    if (checks.some(c=>c.status==='stale'||c.status==='invalid')) return status('数据过期','warn',mock+'需重新检查')
    if (checks.length && checks.every(c=>c.status==='normal')) return status('指标正常','ok',detail+' 快照')
    return status('数据不足','warn',detail+' · 待核对')
  }
  return status('尚未巡检','idle','查看检查项')
}
