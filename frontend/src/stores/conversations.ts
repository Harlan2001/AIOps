import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { usePlatformStore } from './platform'
import { PLATFORM_OPTIONS, type PlatformId } from '@/constants/platforms'
import type { DiagnosisResult } from '@/types/contract'
import type { Turn } from '@/types/conversation'

import { account } from './account'
import { http } from '@/api/client'

interface Thread {
  version?: number
  archiveId?: number
  id: string
  originId?: number
  draft?: {
    text: string
    businessDate?: string
    policy?: 'auto' | 'rules' | 'deep'
    supplement?: boolean
    record?: { source:string; date:string; keyMode:'fields' | 'json'; keyText:string; fields:Record<string,string> }
  }
  turns: Turn[]
  active: number
}

function blank(): Thread {
  return { id: crypto.getRandomValues(new Uint32Array(4)).join('-'), turns: [], active: -1 }
}

function storageKey(platform: PlatformId) {
  return `aiops.threads.v1.${platform}`
}

function restore(platform: PlatformId): Thread[] {
  try {
    const rows = JSON.parse(sessionStorage.getItem(storageKey(platform)) ?? '[]')
    return Array.isArray(rows) ? rows.filter(row =>
      typeof row?.id === 'string' && Array.isArray(row.turns) && row.turns[row.active] &&
      row.turns.every((t: Turn) => typeof t?.input === 'string' && t.result && Array.isArray(t.replies)),
    ) : []
  } catch {
    return []
  }
}

export function threadTitle(thread: Thread) {
  const first = thread.turns[0]
  return first?.result.rule_res?.type?.title || first?.input.trim().split(/\r?\n/)[0].slice(0, 60) || '诊断会话'
}

export const useConversations = defineStore('conversations', () => {
  const platform = usePlatformStore()
  // 登录后使用按用户和环境隔离的历史，不合并旧版浏览器缓存。
  const spaces = ref(Object.fromEntries(PLATFORM_OPTIONS.map(({ id }) => {
    const list = restore(id)
    return [id, { list, current: blank(), temporary: false, drafts: new Map<string, Thread>() }]
  })))
  const space = computed(() => spaces.value[platform.platform])
  const current = computed(() => space.value.current)
  const list = computed(() => space.value.list)
  const temporary = computed(() => space.value.temporary)

  function search(query: string) {
    const term = query.trim().toLowerCase()
    if (!term) return list.value
    return list.value.filter(thread => thread.turns.some(turn => [
      turn.input, turn.result.rule_res?.type?.title, ...turn.replies.map(pair => pair.question),
    ].some(item => item?.toLowerCase().includes(term))))
  }

  // 空白会话不进最近列表。离开后若从历史详情打开了其他会话，返回时仍可找回原草稿。
  function open(id?: string) {
    const previous = current.value
    if (!previous.turns.length && previous.draft) space.value.drafts.set(previous.id, previous)
    space.value.current = list.value.find(thread => thread.id === id)
      ?? (id ? space.value.drafts.get(id) : undefined) ?? blank()
    if (id) space.value.drafts.delete(id)
  }

  function openRecord(id: number, text: string, businessDate?: string, snapshot?: DiagnosisResult) {
    const prior = snapshot && list.value.find(thread => thread.originId === id)
    open(prior?.id)
    const thread = current.value
    if (!snapshot) {
      thread.draft = { text, businessDate }
      return
    }
    if (!prior) {
      thread.originId = id
      thread.turns.push({ input: text, result: snapshot, revision: 1, replies: [] })
    }
    thread.active = 0
    save(thread)
  }

  // 同一份证据复用会话。复发时只引用本平台同指标的复核记录，不继承结论。
  function openInspection(text:string, stamp:string, metric:string, event:string, report:string, source:'mock'|'snapshot', token?:string, contextId?:string, workflow?:import('@/types/conversation').InspectionFlow) {
    const prior = list.value.find(item => item.turns[0]?.inspection?.event===event && item.turns[0].inspection?.contextId===contextId && item.turns[0].input===text)
    open(prior?.id)
    const thread = current.value
    if (prior && thread.turns[0].inspection) {
      Object.assign(thread.turns[0].inspection,{workflow,token})
    }
    if (!prior) {
      const last = list.value.map(item=>item.turns[0]).find(turn=>
        turn?.inspection?.metric===metric && turn.inspection.source===source && turn.inspection.outcome && turn.inspection.event!==event)
      const reference = last ? '\n历史复核（仅供参考） · '+last.result.ldate+' · '+last.inspection?.outcome : ''
      thread.turns.push({input:text, revision:1, replies:[], inspection:{event,metric,source,token,contextId,workflow},
        result:{text,errcode:0,ldate:stamp,loc:'',rule_res:null,kb_card:null,answer:null,
          source:'inspection',escalated:false,report:text+'\n'+report+reference}})
      const older = list.value.filter(item=>item.turns[0]?.inspection && item.turns.length===1).slice(49)
      for (const item of older) list.value.splice(list.value.indexOf(item),1)
    }
    thread.active = 0
    save(thread)
  }

  function save(thread: Thread) {
    if (current.value.id !== thread.id || !thread.turns.length) return
    const index = list.value.findIndex(item => item.id === thread.id)
    if (index !== 0) {
      if (index > 0) list.value.splice(index, 1)
      list.value.unshift(thread)
    }
    persist(thread)
  }

  function remove(id: string) {
    const index = list.value.findIndex(item => item.id === id)
    if (index < 0) return
    const [removed] = list.value.splice(index, 1)
    if (current.value.id === id) open()
    persist(removed, true)
  }

  function loadHistory() {
    for (const id of PLATFORM_OPTIONS.map(p=>p.id)) {
      const target = spaces.value[id]
      target.list = []
      target.current = blank()
      if (!account.platforms.includes(id)) continue
      void http.get<Thread[]>('/v1/workspace/threads', { params:{platform:id} }).then(({data})=>{
        target.list.push(...data.filter(t=>!target.list.some(item=>item.id===t.id)))
        if (platform.platform===id && !target.current.draft && !target.current.turns.length && history.state?.chatThread)
          open(history.state.chatThread)
      }).catch(()=>{target.temporary=true})
    }
  }
  let queue = Promise.resolve()
  function persist(thread:Thread, hide=false) {
    if (account.enabled) {
      const target = space.value
      const id = platform.platform
      const data = hide ? null : JSON.parse(JSON.stringify({...thread,draft:undefined}))
      queue=queue.then(async()=>{
        const saved=await http.post('/v1/workspace/threads',{key:thread.id,version:thread.version??0,data},{params:{platform:id}})
        thread.version=saved.data.version
        thread.archiveId=saved.data.archiveId
      }).catch(()=>{ target.temporary=true })
      return
    }
    try {
      sessionStorage.setItem(storageKey(platform.platform), JSON.stringify(list.value.map(thread => ({ ...thread, draft:undefined }))))
      space.value.temporary = false
    } catch {
      space.value.temporary = true
    }
  }

  return { current, list, temporary, loadHistory, search, open, openRecord, openInspection, save, remove }
})
