export class ApiError extends Error {
  status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

export type ApiOptions = Omit<RequestInit, 'body'> & { body?: any }

export async function api<T = any>(path: string, options: ApiOptions = {}): Promise<T> {
  const init: RequestInit = { credentials: 'same-origin', ...options }
  if (options.body !== undefined && !(options.body instanceof FormData)) {
    init.headers = { 'Content-Type': 'application/json', ...options.headers }
    init.body = JSON.stringify(options.body)
  }
  const response = await fetch(path, init)
  const contentType = response.headers.get('content-type') || ''
  const payload = contentType.includes('json') ? await response.json() : await response.text()
  if (!response.ok) {
    throw new ApiError(response.status, payload?.error || payload?.detail || `请求失败（${response.status}）`)
  }
  return payload as T
}

export function query(params: Record<string, unknown>) {
  const output = new URLSearchParams()
  Object.entries(params).forEach(([key, value]) => {
    if (value !== '' && value !== undefined && value !== null) output.set(key, String(value))
  })
  const value = output.toString()
  return value ? `?${value}` : ''
}
