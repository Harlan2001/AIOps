import { describe, expect, it } from 'vitest'
import { distribution } from './distribution'

function row(id:string, scope:string, method:string) {
  return {id, scope, method, title:id, source:id, disabled:false, revision:0, reason:'', limit:''}
}

describe('知识目录统计',()=>{
  it('按实际显示的条件和步骤分组，不将空行计为步骤',()=>{
    const data = distribution([row('one','报价 · 101','第一步\r\n  \n第二步'),row('two','','')])
    expect(data.average).toBe('1.0')
    expect(data.segments.map(s=>[s.label,s.share])).toEqual([['2–3 项',50],['未限定',50]])
    expect(data.bars.map(b=>[b.label,...b.ids])).toEqual([['0 步','two'],['1 步'],['2 步','one']])
  })
  it('长手册合并展示，平均步数仍使用实际值',()=>{
    const data=distribution([row('long','a · b · c · d','核对\n'.repeat(60))])
    expect(data.average).toBe('60.0')
    expect(data.bars).toHaveLength(8)
    expect(data.bars[7].ids.has('long')).toBe(true)
    expect(data.segments[0].label).toBe('4 项及以上')
  })
  it('空目录不产生虚假数据',()=>{
    expect(distribution([])).toEqual({average:'0',segments:[],bars:[],peak:1})
  })
})
