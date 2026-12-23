import { createPinia, setActivePinia } from 'pinia'
import { expect, it, vi } from 'vitest'
import { useHealthStore } from './health'
import { usePlatformStore } from './platform'

const get = vi.hoisted(() => vi.fn())
vi.mock('@/api/client', () => ({ http: { get } }))

it('切换平台后，迟到的 Dimple 探测结果不能覆盖 iQuant 状态', async () => {
  setActivePinia(createPinia())
  const health = useHealthStore()
  const platform = usePlatformStore()
  let finish!: () => void
  get.mockReturnValueOnce(new Promise(resolve => {
    finish = () => resolve({ data: { status: 'degraded' } })
  })).mockResolvedValueOnce({ data: { status: 'ok' } })

  platform.setPlatform('dimple')
  const first = health.refresh()
  platform.setPlatform('iquant')
  await health.refresh()
  finish()
  await first
  expect(get.mock.calls).toEqual([
    ['/healthz', { params: { platform: 'dimple' } }],
    ['/healthz', { params: { platform: 'iquant' } }],
  ])
  expect(health.data?.status).toBe('ok')
  expect(health.loading).toBe(false)
})
