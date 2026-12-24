import type { PlatformId } from '@/constants/platforms'
import type { Experience } from '@/stores/experience'
import type { RuleItem } from '@/types/contract'

export interface DomainMeta {
  id: string
  label: string
  color: string
  /** 非对称有机星系坐标（0..1000 × 0..420 画布，刻意打破机械对称） */
  x: number
  y: number
}

const IQUANT_DOMAINS: DomainMeta[] = [
  { id: 'bis', label: 'BIS 与 RDI', color: '#ff9f43', x: 425, y: 175 },
  { id: 'db', label: '数据库与连接', color: '#78beff', x: 775, y: 92 },
  { id: 'risk', label: '事中风控', color: '#4be3b5', x: 155, y: 278 },
  { id: 'clear', label: '清算与行情', color: '#f5b856', x: 865, y: 258 },
  { id: 'net', label: 'MQ 认证与网络', color: '#62d6f4', x: 188, y: 88 },
  { id: 'common', label: '通用框架异常', color: '#ff7b8e', x: 642, y: 312 },
]

const DIMPLE_DOMAINS: DomainMeta[] = [
  { id: 'position', label: '持仓与资金', color: '#ff9f43', x: 375, y: 170 },
  { id: 'trade', label: '报价与成交', color: '#78beff', x: 755, y: 110 },
  { id: 'settle', label: '清算与结算', color: '#4be3b5', x: 205, y: 288 },
  { id: 'alert', label: '报警与初始化', color: '#ff7b8e', x: 720, y: 292 },
]

/** 项目真实存在的故障串联链路（仅在两端规则均存在时连线） */
const KNOWN_LINKS: Array<[string, string, string]> = [
  // iQuant RDI 盘前链路
  ['iquant_log_ftp_login_failure', 'iquant_log_rdi_ftp_remote_missing', 'RDI 盘前链路'],
  ['iquant_log_rdi_ftp_remote_missing', 'iquant_log_rdi_download_failure_summary', 'RDI 盘前链路'],
  ['iquant_log_rdi_download_failure_summary', 'iquant_log_bis_rdi_file_missing', 'RDI 盘前链路'],
  ['iquant_log_bis_rdi_file_missing', 'iquant_log_bis_rdi_table_import_failed', 'RDI 盘前链路'],
  // iQuant BIS 缺参对
  ['iquant_log_bis_missing_request_parameter', 'iquant_log_bis_missing_request_parameter_unresolved', '同异常细化'],
  // iQuant MyBatis 多行族
  ['iquant_log_mybatis_select_one_multiple_rows', 'iquant_log_bis_trader_relation_multiple_rows', '同类多行异常'],
  ['iquant_log_mybatis_select_one_multiple_rows', 'iquant_log_front_quote_multiple_rows', '同类多行异常'],
  // iQuant 数据库连接族
  ['iquant_log_db_pool', 'iquant_log_pool_validation_failed', '连接池链路'],
  ['iquant_log_db_pool', 'iquant_log_pg_connection_io', '连接池链路'],
  // iQuant 认证上下文链路
  ['iquant_log_api_login_http_400', 'iquant_log_auth_role_cache_miss', '认证上下文链路'],
  ['iquant_log_auth_role_cache_miss', 'iquant_log_outbound_user_context_missing', '认证上下文链路'],
  ['iquant_log_outbound_user_context_missing', 'iquant_log_websocket_user_header_missing', '认证上下文链路'],
  // iQuant Socket 链路
  ['iquant_log_socket_heartbeat_inactive', 'iquant_log_socket_reconnect_refused', 'TCP 心跳链路'],
  // Dimple 业务链路
  ['settle_not_ready', 'settle_price_not_found', '盘后结算链路'],
  ['settle_price_not_found', 'margin_mismatch', '盘后对账链路'],
  ['position_not_enough', 'close_posi_not_enough', '平仓校验链路'],
  ['position_not_enough', 'position_limit', '持仓风控关联'],
  ['strategy_fund_short', 'exposure_not_enough', '资金敞口关联'],
  ['self_trade', 'self_trade_alert', '拦截与预警联动'],
  ['system_init_error', 'base_data_config_error', '盘前初始化关联'],
]

export function domainsForPlatform(platform: PlatformId): DomainMeta[] {
  return platform === 'iquant' ? IQUANT_DOMAINS : DIMPLE_DOMAINS
}

export function classifyRuleDomain(platform: PlatformId, rule: Pick<RuleItem, 'id' | 'title' | 'keywords'>): string {
  const id = rule.id.toLowerCase()
  const text = `${rule.id} ${rule.title} ${(rule.keywords ?? []).join(' ')}`.toLowerCase()
  if (platform === 'iquant') {
    if (id.startsWith('iquant_') && !id.startsWith('iquant_log_')) return 'risk'
    if (id.includes('bis') || id.includes('rdi') || id.includes('ftp')) return 'bis'
    if (id.includes('db_') || id.includes('sql') || id.includes('pg_') || id.includes('pool') || id.includes('mybatis') || id.includes('query_expected')) return 'db'
    if (id.includes('clear') || id.includes('front') || id.includes('swap')) return 'clear'
    if (id.includes('mq_') || id.includes('socket') || id.includes('websocket') || id.includes('auth') || id.includes('login') || id.includes('outbound') || id.includes('connect') || id.includes('timeout') || id.includes('downstream') || id.includes('tomcat')) return 'net'
    return 'common'
  }
  if (/(position|close_posi|exposure|fund_short|position_limit)/.test(id)) return 'position'
  if (/(settle|defer_fee|margin_mismatch)/.test(id)) return 'settle'
  if (/(price_limit|self_trade$|local_seq|market_closed|contract_state|violation|quote_para)/.test(id)) return 'trade'
  if (text.includes('报警') || text.includes('预警') || text.includes('初始化') || text.includes('基础数据')) return 'alert'
  return 'alert'
}

export interface RuleRelation {
  targetId: string
  targetTitle: string
  reason: string
}

export function buildKnowledgeRelations(
  platform: PlatformId,
  rules: RuleItem[],
  experiences: Experience[],
) {
  const domains = domainsForPlatform(platform)
  const byId = new Map(rules.map(r => [r.id, r]))
  const domainOf = new Map<string, string>()
  const domainRules = new Map<string, RuleItem[]>(domains.map(d => [d.id, []]))

  for (const rule of rules) {
    const dom = classifyRuleDomain(platform, rule)
    domainOf.set(rule.id, dom)
    domainRules.get(dom)?.push(rule)
  }

  const relations = new Map<string, RuleRelation[]>()
  const addLink = (a: string, b: string, reason: string) => {
    if (a === b || !byId.has(a) || !byId.has(b)) return
    const listA = relations.get(a) ?? []
    if (!listA.some(item => item.targetId === b)) {
      listA.push({ targetId: b, targetTitle: byId.get(b)!.title, reason })
      relations.set(a, listA)
    }
    const listB = relations.get(b) ?? []
    if (!listB.some(item => item.targetId === a)) {
      listB.push({ targetId: a, targetTitle: byId.get(a)!.title, reason })
      relations.set(b, listB)
    }
  }

  // 1. 共享错误码自动串联
  const byCode = new Map<string, string[]>()
  for (const rule of rules) {
    for (const code of rule.err_codes ?? []) {
      const key = String(code)
      const list = byCode.get(key) ?? []
      list.push(rule.id)
      byCode.set(key, list)
    }
  }
  for (const [code, ids] of byCode.entries()) {
    if (ids.length < 2 || ids.length > 8) continue
    for (let i = 0; i < ids.length; i++) {
      for (let j = i + 1; j < ids.length; j++) {
        addLink(ids[i], ids[j], `共享错误码 ${code}`)
      }
    }
  }

  // 2. 真实业务/技术故障链路串联
  for (const [a, b, reason] of KNOWN_LINKS) {
    addLink(a, b, reason)
  }

  // 3. 经验 ↔ 知识双向挂接
  const expByRule = new Map<string, Experience[]>()
  const expByDomain = new Map<string, Experience[]>(domains.map(d => [d.id, []]))

  for (const exp of experiences) {
    const haystack = `${exp.source} ${exp.scope} ${exp.title}`.toLowerCase()
    const matchedRule = rules.find(
      r =>
        exp.source === r.id ||
        haystack.includes(r.id.toLowerCase()) ||
        (r.title.length >= 4 && haystack.includes(r.title.toLowerCase())),
    )
    if (matchedRule) {
      const list = expByRule.get(matchedRule.id) ?? []
      list.push(exp)
      expByRule.set(matchedRule.id, list)
      const dom = domainOf.get(matchedRule.id)
      if (dom) expByDomain.get(dom)?.push(exp)
    } else {
      const inferred = classifyRuleDomain(platform, { id: exp.id, title: exp.title, keywords: [exp.scope, exp.source] })
      expByDomain.get(inferred)?.push(exp)
    }
  }

  return {
    domains,
    domainOf,
    domainRules,
    relations,
    expByRule,
    expByDomain,
  }
}

export function buildMemoryFlowData(
  platform: PlatformId,
  rules: RuleItem[],
  experiences: Experience[],
) {
  const domains = domainsForPlatform(platform)
  const domainLabel = new Map(domains.map(d => [d.id, d.label]))
  const domainColor = new Map(domains.map(d => [d.id, d.color]))
  const now = Date.now()

  const srcToDom = new Map<string, number>()
  const domToState = new Map<string, number>()
  const byDomain = new Map<string, number>()

  let activeCount = 0
  let trialCount = 0
  let linkedCount = 0

  for (const exp of experiences) {
    const isVerified = Boolean(exp.caseKey)
    const sourceNode = isVerified ? '报告核实' : '手动沉淀'
    const haystack = `${exp.source} ${exp.scope} ${exp.title}`.toLowerCase()
    const matchedRule = rules.find(
      r => exp.source === r.id || haystack.includes(r.id.toLowerCase()) || (r.title.length >= 4 && haystack.includes(r.title.toLowerCase())),
    )
    if (matchedRule) linkedCount += 1

    const domId = matchedRule
      ? classifyRuleDomain(platform, matchedRule)
      : classifyRuleDomain(platform, { id: exp.id, title: exp.title, keywords: [exp.scope, exp.source] })
    const domName = domainLabel.get(domId) ?? '其他经验'

    const inTrial = !exp.disabled && Boolean(exp.expiresAt && Date.parse(exp.expiresAt) > now)
    const stateNode = exp.disabled ? '已停用' : inTrial ? '试验期有效' : '长期使用'

    if (!exp.disabled) activeCount += 1
    if (inTrial) trialCount += 1

    byDomain.set(domId, (byDomain.get(domId) ?? 0) + 1)
    srcToDom.set(`${sourceNode}__${domName}`, (srcToDom.get(`${sourceNode}__${domName}`) ?? 0) + 1)
    domToState.set(`${domName}__${stateNode}`, (domToState.get(`${domName}__${stateNode}`) ?? 0) + 1)
  }

  const nodeColor: Record<string, string> = {
    报告核实: '#ff9f43',
    手动沉淀: '#78beff',
    试验期有效: '#ff9f43',
    长期使用: '#4be3b5',
    已停用: '#666666',
  }
  for (const d of domains) nodeColor[d.label] = d.color

  const nodeNames = new Set<string>()
  const links: Array<{ source: string; target: string; value: number }> = []

  for (const [key, value] of srcToDom.entries()) {
    const [source, target] = key.split('__')
    nodeNames.add(source)
    nodeNames.add(target)
    links.push({ source, target, value })
  }
  for (const [key, value] of domToState.entries()) {
    const [source, target] = key.split('__')
    nodeNames.add(source)
    nodeNames.add(target)
    links.push({ source, target, value })
  }

  const nodes = Array.from(nodeNames, name => ({
    name,
    itemStyle: { color: nodeColor[name] ?? '#78beff', borderWidth: 0 },
  }))

  const rose = Array.from(byDomain.entries(), ([domId, value]) => ({
    id: domId,
    name: domainLabel.get(domId) ?? '其他',
    value,
    color: domainColor.get(domId) ?? '#78beff',
  })).sort((a, b) => b.value - a.value)

  return {
    total: experiences.length,
    activeCount,
    trialCount,
    linkedCount,
    nodes,
    links,
    rose,
  }
}
