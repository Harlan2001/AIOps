import type { BusinessLine } from '@/types/contract'

export type PlatformId = 'dimple' | 'iquant'

export interface PlatformOption {
  id: PlatformId
  name: string
  shortName: string
  features: readonly string[]
  description: string
  // 后端 /v1/diagnoses 与 /v1/diagnoses/stats 使用 line 区分平台数据：
  // metal = Dimple（历史错误表 + dimple_ 实时来源），ficc = iQuant（iquant_ 来源）。
  line: Exclude<BusinessLine, 'all'>
}

export const PLATFORM_OPTIONS: PlatformOption[] = [
  {
    id: 'dimple',
    name: 'Dimple',
    shortName: 'D',
    features: ['batch'],
    description: '贵金属交易监控与诊断',
    line: 'metal',
  },
  {
    id: 'iquant',
    name: 'iQuant',
    shortName: 'iQ',
    features: ['preopen'],
    description: '固收交易监控与诊断',
    line: 'ficc',
  },
]

export const DEFAULT_PLATFORM: PlatformId = 'dimple'
