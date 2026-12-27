<template>
  <div v-if="projects.length > 1" class="work-project">
    <span>项目</span>
    <el-select aria-label="当前项目" :model-value="selected" filterable placeholder="选择工作项目"
               :disabled="switching" @change="choose" @visible-change="open">
      <el-option v-for="p in projects" :key="p.id" :label="p.name+' · #'+p.id" :value="p.id"/>
    </el-select>
  </div>
</template>
<script setup>
import { computed, inject, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessageBox, ElMessage } from 'element-plus'
import request from '../api/request'
import { useUserStore } from '../store/user'
import { readDraft } from '../views/ai/edge/delivery'
import { observeProject, preferredProject, rememberProject, switchDestination } from '../views/ai/projects/history'

const store = useUserStore(), route = useRoute(), router = useRouter()
const emit = defineEmits(['reload'])
const org = store.contextOrgId, revision = store.contextRevision
const home = inject('customerHomeProjects', ref([]))
const options = ref([]), switching = ref(false), selected = ref(null)
const projects = computed(() => route.name === 'home' ? home.value : options.value)
let requestId = 0, disposed = false

function current() {
  return !disposed && store.contextRevision === revision && store.contextOrgId === org
}
async function load() {
  const id = ++requestId
  try {
    const {data} = await request.get('/ai/projects/accounts')
    if (!current() || id !== requestId) return null
    const rows = data.customers.find(c => c.id === org)?.projects || []
    options.value = rows
    return rows
  } catch {
    if (current() && id === requestId) options.value = []
    return null
  }
}
watch(() => route.name, name => {
  if (name !== 'home') load()
}, {immediate:true})
watch([projects, () => route.query.project], ([rows, raw]) => {
  selected.value = raw == null ? preferredProject(store, rows)?.id : rows.find(p => String(p.id) === raw)?.id
}, {immediate:true})
// Some project pages change their local selector without changing the URL.
const stop = observeProject(store, id => {
  if (current() && projects.value.some(p => p.id === id)) selected.value = id
})
onBeforeUnmount(() => { disposed = true; stop() })
function open(visible) {
  if (visible && route.name !== 'home') load()
}

async function choose(id) {
  if (switching.value || selected.value === id) return
  const old = selected.value, page = route.fullPath
  switching.value = true
  try {
    const draft = old && store.hasPerm('ai:edge:deliver') && readDraft(store, org, old)
    if (draft) {
      const yes = await ElMessageBox.confirm(
        '原项目的下发草稿会保留在此浏览器。返回原项目后可继续办理，切换不会提交订单。',
        '切换工作项目？', {confirmButtonText:'保留草稿并切换', cancelButtonText:'留在当前项目'}
      ).catch(() => false)
      if (!yes) return
    }
    // Recheck membership after the confirmation, before dropping any route context.
    const latest = await load()
    if (!current() || page !== route.fullPath || !latest) return
    const destination = switchDestination(route, org, id, latest)
    if (!destination) return ElMessage.warning('此项目已不可访问，请刷新页面或联系项目负责人。')
    const previous = route.name
    const failure = await router.push(destination)
    if (failure || !current() || route.name !== destination.name || route.query.project !== String(id)) return
    selected.value = id
    rememberProject(store, id, 0)
    // These pages read their project during setup. Their navigation guards run before this reload.
    if (previous === route.name && ['resources','aiBuilds','publications','aiApplications'].includes(previous))
      emit('reload')
  } finally {
    switching.value = false
  }
}
</script>
<style scoped>
.work-project { display:flex; align-items:center; flex-shrink:0; gap:8px; margin:0 14px 0 auto;
  font-size:13px; color:var(--el-text-color-regular) }
.work-project .el-select { width:clamp(140px,15vw,220px); min-width:0 }
@media(max-width:920px) { .work-project .el-select { flex:1 } }
</style>
