<template>
  <div v-if="options.length || failed" class="samples">
    <template v-if="failed">
      验证图列表加载失败
      <el-button link type="primary" @click="load">重试</el-button>
    </template>
    <template v-else>
      <span>项目验证图</span>
      <el-select v-model="selected" aria-label="验证集版本" :disabled="locked" @change="position = 1">
        <el-option v-for="a in options" :key="a.id" :value="a.id"
          :label="a.family + ' v' + a.version + ' · #' + a.id + (linked.has(a.id) ? '（模型关联）' : '')" />
      </el-select>
      <el-input-number v-model="position" :disabled="locked" :min="1" :max="count" :precision="0"
        aria-label="验证图序号" controls-position="right" />
      <span>/ {{ count }} 张</span>
      <el-button type="primary" plain :disabled="locked || !position" :loading="loading" @click="pick">载入验证图</el-button>
    </template>
  </div>
</template>

<script setup>
import { computed, onMounted, onBeforeUnmount, ref } from 'vue'
import request from '../../../api/request'

const props = defineProps({ dag: Object, disabled: Boolean })
const emit = defineEmits(['pick', 'busy'])
const options = ref([])
const selected = ref()
const linked = ref(new Set())
const position = ref(1)
const loading = ref(false)
const failed = ref(false)
const locked = computed(() => props.disabled || loading.value)
const count = computed(() => options.value.find(a => a.id === selected.value)?.info.counts.val || 1)
const base = '/ai/projects/' + props.dag.projectId
const controller = new AbortController()

async function load() {
  failed.value = false
  try {
    const { data } = await request.get(base, { signal: controller.signal })
    const models = new Set(props.dag.nodes.map(n => n.config?.releaseId).filter(Boolean))
    linked.value = new Set(data.assets.filter(a => a.kind === 'model' && a.project === props.dag.projectId &&
      models.has(a.id)).map(a => a.info?.snapshotId))
    options.value = data.assets.filter(a => a.kind === 'data' && a.project === props.dag.projectId &&
      a.rights.includes('download') && a.info?.counts?.val > 0)
    selected.value = options.value.find(a => linked.value.has(a.id))?.id ?? options.value[0]?.id
  } catch {
    if (!controller.signal.aborted) failed.value = true
  }
}

async function pick() {
  if (!position.value || locked.value) return
  loading.value = true
  emit('busy', true)
  try {
    const blob = await request.get(base + '/data/' + selected.value + '/validation/' + position.value, {
      responseType: 'blob', signal: controller.signal,
    })
    if (controller.signal.aborted) return
    const suffix = blob.type.split('/')[1] || 'jpg'
    emit('pick', new File([blob], '验证集 #' + selected.value + ' · 第 ' + position.value + ' 张.' + suffix, { type: blob.type }))
  } catch {
    // The API interceptor shows the server error. Keep the last valid input and its result.
  } finally {
    loading.value = false
    emit('busy', false)
  }
}

onMounted(load)
onBeforeUnmount(() => controller.abort())
</script>

<style scoped>
.samples { display:flex; align-items:center; gap:8px; flex-wrap:wrap; color:var(--test-muted); font-size:13px }
.samples .el-select { flex:1; min-width:min(210px,100%) }
.samples .el-input-number { width:104px }
</style>
