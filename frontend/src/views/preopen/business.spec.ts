import { expect, it } from 'vitest'
import { businessRows, tradeDetail, type BusinessSnapshot } from './business'


const snap:BusinessSnapshot = { platform:'iquant', source:'mock', checks:{
  volume:{phase:'live',status:'alert',delta:5},frequency:{phase:'live',status:'normal',delta:0},
  novel:{phase:'live',status:'alert',delta:2},failures:{phase:'live',status:'unconfigured'},
}, phases:{live:{
  checked_at:'2026-12-19T12:59:00+08:00',
  metrics:{ volume:{value:125,average:100,limit:120},frequency:{value:20,limit:20},novel:{value:1,limit:0},failures:{value:0} },
}}}
it('只展示当前平台的实际明细，历史笔数不补成当日笔数',()=>{
  const bond = { status:'missing' as const, checked_at:'2026-12-23T10:00:00+08:00', previous_count:3 }
  const live = { ...snap, source:'snapshot' as const, bond }
  expect(tradeDetail('iquant',live)).toMatchObject({title:'iQuant 现券成交明细',previous_count:3})
  expect(tradeDetail('iquant',live)?.count).toBeUndefined()
  expect(tradeDetail('dimple',live)).toBeUndefined()
  expect(tradeDetail('iquant',{ ...snap,bond })).toBeUndefined()
})
it('按上限判异常，历史均值只做对比；零上限不能被当成未配置',()=>{
  const rows=businessRows('live',snap)
  expect(rows.map(r=>r.status)).toEqual(['异常','正常','异常','待定阈值'])
  expect(rows[0].detail).toBe('超出上限 5 笔')
  expect(rows[2].detail).toBe('超出上限 2 类')
  expect(rows[0].compare).toContain('25.0%')
})
it('缺少快照或跨交易日都不发布新异常',()=>{
  expect(businessRows('post',snap).every(r=>r.status==='待接入')).toBe(true)
  expect(businessRows('live',{...snap,checks:Object.fromEntries(Object.keys(snap.checks).map(k=>[k,{phase:'live',status:'stale'}]))}).every(r=>r.status==='历史快照')).toBe(true)
})
