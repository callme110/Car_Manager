import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'
import { useAuthStore } from '@/stores/auth'

declare module 'vue-router' {
  interface RouteMeta {
    public?: boolean
    module?: string
    title?: string
  }
}

const routes: RouteRecordRaw[] = [
  { path: '/login', component: () => import('@/views/LoginView.vue'), meta: { public: true, title: '登录' } },
  {
    path: '/',
    component: () => import('@/layouts/AppLayout.vue'),
    children: [
      { path: '', redirect: '/home' },
      { path: 'home', component: () => import('@/views/HomeRedirect.vue') },
      { path: 'workbench', component: () => import('@/views/WorkbenchView.vue'), meta: { module: 'workbench', title: '销售工作台' } },
      { path: 'dashboard', component: () => import('@/views/DashboardView.vue'), meta: { module: 'dashboard', title: '经营看板' } },
      { path: 'cars', component: () => import('@/views/CarsView.vue'), meta: { module: 'cars', title: '车辆档案' } },
      { path: 'inventory', component: () => import('@/views/InventoryView.vue'), meta: { module: 'inventory', title: '库存管理' } },
      { path: 'costs', component: () => import('@/views/CostsView.vue'), meta: { module: 'costs', title: '成本管理' } },
      { path: 'sales', component: () => import('@/views/SalesView.vue'), meta: { module: 'sales', title: '销售管理' } },
      { path: 'reports', component: () => import('@/views/ReportsView.vue'), meta: { module: 'stats', title: '利润报表' } },
      { path: 'agent', component: () => import('@/views/AgentView.vue'), meta: { module: 'agent', title: 'AI 收车顾问' } },
      { path: 'system', component: () => import('@/views/SystemView.vue'), meta: { module: 'system', title: '系统设置' } },
      { path: 'forbidden', component: () => import('@/views/ForbiddenView.vue'), meta: { title: '无权访问' } },
    ],
  },
  { path: '/:pathMatch(.*)*', redirect: '/home' },
]

const router = createRouter({ history: createWebHistory(), routes, scrollBehavior: () => ({ top: 0 }) })

router.beforeEach(async (to) => {
  const auth = useAuthStore()
  if (!auth.restored) await auth.restore()
  if (to.meta.public) return auth.authenticated ? '/home' : true
  if (!auth.authenticated) return { path: '/login', query: { redirect: to.fullPath } }
  if (to.meta.module && !auth.hasModule(to.meta.module)) return '/forbidden'
  document.title = `${to.meta.title || '车管家'} - 车管家`
  return true
})

export default router
