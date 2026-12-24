import type { PlatformId } from '@/constants/platforms'

export interface ExperienceTemplate {
  id: string
  name: string
  icon: string
  color: string
  summary: string
  domainHint: string
  ttlDays: number | null
  title: string
  scope: string
  steps: string[]
  limit: string
  reason: string
  /** 若平台存在对应规则 ID，则优先自动带入为依据来源（否则留空由用户填写） */
  preferredRuleId?: string
}

const IQUANT_TEMPLATES: ExperienceTemplate[] = [
  {
    id: 'api-param',
    name: '接口缺参 / 报文异常',
    icon: '{ }',
    color: '#ff9f43',
    summary: '网关入参透传、字段空值与上下游报文比对',
    domainHint: '可自动关联 BIS 与 RDI 规则',
    ttlDays: null,
    title: '【场景】BIS / 网关接口缺参排查经验',
    scope: 'bis-gateway · MissingServletRequestParameterException · 入参为空',
    steps: [
      '核查上游网关请求报文与 Header，确认缺失字段是否空传或被过滤',
      '比对 BIS 主数据缓存与数据库映射记录，确认对象标识有效',
      '确认同时间窗口内是否存在网关版本发布或路由规则变更',
    ],
    limit: '仅凭单条缺参日志不能直接归因于上游发包错误，须复核网关转发日志与缓存刷新时间。',
    reason: '按接口缺参场景模板沉淀排查顺序',
    preferredRuleId: 'iquant_log_bis_missing_request_parameter',
  },
  {
    id: 'db-pool',
    name: '连接池 / 数据库超时',
    icon: 'DB',
    color: '#78beff',
    summary: '活跃连接打满、慢 SQL 锁表与探针恢复核对',
    domainHint: '可自动关联 数据库与连接 规则',
    ttlDays: null,
    title: '【场景】数据库连接池耗尽或查询超时核查',
    scope: '数据库连接池 · TimeoutException · 慢 SQL',
    steps: [
      '核对当前活跃连接数、等待队列长度与最大连接池阈值',
      '排查同时间段内的慢 SQL、长事务或表锁阻塞记录',
      '确认探针与业务查询恢复后，连续观察 5 分钟无连接超时复发',
    ],
    limit: '连接获取超时可能由下游网络抖动或突发批量任务引起，须结合数据库会话监控综合判定。',
    reason: '按数据库连接池超时场景模板沉淀',
    preferredRuleId: 'iquant_log_db_pool',
  },
  {
    id: 'preopen-init',
    name: '盘前初始化 / 通道异常',
    icon: '☀',
    color: '#4be3b5',
    summary: '交易日同步、RDI 导入与核心会话心跳排查',
    domainHint: '可自动关联 盘前巡检与 MQ 规则',
    ttlDays: null,
    title: '【场景】盘前初始化未完成或通道心跳降级核对',
    scope: '盘前初始化 · 交易通道心跳 · RDI 导入',
    steps: [
      '对照源数据交易日，核对前置导入任务的完成时间与输出日志',
      '区分必需通道与可选通道心跳状态，确认是否影响核心交易开盘',
      '留存复测后的盘前快照时间作为放行或交接依据',
    ],
    limit: '网络可达不能直接证明交易会话已建立，最终放行须以最新有效心跳与快照为准。',
    reason: '按盘前初始化与通道场景模板沉淀',
    preferredRuleId: 'iquant_log_bis_rdi_file_missing',
  },
  {
    id: 'risk-quote',
    name: '事中风控 / 报价偏离',
    icon: '⚡',
    color: '#ff7b8e',
    summary: '中债估值偏离、风控规则阈值与委托拦截复核',
    domainHint: '可自动关联 事中风控 规则',
    ttlDays: null,
    title: '【场景】事中报价偏离或风控拦截复核经验',
    scope: '事中风控 · 估值偏离 · 委托拦截',
    steps: [
      '核对触发风控的证券品种、报价方向与当日中债/行情基准值',
      '比对当前生效的风控阈值配置及是否存在临时参数调整',
      '确认是否为行情源跳点或策略报价异常，并同步业务侧复核结论',
    ],
    limit: '风控拦截记录不能替代全平台成交核对，解除前须由业务与风控共同确认。',
    reason: '按事中风控场景模板沉淀',
  },
  {
    id: 'temp-workaround',
    name: '临时规避与回滚记录',
    icon: '⏱',
    color: '#f5b856',
    summary: '带试验期限的应急处置，到期自动停止引用',
    domainHint: '到期后自动停止诊断引用',
    ttlDays: 30,
    title: '【临时规避】异常应急处置与回滚复核记录',
    scope: '临时规避 · 应急处置 · 试验期复核',
    steps: [
      '记录触发条件、受影响微服务范围及已核实的临时规避操作',
      '明确永久修复排期与本条经验的试验到期时间',
      '复核规避执行后的核心业务指标是否恢复至 7 日基线范围',
    ],
    limit: '本条目仅作为短期应急参考，永久修复上线或到期后应及时停用并归档。',
    reason: '登记带试验期限的临时规避操作',
  },
]

const DIMPLE_TEMPLATES: ExperienceTemplate[] = [
  {
    id: 'api-param',
    name: '持仓 / 资金校验异常',
    icon: '{ }',
    color: '#ff9f43',
    summary: '可用持仓不足、平仓校验与资金敞口核对',
    domainHint: '可自动关联 持仓与资金 规则',
    ttlDays: null,
    title: '【场景】持仓不足或资金敞口预警核查经验',
    scope: '持仓校验 · 可用资金 · 敞口预警',
    steps: [
      '核对策略账户当前可用持仓、冻结数量与在途委托状态',
      '比对当日资金敞口报警时间线与同品种合约仓位上限',
      '确认是否因撤单回报延迟导致瞬时冻结未释放',
    ],
    limit: '单条报警不能直接判定账户穿仓或资金缺口，须结合业务库最新持仓快照复核。',
    reason: '按持仓与资金场景模板沉淀',
    preferredRuleId: 'position_not_enough',
  },
  {
    id: 'db-pool',
    name: '报价 / 成交异常核查',
    icon: '⚡',
    color: '#78beff',
    summary: '涨跌停价格校验、自成交拦截与合约状态排查',
    domainHint: '可自动关联 报价与成交 规则',
    ttlDays: null,
    title: '【场景】委托价格超限或自成交拦截核查',
    scope: '报价校验 · 自成交拦截 · 合约状态',
    steps: [
      '核对委托价格与交易所最新涨跌停板、最小变动价位配置',
      '检查同账户双向挂单时间窗，确认是否触发自成交保护',
      '核对目标合约交易时段状态，排除非交易时段误报',
    ],
    limit: '委托拦截明细不代表全市场行情异常，须核对交易所原始回执。',
    reason: '按报价与成交场景模板沉淀',
    preferredRuleId: 'self_trade',
  },
  {
    id: 'preopen-init',
    name: '盘前初始化 / 看板缺项',
    icon: '☀',
    color: '#4be3b5',
    summary: '交易日切换、基础数据配置与看板发布排查',
    domainHint: '可自动关联 报警与初始化 规则',
    ttlDays: null,
    title: '【场景】盘前基础数据初始化或看板延迟核对',
    scope: '交易日初始化 · 基础数据 · 看板发布',
    steps: [
      '核对交易日表是否已切换至当日有效交易日',
      '检查基础数据同步任务完成状态与当日报警表增量',
      '对照看板应发清单核实缺失项的生成与发布时间',
    ],
    limit: '交易日表已更新不能单独证明全部盘前任务与看板发布完成。',
    reason: '按盘前初始化场景模板沉淀',
    preferredRuleId: 'system_init_error',
  },
  {
    id: 'risk-quote',
    name: '盘后清算 / 对账差异',
    icon: 'DB',
    color: '#ff7b8e',
    summary: '结算价缺失、保证金核对与盘后清算耗时排查',
    domainHint: '可自动关联 清算与结算 规则',
    ttlDays: null,
    title: '【场景】盘后结算未就绪或保证金对账差异核查',
    scope: '盘后结算 · 结算价缺失 · 对账差异',
    steps: [
      '核对当日清算批次起止标志，确认结算文件是否完整到达',
      '比对缺失结算价的合约列表与上游行情收盘同步记录',
      '逐项核查成交笔数、手数及保证金计算差异来源',
    ],
    limit: '结算前检查通过不能代替盘后清算完成，对账结论以最终回执匹配为准。',
    reason: '按盘后清算场景模板沉淀',
    preferredRuleId: 'settle_not_ready',
  },
  {
    id: 'temp-workaround',
    name: '临时规避与回滚记录',
    icon: '⏱',
    color: '#f5b856',
    summary: '带试验期限的应急处置，到期自动停止引用',
    domainHint: '到期后自动停止诊断引用',
    ttlDays: 30,
    title: '【临时规避】异常应急处置与回滚复核记录',
    scope: '临时规避 · 应急处置 · 试验期复核',
    steps: [
      '记录触发条件、受影响模块范围及已核实的临时规避动作',
      '明确永久修复排期与本条经验的试验到期时间',
      '复核规避后核心业务巡检指标是否恢复基线',
    ],
    limit: '本条目仅作为短期应急参考，永久修复上线或到期后应及时停用并归档。',
    reason: '登记带试验期限的临时规避操作',
  },
]

export function templatesForPlatform(platform: PlatformId): ExperienceTemplate[] {
  return platform === 'iquant' ? IQUANT_TEMPLATES : DIMPLE_TEMPLATES
}

/** 计算距今 N 天后的 ISO 过期时间；传入 null 表示长期有效（不设置 expiresAt） */
export function ttlPresetIso(days: number | null, now = Date.now()): string | undefined {
  if (days == null) return undefined
  return new Date(now + days * 86_400_000).toISOString().slice(0, 19) + 'Z'
}

export function detectTtlPreset(expiresAt?: string, now = Date.now()): 'forever' | '7' | '30' | '90' | 'custom' {
  if (!expiresAt) return 'forever'
  const ts = Date.parse(expiresAt)
  if (Number.isNaN(ts)) return 'custom'
  const days = Math.round((ts - now) / 86_400_000)
  if (days >= 5 && days <= 9) return '7'
  if (days >= 25 && days <= 35) return '30'
  if (days >= 80 && days <= 100) return '90'
  return 'custom'
}

const SENSITIVE_PATTERNS: Array<{ label: string; regex: RegExp }> = [
  { label: '疑似密码或口令赋值', regex: /(password|passwd|pwd|密码)\s*[:=：]\s*\S+/i },
  { label: '疑似密钥或令牌值', regex: /(api[_-]?key|secret|token|bearer)\s*[:=：]\s*[a-z0-9._-]{8,}/i },
  { label: '疑似手机号或长串账号', regex: /(?<!\d)1[3-9]\d{9}(?!\d)/ },
]

/** 本地轻量脱敏扫描：仅做填写提醒，不阻断正常业务词汇 */
export function detectSensitiveHints(fields: string[]): string[] {
  const joined = fields.join('\n')
  return SENSITIVE_PATTERNS.filter(p => p.regex.test(joined)).map(p => p.label)
}
