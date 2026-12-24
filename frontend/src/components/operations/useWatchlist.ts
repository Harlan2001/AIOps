import { computed, inject, onMounted, provide, ref, type InjectionKey } from 'vue'
import { message } from 'ant-design-vue'
import { http } from '@/api/client'
import { account } from '@/stores/account'
import { usePlatformStore } from '@/stores/platform'

export interface Target {
  service: string
  group_key?: string
}

export interface WatchRow extends Target {
  example?: string | null
  available: boolean
  total: number | null
  last_at?: string | null
}

export interface HourlyBucket {
  service: string
  hour: string
  total: number
}

interface Snapshot {
  day: string
  checked: string | null
  items: WatchRow[]
  hourly?: HourlyBucket[]
}

const watchKey: InjectionKey<ReturnType<typeof provideWatchlist>> = Symbol('monitorWatch')
const id = (item: Target) => JSON.stringify([item.service, item.group_key || ''])

// 只在当前监控页面共享。用户由工作台会话确定，切平台时页面重建。
export function provideWatchlist() {
  const platform = usePlatformStore().platform
  const snapshot = ref<Snapshot>()
  const error = ref('')
  const saving = ref(false)
  const pending = ref(false)
  const ids = computed(() => new Set(snapshot.value?.items.map(id)))
  const includes = (item: Target) => ids.value.has(id(item))
  const url = '/v1/operations/watchlist'
  let generation = 0

  async function reload() {
    if (!account.enabled || !account.name) return
    const request = ++generation
    pending.value = true
    try {
      const { data } = await http.get<Snapshot>(url, { params: { platform } })
      if (request !== generation) return
      snapshot.value = data
      error.value = ''
    } catch {
      if (request === generation) {
        snapshot.value = undefined
        error.value = '无法读取个人关注，请重试或请管理员核对工作台表结构。'
      }
    } finally {
      if (request === generation) pending.value = false
    }
  }

  async function toggle(item: Target) {
    if (saving.value || !snapshot.value) return
    const active = !includes(item)
    saving.value = true
    try {
      await http.post(url, { service: item.service, group_key: item.group_key || '', active }, { params: { platform } })
      message.success({ key: 'monitor-watch', content: active ? '已添加关注' : '已取消关注', duration: 1.5 })
    } catch {
      message.warning({ key: 'monitor-watch', content: '关注操作未确认，请刷新后检查' })
    } finally {
      await reload()
      saving.value = false
    }
  }

  const state = { snapshot, error, saving, pending, includes, toggle, reload }
  provide(watchKey, state)
  onMounted(reload)
  return state
}

export function useWatchlist() {
  const state = inject(watchKey)
  if (!state) throw new Error('缺少实时监控上下文')
  return state
}
