import apiClient from './client'

/** Session info served only in Babel's multi-user mode (BABEL_MULTIUSER). */
export interface BabelSession {
  multi_user: boolean
  role: 'user' | 'system'
  owner: string | null
  global_config_read_only: boolean
}

export const babelApi = {
  session: async (): Promise<BabelSession> => {
    const response = await apiClient.get<BabelSession>('/babel/session')
    return response.data
  },
}
