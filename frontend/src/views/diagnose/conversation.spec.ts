import { describe, expect, it } from 'vitest'
import type { DiagnosisResult, InvestigationWorkflowResult } from '@/types/contract'
import { followUp, supplement } from './conversation'

const line = (trace:string,level:string) =>
  `[2026-12-02 16:51:56.000 +0800] [DEV] [risk] [30] [t] [a] [${trace}] [] [/query] [${level}] message`
const original=line('same','ERROR')

describe('单条诊断会话',()=>{
  it('只合并同一环境与链路的补充日志',()=>{
    const info=line('same',' INFO')
    expect(supplement(original,info)).toBe(original+'\n'+info)
    for (const bad of [original,info.replace('DEV','OTHER'),line('other',' INFO'),'无时间信息']) {
      expect(()=>supplement(original,bad)).toThrow()
    }
  })
  it('按当前报告的订单和组合去重，不复用其他报告的结果',()=>{
    const result={rule_res:null} as DiagnosisResult
    const flow={kind:'bis',evidence:{candidates:[
      {result_id:'r1',order_id:'o1',portfolio:'A'},{result_id:'r2',order_id:'o1',portfolio:'B'},
    ]}} as InvestigationWorkflowResult
    expect(followUp('关联订单',result,flow).reply).toContain('1 个关联订单')
    expect(followUp('关联订单',result,flow).reply).toContain('2 个组合名称')
    expect(followUp('关联订单',result).reply).not.toContain('o1')
  })
})
