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
      Object.assign(account, data)
      if (account.name) http.defaults.headers.common['X-Workspace-User'] = account.name
    }
    account.ready = true
  } catch { account.error = '登录服务不可用，请检查本机后端和应用库。' }
}

export async function logout() {
  await http.post('/v1/workspace/logout')
  localStorage.removeItem('aiops.monitor-platform')
  location.replace('/')
}
