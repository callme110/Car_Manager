<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { api } from '@/api/http'
import KpiCard from '@/components/KpiCard.vue'

const data = ref<any>({ items: [], summary: {} })
const loading = ref(true)
const priority = computed(() => [...data.value.items].sort((a: any, b: any) => {
  const rank: any = { critical: 3, warning: 2, normal: 1 }
  return (rank[b.risk_level] - rank[a.risk_level]) || b.inventory_days - a.inventory_days
}).slice(0, 10))
onMounted(async () => { try { data.value = await api('/api/inventory') } finally { loading.value = false } })
</script>

<template>
  <section v-loading="loading" class="page">
    <div class="page-head"><div><h2>今日销售工作台</h2><p>先处理高库存风险车辆，再完成新车建档和 AI 估价。</p></div><div class="head-actions"><el-button @click="$router.push('/cars')">录入车辆</el-button><el-button type="primary" @click="$router.push('/agent')">开始估价</el-button></div></div>
    <div class="kpi-grid">
      <KpiCard label="可跟进库存" :value="`${data.summary.inventory_count || 0} 辆`" note="当前在库车辆" />
      <KpiCard label="库存预警" :value="`${data.summary.warning_count || 0} 辆`" note="建议本周处理" tone="amber" />
      <KpiCard label="严重超期" :value="`${data.summary.critical_count || 0} 辆`" note="需要立即跟进" tone="red" />
      <KpiCard label="已预订" :value="`${data.items.filter((x: any) => x.status === '已预订').length} 辆`" note="关注交付节点" tone="green" />
    </div>
    <article class="section"><div class="section-head"><div><h3>优先跟进清单</h3><span>按照风险等级与库存天数自动排序</span></div></div>
      <el-table :data="priority">
        <el-table-column prop="car_code" label="车号" width="110" /><el-table-column label="车辆" min-width="190"><template #default="s"><b>{{ s.row.brand }} {{ s.row.model }}</b><br><small>{{ s.row.year_version || s.row.license_year || '-' }} · {{ s.row.mileage || 0 }} km</small></template></el-table-column>
        <el-table-column prop="status" label="状态" width="90" /><el-table-column prop="current_price" label="当前售价" width="120" /><el-table-column prop="inventory_days" label="库存天数" width="100" />
        <el-table-column label="风险" width="90"><template #default="s"><el-tag :type="s.row.risk_level === 'critical' ? 'danger' : s.row.risk_level === 'warning' ? 'warning' : 'success'">{{ s.row.risk_level === 'critical' ? '严重' : s.row.risk_level === 'warning' ? '预警' : '正常' }}</el-tag></template></el-table-column>
        <el-table-column label="操作" width="100"><template #default="s"><el-button link type="primary" @click="$router.push({ path: '/inventory', query: { car: s.row.id } })">去跟进</el-button></template></el-table-column>
      </el-table>
    </article>
  </section>
</template>
