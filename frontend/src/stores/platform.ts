import { defineStore } from 'pinia'

import { DEFAULT_PLATFORM, PLATFORM_OPTIONS, type PlatformId } from '@/constants/platforms'

const STORAGE_KEY = 'aiops.monitor-platform'

const SIGNATURE_KEY = 'aiops.annotation-signature'

function saved(key: string) {
  try {
    return window.localStorage.getItem(key) ?? ''
  } catch {
    return ''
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
      try {
        window.localStorage.setItem(STORAGE_KEY, platform)
        window.localStorage.setItem(SIGNATURE_KEY, this.signature)
      } catch {
        // 存储不可用时仅保留当前会话状态。
      }
    },
  },
})
