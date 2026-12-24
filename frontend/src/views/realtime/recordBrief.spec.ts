import { expect,it } from 'vitest'
import { recordBrief } from './recordBrief'

it('保留服务和短类名，跳过重复兜底说明',()=>{
  expect(recordBrief('技术报错：未识别技术异常，服务 bond-backtest，异常 java.net.BindException，发生时间 09:00','当前日志未命中已有的精确诊断规则。')).toEqual({
    service:'bond-backtest',title:'BindException',note:'未匹配诊断规则'
  })
})
it('普通业务报错保留首行和独立判断',()=>{
  expect(recordBrief('资金不足\n详情','可用余额低于限额').note).toBe('可用余额低于限额')
  expect(recordBrief(null,'连接超时').title).toBe('连接超时')
})
