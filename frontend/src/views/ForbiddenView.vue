<script setup lang="ts">
import { useRouter } from 'vue-router'
const router = useRouter()
</script>

<template>
  <section class="empty-page"><strong>403</strong><h2>当前身份不能访问该模块</h2><p>页面权限由账号角色和后端接口共同控制。</p><el-button type="primary" @click="router.replace('/home')">返回工作台</el-button></section>
</template>
