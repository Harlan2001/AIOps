import { describe, expect, it } from 'vitest'
import type { CallAnalysis, InvestigationWorkflowResult, DiagnosisResult } from '@/types/contract'
import { diagnosisReport } from './diagnosisReport'

const diagnosis: DiagnosisResult = {
  text: '示例日志', errcode: 0, ldate: '', loc: '', source: '规则诊断', escalated: false, kb_card: null,
  rule_res: {
    type: { title: '缺少曲线' },
    finding: { status: 'observed', fields: [], pending: ['核对历史计算记录'], recovery: ['验证指标已生成'] },
  },
  answer: { root: '计算返回缺少曲线', actions: ['核对曲线构建任务'], secondary: [] },
}

const flow: InvestigationWorkflowResult = {
  key: 'clear-curve', kind: 'core', title: '曲线缺失', rule_id: 'clear-curve',
  run_id: 'run-1', version: '1', revision: 1, inspected_at: '', can_query: true, steps: [],
  evidence: {
    title: '曲线缺失', detail: '已取得日志', status: 'observed', service: 'fiims-clear',
    team: '清算运维', action: '核对业务日', facts: [], evidence: [], pending: [], recovery: [], handoff: '',
  },
}

describe('单条诊断报告', () => {
  it('puts the source log before the route and keeps uncertain links visible in the copied report', () => {
    const risk = { service: 'fiims-risk', request: 'POST /risk', time: '16:51:56.100', source: 'risk.log:53', detail: '列表查询' }
    const bis = { service: 'bis', request: 'GET /query', time: '16:51:56.148', source: 'bis.log:4926', detail: '缺少 instId' }
    const timeline = [{ ...bis, phase: 'BIS 拒绝机构查询' }]
    const chain: CallAnalysis = { trace: 'trace-1', account: null, calls: [risk, bis], timeline, findings: [], actions: [] }
    const result = { ...diagnosis, rule_res: { ...diagnosis.rule_res, call_analysis: chain } }
    const report = diagnosisReport(result)

    expect(report).toMatch(/1\. 原始数据\n示例日志\n\n2\. 调用链[\s\S]*3\. 平台执行与取证/)
    expect(report).toContain('fiims-risk → [出站待核实] bis')
    expect(report).toContain('16:51:56.148 · BIS 拒绝机构查询 · GET /query · 缺少 instId · bis.log:4926')
    const outbound = { ...risk, request: bis.request, phase: '风控发送 BIS 子调用' }
    const verified = { ...result, rule_res: { ...result.rule_res, call_analysis: { ...chain, timeline: [outbound, ...timeline] } } }
    expect(diagnosisReport(verified)).toContain('fiims-risk → [出站已关联] bis')
  })

  it('keeps the historical question open when current snapshot rows are added', () => {
    const report = diagnosisReport(diagnosis, {
      ...flow,
      steps: [{ id: 'business_snapshot', title: '查询债券日度指标', state: 'completed', detail: '核对历史计算记录',
        source: 'clear.log:2', snapshot: {
        status: 'ok', title: '查询债券日度指标', checked_at: '2026-12-09T08:00:00Z', matched: 1,
        target: { environment: 'DEV', database: 'postgres', table: 'clear.bond_daily_indicator' },
        cols: ['bond_code'], rows: [['BOND123']],
        query: { sql: 'SELECT bond_code FROM clear.bond_daily_indicator WHERE bond_code = :bond',
          missing: [], parameters: [{ name: 'bond', value: 'BOND123' }] },
      } }],
    })

    expect(report).toContain('当前快照 · 1 条匹配')
    expect(report).toContain('DEV / postgres / clear.bond_daily_indicator')
    expect(report).toContain(':bond = BOND123')
    expect(report).toContain('bond_code=BOND123')
    expect(report).toContain('clear.log:2')
    expect(report).toContain('核对历史计算记录')
    expect(report).toContain('验证指标已生成')
  })

  it('separates permission errors from a successful query with no rows', () => {
    const denied = diagnosisReport(diagnosis, {
      ...flow, steps: [{
        id: 'business_snapshot', title: '查询指标', state: 'failed', detail: '数据库账号无权读取目标表或字段。',
        snapshot: { status: 'denied' },
      }],
    })
    const empty = diagnosisReport(diagnosis, {
      ...flow, steps: [{
        id: 'business_snapshot', title: '查询指标', state: 'completed', detail: '查询完成。',
        snapshot: { status: 'ok', matched: 0, rows: [] },
      }],
    })

    expect(denied).toContain('无权读取')
    expect(denied).not.toContain('查无记录')
    expect(empty).toContain('查无记录')
  })

  it('scopes planned and completed queries to the current report', () => {
    const step: InvestigationWorkflowResult['steps'][number] = {
      id: 'business_snapshot', title: '查询指标', state: 'ready', detail: '按标识查询',
      snapshot: { status: 'ready', query: { sql: 'SELECT bond_code FROM clear.bond_daily_indicator', missing: [] } },
    }
    const reportWith = (changes: Partial<InvestigationWorkflowResult['steps'][number]>) =>
      diagnosisReport(diagnosis, { ...flow, steps: [{ ...step, ...changes }] })

    expect(reportWith({})).toContain('查询指标 · 本报告尚未查询')
    expect(reportWith({ state: 'blocked', snapshot: { status: 'not_configured' } })).toContain('查询指标 · 数据源待配置')
    expect(reportWith({ state: 'failed', snapshot: { status: 'error' } })).toContain('查询指标 · 查询失败')
    expect(reportWith({ state: 'completed', snapshot: { status: 'ok', matched: 1 } })).toContain('查询指标 · 本报告已查询')
  })
})
