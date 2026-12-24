import { defineStore } from 'pinia'

import { DEFAULT_PLATFORM, PLATFORM_OPTIONS, type PlatformId } from '@/constants/platforms'

const STORAGE_KEY = 'aiops.monitor-platform'
const USER_PLATFORM_PREFIX = 'aiops.monitor-platform.user.'
const SIGNATURE_KEY = 'aiops.annotation-signature'

function saved(key: string) {
  try {
    return window.localStorage.getItem(key) ?? ''
  } catch {
    return ''
  }
}

function writeStorage(key: string, value: string) {
  try {
    window.localStorage.setItem(key, value)
  } catch {
    // 存储不可用时仅保留当前会话状态。
  }
}

export const usePlatformStore = defineStore('platform', {
  state: () => {
    const previous = saved(STORAGE_KEY)
    const selected = PLATFORM_OPTIONS.find(item => item.id === previous)
    return {
      platform: selected?.id ?? DEFAULT_PLATFORM,
      ready: !!selected,
      signature: saved(SIGNATURE_KEY),
      owner: '',
    }
  },
  getters: {
    current: (state) => PLATFORM_OPTIONS.find(item => item.id === state.platform) ?? PLATFORM_OPTIONS[0],
    isIquant: (state) => state.platform === 'iquant',
    line(): 'metal' | 'ficc' { return this.current.line },
  },
  actions: {
    setPlatform(platform: PlatformId, signature?: string) {
      this.platform = platform
      this.signature = signature?.trim() ?? this.signature
      this.ready = true
      writeStorage(STORAGE_KEY, platform)
      writeStorage(SIGNATURE_KEY, this.signature)
      if (this.owner) writeStorage(USER_PLATFORM_PREFIX + this.owner, platform)
    },
    /** 登录后按账号自动恢复上次授权平台，避免每次登录重复弹窗选平台。 */
    restoreForUser(user: string, allowed: PlatformId[]) {
      this.owner = user
      if (!allowed.length) {
        this.ready = false
        return
      }
      const userSaved = saved(USER_PLATFORM_PREFIX + user) as PlatformId
      const globalSaved = saved(STORAGE_KEY) as PlatformId
      const candidate = allowed.includes(userSaved)
        ? userSaved
        : allowed.includes(globalSaved)
          ? globalSaved
          : allowed.length === 1
            ? allowed[0]
            : undefined
      if (candidate) {
        this.platform = candidate
        this.ready = true
        writeStorage(STORAGE_KEY, candidate)
        writeStorage(USER_PLATFORM_PREFIX + user, candidate)
      } else {
        this.ready = false
      }
    },
  },
})
