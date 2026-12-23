import type { DimensionResult } from '@/api/preopen'
import { dimensionStatus } from './status'

export interface CheckRow {
  id:string
  name:string
  meta:string
  status:string
  tone:'success'|'warning'|'danger'
  evidence:string
  extra:string[]
  next:string
}

const sessionLabels:Record<string,string> = {
  established:'正常', degraded:'部分降级', disconnected:'已断开',
  evidence_unavailable:'待确认', error:'检查失败', unknown:'未知',
}
const networks:Record<string,string> = { reachable:'可达', unreachable:'不通', unknown:'未知' }
const tasks:Record<string,string> = { '2':'已完成', '-1':'失败', '0':'未开始', '1':'执行中', missing:'未找到' }

// 分项结果依据各自的原始状态，整体交易结论仅由后端快照决定。
export function checkRows(item:DimensionResult):CheckRow[] {
  if (item.channels?.length) return item.channels.map(ch => {
    const unavailable = ch.session_status === 'evidence_unavailable'
    const down = ch.network === 'unreachable' || ch.session_status === 'disconnected'
    const normal = !down && ch.session_status === 'established' && ch.state === 'pass'
    return {
      id:ch.id, name:[ch.id,ch.market].filter(Boolean).join(' · '),
      meta:networks[ch.network] || ch.network || '未知',
      status:ch.network === 'unreachable' && ch.session_status === 'established' ? '待确认' : sessionLabels[ch.session_status] || ch.session_status || '未知',
      tone:down ? 'danger' : normal ? 'success' : 'warning',
      evidence:ch.reason || (unavailable ? '未取得有效心跳证据' : normal ? '已确认会话建立' : '暂无进一步说明'),
      extra:(ch.sessions ?? []).map(s => [s.role,s.address,s.status ? '正常' : s.required ? '必要会话异常' : '可选会话异常'].join(' · ')),
      next:down ? '核对网关连通性与断开记录。' : unavailable ? '核对心跳采集和当前交易会话。网络可达不能证明会话已建立或断开。'
        : normal ? '如仍有报错，按同一时段核对交易回执。' : '核对通道会话与网关日志。',
    }
  })
  if (item.services?.length) return item.services.map(s => {
    const ok = ['up','正常'].includes(s.health?.toLowerCase())
    const extra = Object.entries(s.components ?? {}).map(([name,value]) => name + ' · ' + value)
    return { id:s.name, name:s.name, meta:extra.length ? extra.length + ' 个组件' : '未提供',
      status:ok ? '正常' : s.health === 'down' ? '异常' : s.health || '待核实',
      tone:ok ? 'success' : s.health === 'down' ? 'danger' : 'warning',
      evidence:s.health_reason || extra.join('，') || '暂无组件明细', extra,
      next:ok ? '如有业务报错，继续核对相关依赖。' : '检查服务健康接口及异常组件的日志。' }
  })
  if (item.tasks && Object.keys(item.tasks).length) return Object.entries(item.tasks).map(([id,t]) => ({
    id, name:t.name || t.taskName || id, meta:id, status:tasks[t.status] || t.status || '未知',
    tone:t.status === '2' ? 'success' : t.status === '-1' ? 'danger' : 'warning',
    evidence:item.blockers?.find(b => [id,t.name,t.taskName].includes(b.object))?.reason
      || (t.status === '2' ? '已收到任务完成状态' : '尚未确认任务完成'),
    extra:[], next:t.status === '2' ? '按业务日核对加载结果。' : '核对初始化任务日志和前置数据是否到达。',
  }))
  return (item.blockers ?? []).map(b => ({ id:b.object,name:b.object,meta:'—', status:dimensionStatus(item),
    tone:'warning', evidence:b.reason,extra:[],next:'核对本次检查的原始记录。' }))
}
