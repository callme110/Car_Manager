<script setup lang="ts">
import { onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'

const router = useRouter()
const auth = useAuthStore()
onMounted(() => router.replace(`/${auth.user?.default_view || 'inventory'}`))
</script>

<template><div class="page-loading">正在进入工作台...</div></template>
