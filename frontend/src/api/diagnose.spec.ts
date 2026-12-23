import { beforeEach, describe, expect, it, vi } from 'vitest'
import { http } from './client'
import { diagnose, runInvestigationWorkflow } from './diagnose'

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

  it('binds the approval to the displayed revision', async () => {
    post.mockResolvedValue({ data: {} })
    await runInvestigationWorkflow(text)
    await runInvestigationWorkflow(text, { runId: 'run-1', stepId: 'risk_snapshot', revision: 2, action: 'query' })

    expect(post).toHaveBeenNthCalledWith(1, '/v1/diagnose/workflow', { text, action: 'inspect' }, undefined)
    expect(post).toHaveBeenNthCalledWith(2, '/v1/diagnose/workflow',
      { text, action: 'query', run_id: 'run-1', step_id: 'risk_snapshot', revision: 2 }, undefined)
  })
})
