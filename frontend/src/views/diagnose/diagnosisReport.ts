import type { CallAnalysis, DatabaseSnapshot, DiagnosisResult, InvestigationWorkflowResult, WorkflowStep } from '@/types/contract'

export function callTimeline(chain?: CallAnalysis, flow?: InvestigationWorkflowResult) {
  return (flow?.kind === 'bis' ? flow.evidence.timeline : undefined) ?? chain?.timeline ?? []
}

export function isCallFailure(event: NonNullable<CallAnalysis['timeline']>[number]) {
  return /拒绝|失败|异常/.test(event.phase)
}

export function callRoute(analysis: CallAnalysis, timeline: NonNullable<CallAnalysis['timeline']>) {
  return analysis.calls.map((call, index, calls) => {
    const failure = timeline.some(event => event.service === call.service
      && event.time === call.time && isCallFailure(event))
    const previous = calls[index - 1]
    const outbound = failure && previous && timeline.some(event =>
      event.service === previous.service && event.request === call.request && event.phase === '风控发送 BIS 子调用')
    return {
      ...call,
      failure,
      unverified: Boolean(previous && failure && !outbound),
      linkLabel: failure ? (outbound ? '出站已关联' : '出站待核实') : '同一 Trace',
    }
  })
}

export function fmtWorkflowTime(value: string) {
  const date = new Date(value)
  return Number.isNaN(date.valueOf()) ? value : date.toLocaleString('zh-CN')
}

export function queryRunStatus(snapshot?: Partial<Pick<DatabaseSnapshot, 'status' | 'matched' | 'rows'>>) {
  switch (snapshot?.status) {
    case 'ready': return '本报告尚未查询'
    case 'ok': return (snapshot.matched ?? snapshot.rows?.length) === 0 ? '本报告已查询 · 查无记录' : '本报告已查询'
    case 'not_configured': return '数据源待配置'
    case 'not_run': return '本报告未执行查询'
    case 'denied': return '无权读取'
    case 'error': return '查询失败'
  }
}

export function workflowStepStatus(step: WorkflowStep) {
  return queryRunStatus(step.snapshot)
    ?? { completed: '已取得结果', ready: '可执行', blocked: '未满足条件', failed: '执行失败' }[step.state]
}

function stepLines(step: WorkflowStep, index: number) {
  const { snapshot, inputs, source, fields, logs, candidates, attempts } = step
  return [
    `${index + 1}. ${step.title} · ${workflowStepStatus(step)}`,
    step.purpose && `排查目的：${step.purpose}`,
    step.detail,
    step.interpretation && `结果判断：${step.interpretation}`,
    source && `来源：${source}`,
    ...(inputs ?? []).map(input => `${input.label}：${input.value}`),
    ...(logs ?? []).map(log => [log.time, log.label, log.detail, log.source].filter(Boolean).join(' · ')),
    ...(candidates ?? []).map(row => [row.result_id, row.order_id, row.trade_id, row.portfolio].filter(Boolean).join(' · ')),
    ...(fields ?? []).map(field => `${field.label} · ${field.value || field.state} · ${field.source}`),
    snapshot?.target && [snapshot.target.environment, snapshot.target.database, snapshot.target.table].filter(Boolean).join(' / '),
    snapshot?.query?.sql,
    snapshot?.query?.template && `执行模板：\n${snapshot.query.template}`,
    ...(snapshot?.query?.parameters ?? []).map(param => `:${param.name} = ${param.value}`),
    snapshot?.checked_at && `当前快照 · ${snapshot.truncated ? '至少 ' : ''}${snapshot.matched} 条匹配 · ${fmtWorkflowTime(snapshot.checked_at)}`,
    ...(snapshot?.rows ?? []).map(row => (snapshot?.cols ?? []).map((column, i) => `${column}=${row[i] ?? 'NULL'}`).join(' | ')),
    ...(attempts ?? []).map(attempt => `第 ${attempt.number} 次 · ${fmtWorkflowTime(attempt.at)} · ${attempt.detail}`),
  ].filter(Boolean)
}

/** 纯文本诊断报告 — 复制用，格式对齐页面展示顺序 */
export function diagnosisReport(result: DiagnosisResult, flow?: InvestigationWorkflowResult): string {
  const rule = result.rule_res
  const finding = rule?.finding
  const chain = rule?.call_analysis
  const timeline = callTimeline(chain, flow)
  const route = chain ? callRoute(chain, timeline) : []
  const analysis = flow?.analysis ?? rule?.analysis
  const conclusion = analysis?.conclusion || result.answer?.root || rule?.verdict || '根因待核实'
  const actions = result.answer?.actions ?? []
  const recovery = [...new Set([...(finding?.recovery ?? []), ...(flow?.kind === 'core' ? flow.evidence.recovery : [])])]
  let section = 0
  const heading = (title: string) => `\n${++section}. ${title}`

  const evidence = (rule?.evidence ?? []).flatMap(item => [
    [item.title || item.id, item.r?.query && queryRunStatus(item.r)].filter(Boolean).join(' · '),
    item.r?.message || item.r?.error || '',
    ...(item.r?.rows ?? []).map(row => (item.r?.cols ?? []).map((c, i) => `${c}=${(row as unknown[])[i] ?? 'NULL'}`).join(', ')),
  ]).filter(Boolean)

  return [
    '单条故障诊断报告',
    heading('原始数据'),
    result.ldate && `业务日期：${result.ldate}`,
    result.text || '暂无原始报错文本。',
    ...(chain?.calls?.length ? [
      heading('调用链'),
      chain.trace && `Trace：${chain.trace}`,
      chain.account && `账号：${chain.account}`,
      `同 Trace 服务：${route.map((call, index) => index ? ` → [${call.linkLabel}] ${call.service}` : call.service).join('')}`,
      chain.impact,
      ...chain.calls.map(call => [call.service, call.request, call.detail, call.source].filter(Boolean).join(' · ')),
      ...(timeline.length ? ['日志时间线', ...timeline.map(event =>
        [event.time, event.phase, event.request, event.detail, event.source].filter(Boolean).join(' · '))] : []),
    ] : []),
    ...(analysis ? [heading('业务路径与字段来源'), analysis.path.join(' → '),
      ...analysis.fields.map(x => [x.name, x.meaning, x.value].filter(Boolean).join(' · ')),
      ...analysis.sources.map(x => '源码参考（需核对版本） ' + x)] : []),
    heading('平台执行与取证'),
    ...(flow ? [
      `${flow.title} · 运行编号 ${flow.run_id} · 版本 ${flow.version} · 第 ${flow.revision} 次更新`,
      ...flow.steps.flatMap(stepLines),
    ] : evidence.length ? evidence : ['暂无平台取证步骤。']),
    heading('范围与定位结论'),
    `类型：${rule?.type?.title || '待分类'}`,
    finding?.fields?.map((f: { label: string; value: string }) => `${f.label}：${f.value}`).join('\n'),
    conclusion,
    flow?.evidence.scope?.summary,
    flow?.kind === 'bis' && flow.evidence.snapshot_diagnosis?.summary,
    ...(flow?.kind === 'bis' && flow.evidence.snapshot_diagnosis?.first_candidate ? [
      `首查候选：${flow.evidence.snapshot_diagnosis.first_candidate.result_id}`,
      flow.evidence.snapshot_diagnosis.condition,
    ] : []),
    result.source && `来源：${result.source}`,
    ...(finding?.source_refs?.length ? [
      '\n源码参考（部署版本需现场核对）',
      ...finding.source_refs,
    ] : []),
    ...(analysis ? [heading('业务影响与后续核实'),
      analysis.localized ? '已定位异常环节' : '根因待核实',
      analysis.metrics.map(m => m.label + ' ' + m.value).join(' · '),
      ...[...analysis.impact, ...analysis.checks].map(x => x.state + ' · ' + x.text),
      ...analysis.pending, analysis.team, analysis.next_action,
      ...analysis.recovery.map(x => '复测 · ' + x)] : []),
    ...(actions.length || recovery.length || (!flow && finding?.pending?.length) ? [
      heading('处置与恢复'),
      ...actions,
      ...(!flow && finding?.pending?.length ? ['待核实', ...finding.pending] : []),
      ...(recovery.length ? ['恢复验证', ...recovery] : []),
    ] : []),
  ].filter(Boolean).join('\n')
}
