<template>
  <div class="inventory" v-loading="loading">
    <el-alert v-if="failed" type="warning" title="统计读取失败，稍后自动重试" :closable="false" />
    <template v-else-if="modelId">
      <h3>权重参数</h3>
      <WeightFacts v-if="rows.length" :row="rows[0]" />
      <span v-else-if="!loading">当前模型暂无统计</span>
    </template>
    <template v-else>
      <div class="controls">
        <el-radio-group v-model="status" aria-label="模型状态">
          <el-radio-button value="0">启用</el-radio-button>
          <el-radio-button value="1">停用</el-radio-button>
          <el-radio-button v-if="candidateCount" value="candidate">候选 {{ candidateCount }}</el-radio-button>
          <el-radio-button value="">全部</el-radio-button>
        </el-radio-group>
        <el-input v-model="keyword" clearable placeholder="搜索名称、标识、类别或 ID" :prefix-icon="Search" />
        <el-select v-model="format" clearable placeholder="全部格式" aria-label="权重格式">
          <el-option v-for="value in formats" :key="value" :value="value" :label="value" />
        </el-select>
        <el-button :icon="Download" :disabled="!filtered.length" @click="download">导出 CSV</el-button>
      </div>
      <div class="totals">
        <div>筛选权重 / 全部<strong>{{ filtered.length }} <small>/ {{ rows.length }}</small></strong></div>
        <div>参数量合计<strong>{{ totalParams.toLocaleString('zh-CN') }}</strong></div>
        <div>权重文件合计<strong>{{ (totalSize / 2 ** 20).toFixed(1) }} <small>MiB</small></strong></div>
        <div>ONNX / PT<strong>{{ count('ONNX') }} <small>/ {{ count('PT') }}</small></strong></div>
      </div>
      <p v-if="candidateCount" class="sub">已登记 {{ rows.length - candidateCount }} 条，另有 {{ candidateCount }} 个候选版本。T 代表训练任务编号，候选仅用于测试和微调。</p>
      <el-alert v-if="missing" :title="missing + ' 条记录暂无有效参数，参数合计只含已统计模型'" type="warning" :closable="false" />
      <el-table :data="filtered" row-key="id" max-height="50vh" stripe empty-text="未找到匹配的模型">
        <el-table-column type="expand" width="40">
          <template #default="{ row }"><WeightFacts :row="row" /></template>
        </el-table-column>
        <el-table-column prop="id" label="ID" sortable width="88" />
        <el-table-column label="模型 / 标识" min-width="210">
          <template #default="{ row }">
            <strong class="name">{{ row.modelName }}</strong>
            <div class="sub">{{ row.modelKey }}</div>
          </template>
        </el-table-column>
        <el-table-column label="版本" width="122">
          <template #default="{ row }">
            <el-button v-if="row.status === 'candidate'" link type="primary" @click="$emit('version', row.family, row.number)">{{ row.version }} · 查看测试</el-button>
            <span v-else>{{ row.version }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="format" label="格式" width="72" />
        <el-table-column prop="paramCount" label="参数量" sortable width="135" align="right">
          <template #default="{ row }">{{ row.paramCount?.toLocaleString('zh-CN') ?? row.warning }}</template>
        </el-table-column>
        <el-table-column prop="fileSize" label="权重 (MiB)" sortable width="130" align="right">
          <template #default="{ row }">{{ size(row) }}</template>
        </el-table-column>
        <el-table-column prop="input" label="输入宽 × 高" width="130" align="center" />
        <el-table-column label="类别数" sortable :sort-by="row => row.names?.length ?? -1" width="100" align="right">
          <template #default="{ row }">{{ row.names?.length ?? '—' }}</template>
        </el-table-column>
        <el-table-column label="状态" width="70" align="center">
          <template #default="{ row }"><el-tag :type="row.status === 'candidate' ? 'warning' : row.status === '0' ? 'success' : 'info'" size="small">{{ statusLabel(row) }}</el-tag></template>
        </el-table-column>
      </el-table>
      <p class="sub">展开行查看类别和参数。ONNX 统计初始化张量元素，PT 统计网络参数，两种口径存在差异。按模型记录求和，文件大小不代表显存占用。</p>
    </template>
    <p class="sub">
      后台每 20 秒检查权重变化，页面自动刷新。
      <span v-if="scannedAt">统计最近更新于 {{ new Date(scannedAt).toLocaleString('zh-CN') }}</span>
    </p>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import { Search, Download } from '@element-plus/icons-vue'
import { modelApi } from '../../../api/ai'
import WeightFacts from './WeightFacts.vue'

defineEmits(['version'])
const statusLabel = r => r.status === 'candidate' ? '候选' : r.status === '0' ? '启用' : '停用'
const props = defineProps({ modelId: Number })
const loading = ref(true)
const failed = ref(false)
const rows = ref([])
const candidateCount = computed(() => rows.value.filter(r => r.status === 'candidate').length)
const status = ref('0')
const format = ref('')
const keyword = ref('')
const scannedAt = ref('')
const formats = computed(() => [...new Set(rows.value.map(row => row.format).filter(Boolean))])
const filtered = computed(() => {
  const search = keyword.value.trim().toLowerCase()
  return rows.value.filter(r => (!status.value || r.status === status.value) &&
    (!format.value || r.format === format.value) &&
    (!search || [r.id, r.modelName, r.modelKey, r.category, r.version, r.training?.jobId, ...(r.names || [])]
      .some(value => String(value ?? '').toLowerCase().includes(search))))
})
const totalParams = computed(() => filtered.value.reduce((n, r) => n + (r.paramCount ?? 0), 0))
const totalSize = computed(() => filtered.value.reduce((n, r) => n + (r.fileSize ?? 0), 0))
const missing = computed(() => filtered.value.filter(r => r.warning).length)
const count = type => filtered.value.filter(r => r.format === type).length
const size = row => row.fileSize == null ? '—' : (row.fileSize / 2 ** 20).toFixed(2)

let timer
let disposed = false
let lastResponse

async function refresh() {
  if (disposed) return
  try {
    if (!loading.value && document.hidden) return
    const { data } = await modelApi.kyeeaiParameters(props.modelId)
    if (disposed) return
    failed.value = false
    const response = JSON.stringify(data)
    if (response !== lastResponse) {
      rows.value = [...data.rows, ...(data.candidates || [])]
      scannedAt.value = data.scannedAt
      lastResponse = response
    }
  } catch {
    failed.value = true
  } finally {
    loading.value = false
    if (!disposed) timer = setTimeout(refresh, failed.value ? 30000 : 10000)
  }
}

onMounted(refresh)
onBeforeUnmount(() => {
  disposed = true
  clearTimeout(timer)
})

function csvCell(value) {
  let text = String(value ?? '').replace(/[\r\n]+/g, ' ')
  if (/^\s*[=+@-]/.test(text)) text = "'" + text
  return '"' + text.replaceAll('"', '""') + '"'
}
function download() {
  const lines = [['ID','模型名称','标识','分类','状态','版本','格式','参数量','权重字节','输入宽×高','类别数','类别','统计说明']]
  for (const r of filtered.value) {
    lines.push([r.id, r.modelName, r.modelKey, r.category, statusLabel(r), r.version,
      r.format, r.paramCount, r.fileSize, r.input, r.names?.length, r.names?.join('、'),
      r.warning || (r.format === 'PT' ? '网络参数' : '初始化张量元素')])
  }
  const csv = lines.map(line => line.map(csvCell).join(',')).join('\r\n')
  const url = URL.createObjectURL(new Blob(['\uFEFF', csv], { type: 'text/csv;charset=utf-8' }))
  const a = document.createElement('a')
  a.href = url
  a.download = 'kyeeai-模型参数.csv'
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
</script>

<style scoped>
.inventory { min-height:80px; margin-bottom:16px; color:#29475d; font-variant-numeric:tabular-nums }
h3 { margin:0 0 10px; font-size:15px }
.controls { display:flex; gap:12px; flex-wrap:wrap; align-items:center }
.controls .el-input { width:280px; max-width:100% }
.controls .el-select { width:136px }
.totals { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); margin:16px 0; background:#f1f8fc; border-radius:10px }
.totals div { padding:14px 16px; font-size:13px }
.totals strong { display:block; color:#11486a; font-size:clamp(16px,2vw,22px); margin-top:6px }
small,.sub { color:#596f85; font-weight:400 }
.sub { font-size:12px; margin-bottom:2px }
.name { font-weight:600; overflow-wrap:anywhere }
@media(max-width:760px){ .totals { grid-template-columns:repeat(2,1fr) } }
</style>
