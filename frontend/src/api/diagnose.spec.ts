import { beforeEach, describe, expect, it, vi } from 'vitest'
import { http } from './client'
import { diagnose, investigateBisMissingParameter, investigateIquant } from './diagnose'

vi.mock('./client', () => ({ http: { post: vi.fn() } }))
const post = vi.mocked(http.post)

beforeEach(() => {
  post.mockReset()
})

describe('iQuant diagnosis requests', () => {
  const text = '[bis] [ERROR] missing request parameter'

  it('preserves the log source and cancellation signal for manual diagnosis', async () => {
    const payload = { text, text_source: 'iquant_log' } as const
    const config = { signal: new AbortController().signal }
    const result = { rule_res: { runbook: 'rb_iquant_log_bis_missing_request_parameter' } }
    post.mockResolvedValue({ data: result })

    await expect(diagnose(payload, config)).resolves.toBe(result)
    expect(post).toHaveBeenCalledTimes(1)
    expect(post).toHaveBeenCalledWith('/v1/diagnose', payload, config)
  })

  it.each([
    { investigate: investigateBisMissingParameter, path: '/v1/diagnose/bis-missing-parameter/investigate' },
    { investigate: investigateIquant, path: '/v1/diagnose/iquant/investigate' },
  ])('sends the original log to $path and returns the investigation', async ({ investigate, path }) => {
    const result = { handoff: '原始日志中的只读取证结果' }
    post.mockResolvedValue({ data: result })

    await expect(investigate(text)).resolves.toBe(result)
    expect(post).toHaveBeenCalledTimes(1)
    expect(post).toHaveBeenCalledWith(path, { text })
  })
})
