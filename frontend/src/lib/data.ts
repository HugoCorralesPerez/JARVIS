import { QueryClient, keepPreviousData, useQuery } from '@tanstack/react-query'
import { api, isGone } from './api'
import type { Agent, Overview, Settings } from './types'

/** La clave de cada consulta es su ruta, así que cualquiera sabe pedirse sola, también desde fuera de un componente. */
export const client = new QueryClient({
  defaultOptions: {
    queries: { queryFn: ({ queryKey: [path] }) => api.get(String(path)), staleTime: 15_000, retry: 1, refetchOnWindowFocus: false },
  },
})

interface Options {
  /** Mientras carga otra versión (otro filtro, otra página) se conserva lo que había en pantalla. */
  keep?: boolean
  every?: number | false
}

/** Lee una ruta de la API. La propia ruta es la clave, así que cualquier suceso puede refrescarla por prefijo. */
export function useApi<T>(path: string | null, { keep = false, every = false }: Options = {}) {
  return useQuery<T>({
    queryKey: [path],
    enabled: path !== null,
    placeholderData: keep ? keepPreviousData : undefined,
    refetchInterval: every,
  })
}

export function refresh(...prefixes: string[]) {
  return client.invalidateQueries({ predicate: ({ queryKey: [path] }) => prefixes.some((p) => String(path).startsWith(p)) && !isGone(String(path)) })
}

export const useOverview = () => useApi<Overview>('/overview')
export const useAgents = () => useApi<Agent[]>('/agents')
export const useSettings = () => useApi<Settings>('/settings')

export async function saveSettings<K extends keyof Settings>(section: K, change: Partial<Settings[K]>) {
  await api.patch(`/settings/${String(section)}`, change)
  await refresh('/settings')
}
