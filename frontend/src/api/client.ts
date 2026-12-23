import axios, { AxiosError } from 'axios'

// 统一可识别的接口错误，携带 HTTP 状态码与后端提示信息。
export class ApiError extends Error {
  status: number

  constructor(status: number, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

// 只根据后端的异常分类提示处理办法，不向页面拼接底层连接信息。
export function monitoringError(error: unknown, fallback: string) {
  if (!(error instanceof ApiError)) return fallback
  if (error.status === 503 && error.message.includes('DatabaseUnavailable')) {
    return '无法连接 GaussDB，诊断记录暂不可用。请检查内网或 VPN 连接及数据库服务。'
  }
  if (error.status === 503) return '诊断存储暂不可用，请核对日志表和读取权限。'
  if (!error.status || [502, 504].includes(error.status)) return '诊断服务未响应，请检查后端服务和网络连接。'
  return fallback
}

interface ValidationItem {
  loc?: Array<string | number>
  msg?: string
  type?: string
}

// 把后端 detail 格式化为可读文本：字符串原样返回；Pydantic 校验数组拼接字段路径与 msg；
// 其他对象回退 JSON。
function formatDetail(detail: unknown): string {
  if (typeof detail === 'string' && detail.trim()) {
    return detail
  }
  if (Array.isArray(detail)) {
    const lines = (detail as ValidationItem[]).map((item) => {
      const loc = (item.loc ?? [])
        .filter((p) => p !== 'body')
        .map(String)
        .join('.')
      const msg = item.msg ?? '校验失败'
      return loc ? `${loc}：${msg}` : msg
    })
    if (lines.length) {
      return lines.join('；')
    }
  }
  if (detail && typeof detail === 'object') {
    const obj = detail as ValidationItem
    if (obj.msg) {
      return obj.msg
    }
    return JSON.stringify(detail)
  }
  return ''
}

export const http = axios.create({
  baseURL: '/',
  timeout: 60000,
  headers: { 'Content-Type': 'application/json' },
})

http.interceptors.response.use(
  (response) => response,
  (error: AxiosError<{ detail?: unknown }>) => {
    const status = error.response?.status ?? 0
    if (status === 401 && error.config?.headers?.['X-Workspace-User'] && !error.config?.url?.startsWith('/v1/workspace/')) location.reload()
    const message =
      formatDetail(error.response?.data?.detail) ||
      error.message ||
      '网络异常或服务不可用，请稍后重试'
    return Promise.reject(new ApiError(status, message))
  },
)
