<script setup lang="ts">
import { reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import { Lock, User } from '@element-plus/icons-vue'

const auth = useAuthStore()
const router = useRouter()
const route = useRoute()
const busy = ref(false)
const logoUrl = '/static/logo-car-manager.png'
const form = reactive({ username: '', password: '' })

async function submit() {
  if (!form.username || !form.password) return ElMessage.warning('请输入用户名和密码')
  busy.value = true
  try {
    await auth.login(form.username, form.password)
    await router.replace(String(route.query.redirect || '/home'))
  } catch (error: any) {
    ElMessage.error(error.message)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <main class="login-page">
    <section class="login-intro">
      <img :src="logoUrl" alt="车管家 Logo" />
      <div><span>CAR MANAGER 2.0</span><h1>车管家</h1><p>门店经营、库存协同与 AI 收车估价工作台</p></div>
      <ul><li>销售员专注录车、库存和客户跟进</li><li>老板掌握利润、周转与经营风险</li><li>Agent 基于真实历史成交数据给出预算区间</li></ul>
    </section>
    <section class="login-panel">
      <div class="login-box">
        <span class="eyebrow">WELCOME BACK</span><h2>登录工作台</h2><p>系统会根据账号身份加载对应功能。</p>
        <el-form size="large" @submit.prevent="submit">
          <el-form-item><el-input v-model="form.username" :prefix-icon="User" placeholder="用户名" autocomplete="username" /></el-form-item>
          <el-form-item><el-input v-model="form.password" :prefix-icon="Lock" placeholder="密码" type="password" show-password autocomplete="current-password" @keyup.enter="submit" /></el-form-item>
          <el-button type="primary" size="large" class="full-button" :loading="busy" @click="submit">登录系统</el-button>
        </el-form>
        <div class="demo-accounts"><span>老板：<b>admin</b></span><span>销售：<b>sales_demo</b></span></div>
      </div>
    </section>
  </main>
</template>
