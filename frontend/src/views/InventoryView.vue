<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api, query } from '@/api/http'
import { useAuthStore } from '@/stores/auth'
import { useMetaStore } from '@/stores/meta'
import KpiCard from '@/components/KpiCard.vue'

const auth = useAuthStore(), meta = useMetaStore()
const data = ref<any>({ items: [], summary: {} }), loading = ref(false), drawer = ref(false), timeline = ref(false), events = ref<any[]>([])
const filters = reactive({ brand: '', model: '', status: '', risk: '' })
const form = reactive<any>({ car_id: 0, car: '', status: '', current_price: '', remark: '' })
async function load() { loading.value=true; try { data.value=await api(`/api/inventory${query(filters)}`) } catch(e:any){ElMessage.error(e.message)} finally{loading.value=false} }
function edit(item:any){ Object.assign(form,{car_id:item.id,car:`${item.brand} ${item.model}`,status:item.status,current_price:item.current_price,remark:''});drawer.value=true }
async function save(){try{await api(`/api/inventory/${form.car_id}`,{method:'PUT',body:form});ElMessage.success('库存调整已保存');drawer.value=false;await load()}catch(e:any){ElMessage.error(e.message)}}
async function showEvents(item:any){try{const r=await api(`/api/cars/${item.id}/events`);events.value=r.items;timeline.value=true}catch(e:any){ElMessage.error(e.message)}}
onMounted(async()=>{await meta.load();await load()})
</script>

<template>
  <section class="page">
    <div class="page-head"><div><h2>库存管理</h2><p>跟踪库存天数、状态、价格和完整操作轨迹。</p></div><el-button @click="load">刷新库存</el-button></div>
    <div class="kpi-grid"><KpiCard label="当前库存" :value="`${data.summary.inventory_count || 0} 辆`" /><KpiCard label="库存预警" :value="`${data.summary.warning_count || 0} 辆`" tone="amber" /><KpiCard label="严重超期" :value="`${data.summary.critical_count || 0} 辆`" tone="red" /><KpiCard v-if="data.summary.book_margin !== undefined" label="账面利润空间" :value="`¥${Number(data.summary.book_margin || 0).toLocaleString()}`" tone="green" /></div>
    <article class="section"><div class="filter-bar"><el-input v-model="filters.brand" clearable placeholder="品牌" style="width:140px" /><el-input v-model="filters.model" clearable placeholder="车型" style="width:160px" /><el-select v-model="filters.status" clearable placeholder="状态" style="width:130px"><el-option v-for="s in meta.statuses" :key="s" :value="s" /></el-select><el-select v-model="filters.risk" clearable placeholder="风险" style="width:130px"><el-option label="正常" value="normal" /><el-option label="预警" value="warning" /><el-option label="严重" value="critical" /></el-select><el-button type="primary" plain @click="load">筛选</el-button></div>
      <el-table v-loading="loading" :data="data.items" style="margin-top:16px">
        <el-table-column prop="car_code" label="车号" width="110" /><el-table-column label="车辆" min-width="190"><template #default="s"><b>{{s.row.brand}} {{s.row.model}}</b><br><small>{{s.row.year_version || '-'}}</small></template></el-table-column><el-table-column prop="status" label="状态" width="90" /><el-table-column prop="current_price" label="当前售价" width="120" /><el-table-column prop="inventory_days" label="库存天数" width="100" />
        <el-table-column label="风险" width="90"><template #default="s"><el-tag :type="s.row.risk_level==='critical'?'danger':s.row.risk_level==='warning'?'warning':'success'">{{s.row.risk_level==='critical'?'严重':s.row.risk_level==='warning'?'预警':'正常'}}</el-tag></template></el-table-column>
        <el-table-column label="操作" width="135" fixed="right"><template #default="s"><el-button v-if="auth.can('write')" link type="primary" @click="edit(s.row)">调整</el-button><el-button link @click="showEvents(s.row)">轨迹</el-button></template></el-table-column>
      </el-table>
    </article>
    <el-drawer v-model="drawer" title="库存调整" size="min(480px, 94vw)"><el-form label-position="top"><el-form-item label="车辆"><el-input :model-value="form.car" disabled /></el-form-item><el-form-item label="状态"><el-select v-model="form.status" style="width:100%"><el-option v-for="s in meta.statuses.filter((x: string)=>x!=='已售出')" :key="s" :value="s" /></el-select></el-form-item><el-form-item label="当前售价(元)"><el-input v-model="form.current_price" /></el-form-item><el-form-item label="跟进备注"><el-input v-model="form.remark" type="textarea" :rows="4" /></el-form-item></el-form><template #footer><el-button @click="drawer=false">取消</el-button><el-button type="primary" @click="save">保存调整</el-button></template></el-drawer>
    <el-drawer v-model="timeline" title="车辆操作轨迹" size="min(520px, 94vw)"><el-timeline><el-timeline-item v-for="item in events" :key="item.id" :timestamp="item.occurred_at || item.created_at" placement="top"><b>{{item.event_type}}</b><p>{{item.old_value || '-'}} → {{item.new_value || '-'}}</p><small>{{item.operator}} {{item.remark}}</small></el-timeline-item></el-timeline></el-drawer>
  </section>
</template>
