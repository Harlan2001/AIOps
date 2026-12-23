import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '@/api/client'
import { getMonitorSummary } from '@/api/realtime'
import { useMonitorSummary } from './useMonitorSummary'

vi.mock('@/api/realtime', () => ({ getMonitorSummary: vi.fn() }))
const fetchSummary = vi.mocked(getMonitorSummary)
const counts = { total: 4, biz: 3, technical: 1, failed: 0 }

describe('实时监控的今日统计', () => {
  beforeEach(() => {
    fetchSummary.mockReset()
    vi.useFakeTimers()
    vi.setSystemTime(new Date(2026, 11, 18, 12))
  })

  afterEach(() => { vi.useRealTimers() })

  it('定时和手动刷新重叠时只请求一次，并提示采集异常', async () => {
    fetchSummary.mockResolvedValue({ ...counts, collection: { state: 'unavailable' } })
    const state = useMonitorSummary('metal')
    await Promise.all([state.loadSummary(), state.loadSummary()])
    expect(fetchSummary).toHaveBeenCalledTimes(1)
    expect(fetchSummary).toHaveBeenCalledWith('metal', '20261218')
    expect(state.summary.value?.total).toBe(4)
    expect(state.collectionWarning.value).toContain('暂不可用')
    expect(state.summaryLoading.value).toBe(false)
  })

  it('数据库离线时提示连接问题，不用零值冒充正常统计', async () => {
    fetchSummary.mockRejectedValueOnce(new ApiError(503, '存储未就绪：DatabaseUnavailable'))
    const state = useMonitorSummary('metal')
    await state.loadSummary()
    expect(state.summaryError.value).toContain('GaussDB')
    expect(state.summary.value).toBeUndefined()
  })

  it('同日失败保留上次结果，跨日失败不展示昨日统计', async () => {
    fetchSummary.mockResolvedValueOnce(counts)
      .mockRejectedValueOnce(new Error('offline'))
      .mockRejectedValueOnce(new ApiError(422, 'invalid'))
    const state = useMonitorSummary('ficc')
    await state.loadSummary()
    await state.loadSummary()
    expect(state.summary.value).toEqual(counts)
    expect(state.summaryError.value).toContain('加载失败')

    vi.setSystemTime(new Date(2026, 11, 19, 0, 1))
    await state.loadSummary()
    expect(fetchSummary).toHaveBeenLastCalledWith('ficc', '20261219')
    expect(state.summary.value).toBeUndefined()
    expect(state.summaryError.value).toContain('检查服务版本')
    expect(state.summaryLoading.value).toBe(false)
  })
})
