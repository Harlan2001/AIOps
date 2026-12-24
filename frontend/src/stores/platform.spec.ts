import { createPinia, setActivePinia } from 'pinia'
import { afterEach, expect, it, vi } from 'vitest'
import { usePlatformStore } from './platform'

afterEach(() => vi.unstubAllGlobals())

it('首次进入需选择，后续仅恢复合法平台和浏览器署名', () => {
  const data = new Map([['aiops.monitor-platform', 'invalid']])
  vi.stubGlobal('window', { localStorage: { getItem: data.get.bind(data), setItem: data.set.bind(data) } })
  setActivePinia(createPinia())
  const store = usePlatformStore()
  expect(store.ready).toBe(false)
  store.setPlatform('iquant', ' 李 ')
  setActivePinia(createPinia())
  const restored = usePlatformStore()
  expect(restored.ready).toBe(true)
  expect(restored.line).toBe('ficc')
  expect(restored.signature).toBe('李')
  expect(restored.current.features).toEqual(['preopen'])
  restored.setPlatform('dimple')
  expect(restored.line).toBe('metal')
  expect(restored.current.features).toEqual(['batch'])
})

it('登录工作台按账号记忆上次授权平台，避免每次弹窗重选', () => {
  const data = new Map<string, string>()
  vi.stubGlobal('window', {
    localStorage: {
      getItem: (k: string) => data.get(k) ?? null,
      setItem: (k: string, v: string) => data.set(k, v),
    },
  })
  setActivePinia(createPinia())
  const store = usePlatformStore()
  store.restoreForUser('alice', ['iquant', 'dimple'])
  expect(store.ready).toBe(false)
  store.setPlatform('iquant')
  setActivePinia(createPinia())
  const next = usePlatformStore()
  next.restoreForUser('alice', ['iquant', 'dimple'])
  expect(next.ready).toBe(true)
  expect(next.platform).toBe('iquant')
  next.restoreForUser('bob', ['dimple'])
  expect(next.ready).toBe(true)
  expect(next.platform).toBe('dimple')
})
