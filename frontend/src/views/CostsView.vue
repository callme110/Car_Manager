<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api } from '@/api/http'
import { useAuthStore } from '@/stores/auth'
import { useMetaStore } from '@/stores/meta'
import KpiCard from '@/components/KpiCard.vue'

const auth=useAuthStore(),meta=useMetaStore(),items=ref<any[]>([]),cars=ref<any[]>([]),total=ref(0),drawer=ref(false),loading=ref(false)
const blank=()=>({id:0,car_id:undefined as number|undefined,cost_type:'整备维修',cost_amount:'',cost_date:new Date().toISOString().slice(0,10),remark:''})
const form=reactive<any>(blank())
async function load(){loading.value=true;try{const [c,d]=await Promise.all([api('/api/cars'),api('/api/costs')]);cars.value=c.items;items.value=d.items;total.value=d.total_amount}finally{loading.value=false}}
function open(row?:any){Object.assign(form,blank(),row||{});drawer.value=true}
async function save(){try{const path=form.id?`/api/costs/${form.id}`:`/api/cars/${form.car_id}/costs`;await api(path,{method:form.id?'PUT':'POST',body:form});ElMessage.success('成本记录已保存');drawer.value=false;await load()}catch(e:any){ElMessage.error(e.message)}}
async function remove(row:any){try{await ElMessageBox.confirm('确认删除该成本记录？','删除成本',{type:'warning'});await api(`/api/costs/${row.id}`,{method:'DELETE'});await load()}catch(e:any){if(e!=='cancel'&&e!=='close')ElMessage.error(e.message)}}
onMounted(async()=>{await meta.load();await load()})
</script>
<template><section class="page"><div class="page-head"><div><h2>车辆成本</h2><p>整备、维修、保险等费用统一归集到车辆。</p></div><el-button v-if="auth.can('write')" type="primary" @click="open()">新增成本</el-button></div><div class="kpi-grid"><KpiCard label="成本记录" :value="`${items.length} 条`"/><KpiCard label="成本合计" :value="`¥${Number(total).toLocaleString()}`" tone="amber" /></div><article class="section"><el-table v-loading="loading" :data="items"><el-table-column prop="cost_date" label="日期" width="110"/><el-table-column label="车辆" min-width="190"><template #default="s">{{s.row.car_code}} · {{s.row.brand}} {{s.row.model}}</template></el-table-column><el-table-column prop="cost_type" label="类型" width="110"/><el-table-column prop="cost_amount" label="金额" width="120"/><el-table-column prop="remark" label="备注" min-width="160"/><el-table-column label="操作" width="130"><template #default="s"><el-button link type="primary" @click="open(s.row)">编辑</el-button><el-button v-if="auth.can('delete')" link type="danger" @click="remove(s.row)">删除</el-button></template></el-table-column></el-table></article><el-drawer v-model="drawer" :title="form.id?'编辑成本':'新增成本'" size="min(460px,94vw)"><el-form label-position="top"><el-form-item label="车辆" required><el-select v-model="form.car_id" filterable :disabled="Boolean(form.id)" style="width:100%"><el-option v-for="c in cars" :key="c.id" :label="`${c.car_code} · ${c.brand} ${c.model}`" :value="c.id"/></el-select></el-form-item><el-form-item label="成本类型"><el-select v-model="form.cost_type" style="width:100%"><el-option v-for="t in meta.costTypes" :key="t" :value="t"/></el-select></el-form-item><el-form-item label="金额(元)" required><el-input v-model="form.cost_amount"/></el-form-item><el-form-item label="发生日期"><el-date-picker v-model="form.cost_date" value-format="YYYY-MM-DD" style="width:100%"/></el-form-item><el-form-item label="备注"><el-input v-model="form.remark" type="textarea" :rows="3"/></el-form-item></el-form><template #footer><el-button @click="drawer=false">取消</el-button><el-button type="primary" @click="save">保存</el-button></template></el-drawer></section></template>
