<template>
  <section class="guide">
    <nav aria-label="训练步骤">
      <button v-for="(title,i) in steps" :key="title" :aria-current="step===i?'step':undefined"
        :class="{past:step>i}" :disabled="busy || i>limit" @click="go(i)">
        <b>{{ i+1 }}</b>{{ title }}
      </button>
    </nav>
    <div v-if="failed" class="empty">加载失败 <el-button @click="init">重试</el-button></div>
    <el-skeleton v-else-if="loading" :rows="6" animated />
    <template v-else>
      <header>
        <div>
          <h2>{{ headings[step] }}</h2>
          <p v-if="step && dataset">{{ dataset.name }}　{{ dataset.classNames?.length || 0 }} 个类别
            <template v-if="step>=3">　/　{{ job?.jobName }}</template>
          </p>
        </div>
        <el-button v-if="step" link type="primary" :disabled="busy" @click="go(0)">更换数据集</el-button>
      </header>
      <div v-if="step===0" class="source">
        <div class="form">
          <label>选择数据集</label>
          <div class="line">
            <el-select :model-value="dataset?.id" filterable :disabled="busy" placeholder="选择已有数据集" @change="selectDataset">
              <el-option v-for="d in datasets" :key="d.id" :label="d.name" :value="d.id" />
            </el-select>
            <el-button v-permission="'ai:training:add'" icon="Plus" :disabled="busy" @click="emit('dataset')">新建数据集</el-button>
          </div>
          <template v-if="dataset">
            <p>{{ dataset.format }}　{{ dataset.classNames?.length || 0 }} 个类别　{{ ready ? '已构建' : '待构建' }}</p>
            <div v-if="ready" class="numbers">
              <div><span>训练集</span><b>{{ dataset.trainCount }} 张</b></div>
              <div><span>验证集</span><b>{{ dataset.valCount }} 张</b></div>
            </div>
            <p class="classes">{{ dataset.classNames?.join('、') || '构建时从标注文件读取类别，或手动配置类别。' }}</p>
            <el-button v-permission="'ai:training:edit'" :disabled="busy" link type="primary" @click="emit('dataset',dataset)">编辑数据集</el-button>
            <el-button link type="primary" @click="emit('preview',dataset)">预览样本</el-button>
          </template>
          <p v-else>上传前先新建数据集，选择格式并填写类别。已上传的项目可以直接继续。</p>
        </div>
        <div class="upload">
          <template v-if="dataset && dataset.format!=='import'">
            <input hidden ref="picker" type="file" multiple accept=".jpg,.jpeg,.png,.webp,.bmp,.zip,.yaml,.yml,.xml,.txt,.json" @change="upload" />
            <el-icon :size="38"><UploadFilled /></el-icon>
            <h3>{{ ready ? '已有数据，可直接继续' : '上传图片、标注或压缩包' }}</h3>
            <p>{{ uploadNote || '支持批量选择文件。追加数据后请重新构建。' }}</p>
            <el-button v-permission="'ai:training:add'" :loading="busy" @click="picker.click()">选择文件上传</el-button>
            <el-button v-permission="'ai:training:add'" :disabled="busy" @click="emit('extract',dataset)">视频抽帧</el-button>
          </template>
          <p v-else>{{ dataset ? '使用服务器目录，下一步检查并构建数据集。' : '选择数据集后可上传文件' }}</p>
        </div>
      </div>

      <template v-else-if="step===1">
        <div class="note">
          <span>{{ ready ? '数据集已构建，可检查标注或继续训练。' : '保存标注后构建数据集，生成训练集和验证集。' }}</span>
          <el-button v-if="dataset.format!=='import'" v-permission="'ai:training:edit'" :disabled="busy || annotator?.dirty" link @click="emit('dataset',dataset)">编辑类别</el-button>
          <el-button v-permission="'ai:training:edit'" :disabled="annotator?.dirty" :loading="busy" type="primary" plain @click="build">{{ ready?'重新构建':'构建数据集' }}</el-button>
        </div>
        <Annotate v-if="dataset.format!=='import' && dataset.classNames?.length" ref="annotator" :key="dataset.id"
          locked :initial-dataset-id="dataset.id" @saved="markDirty" />
        <div v-else class="empty">
          <p>{{ dataset.format==='import' ? '服务器目录使用外部标注，可在此预览并构建。' : '请先配置类别，或通过构建从已有标注中读取类别。' }}</p>
          <el-button @click="emit('preview',dataset)">预览样本</el-button>
        </div>
      </template>

      <template v-else-if="step===2">
        <div class="line">
          <el-select :model-value="job?.id" placeholder="选择本数据集的训练任务" filterable :disabled="busy" @change="selectJob">
            <el-option v-for="j in choices" :key="j.id" :label="j.jobName + ' · '+ statusLabel[j.status]" :value="j.id" />
          </el-select>
          <el-button v-permission="'ai:training:add'" icon="Plus" type="primary" :disabled="busy" @click="emit('job',dataset)">配置新任务</el-button>
        </div>
        <div v-if="job" class="job">
          <h3>{{ job.jobName }}　<el-tag>{{ job.queued ? '排队中' : statusLabel[job.status] }}</el-tag></h3>
          <p>基座模型　{{ job.baseModel }}</p>
          <p>训练轮次　{{ job.currentEpoch || 0 }} / {{ job.totalEpochs }}　　设备　{{ device }}</p>
          <el-progress :percentage="job.status==='done'?100:Math.min(100,Math.max(0,job.progress||0))" :status="job.status==='done'?'success':undefined" />
          <p v-if="job.errorMessage">{{ job.errorMessage }}</p>
          <div class="actions">
            <el-button v-if="!job.queued && !job.currentEpoch && ['pending','failed','cancelled'].includes(job.status)" v-permission="'ai:training:edit'"
              type="primary" :disabled="checking" :loading="busy" @click="start">启动训练</el-button>
            <el-button v-permission="'ai:training:edit'" v-if="job.currentEpoch && ['failed','cancelled'].includes(job.status)" @click="emit('resume',job)">断点续训</el-button>
            <el-button :disabled="busy" @click="emit('monitor',job)">查看训练详情</el-button>
            <el-button icon="Refresh" :disabled="busy" @click="refreshJob">刷新</el-button>
          </div>
        </div>
        <div v-else class="empty">还没有训练任务。先配置参数，保存后由你手动启动。</div>
      </template>

      <template v-else-if="step===3">
        <h3>{{ validation?.status==='done' ? '验证集评估结果' : '训练记录中的最新指标' }}</h3>
        <div class="numbers">
          <div v-for="[label,value] in metrics" :key="label"><span>{{ label }}</span><b>{{ value }}</b></div>
        </div>
        <div class="actions">
          <el-button v-permission="'ai:training:query'" type="primary" plain :disabled="busy || checking" :loading="evaluating" @click="evaluate">{{ evaluating?'正在评估':validation?.status==='done'?'重新评估':'运行验证集评估' }}</el-button>
          <el-button :disabled="busy" @click="emit('monitor',job)">图片测试与训练曲线</el-button>
        </div>
        <p v-if="validation?.status==='error'" role="alert">{{ validation.error || '评估失败，请重试' }}</p>
        <p v-else>确认指标满足要求后再部署。验证集指标不能代替独立测试集结果。</p>
        <el-checkbox v-model="approved" :disabled="checking || evaluating || !hasMetrics">我已核对当前任务的评估结果</el-checkbox>
      </template>

      <template v-else-if="step===4">
        <el-result v-if="job.outputModelId" icon="success" :title="'模型已注册 · #'+job.outputModelId" sub-title="可在算法工坊中上传图片测试。">
          <template #extra><el-button type="primary" @click="router.push({path:'/ai/workshop',query:{modelId:job.outputModelId}})">去算法工坊测试</el-button></template>
        </el-result>
        <el-form v-else label-position="top" class="deploy">
          <p>将当前任务的最佳权重注册为新模型，原模型保留。</p>
          <el-form-item label="模型名称"><el-input v-model="form.modelName" maxlength="100" /></el-form-item>
          <el-form-item label="模型标识"><el-input v-model="form.modelKey" placeholder="唯一英文标识" maxlength="64" /></el-form-item>
          <el-form-item label="分类"><el-input v-model="form.category" /></el-form-item>
          <el-button v-permission="'ai:training:edit'" type="primary" :disabled="checking" :loading="busy" @click="deploy">确认部署到模型库</el-button>
        </el-form>
      </template>
      <p v-if="step===1 && annotator?.dirty" role="status">请先保存当前图片的标注，再切换图片或构建数据集。</p>
      <footer>
        <el-button v-if="step>0" :disabled="busy" @click="go(step-1)">上一步</el-button>
        <el-button v-if="step===0 && ready" :disabled="busy" @click="go(2)">使用已构建数据训练</el-button>
        <el-button v-if="step<4" type="primary" :disabled="busy || step>=limit" @click="go(step+1)">下一步 · {{ steps[step+1] }} <el-icon><ArrowRight /></el-icon></el-button>
        <el-button v-else-if="job?.outputModelId" @click="go(0)">返回数据选择</el-button>
      </footer>
    </template>
  </section>
</template>

<script setup>
import { computed, ref, watch, onMounted, onBeforeUnmount } from 'vue'
import { useRouter, onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { UploadFilled, ArrowRight } from '@element-plus/icons-vue'
import { trainingApi } from '../../../api/ai'
import { useUserStore } from '../../../store/user'
import Annotate from './annotate.vue'
import { steps, statusLabel, maxStep, scores } from './flow.js'

const emit = defineEmits(['dataset','preview','extract','job','monitor','resume','changed'])
const router = useRouter()
const store = useUserStore()
const key = ['training-guide', store.userInfo?.id ?? store.userInfo?.username, store.contextOrgId].join('/')
const headings = ['选择或上传训练数据','检查标注，构建数据集','配置并启动训练','核对检测效果','部署到模型库']
const picker = ref()
const annotator = ref()
const loading = ref(true)
const failed = ref(false)
const busy = ref(false)
const step = ref(0)
const datasets = ref([])
const jobs = ref([])
const dataset = ref(null)
const job = ref(null)
const validation = ref(null)
const approved = ref(false)
const checking = ref(false)
const form = ref({})
const uploadNote = ref('')
const ready = computed(() => dataset.value?.status === 'ready')
const choices = computed(() => jobs.value.filter(j => j.datasetId === dataset.value?.id))
const evaluating = computed(() => ['queued','running'].includes(validation.value?.status))
const metrics = computed(() => scores(validation.value?.status === 'done' ? validation.value.result : job.value?.latestMetrics))
const hasMetrics = computed(() => validation.value?.status !== 'error' && metrics.value.some(([,v]) => v !== '—'))
const limit = computed(() => {
  const stage = maxStep(dataset.value,job.value,annotator.value?.dirty)
  if (stage === 3 && (job.value.outputModelId || (approved.value && hasMetrics.value && !evaluating.value))) return 4
  return stage
})
const device = computed(() => {
  const d = job.value?.hyperparams?.device
  return d == null || d === '' ? '自动' : d === 'cpu' ? 'CPU' : 'GPU ' + d
})

let timer, revision = 0
function invalidate() {
  clearTimeout(timer)
  revision++
  checking.value = false
}
onBeforeUnmount(invalidate)
async function allPages(list) {
  const rows = []
  for (let pageNum=1; ;pageNum++) {
    const {data} = await list({pageNum,pageSize:100})
    rows.push(...data.rows)
    if (!data.rows.length || rows.length >= data.total) return rows
  }
}
async function init() {
  failed.value = false
  loading.value = true
  try {
    const [ds,js] = await Promise.all([allPages(trainingApi.listDatasets), allPages(trainingApi.listJobs)])
    datasets.value = ds
    jobs.value = js
    let saved
    try { saved = JSON.parse(localStorage.getItem(key)) } catch {}
    const prior = ds.find(d => d.id === saved?.datasetId)
    selectDataset((prior || ds[0])?.id, prior ? saved.jobId : undefined)
    if (prior && Number.isInteger(saved.step)) step.value = Math.max(0,Math.min(saved.step,limit.value))
  } catch { failed.value = true }
  finally { loading.value = false }
}
onMounted(init)
watch([step,dataset,job,loading], () => {
  if (!loading.value && dataset.value) {
    localStorage.setItem(key, JSON.stringify({datasetId:dataset.value.id,jobId:job.value?.id || null,step:step.value}))
  }
})
watch([step, () => job.value?.id, loading], () => {
  invalidate()
  if (!loading.value && step.value >= 2 && job.value) refreshJob()
})
function selectDataset(id, preferredJob) {
  dataset.value = datasets.value.find(d => d.id === id) || null
  uploadNote.value = ''
  selectJob(preferredJob === null ? null : preferredJob ?? choices.value[0]?.id)
}
function acceptDataset(data) {
  const previous = dataset.value?.id
  datasets.value = [data,...datasets.value.filter(d => d.id !== data.id)]
  if (previous !== data.id) selectDataset(data.id)
  else dataset.value = data
  if (!ready.value) selectJob(null)
  annotator.value?.reload()
}
function markDirty() {
  dataset.value.status = 'draft'
  selectJob(null)
  emit('changed')
}
function selectJob(id) {
  invalidate()
  job.value = choices.value.find(j => j.id === id) || null
  approved.value = false
  validation.value = null
  form.value = id ? {modelName:job.value?.jobName, modelKey:'custom-'+id, category:'目标检测'} : {}
}
function acceptJob(data) {
  if (data.datasetId !== dataset.value?.id) return
  jobs.value = [data,...jobs.value.filter(j => j.id !== data.id)]
  selectJob(data.id)
  refreshJob()
}
async function refreshJob() {
  if (!job.value || step.value < 2) return
  invalidate()
  const current = revision
  const id = job.value.id
  checking.value = true
  try {
    await readProgress(current, id)
  } finally {
    if (current === revision) checking.value = false
  }
}
async function readProgress(current, id) {
  const {data} = await trainingApi.jobProgress(id)
  if (revision !== current) return
  job.value = data
  const item = jobs.value.find(j => j.id === id)
  if (item) Object.assign(item,data)
  if (step.value >= 3 && limit.value >= 3) {
    const result = await trainingApi.validateProgress(id)
    if (revision !== current) return
    if (JSON.stringify(result.data) !== JSON.stringify(validation.value)) approved.value = false
    validation.value = result.data
  }
  if (step.value > limit.value) step.value = limit.value
  if (data.queued || ['running','cancelling'].includes(data.status) || evaluating.value)
    timer = setTimeout(refreshJob,3000)
}
const blocked = () => busy.value || annotator.value?.dirty
function canLeave() {
  if (!blocked()) return true
  ElMessage.warning('请先完成当前操作并保存标注')
  return false
}
onBeforeRouteLeave(canLeave)
onBeforeRouteUpdate(canLeave)
defineExpose({canLeave,acceptDataset,acceptJob,refreshJob})

function go(i) {
  if (busy.value || i > limit.value || step.value === i) return
  if (annotator.value?.dirty) return ElMessage.warning('有未保存的标注，请保存后继续')
  step.value = i
}
async function perform(action, question) {
  if (busy.value) return
  busy.value = true
  try {
    if (question) {
      try { await ElMessageBox.confirm(question,'确认操作',{type:'warning'}) } catch { return }
    }
    invalidate()
    await action()
    emit('changed')
  } finally { busy.value = false }
}
function upload(event) {
  const files = Array.from(event.target.files)
  event.target.value = ''
  if (!files.length) return
  perform(async () => {
    const fd = new FormData()
    files.forEach(file => fd.append('files',file))
    const {data,message} = await trainingApi.uploadDatasetFiles(dataset.value.id,fd)
    if (!data.saved) return ElMessage.warning('没有可导入的文件，请检查文件格式')
    uploadNote.value = message
    dataset.value.status = 'draft'
    selectJob(null)
    ElMessage.success(message)
  },ready.value ? '将向当前数据集追加文件，同名文件可能被覆盖。继续上传？' : '')
}
function build() {
  if (annotator.value?.dirty) return ElMessage.warning('请先保存当前标注')
  perform(async () => {
    const {data,message} = await trainingApi.buildDataset(dataset.value.id)
    acceptDataset(data)
    selectJob(null)
    ElMessage.success(message)
  },'将根据当前数据和标注生成训练集和验证集，替换之前的构建结果。确认构建？')
}
function start() {
  perform(async () => {
    await trainingApi.startJob(job.value.id)
    await refreshJob()
  },'确认启动训练任务「'+job.value.jobName+'」？')
}
function evaluate() {
  perform(async () => {
    approved.value = false
    await trainingApi.validateJob(job.value.id)
    validation.value = {status:'queued'}
    await refreshJob()
  },'使用当前数据集的验证集评估本次训练的权重，确认运行？')
}
function deploy() {
  if (limit.value < 4 || job.value.outputModelId) return
  if (!form.value.modelName?.trim() || !form.value.modelKey?.trim()) return ElMessage.warning('请填写模型名称和标识')
  perform(async () => {
    const {data,message} = await trainingApi.deployJob(job.value.id,{...form.value})
    job.value.outputModelId = data.modelId
    ElMessage.success(message)
  },'将「'+job.value.jobName+'」注册为新模型「'+form.value.modelName+'」，确认部署？')
}
</script>

<style scoped>
.guide { max-width:1240px; margin:auto; padding:clamp(2px,1.4vw,22px); color:#173452 }
nav { display:grid; grid-template-columns:repeat(5,1fr); gap:6px }
nav button { display:flex; gap:9px; justify-content:center; align-items:center; padding:15px 0; background:#f1f5fa; color:#435e79; border:0; border-radius:7px; cursor:pointer; font:inherit; font-weight:600 }
nav b { display:grid; place-items:center; border-radius:50%; width:23px; height:23px; background:#ffffffd6; color:#365274; font-size:13px }
nav .past { color:#06766e; background:#e7f8f4 }
nav [aria-current] { color:white; background:#135fe4 }
nav :disabled:not([aria-current]) { color:#70849c; cursor:default }
nav button:enabled:hover { box-shadow:inset 0 0 0 1px #609ce1 }
header,footer,.line,.actions,.note { display:flex; align-items:center; gap:12px; flex-wrap:wrap }
header { justify-content:space-between; margin:28px 0 16px }
h2,h3 { margin:0; font-size:19px }
h3 { font-size:16px }
p { margin:9px 0; color:#526a85; line-height:1.7; overflow-wrap:anywhere }
.source { display:grid; grid-template-columns:1fr 1fr; gap:20px }
.form,.job,.upload { padding:24px; min-width:0; border:1px solid #dce5ef; border-radius:10px }
.form label { display:block; font-weight:600; margin-bottom:12px }
.line :deep(.el-select) { flex:1; min-width:165px; max-width:590px }
.upload { display:flex; flex-wrap:wrap; align-items:center; align-content:center; justify-content:center; background:#f5f9ff; border:1px dashed #99b7de; text-align:center; min-height:220px }
.upload h3,.upload p { width:100% }
.upload .el-icon { color:#196be8; margin-bottom:14px }
.numbers { display:grid; gap:12px; grid-template-columns:repeat(auto-fit,minmax(125px,1fr)); margin:18px 0 }
.numbers div { padding:16px; background:#f1f6fc; border-radius:8px; color:#526a85 }
.numbers b { display:block; color:#12355f; font-size:23px; margin-top:8px; font-variant-numeric:tabular-nums }
.note { padding:14px; background:#f1f6fc; margin-bottom:18px }
.note span { flex:1 }
.note + div { min-width:0; overflow:auto }
.empty { padding:55px 0; text-align:center; color:#607690 }
.job,.actions { margin-top:20px }
.actions .el-button,footer .el-button { margin:0 }
.deploy { max-width:530px }
footer { justify-content:flex-end; margin-top:26px; padding-top:18px; border-top:1px solid #e2eaf4 }
@media(max-width:820px){
  .source { grid-template-columns:100% }
  nav button { font-size:12px; flex-direction:column; padding:8px 1px }
  .form,.job,.upload { padding:14px }
  nav { gap:3px }
}
</style>
