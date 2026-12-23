/** Única puerta al servidor. Los errores llegan siempre como `ApiError` con un mensaje listo para mostrar. */

export class ApiError extends Error {
  constructor(
    message: string,
    readonly code = 'error',
    readonly status = 0,
    readonly details?: any,
  ) {
    super(message)
  }
}

const isRaw = (body: unknown): body is FormData | Blob => body instanceof FormData || body instanceof Blob

async function send(method: string, path: string, body?: unknown): Promise<Response> {
  let response: Response
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers: body === undefined || isRaw(body) ? undefined : { 'content-type': 'application/json' },
      body: body === undefined ? undefined : isRaw(body) ? body : JSON.stringify(body),
    })
  } catch {
    throw new ApiError('JARVIS no responde. Comprueba que sigue en marcha.', 'offline')
  }
  if (response.ok) return response
  // La sesión vive en una cookie que entrega la propia página: si se perdió, basta con pedirla otra vez.
  if (response.status === 401 && !sessionStorage.getItem('renewed')) {
    sessionStorage.setItem('renewed', '1')
    location.reload()
  }
  const problem = await response.json().catch(() => null)
  throw new ApiError(problem?.message ?? `El servidor respondió ${response.status}`, problem?.code, response.status, problem?.details)
}

async function json<T>(method: string, path: string, body?: unknown): Promise<T> {
  const response = await send(method, path, body)
  sessionStorage.removeItem('renewed')
  return response.status === 204 ? (undefined as T) : response.json()
}

export const api = {
  get: <T>(path: string) => json<T>('GET', path),
  post: <T = unknown>(path: string, body: unknown = {}) => json<T>('POST', path, body),
  patch: <T = unknown>(path: string, body: unknown) => json<T>('PATCH', path, body),
  put: <T = unknown>(path: string, body: unknown) => json<T>('PUT', path, body),
  delete: <T = unknown>(path: string) => json<T>('DELETE', path),
  raw: (path: string, body: unknown) => send('POST', path, body),
}

/** Añade a la ruta solo los filtros que tienen valor. */
export function query(path: string, filters: Record<string, string | number | boolean | null | undefined>): string {
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(filters)) if (value !== '' && value != null && value !== false) params.set(key, String(value))
  const text = params.toString()
  return text ? `${path}?${text}` : path
}
