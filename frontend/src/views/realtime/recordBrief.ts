// 只压缩列表文案，详情、复制与重新诊断始终使用原始字段。
export function recordBrief(text?:string|null, root?:string|null, fallback='') {
  const raw = (text || root || fallback).trim()
  const service = raw.match(/(?:^|[，,·]\s*)服务[：:\s]+([\w.-]+)/)?.[1]
  const exception = raw.match(/(?:^|[，,·]\s*)异常[：:\s]+([\w.$]+(?:Exception|Error)\b)/)?.[1]
  const first = raw.split(/\r?\n/,1)[0].replace(/^技术报错[：:]\s*/, '')
  const title = exception?.split('.').pop() || first.replace(/[，,]\s*发生时间\s.*$/, '')
  const detail = root?.trim()
  const note = detail?.startsWith('当前日志未命中已有的精确诊断规则')
    ? '未匹配诊断规则' : detail && detail !== raw ? detail : exception ? '' : fallback
  return {service,title,note:note===title?'':note}
}
