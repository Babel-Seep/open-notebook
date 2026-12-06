import { useQuery } from '@tanstack/react-query'
import { babelApi } from '@/lib/api/babel'

export const BABEL_QUERY_KEYS = {
  session: ['babel', 'session'] as const,
}

/**
 * Whether the global configuration (models, credentials, settings, default
 * prompt) is read-only for the current person. Only Babel's multi-user mode
 * serves /api/babel/session; anywhere else the request fails (404) and the
 * pages stay editable, as upstream.
 */
export function useGlobalConfigReadOnly(): boolean {
  const { data } = useQuery({
    queryKey: BABEL_QUERY_KEYS.session,
    queryFn: () => babelApi.session(),
    retry: false,
    staleTime: Infinity,
    gcTime: Infinity,
  })
  return data?.global_config_read_only ?? false
}
