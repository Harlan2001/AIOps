import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useConversations, threadTitle } from './conversations'
import { usePlatformStore } from './platform'

beforeEach(() => {
  setActivePinia(createPinia())
  const data = new Map<string, string>()
  vi.stubGlobal('sessionStorage', { getItem: data.get.bind(data), setItem: data.set.bind(data) })
})
afterEach(() => vi.unstubAllGlobals())

function createThread(text: string) {
  const store = useConversations()
  store.open()
  const thread = store.current
  thread.turns.push({
    input: text, revision: 1,
    result: { text, errcode: 0, loc: '', ldate: '', rule_res: null, answer: null, kb_card: null, source: '', escalated: false },
    replies: [{ question: '如何恢复？', reply: '补充日志', part: 'recovery' }],
  })
  thread.active = 0
  store.save(thread)
  return thread
}

describe('诊断会话', () => {
  it('删除搜索结果保留当前会话，刷新后不会恢复已删除的记录', () => {
    const first = createThread('交易超时')
    const active = createThread('行情中断')
    const store = useConversations()
    store.remove(first.id)
    expect(store.current.id).toBe(active.id)
    expect(store.search('超时')).toHaveLength(0)
    setActivePinia(createPinia())
    expect(useConversations().list.map(threadTitle)).toEqual(['行情中断'])
  })

  it('删除当前会话后打开空白会话，延迟返回的结果不能恢复旧会话', () => {
    const row = createThread('旧会话')
    const store = useConversations()
    store.remove(row.id)
    store.save(row)
    expect(store.current.id).not.toBe(row.id)
    expect(store.current.turns).toHaveLength(0)
    expect(store.list).toHaveLength(0)
  })

  it('删除操作仅作用于当前平台', () => {
    const dimple = createThread('Dimple 报错')
    const platform = usePlatformStore()
    platform.setPlatform('iquant')
    const iquant = createThread('iQuant 报错')
    const store = useConversations()
    store.remove(dimple.id)
    expect(store.current.id).toBe(iquant.id)
    store.remove(iquant.id)
    platform.setPlatform('dimple')
    expect(store.list.map(threadTitle)).toEqual(['Dimple 报错'])
  })

  it('搜索报错及追问，恢复标签页会话并保持平台隔离', () => {
    const dimple = createThread('数据校验失败')
    usePlatformStore().setPlatform('iquant')
    const store = useConversations()
    store.save(dimple)
    expect(store.list).toHaveLength(0)
    const first = createThread('BIS error')
    createThread('RDI 日志')
    expect(store.search(' bis ')).toHaveLength(1)
    expect(store.search('恢复')).toHaveLength(2)
    store.open(first.id)
    store.save(store.current)
    expect(store.list.map(threadTitle)).toEqual(['BIS error', 'RDI 日志'])
    setActivePinia(createPinia())
    const restored = useConversations()
    expect(restored.list.map(threadTitle)).toEqual(['数据校验失败'])
    usePlatformStore().setPlatform('iquant')
    restored.open(first.id)
    expect(restored.current.turns[0].replies[0].reply).toBe('补充日志')
  })

  it('从历史详情进入另一个会话后，可以按原会话编号取回未发送的草稿', () => {
    const store = useConversations()
    const original = store.current
    original.draft = { text:'未发送内容', businessDate:'20261218', policy:'rules' }
    store.openRecord(8, '历史快照', '20261217')
    expect(store.current.draft?.text).toBe('历史快照')
    usePlatformStore().setPlatform('iquant')
    store.open(original.id)
    expect(store.current.draft).toBeUndefined()
    usePlatformStore().setPlatform('dimple')
    store.open(original.id)
    expect(store.current.draft).toEqual(original.draft)
    expect(store.list).toHaveLength(0)
  })

  it('保存其他会话时不将未发送的草稿写入浏览器存储', () => {
    const first = createThread('已有报告')
    first.draft = { text:'未发送的草稿' }
    createThread('另一个报告')
    setActivePinia(createPinia())
    const store = useConversations()
    store.open(first.id)
    expect(store.current.draft).toBeUndefined()
    expect(store.current.turns[0].input).toBe('已有报告')
  })

  it('存储异常时仍可新建、查找和重开会话', () => {
    vi.stubGlobal('sessionStorage', { getItem: () => '{', setItem: () => { throw new Error('quota') } })
    const row = createThread('测试告警')
    const store = useConversations()
    store.open()
    expect(store.temporary).toBe(true)
    expect(store.current.turns).toHaveLength(0)
    store.open(row.id)
    expect(threadTitle(store.current)).toBe('测试告警')
  })
})

it('重复查看复用会话，复发只引用同指标历史，单独巡检会话最多保留 50 条',()=>{
  const store = useConversations()
  store.openInspection('模拟交易量','10:00','volume','first','超限','mock')
  const first = store.current
  first.turns[0].inspection!.outcome='模拟复核一致'
  store.openInspection('模拟交易量','10:00','volume','first','超限','mock')
  expect(store.current.id).toBe(first.id)
  store.openInspection('模拟交易量','11:00','volume','second','超限','mock')
  expect(store.current.turns[0].result.report).toContain('模拟复核一致')
  store.openInspection('业务交易量','11:00','volume','third','超限','snapshot')
  expect(store.current.turns[0].result.report).not.toContain('模拟复核一致')
  for(let i=0;i<51;i++) store.openInspection('模拟清算','15:00','clearing',String(i),'超时','mock')
  expect(store.current.turns[0].result.report).not.toContain('模拟复核一致')
  expect(store.list.length).toBe(50)
})
