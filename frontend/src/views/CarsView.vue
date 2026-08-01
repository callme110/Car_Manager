<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api, query } from '@/api/http'
import { useAuthStore } from '@/stores/auth'
import { useMetaStore } from '@/stores/meta'

const auth = useAuthStore(), meta = useMetaStore()
const items = ref<any[]>([]), loading = ref(false), drawer = ref(false), saving = ref(false)
const filters = reactive({ keyword: '', brand: '', status: '' })
const emptyForm = () => ({ id: 0, car_code: '', brand: '', model: '', year_version: '', license_year: undefined as number | undefined, mileage: undefined as number | undefined, color: '', energy_type: '汽油', first_registration_month: '', city: '', transfer_count: 0, condition_level: '', accident_level: '无事故', purchase_date: new Date().toISOString().slice(0, 10), purchase_price: '', expected_price: '', current_price: '', source_channel: '', status: '整备中', remark: '' })
const form = reactive<any>(emptyForm())

async function load() { loading.value = true; try { const data = await api(`/api/cars${query(filters)}`); items.value = data.items } catch (e: any) { ElMessage.error(e.message) } finally { loading.value = false } }
function open(item?: any) { Object.assign(form, emptyForm(), item || {}); drawer.value = true }
async function save() { saving.value = true; try { const path = form.id ? `/api/cars/${form.id}` : '/api/cars'; await api(path, { method: form.id ? 'PUT' : 'POST', body: form }); ElMessage.success(form.id ? '车辆信息已更新' : '车辆已建档'); drawer.value = false; await load() } catch (e: any) { ElMessage.error(e.message) } finally { saving.value = false } }
async function remove(item: any) { try { await ElMessageBox.confirm(`确认删除 ${item.brand} ${item.model}？`, '删除车辆', { type: 'warning' }); await api(`/api/cars/${item.id}`, { method: 'DELETE' }); ElMessage.success('车辆已删除'); await load() } catch (e: any) { if (e !== 'cancel' && e !== 'close') ElMessage.error(e.message) } }
onMounted(async () => { await meta.load(); await load() })
</script>

<template>
  <section class="page">
    <div class="page-head"><div><h2>车辆档案</h2><p>统一维护车辆基础信息、车况与采购价格。</p></div><el-button v-if="auth.can('write')" type="primary" @click="open()">新增车辆</el-button></div>
    <article class="section"><div class="filter-bar"><el-input v-model="filters.keyword" clearable placeholder="搜索车号、品牌或车型" style="width:240px" @keyup.enter="load" /><el-input v-model="filters.brand" clearable placeholder="品牌" style="width:140px" /><el-select v-model="filters.status" clearable placeholder="状态" style="width:140px"><el-option v-for="s in meta.statuses" :key="s" :value="s" /></el-select><el-button @click="load">查询</el-button></div>
      <el-table v-loading="loading" :data="items" style="margin-top:16px">
        <el-table-column prop="car_code" label="车号" width="112" /><el-table-column label="车辆" min-width="210"><template #default="s"><b>{{ s.row.brand }} {{ s.row.model }}</b><br><small>{{ s.row.year_version || '-' }} · {{ s.row.color || '-' }}</small></template></el-table-column>
        <el-table-column prop="mileage" label="里程(km)" width="100" /><el-table-column prop="purchase_date" label="入库日期" width="110" /><el-table-column prop="current_price" label="当前售价" width="120" /><el-table-column prop="status" label="状态" width="90" /><el-table-column prop="inventory_days" label="库存天数" width="100" />
        <el-table-column label="操作" width="140" fixed="right"><template #default="s"><el-button link type="primary" @click="open(s.row)">查看/编辑</el-button><el-button v-if="auth.can('delete')" link type="danger" @click="remove(s.row)">删除</el-button></template></el-table-column>
      </el-table>
    </article>
    <el-drawer v-model="drawer" :title="form.id ? '编辑车辆档案' : '新增车辆档案'" size="min(720px, 94vw)">
      <el-form label-position="top" class="form-grid">
        <el-form-item label="品牌" required><el-input v-model="form.brand" /></el-form-item><el-form-item label="车型" required><el-input v-model="form.model" /></el-form-item>
        <el-form-item label="年款"><el-input v-model="form.year_version" placeholder="如 2020款 2.0G" /></el-form-item><el-form-item label="上牌年份"><el-input-number v-model="form.license_year" :controls="false" style="width:100%" /></el-form-item>
        <el-form-item label="里程(km)"><el-input-number v-model="form.mileage" :min="0" :controls="false" style="width:100%" /></el-form-item><el-form-item label="颜色"><el-input v-model="form.color" /></el-form-item>
        <el-form-item label="能源类型"><el-select v-model="form.energy_type" style="width:100%"><el-option v-for="s in ['汽油','柴油','油电混合','插电混动','纯电']" :key="s" :value="s" /></el-select></el-form-item><el-form-item label="首次上牌月份"><el-date-picker v-model="form.first_registration_month" type="month" value-format="YYYY-MM" style="width:100%" /></el-form-item>
        <el-form-item label="所在城市"><el-input v-model="form.city" /></el-form-item><el-form-item label="过户次数"><el-input-number v-model="form.transfer_count" :min="0" style="width:100%" /></el-form-item>
        <el-form-item label="车况等级"><el-input v-model="form.condition_level" placeholder="优秀 / 良好 / 一般" /></el-form-item><el-form-item label="事故等级"><el-select v-model="form.accident_level" style="width:100%"><el-option v-for="s in ['无事故','轻微事故','一般事故','重大事故']" :key="s" :value="s" /></el-select></el-form-item>
        <el-form-item label="购入日期" required><el-date-picker v-model="form.purchase_date" value-format="YYYY-MM-DD" style="width:100%" /></el-form-item><el-form-item label="车辆状态"><el-select v-model="form.status" style="width:100%"><el-option v-for="s in meta.statuses.filter((x: string) => x !== '已售出')" :key="s" :value="s" /></el-select></el-form-item>
        <el-form-item label="购入价格(元)" required><el-input v-model="form.purchase_price" /></el-form-item><el-form-item label="预计售价(元)"><el-input v-model="form.expected_price" /></el-form-item>
        <el-form-item label="当前售价(元)"><el-input v-model="form.current_price" /></el-form-item><el-form-item label="来源渠道"><el-input v-model="form.source_channel" /></el-form-item>
        <el-form-item label="备注" class="span-2"><el-input v-model="form.remark" type="textarea" :rows="3" /></el-form-item>
      </el-form>
      <template #footer><el-button @click="drawer=false">取消</el-button><el-button v-if="auth.can('write')" type="primary" :loading="saving" @click="save">保存车辆</el-button></template>
    </el-drawer>
  </section>
</template>

<style scoped>
.form-grid { display:grid; grid-template-columns:1fr 1fr; column-gap:18px; }.span-2 { grid-column:1 / -1; }
@media(max-width:600px){.form-grid{grid-template-columns:1fr}.span-2{grid-column:auto}}
</style>
