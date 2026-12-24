import { reactive } from 'vue'
import { http } from '@/api/client'
import type { PlatformId } from '@/constants/platforms'

export const account = reactive({
  ready: false, enabled: false, name: '', admin: false, change: false,
  platforms: [] as PlatformId[], error: '',
})

export async function session() {
  account.error = ''
  try {
    if (!(import.meta.env.DEV && import.meta.env.MODE === 'demo')) {
      const { data } = await http.get('/v1/workspace/session')
      if (typeof data?.enabled !== 'boolean') throw new Error()
      account.enabled = data.enabled
      account.name = data.name ?? ''
      account.admin = Boolean(data.admin)
      account.change = Boolean(data.change)
      account.platforms = Array.isArray(data.platforms) ? data.platforms : []
      if (account.name) http.defaults.headers.common['X-Workspace-User'] = account.name
      else delete http.defaults.headers.common['X-Workspace-User']
    }
    account.ready = true
  } catch { account.error = '登录服务不可用，请检查本机后端和应用库。' }
}

export async function logout() {
  try {
    await http.post('/v1/workspace/logout')
  } finally {
    delete http.defaults.headers.common['X-Workspace-User']
    location.replace('/')
  }
}
