import { describe, expect, it } from 'vitest'
import { buildKnowledgeRelations, buildMemoryFlowData, classifyRuleDomain } from './knowledgeGraph'
import type { Experience } from '@/stores/experience'
import type { RuleItem } from '@/types/contract'

const sampleIquantRules: RuleItem[] = [
  { id: 'iquant_quote_market_deviation', title: '在市报价市场偏离', runbook: 'rb_1', keywords: ['在市报价'], err_codes: [] },
  { id: 'iquant_log_bis_rdi_file_missing', title: 'bis RDI 导入文件不存在', runbook: 'rb_2', keywords: ['bis'], err_codes: [] },
  { id: 'iquant_log_bis_rdi_table_import_failed', title: 'BIS RDI 目标表导入失败', runbook: 'rb_3', keywords: ['bis'], err_codes: [] },
  { id: 'iquant_log_db_pool', title: '数据库连接池失败', runbook: 'rb_4', keywords: ['pool'], err_codes: [] },
]

const sampleDimpleRules: RuleItem[] = [
  { id: 'settle_price_not_found', title: '结算价不存在', runbook: 'rb_a', keywords: ['结算价'], err_codes: [101022001] },
  { id: 'defer_fee_not_found', title: '递延费率不存在', runbook: 'rb_b', keywords: ['递延费率'], err_codes: [101022001] },
]

describe('知识图谱与记忆流向构建', () => {
  it('按平台精准划分规则业务域并建立链路与共享错误码关联', () => {
    expect(classifyRuleDomain('iquant', sampleIquantRules[0])).toBe('risk')
    expect(classifyRuleDomain('iquant', sampleIquantRules[1])).toBe('bis')
    expect(classifyRuleDomain('iquant', sampleIquantRules[3])).toBe('db')

    const iquantRel = buildKnowledgeRelations('iquant', sampleIquantRules, [])
    expect(iquantRel.relations.get('iquant_log_bis_rdi_file_missing')?.[0]?.targetId).toBe(
      'iquant_log_bis_rdi_table_import_failed',
    )

    const dimpleRel = buildKnowledgeRelations('dimple', sampleDimpleRules, [])
    expect(dimpleRel.relations.get('settle_price_not_found')?.[0]?.reason).toContain('101022001')
  })

  it('根据真实经验生成桑基流向和业务域覆盖统计', () => {
    const exp: Experience[] = [
      {
        id: 'e1',
        title: 'BIS 文件缺失核对',
        scope: 'bis',
        method: '核对路径',
        limit: '无',
        source: 'iquant_log_bis_rdi_file_missing',
        reason: '新增',
        caseKey: 'case-1',
        expiresAt: new Date(Date.now() + 86400000).toISOString(),
        revision: 1,
        disabled: false,
      },
      {
        id: 'e2',
        title: '历史手动经验',
        scope: 'pool',
        method: '查连接数',
        limit: '无',
        source: 'manual',
        reason: '手动',
        revision: 1,
        disabled: true,
      },
    ]
    const flow = buildMemoryFlowData('iquant', sampleIquantRules, exp)
    expect(flow.total).toBe(2)
    expect(flow.activeCount).toBe(1)
    expect(flow.trialCount).toBe(1)
    expect(flow.linkedCount).toBe(1)
    expect(flow.links.length).toBeGreaterThanOrEqual(4)
    expect(flow.rose.length).toBeGreaterThanOrEqual(1)
  })
})
