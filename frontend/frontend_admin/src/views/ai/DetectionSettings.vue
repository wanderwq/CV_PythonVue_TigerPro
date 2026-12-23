<template>
  <div v-if="loading" class="hint">正在读取推理设置…</div>
  <div v-else-if="failed" class="hint">未能读取推理设置 <el-button link type="primary" @click="load">重试</el-button></div>
  <div v-else-if="opts" class="settings">
    <div class="bar">
      <el-radio-group v-model="opts.mode" size="small" aria-label="推理模式">
        <el-radio-button value="standard">标准模式</el-radio-button>
        <el-radio-button value="fixed">固定尺寸</el-radio-button>
        <el-radio-button value="smart">智能补检</el-radio-button>
      </el-radio-group>
      <el-button v-if="smart" link type="primary" @click="expanded = !expanded">{{ expanded ? '收起参数' : '推理参数' }}</el-button>
      <el-button v-permission="job ? 'ai:training:edit' : 'ai:model:edit'" size="small"
        :disabled="!!error || !dirty" :loading="saving" @click="save">保存为默认</el-button>
    </div>
    <div class="hint">
      {{ smart ? [opts.mainSize, ...opts.fallbackSizes].join(' → ') + ' · 整图无检出时依次补检' : fixed ? '按指定边长等比缩放并补边，单次检测，按类别抑制重叠框' : '使用模型原有输入尺寸' }}
      <span v-if="dirty"> · 本次修改尚未保存</span>
    </div>
    <div class="grid">
      <label>正常阈值
        <el-input-number v-model="opts.confidence" size="small" :min="0.02" :max="1" :step="0.01" :precision="2" />
      </label>
      <template v-if="fixed || (smart && expanded)">
        <label>主检测尺寸
          <el-select v-model="opts.mainSize" size="small">
            <el-option v-for="s in sizes" :key="s" :value="s" :label="String(s)" />
          </el-select>
        </label>
        <label v-if="fixed">NMS IoU
          <el-input-number v-model="opts.iou" size="small" :min="0.01" :max="1" :step="0.05" :precision="2" />
        </label>
      </template>
      <template v-if="smart && expanded">
        <label class="wide">补检顺序
          <el-select v-model="opts.fallbackSizes" multiple :multiple-limit="3" size="small" placeholder="依次选择 1 至 3 个尺寸">
            <el-option v-for="s in sizes" :key="s" :value="s" :label="String(s)" :disabled="s === opts.mainSize" />
          </el-select>
        </label>
        <label>显示疑似目标 <el-switch v-model="opts.showSuspects" size="small" /></label>
        <label>疑似阈值
          <el-input-number v-model="opts.suspectConfidence" size="small" :disabled="!opts.showSuspects" :min="0.01" :max="0.99" :step="0.01" :precision="2" />
        </label>
        <label>跨类别去重 <el-switch v-model="opts.crossClass" size="small" /></label>
        <label>重复框 IoU
          <el-input-number v-model="opts.iou" size="small" :disabled="!opts.crossClass" :min="0.01" :max="1" :step="0.05" :precision="2" />
        </label>
      </template>
    </div>
    <div v-if="error" class="hint error">{{ error }}</div>
    <div v-else-if="expanded && smart" class="hint">最后一次仍无正式结果时，疑似目标仅用黄色虚线标出，不计数、不告警。</div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import request from '../../api/request'

const props = defineProps({ id: { type: Number, required: true }, job: Boolean })
const endpoint = (props.job ? '/ai/training/jobs/' : '/ai/model/') + props.id + '/image-settings'
const opts = ref(null)
const saved = ref('')
const loading = ref(true)
const saving = ref(false)
const failed = ref(false)
const expanded = ref(false)
const sizes = Array.from({ length: 31 }, (_, i) => 320 + i * 32)
const fixed = computed(() => opts.value?.mode === 'fixed')
const smart = computed(() => opts.value?.mode === 'smart')
const dirty = computed(() => JSON.stringify(opts.value) !== saved.value)
const error = computed(() => {
  const o = opts.value
  if (!o) return ''
  if (!Number.isFinite(o.confidence)) return '请填写正常阈值'
  if (![o.suspectConfidence, o.iou].every(Number.isFinite)) return '请填写所有阈值'
  if (smart.value && (!o.fallbackSizes.length || o.fallbackSizes.includes(o.mainSize))) return '请选择至少一个与主检测尺寸不同的补检尺寸'
  if (smart.value && o.showSuspects && o.suspectConfidence >= o.confidence) return '请展开推理参数，将疑似阈值设得比正常阈值低'
  return ''
})
async function load() {
  loading.value = true
  failed.value = false
  try {
    const { data } = await request.get(endpoint)
    opts.value = data
    saved.value = JSON.stringify(data)
  } catch { failed.value = true }
  finally { loading.value = false }
}
async function save() {
  saving.value = true
  const snapshot = JSON.stringify(opts.value)
  try {
    await request.put(endpoint, JSON.parse(snapshot))
    saved.value = snapshot
    ElMessage.success('已保存当前' + (props.job ? '任务' : '模型') + '的图片推理设置')
  } finally { saving.value = false }
}
function append(fd) {
  if (loading.value || failed.value || error.value) {
    ElMessage.warning(error.value || '请先读取推理设置')
    return false
  }
  if (opts.value) fd.append('inferenceOptions', JSON.stringify(opts.value))
  return true
}
onMounted(load)
defineExpose({ append, ready: computed(() => !loading.value && !failed.value && !error.value),
  supported: computed(() => !!opts.value), confidence: computed(() => opts.value?.confidence) })
</script>

<style scoped>
.settings { margin: 0 0 12px; background: var(--el-fill-color-lighter); padding: 12px; border: 1px solid var(--el-border-color-light); border-radius: 8px; }
.bar { display:flex; align-items:center; gap:8px; flex-wrap:wrap; }
.bar .el-button { margin-left:0; }
.grid { display:grid; grid-template-columns: repeat(auto-fit,minmax(min(174px,100%),1fr)); gap:9px 16px; margin-top:9px; }
.grid label { font-size: 13px; display:flex; align-items:center; justify-content:space-between; gap:4px; white-space:nowrap; }
.grid .el-input-number, .grid .el-select { width: 108px; }
.grid .wide { grid-column: 1 / -1; justify-content:flex-start; gap:12px; }
.grid .wide .el-select { width:min(340px,100%); min-width:0; }
.hint { margin:7px 0 4px; color:var(--el-text-color-secondary); font-size:12px; line-height:1.5; }
.error { color:var(--el-color-danger); }
</style>
