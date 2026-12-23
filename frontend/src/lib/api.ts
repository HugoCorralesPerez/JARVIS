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
  if (method === 'GET') gone.delete(path)
  return response.status === 204 ? (undefined as T) : response.json()
}

/** Lo eliminado no se vuelve a pedir, aunque su panel tarde un instante en cerrarse. */
const gone = new Set<string>()
export const isGone = (path: string) => [...gone].some((g) => path === g || path.startsWith(`${g}/`) || path.startsWith(`${g}?`))

export const api = {
  get: <T>(path: string) => json<T>('GET', path),
  post: <T = unknown>(path: string, body: unknown = {}) => json<T>('POST', path, body),
  patch: <T = unknown>(path: string, body: unknown) => json<T>('PATCH', path, body),
  put: <T = unknown>(path: string, body: unknown) => json<T>('PUT', path, body),
  /** Borra un elemento. Se apunta antes de pedirlo: el aviso en directo puede llegar antes que la respuesta. */
  delete: async <T = unknown>(path: string) => {
    gone.add(path)
    try {
      return await json<T>('DELETE', path)
    } catch (error) {
      gone.delete(path)
      throw error
    }
  },
  /** Vacía una lista, que después se vuelve a leer. */
  clear: (path: string) => json('DELETE', path),
  raw: (path: string, body: unknown) => send('POST', path, body),
}

/** Añade a la ruta solo los filtros que tienen valor. */
export function query(path: string, filters: Record<string, string | number | boolean | null | undefined>): string {
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(filters)) if (value !== '' && value != null && value !== false) params.set(key, String(value))
  const text = params.toString()
  return text ? `${path}?${text}` : path
}
