<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { api } from '@/api/http'
import KpiCard from '@/components/KpiCard.vue'
import EChart from '@/components/EChart.vue'

const data = ref<any>({ year_monthly: [], slow_inventory: [], hot_models: [] })
const loading = ref(true)
const money = (value: any) => `¥${Number(value || 0).toLocaleString('zh-CN', { minimumFractionDigits: 2 })}`
const profitOption = computed(() => ({
  color: ['#075ee6', '#00875a'],
  tooltip: { trigger: 'axis', valueFormatter: (value: any) => money(value) },
  legend: { data: ['销售额', '净利润'], top: 0, textStyle: { color: '#697586' } },
  grid: { left: 18, right: 18, top: 45, bottom: 22, containLabel: true },
  xAxis: { type: 'category', data: data.value.year_monthly.map((item: any) => `${String(item.month).slice(5)}月`), axisLine: { lineStyle: { color: '#d9dee7' } } },
  yAxis: { type: 'value', splitLine: { lineStyle: { color: '#edf0f5' } } },
  series: [
    { name: '销售额', type: 'line', smooth: true, symbol: 'circle', data: data.value.year_monthly.map((item: any) => item.total_sale_amount), areaStyle: { opacity: .06 } },
    { name: '净利润', type: 'bar', barMaxWidth: 22, data: data.value.year_monthly.map((item: any) => item.total_profit) },
  ],
}))

onMounted(async () => { try { data.value = await api('/api/dashboard') } finally { loading.value = false } })
</script>

<template>
  <section v-loading="loading" class="page">
    <div class="page-head"><div><h2>门店经营全景</h2><p>聚焦资金占用、利润质量和库存周转风险。</p></div><el-tag effect="plain">数据实时口径</el-tag></div>
    <div class="kpi-grid">
      <KpiCard label="当前库存" :value="`${data.current_inventory_count || 0} 辆`" :note="`${data.overdue_inventory_count || 0} 辆需关注`" />
      <KpiCard label="本月销售额" :value="money(data.month_sale_amount)" :note="`${data.month_sale_count || 0} 辆成交`" tone="green" />
      <KpiCard label="本月净利润" :value="money(data.month_net_profit)" :note="`利润率 ${data.month_sale_amount ? (Number(data.month_net_profit) / Number(data.month_sale_amount) * 100).toFixed(2) : '0.00'}%`" :tone="Number(data.month_net_profit) >= 0 ? 'green' : 'red'" />
      <KpiCard label="库存账面空间" :value="money(data.inventory_book_margin)" :note="`周转率 ${Number(data.inventory_turnover_rate || 0).toFixed(2)} 次`" tone="amber" />
    </div>
    <div class="content-grid">
      <article class="section"><div class="section-head"><div><h3>销售与利润趋势</h3><span>按月对照销售规模与真实净利润</span></div></div><EChart :option="profitOption" :height="350" /></article>
      <article class="section"><div class="section-head"><div><h3>高周转车型</h3><span>基于历史成交表现</span></div></div>
        <el-table :data="data.high_profit_models || []" size="small">
          <el-table-column prop="model" label="车型" min-width="130" /><el-table-column prop="sale_count" label="成交" width="65" />
          <el-table-column label="均利润" width="110"><template #default="scope"><span class="money-positive">{{ money(scope.row.avg_profit) }}</span></template></el-table-column>
        </el-table>
      </article>
    </div>
    <article class="section"><div class="section-head"><div><h3>慢周转库存</h3><span>优先处理临界和严重超期车辆</span></div></div>
      <el-table :data="data.slow_inventory || []" empty-text="当前没有超期库存">
        <el-table-column prop="car_code" label="车号" width="110" /><el-table-column label="车辆" min-width="180"><template #default="s">{{ s.row.brand }} {{ s.row.model }}</template></el-table-column>
        <el-table-column prop="inventory_days" label="库存天数" width="100" /><el-table-column prop="current_price" label="当前售价" width="120" />
        <el-table-column label="风险" width="90"><template #default="s"><el-tag :type="s.row.risk_level === 'critical' ? 'danger' : 'warning'" effect="light">{{ s.row.risk_level === 'critical' ? '严重' : '预警' }}</el-tag></template></el-table-column>
      </el-table>
    </article>
  </section>
</template>
