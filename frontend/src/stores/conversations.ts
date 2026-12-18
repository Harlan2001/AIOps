import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { usePlatformStore } from './platform'
import { PLATFORM_OPTIONS, type PlatformId } from '@/constants/platforms'
import type { DiagnosisResult, InvestigationWorkflowResult } from '@/types/contract'
import type { ReportPart } from '@/views/diagnose/conversation'

export interface Turn {
  input: string
  result: DiagnosisResult
  flow?: InvestigationWorkflowResult
  revision: number
  replies: { question: string; reply: string; part: ReportPart }[]
}

interface Thread {
  id: string
  originId?: number
  draft?: { text: string; businessDate?: string }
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
  // 只保存到当前标签页，不向其他平台或浏览器长期存储写入日志。
  const spaces = ref(Object.fromEntries(PLATFORM_OPTIONS.map(({ id }) => {
    const list = restore(id)
    return [id, { list, current: blank(), temporary: false }]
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

  function open(id?: string) {
    space.value.current = list.value.find(thread => thread.id === id) ?? blank()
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

  function save(thread: Thread) {
    if (current.value.id !== thread.id || !thread.turns.length) return
    const index = list.value.findIndex(item => item.id === thread.id)
    if (index !== 0) {
      if (index > 0) list.value.splice(index, 1)
      list.value.unshift(thread)
    }
    persist()
  }

  function remove(id: string) {
    const index = list.value.findIndex(item => item.id === id)
    if (index < 0) return
    list.value.splice(index, 1)
    if (current.value.id === id) open()
    persist()
  }

  function persist() {
    try {
      sessionStorage.setItem(storageKey(platform.platform), JSON.stringify(list.value))
      space.value.temporary = false
    } catch {
      space.value.temporary = true
    }
  }

  return { current, list, temporary, search, open, openRecord, save, remove }
})
