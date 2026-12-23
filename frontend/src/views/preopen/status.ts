import type { DimensionResult } from '@/api/preopen'

export const dimensionNames: Record<string, string> = {
  trade_channels: '交易通道', bis_init: 'BIS 初始化', core_services: '核心服务',
}

// 门禁没有阻断项仍可能缺少会话心跳。与后端整体待确认的判断保持一致。
export function dimensionStatus(item: DimensionResult) {
  if (item.state === 'skip') return '跳过'
  if (item.state === 'fail' && item.blockers?.length) return '未通过'
  if (item.channels?.some(channel => channel.session_status === 'evidence_unavailable')
    && !item.channels.some(channel => channel.network === 'unreachable' || channel.session_status === 'disconnected')) return '待核实'
  if (item.state === 'pass') return '通过'
  return item.state === 'fail' ? '未通过' : '待核实'
}
