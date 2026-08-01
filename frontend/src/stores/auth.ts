import { defineStore } from 'pinia'
import { api } from '@/api/http'

export interface SessionUser {
  username: string
  role: string
  role_label: string
  permissions: string[]
  modules: string[]
  default_view: string
  must_change_password?: boolean
}

export const useAuthStore = defineStore('auth', {
  state: () => ({ user: null as SessionUser | null, restored: false }),
  getters: {
    authenticated: (state) => Boolean(state.user),
    can: (state) => (permission: string) => state.user?.permissions.includes(permission) ?? false,
    hasModule: (state) => (module: string) => state.user?.modules.includes(module) ?? false,
  },
  actions: {
    async restore() {
      try {
        this.user = await api<SessionUser>('/api/session')
      } catch {
        this.user = null
      } finally {
        this.restored = true
      }
    },
    async login(username: string, password: string) {
      this.user = await api<SessionUser>('/api/login', { method: 'POST', body: { username, password } })
    },
    async logout() {
      await api('/api/session', { method: 'DELETE' })
      this.user = null
    },
  },
})
