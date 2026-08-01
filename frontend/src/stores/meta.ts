import { defineStore } from 'pinia'
import { api } from '@/api/http'

export const useMetaStore = defineStore('meta', {
  state: () => ({ statuses: [] as string[], costTypes: [] as string[], roles: {} as Record<string, string>, loaded: false }),
  actions: {
    async load(force = false) {
      if (this.loaded && !force) return
      const data = await api('/api/meta')
      this.statuses = data.statuses
      this.costTypes = data.cost_types
      this.roles = data.roles
      this.loaded = true
    },
  },
})
