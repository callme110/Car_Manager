<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import {
  Aim, Box, ChatLineRound, DataAnalysis, Document, HomeFilled, Menu, Money,
  Setting, SwitchButton, Tickets, TrendCharts,
} from '@element-plus/icons-vue'

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()
const mobileOpen = ref(false)
const logoUrl = '/static/logo-car-manager.png'

const entries = [
  { path: '/workbench', label: '销售工作台', module: 'workbench', icon: Aim },
  { path: '/dashboard', label: '经营看板', module: 'dashboard', icon: HomeFilled },
  { path: '/cars', label: '车辆档案', module: 'cars', icon: Document },
  { path: '/inventory', label: '库存管理', module: 'inventory', icon: Box },
  { path: '/costs', label: '成本管理', module: 'costs', icon: Tickets },
  { path: '/sales', label: '销售管理', module: 'sales', icon: Money },
  { path: '/reports', label: '利润报表', module: 'stats', icon: TrendCharts },
  { path: '/agent', label: 'AI 收车顾问', module: 'agent', icon: ChatLineRound },
  { path: '/system', label: '系统设置', module: 'system', icon: Setting },
]
const menu = computed(() => entries.filter((item) => auth.hasModule(item.module)))
const pageTitle = computed(() => String(route.meta.title || '车管家'))

async function logout() {
  await auth.logout()
  await router.replace('/login')
}
</script>

<template>
  <div class="app-shell">
    <aside class="sidebar">
      <router-link class="brand" to="/home">
        <img :src="logoUrl" alt="车管家" />
        <span><strong>车管家</strong><small>经营与智能估价</small></span>
      </router-link>
      <el-menu :default-active="route.path" router class="nav-menu">
        <el-menu-item v-for="item in menu" :key="item.path" :index="item.path">
          <el-icon><component :is="item.icon" /></el-icon>
          <span>{{ item.label }}</span>
        </el-menu-item>
      </el-menu>
      <div class="sidebar-user">
        <span class="avatar">{{ auth.user?.username.slice(0, 1).toUpperCase() }}</span>
        <span class="user-copy"><strong>{{ auth.user?.username }}</strong><small>{{ auth.user?.role_label }}</small></span>
        <el-tooltip content="退出登录" placement="top"><el-button text circle :icon="SwitchButton" @click="logout" /></el-tooltip>
      </div>
    </aside>

    <main class="main-area">
      <header class="topbar">
        <el-button class="mobile-menu" text circle :icon="Menu" @click="mobileOpen = true" />
        <div><span class="eyebrow">CAR MANAGER</span><h1>{{ pageTitle }}</h1></div>
        <div class="topbar-role"><el-icon><DataAnalysis /></el-icon>{{ auth.user?.role_label }}视图</div>
      </header>
      <div v-if="auth.user?.must_change_password" class="password-alert">当前使用初始密码，请前往系统设置尽快修改。</div>
      <router-view />
    </main>

    <el-drawer v-model="mobileOpen" direction="ltr" size="280px" :with-header="false" class="mobile-drawer">
      <router-link class="brand" to="/home" @click="mobileOpen = false">
        <img :src="logoUrl" alt="车管家" /><span><strong>车管家</strong><small>经营与智能估价</small></span>
      </router-link>
      <el-menu :default-active="route.path" router class="nav-menu" @select="mobileOpen = false">
        <el-menu-item v-for="item in menu" :key="item.path" :index="item.path">
          <el-icon><component :is="item.icon" /></el-icon><span>{{ item.label }}</span>
        </el-menu-item>
      </el-menu>
    </el-drawer>
  </div>
</template>
