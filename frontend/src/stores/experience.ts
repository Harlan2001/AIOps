import { defineStore } from 'pinia'
import type { PlatformId } from '@/constants/platforms'

export interface Experience {
  id: string
  title: string
  scope: string
  method: string
  limit: string
  source: string
  reason: string
  caseKey?: string
  expiresAt?: string
  revision: number
  disabled: boolean
}

// 仅在证据模式和规则版本相同的模拟会话中使用，停用与过期立即阻止后续引用。
export function findCase(rows:Experience[], key:string, now:number) {
  return rows.find(row=>row.caseKey===key && !row.disabled && row.expiresAt &&
    Date.parse(row.expiresAt)>now && row.source.trim() && row.method.trim())
}

type Tab = 'knowledge'|'experience'
type Archived = {tab:Tab; row:Experience; archivedAt:string}
type Library = Record<Tab,Experience[]> & { history:Archived[] }
export function revise(library:Library, tab:Tab, row:Experience, remove=false):Library {
  const current=library[tab].find(item=>item.id===row.id)
  const rows=library[tab].filter(item=>item.id!==row.id)
  // 历史与当前条目分开，旧版本不会参加自动匹配。移除本地条目时一并清除。
  const same=(item:Archived)=>item.tab===tab && item.row.id===row.id
  let history=library.history.filter(item=>!same(item))
  if (!remove) {
    rows.unshift({...row,revision:(current?.revision ?? row.revision)+1})
    if (current) {
      let older=0
      history=[{tab,row:{...current},archivedAt:new Date().toISOString()},
        ...library.history.filter(item=>!same(item) || ++older<=9)].slice(0,100)
    }
  }
  return {...library,[tab]:rows,history}
}
const storageKey = (platform: PlatformId) => 'aiops.library.v1.' + platform
function valid(row:Experience) {
  return row && ['id','title','scope','method','limit','source','reason'].every(
    key => typeof row[key as keyof Experience] === 'string') &&
    typeof row.disabled === 'boolean' && Number.isInteger(row.revision)
}
function load(platform:PlatformId):Library {
  try {
    const data = JSON.parse(sessionStorage.getItem(storageKey(platform)) || 'null')
    const history=Array.isArray(data?.history) ? data.history.filter((item:Archived)=>
      item && ['knowledge','experience'].includes(item.tab) && valid(item.row) &&
      typeof item.archivedAt==='string').slice(0,100) : []
    if (Array.isArray(data?.knowledge) && Array.isArray(data?.experience) &&
        [...data.knowledge,...data.experience].every(valid)) return {...data,history}
  } catch { /* 浏览器禁止存储时，保存动作会给出错误提示。 */ }
  return {knowledge:[], experience:[],history:[]}
}

// 会话级副本只保存用户显式编辑的资料，不发布到规则引擎，不缓存整份规则库。
export const useExperience = defineStore('experience', {
  state: () => ({ libraries:{ dimple:load('dimple'),iquant:load('iquant') }, editing:false }),
  actions: {
    update(platform:PlatformId, tab:Tab, row:Experience, remove=false) {
      const next=revise(this.libraries[platform],tab,row,remove)
      sessionStorage.setItem(storageKey(platform),JSON.stringify(next))
      this.libraries[platform]=next
    },
  },
})
