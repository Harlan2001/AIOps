import { describe, expect, it } from 'vitest'
import { checkRows } from './evidence'
import { dimensionStatus } from './status'

describe('开盘检查和总览使用相同的分项口径', () => {
  const channel = { id:'A', market:'test', state:'fail', network:'reachable', session_status:'evidence_unavailable', reason:'' }
  it('缺少心跳时不声称通道断开', () => {
    expect(dimensionStatus({ state:'fail', channels:[channel] })).toBe('待核实')
  })
  it('无阻断但心跳缺失时仍需核实', () => {
    expect(dimensionStatus({ state:'pass', blockers:[], channels:[channel] })).toBe('待核实')
  })
  it('明确断开的通道不能被另一通道缺少证据掩盖', () => {
    expect(dimensionStatus({ state:'fail', channels:[channel,{ ...channel, id:'B', session_status:'disconnected' }] })).toBe('未通过')
  })
  it('跳过不能计作通过', () => {
    expect(dimensionStatus({ state:'skip' })).toBe('跳过')
    expect(dimensionStatus({ state:'pass' })).toBe('通过')
  })
})

describe('开盘检查证据行', () => {
  it('未取得心跳时保留可达事实和待确认提示', () => {
    const [row] = checkRows({ state:'pass', channels:[{id:'A',market:'',network:'reachable',state:'pass',session_status:'evidence_unavailable',reason:''}] })
    expect(row.meta).toBe('可达')
    expect(row.status).toBe('待确认')
    expect(row.tone).toBe('warning')
  })
  it('初始化失败关联相同任务的阻断原因', () => {
    const [row] = checkRows({ state:'fail', tasks:{load:{name:'加载',status:'-1'}}, blockers:[{object:'加载',dimension:'bis_init',reason:'读取失败'}] })
    expect(row.evidence).toBe('读取失败')
    expect(row.tone).toBe('danger')
  })
  it('缺少任务和服务明细时仍保留阻断依据', () => {
    expect(checkRows({state:'fail',blockers:[{dimension:'core_services',object:'Risk',reason:'超时'}]})[0].evidence).toBe('超时')
  })
})
