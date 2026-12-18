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
