import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { http } from '@/api/client'
import { usePlatformStore } from '@/stores/platform'
import type { PlatformId } from '@/constants/platforms'

export const phases = { pre:'盘前', live:'盘中', post:'盘后' } as const
export type Phase = keyof typeof phases
export const phaseKeys = Object.keys(phases) as Phase[]
const fields: Record<Phase, [string,string,string,string][]> = {
  pre: [
    ['initialization','未完成初始化','项','核对交易日、账户权限与基础数据到达时间。'],
    ['board_missing','看板缺失输出','项','核对预期输出清单、生成时间及发布状态。'],
    ['channel_missing','未就绪交易通道','条','分别核实各交易通道的网络和会话。'],
  ],
  live: [
    ['volume','今日累计交易量','笔','对比历史交易日同一时点，核实成交笔数和重复上报。'],
    ['frequency','近五分钟交易频次','笔','对比相同时段的交易频次，核对是否存在集中报单。'],
    ['novel','首次出现的交易特征','类','核对历史样本范围、业务品种和新增交易类型。'],
    ['failures','交易失败','笔','按失败原因核对交易回执和技术日志。'],
  ],
  post: [
    ['daily_volume','全天交易量','笔','对比历史完整交易日，核对收盘汇总与成交记录。'],
    ['clearing','清算耗时','分钟','从实际清算启动时点计算，核对各批次的完成状态。'],
    ['unmatched','对账差异','笔','核对成交汇总、清算回执与日终看板是否一致。'],
  ],
}
export interface ReplayTask {
  count:number; minutes:Record<string,number>; first_at:string; last_at:string
  impacts?:{metric:string; origin:string; upstream:string[]; downstream:string[]}[]
  group_id?:string; revision?:number; reason?:string; updated_at?:string; state:'pending'|'read'|'deferred'
}
interface Measurement { value:number; average?:number; limit?:number }
export const labels = { normal:'正常', alert:'异常', missing:'待接入', stale:'历史快照', invalid:'时间无效', unconfigured:'待定阈值' }
interface Incident {
  first_at:string; last_at:string; duration_seconds:number; samples:number; peak:number
  acknowledged:boolean; priority:'normal'|'high'; muted_until:string|null
}
interface Check { draft?:{revision:number; limit:number|null; status?:'normal'|'alert'; delta?:number}; baseline?:{direction:string; text:string}; workflow?:import('@/types/conversation').InspectionFlow; incident?:Incident; phase:Phase; status:keyof typeof labels; delta?:number; event_id?:string; context_id?:string; report?:string; token?:string }
export interface InspectionSummary {
  day:string; usable:number; total:number; open:number; unknown:number; high:number
  recovered:number; samples:number; recurrent:number; mean_recovery_seconds:number|null
  risks?:{metric:string; event_id:string; first_at:string; reasons:string[]}[]
  hours:Record<string,number>
  incidents:(Incident & {event_id:string; handling?:{
    state:'pending'|'investigating'|'resolved'; revision:number
    entries:{operation:'handle'|'pass'|'fail'; operator:string; detail:string; at:string}[]
  } | null; metric:string; phase:Phase; state:'active'|'unknown'|'recovered'; recovered_at?:string})[]
}
interface TradeCounts {
  status:'available'|'missing'|'day_mismatch'|'unavailable'|'review'
  checked_at:string; day?:string; count?:number
  previous_day?:string; previous_count?:number; previous_review?:boolean
}

export function tradeDetail(platform:PlatformId, data?:BusinessSnapshot) {
  if (!data || data.platform !== platform || data.source==='mock') return
  const counts = platform==='dimple' ? data.futures : data.bond
  if (!counts) return
  return { ...counts, title:platform==='dimple' ? 'Dimple 期货成交明细' : 'iQuant 现券成交明细' }
}

export interface BusinessSnapshot {
  futures?: TradeCounts
  bond?: TradeCounts
  feedback?:{total:number; rated:number; verified:number; correct:number; partial:number; adopted:number; assessed:number; effective:number}
  log_replay?:{invalid:true}|{invalid?:false; unique:number; replays:number; tasks:ReplayTask[]}
  self_check?:{state:'missing'|'partial'|'ready'; rules_ok:boolean; issues:string[]; scope:string}
  summary?:InspectionSummary
  platform: PlatformId
  source:'mock'|'snapshot'|'missing'
  checks:Record<string,Check>
  phases: Partial<Record<Phase,{ checked_at:string; origin?:'iquant_preopen'; metrics:Record<string,Measurement> }>>
}

export function isToday(stamp?:string, now = new Date()) {
  if (!stamp) return false
  const time = new Date(stamp)
  const day = (date:Date) => date.toLocaleDateString('sv-SE',{ timeZone:'Asia/Shanghai' })
  return Number.isFinite(time.getTime()) && day(time) === day(now) && time.getTime() <= now.getTime() + 60000
}
export function businessRows(phase:Phase, data?:BusinessSnapshot) {
  const snapshot = data?.phases[phase]
  const source = data?.source==='mock' ? '模拟快照' : snapshot?.origin==='iquant_preopen' ? 'iQuant 盘前检查' : snapshot ? '业务快照' : '未接入'
  return fields[phase].map(([id,name,unit,help]) => {
    const point = snapshot?.metrics[id]
    const valid = !!point && Number.isFinite(point.value)
    const check = data?.checks[id]
    const delta = check?.delta
    const status = check?.phase===phase ? labels[check.status] ?? '状态未知' : '待接入'
    const fmt = (n?:number) => n == null ? '—' : n.toLocaleString('zh-CN') + ' ' + unit
    const change = valid && point.average != null && point.average > 0
      ? (point.value / point.average - 1) * 100 : undefined
    const compare = change == null ? '' : '较均值' + (change === 0 ? '持平' :
      (change > 0 ? '增加 ' : '减少 ') + Math.abs(change).toFixed(1) + '%')
    const detail = delta != null && delta > 0 ? '超出上限 ' + fmt(Number(delta.toFixed(2))) : ''
    return { id, phase, name, unit, help, status, source, check, value:valid ? fmt(point.value) : '—', average:fmt(point?.average),
      limit:fmt(point?.limit), compare, detail, stamp:snapshot?.checked_at }
  })
}

export function useBusinessChecks() {
  const platform = usePlatformStore()
  const data = ref<BusinessSnapshot>()
  const failed = ref(false)
  const loading = ref(false)

  const all = computed(() => phaseKeys.flatMap(key => businessRows(key,data.value)))
  const alerts = computed(() => failed.value ? [] : all.value.filter(row => row.status === '异常'))
  let timer: ReturnType<typeof setInterval>
  let disposed = false
  async function reload() {
    if (loading.value) return
    loading.value = true
    const id = platform.platform
    try {
      const result = (await http.get<BusinessSnapshot>('/v1/inspections',{ params:{ platform:id } })).data
      if (disposed || platform.platform !== id) return
      if (result.platform !== id || !result.phases || !result.checks || !['mock','snapshot','missing'].includes(result.source)) throw new Error('平台不匹配')
      data.value = result
      failed.value = false
    } catch { data.value = undefined; failed.value = true }
    finally { loading.value = false }
  }
  onMounted(() => { void reload(); timer = setInterval(reload, 30000) })
  onBeforeUnmount(() => { disposed = true; clearInterval(timer) })
  return { all, data, alerts, loading, failed, reload }
}
