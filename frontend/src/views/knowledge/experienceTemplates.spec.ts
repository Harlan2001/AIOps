import { describe, expect, it } from 'vitest'
import {
  detectSensitiveHints,
  detectTtlPreset,
  templatesForPlatform,
  ttlPresetIso,
} from './experienceTemplates'

describe('experienceTemplates', () => {
  it('provides 5 distinct desensitized templates per platform', () => {
    const iq = templatesForPlatform('iquant')
    const dp = templatesForPlatform('dimple')
    expect(iq).toHaveLength(5)
    expect(dp).toHaveLength(5)
    expect(iq[0].steps.length).toBeGreaterThanOrEqual(3)
    expect(dp[0].steps.length).toBeGreaterThanOrEqual(3)
  })

  it('computes and classifies TTL presets accurately', () => {
    const now = Date.UTC(2026, 11, 24, 0, 0, 0)
    expect(ttlPresetIso(null, now)).toBeUndefined()
    expect(detectTtlPreset(undefined, now)).toBe('forever')

    const iso30 = ttlPresetIso(30, now)
    expect(iso30).toBe('2027-01-23T00:00:00Z')
    expect(detectTtlPreset(iso30, now)).toBe('30')
  })

  it('flags obvious credential patterns while allowing clean technical terms', () => {
    expect(detectSensitiveHints(['核查上游网关 Token 过期日志', 'instId 为空'])).toEqual([])
    expect(detectSensitiveHints(['password=my_secret_123'])).toContain('疑似密码或口令赋值')
    expect(detectSensitiveHints(['联系人 13812345678'])).toContain('疑似手机号或长串账号')
  })
})
