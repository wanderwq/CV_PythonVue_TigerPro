<template>
  <CustomerWorkspace v-if="store.customerWorkspace" />
  <div v-else class="desk">
    <section class="launch">
      <div>
        <h1>{{ organization }}</h1>
        <p>项目工作台 · 数据、模型与部署</p>
      </div>
      <nav aria-label="开始工作">
        <router-link v-if="store.hasPerm('ai:edge:list')" to="/ai/edge-licenses"><el-icon><Key /></el-icon>账户授权</router-link>
        <router-link v-for="item in actions" :key="item.name" :to="{ path:item.path, query:item.query }">
          <el-icon><component :is="item.icon" /></el-icon>{{ item.name }}
        </router-link>
        <span v-if="!actions.length">请从左侧导航选择可用功能</span>
      </nav>
    </section>

    <section v-if="training" class="panel projects-home">
      <header>
        <h2>最近项目</h2>
        <router-link to="/ai/projects">项目中心 <el-icon><ArrowRight /></el-icon></router-link>
      </header>
      <div v-if="!projects?.length" class="project-empty">
        <span>{{ projects ? '当前工作组织还没有可访问的项目' : loading ? '正在读取项目…' : '项目列表加载失败' }}</span>
        <button v-if="!projects && !loading" @click="refresh">重试</button>
      </div>
      <div v-else class="project-list">
        <router-link v-for="p in projects" :key="p.id" :to="{path:'/ai/projects', query:{project:p.id, tab:p.lastTab}}">
          <el-icon><FolderOpened /></el-icon>
          <span><strong>{{ p.name }}</strong><small>#{{ p.id }} · {{ p.manage ? '管理' : '成员' }}</small></span>
          <span class="resume">{{ ['数据版本','训练任务','模型评估','应用部署','共享授权','操作记录'][p.lastTab] }}</span>
          <el-icon><ArrowRight /></el-icon>
        </router-link>
      </div>
    </section>

    <section class="totals panel" v-if="stats.length" aria-label="资产概览">
      <router-link v-for="[label,value,icon,path] in stats" :key="label" :to="path">
        <span><el-icon><component :is="icon" /></el-icon>{{ label }}</span>
        <b>{{ value ?? '—' }}</b>
      </router-link>
    </section>

    <div class="panels" :class="{ single: !training || !library }">
      <section v-if="training" class="panel recent">
        <header>
          <div class="switch">
            <button v-for="name in ['训练任务','数据集']" :key="name" :aria-pressed="tab===name" @click="tab=name">{{ name }}</button>
          </div>
          <router-link :to="showJobs ? jobPath : datasetPath">查看全部 <el-icon><ArrowRight /></el-icon></router-link>
        </header>
        <div v-if="!entries?.length" class="empty" role="status">
          {{ entries ? '暂无' + tab : loading ? '正在加载…' : tab + '加载失败' }}
          <button v-if="!entries && !loading" @click="refresh">重试</button>
        </div>
        <div v-else class="records">
          <div class="record columns">
            <span>{{ showJobs ? '任务名称' : '数据集名称' }}</span><span>{{ showJobs ? '训练轮次' : '训练 / 验证' }}</span>
            <span>{{ showJobs ? 'mAP50' : '类别数' }}</span><span>{{ showJobs ? '状态' : '操作' }}</span>
          </div>
          <router-link v-for="row in entries" :key="row.id" class="record"
            :to="{path:trainPath, query:showJobs ? {tab:'job',jobId:row.id} : {tab:'annotate',datasetId:row.id}}">
            <div class="name">
              <strong :title="row.jobName || row.name">{{ row.jobName || row.name }}</strong>
              <small :title="row.datasetName || row.format">{{ row.datasetName || row.format }}</small>
            </div>
            <template v-if="showJobs">
              <div>
                {{ row.currentEpoch ?? 0 }} / {{ row.totalEpochs ?? '—' }}
                <progress v-if="row.totalEpochs" :max="row.totalEpochs" :value="row.currentEpoch || 0" aria-label="已训练轮次"></progress>
              </div>
              <span>{{ metric(row) }}</span>
              <span class="state" :class="row.status">{{ states[row.status] || row.status }}</span>
            </template>
            <template v-else>
              <span>{{ row.trainCount ?? '—' }} / {{ row.valCount ?? '—' }}</span>
              <span>{{ row.classNames?.length ?? '—' }}</span>
              <span class="annotate">去标注</span>
            </template>
          </router-link>
        </div>
        <footer>
          <button @click="refresh" :disabled="loading"><el-icon :class="{ 'is-loading':loading }"><Refresh /></el-icon>{{ loading ? '更新中' : '刷新数据' }}</button>
          <span v-if="updated">{{ updated }} 更新</span>
        </footer>
      </section>

      <section v-if="library" class="panel chart">
        <header>
          <h2>模型分布</h2>
          <div class="group">
            <button v-for="item in ['任务','分类']" :key="item" @click="dimension=item" :aria-pressed="dimension===item">{{ item }}</button>
          </div>
        </header>
        <div v-if="!models?.length" class="empty">
          {{ models ? '暂无模型' : loading ? '正在加载…' : '模型加载失败' }}
          <button v-if="!models && !loading" @click="refresh">重试</button>
        </div>
        <div v-else class="bars" :key="dimension" tabindex="0" :aria-label="'按' + dimension + '统计的模型数，可滚动查看更多'">
          <div v-for="[label,n] in ranked" :key="label" class="bar">
            <span :title="label">{{ label }}</span>
            <div><i :style="{width:100*n/ranked[0][1]+'%'}"></i></div><b>{{ n }}</b>
          </div>
        </div>
        <footer v-if="ranked.length"><span>共 {{ ranked.length }} 种{{ dimension }}</span>
          <button @click="allVisible=true">完整分布 <el-icon><FullScreen /></el-icon></button>
        </footer>
        <el-dialog v-model="allVisible" :title="'模型分布 · 按' + dimension" width="min(560px, 94vw)" append-to-body>
          <div class="full-ranking">
            <div v-for="[label,n] in ranked" :key="label"><span>{{ label }}</span><b>{{ n }} 个</b></div>
          </div>
        </el-dialog>
      </section>
    </div>

    <section class="panel scenes" v-if="scenes.length">
      <header>
        <h2>扩展中心</h2>
        <el-input class="scene-search" v-model="keyword" placeholder="搜索场景" clearable prefix-icon="Search" />
        <button v-if="!keyword && scenes.length > 8" @click="toggle" :aria-expanded="expanded">
          {{ expanded ? '收起' : '全部 ' + scenes.length }}<el-icon><ArrowUp v-if="expanded" /><ArrowDown v-else /></el-icon>
        </button>
      </header>
      <div class="catalog">
        <router-link v-for="item in filtered" :key="item.title" :to="item.to" :title="item.desc">
          {{ item.title }}<el-icon><TopRight /></el-icon>
        </router-link>
      </div>
      <p class="empty" v-if="!filtered.length">没有匹配的场景</p>
    </section>
  </div>
</template>

<script setup>
import { computed, onMounted, onBeforeUnmount, ref } from 'vue'
import CustomerWorkspace from './CustomerWorkspace.vue'
import { modelApi, trainingApi } from '../api/ai'
import { menuLinks, shortcuts } from '../layout/navigation'
import { useUserStore } from '../store/user'
import { sceneCards, taskLabel } from './dashboardCatalog'
import request from '../api/request'
import { recentProjects } from './ai/projects/history'

const store = useUserStore()
const available = computed(() => new Set(menuLinks(store.routers).map(item => item.path)))
const trainPath = '/ai/training'
const datasetPath = trainPath + '?tab=dataset'
const jobPath = trainPath + '?tab=job'
const training = computed(() => available.value.has(trainPath))
const library = computed(() => available.value.has('/ai/model'))
const organization = computed(() => store.contexts.find(c => c.orgId === store.contextOrgId)?.orgName || (store.isAdmin ? '平台总览' : '我的工作台'))
const projects = ref(null)
const actions = computed(() => [
  ...(training.value && store.hasPerm('ai:training:add') ? [{path:'/ai/projects',query:{create:'1'},name:'新建项目',icon:'Plus'}] : []),
  ...(library.value ? [{path:'/ai/workshop',name:'算法工坊',icon:'Grid'}] : shortcuts.slice(0,1).filter(item=>available.value.has(item.path))),
  ...(training.value ? [shortcuts[1]] : []),
])

const models = ref(null)
const jobs = ref(null)
const datasets = ref(null)
const loading = ref(false)
const updated = ref('')
const tab = ref('训练任务')
const showJobs = computed(() => tab.value === '训练任务')
const entries = computed(() => (showJobs.value ? jobs : datasets).value?.rows)
const metric = row => {
  const value = row.latestMetrics?.['metrics/mAP50(B)']
  return value == null ? '—' : Number(value).toFixed(4)
}
const states = { pending:'待训练', running:'训练中', cancelling:'取消中', done:'已完成', failed:'失败', cancelled:'已取消' }
const stats = computed(() => {
  const unique = key => models.value && new Set(models.value.map(row => row[key]).filter(Boolean)).size
  return [
    ['全部模型（含停用）', models.value?.length, 'Box', '/ai/model'],
    ['启用且有权重', models.value?.filter(row => row.status === '0' && row.filePath).length, 'CircleCheck', '/ai/model'],
    ['训练数据集', datasets.value?.total, 'FolderOpened', datasetPath],
    ['训练任务', jobs.value?.total, 'TrendCharts', jobPath],
    ['任务种类', unique('task'), 'Cpu', '/ai/model'],
    ['模型分类', unique('category'), 'Collection', '/ai/model'],
  ].filter(item => available.value.has(item[3].split('?')[0]))
})
const dimension = ref('任务')
const allVisible = ref(false)
const ranked = computed(() => {
  const counts = new Map()
  for (const row of models.value || []) {
    const key = dimension.value === '任务' ? taskLabel(row.task) : row.category || '未分类'
    counts.set(key, (counts.get(key) || 0) + 1)
  }
  return Array.from(counts).sort((a,b) => b[1] - a[1])
})

async function allModels() {
  const rows = []
  for (let pageNum = 1; ; pageNum++) {
    const { data } = await modelApi.list({ pageNum, pageSize:200 })
    rows.push(...data.rows)
    if (!data.rows.length || rows.length >= (data.total ?? rows.length)) return rows
  }
}
let poll
let disposed = false
async function refresh() {
  if (loading.value) return
  clearTimeout(poll)
  loading.value = true
  const page = { pageNum:1, pageSize:3 }
  const [model, ds, job, work] = await Promise.allSettled([
    library.value ? allModels() : null,
    training.value ? trainingApi.listDatasets(page) : null,
    training.value ? trainingApi.listJobs(page) : null,
    training.value ? request.get('/ai/projects') : null,
  ])
  if (disposed) return
  projects.value = work.value ? recentProjects(store, work.value.data) : null
  models.value = model.value ?? null
  datasets.value = ds.value?.data ?? null
  jobs.value = job.value?.data ?? null
  loading.value = false
  updated.value = [model, ds, job, work].some(result => result.status === 'rejected') ? '' : new Date().toTimeString().slice(0,8)
  if (jobs.value?.rows.some(row => ['running','cancelling'].includes(row.status))) {
    poll = setTimeout(refresh, 15000)
  }
}
onMounted(() => { if (!store.customerWorkspace) refresh() })
onBeforeUnmount(() => { disposed = true; clearTimeout(poll) })

const scenes = computed(() => sceneCards.filter(item => {
  const path = item.to.path
  if (['/ai/training','/ai/alert','/camera','/camera/wall'].includes(path) || item.title === '模型管理') return false
  return available.value.has(path) || (path.startsWith('/ai/scenarios') && store.hasPerm('ai:model:list'))
}))
const keyword = ref('')
const expanded = ref(false)
const expandKey = 'tiger.home.sceneExpanded'
try { expanded.value = localStorage.getItem(expandKey) === '1' } catch {}
function toggle() {
  expanded.value = !expanded.value
  try { localStorage.setItem(expandKey, expanded.value ? '1' : '0') } catch {}
}
const filtered = computed(() => {
  const search = keyword.value.trim().toLowerCase()
  if (search) return scenes.value.filter(item => (item.title + item.desc).toLowerCase().includes(search))
  return expanded.value ? scenes.value : scenes.value.slice(0,8)
})
</script>

<style scoped>
.desk { container-type:inline-size; display:grid; grid-template-columns:minmax(0,1fr); gap:18px; max-width:1640px; margin:auto; font-size:14px; font-variant-numeric:tabular-nums; }
a { color:inherit; text-decoration:none; }
button { border:0; padding:0; background:none; font:inherit; color:inherit; cursor:pointer; }
button:disabled { cursor:wait; }
.launch { display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:16px; padding:6px 0; }
.launch p { margin:6px 0 0; color:#536980; }
.launch nav { margin:0; flex-wrap:wrap; }
.launch nav a { white-space:nowrap; padding-inline:14px; }
.project-list { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%,320px),1fr)); }
.project-list a { padding:19px 22px; display:flex; align-items:center; gap:12px; min-width:0; }
.project-list a:hover { background:var(--el-fill-color-light); }
.project-list a>span:first-of-type { min-width:0; flex:1; }
.project-list strong { display:block; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; font-size:15px; }
.project-list .el-icon:first-child { font-size:22px; color:#147a83; }
.resume,.project-list a>.el-icon:last-child { color:var(--el-color-primary); font-size:13px; }
.project-empty { display:flex; align-items:center; gap:16px; padding:22px; color:var(--el-text-color-secondary); }
.project-empty button { color:var(--el-color-primary); }
h1,h2 { margin:0; line-height:1.35; font-weight:650; }
h1 { font-size:30px; letter-spacing:1px; }
h2 { font-size:18px; }
nav,nav a,header,header a,button,footer,.totals span,.catalog a { display:flex; align-items:center; }
nav { margin-top:24px; gap:12px; }
nav a { border:1px solid #bfd3eb; padding:0 19px; height:39px; gap:9px; border-radius:7px; font-size:15px; background:#fff; font-weight:550; }
nav a:first-child { background:#145ed8; border-color:#145ed8; color:#fff; }
nav a:hover { background:#eff6ff; color:#104da7; }
nav a:first-child:hover { background:#104da7; border-color:#104da7; color:#fff; }
nav .el-icon,.totals .el-icon { font-size:18px; }
.panel { min-width:0; border:1px solid #dbe4ee; background:white; border-radius:11px; }
.totals { display:grid; grid-template-columns:repeat(auto-fit,minmax(125px,1fr)); padding:19px 0; }
.totals a { padding:0 14%; border-left:1px solid #e3eaf1; }
.totals a:first-child { border:0; }
.totals span { gap:8px; font-size:14px; color:#51667e; white-space:nowrap; }
.totals .el-icon { color:#236bd7; }
.totals a:nth-child(2) .el-icon { color:#00867b; }
.totals b { font:600 30px/1.1 Arial,sans-serif; display:block; margin:8px 0 0 26px; }
.panels { display:grid; grid-template-columns:minmax(0,1.45fr) minmax(315px,1fr); gap:18px; }
.panels.single { grid-template-columns:minmax(0,1fr); }
.recent,.chart { display:flex; flex-direction:column; }
header,footer { padding:0 22px; justify-content:space-between; gap:12px; }
header { min-height:65px; }
header a,footer,button { gap:5px; color:#49637d; font-size:13px; }
header a,footer button,.annotate,.empty button { color:#145ed8; }
button:hover,a:hover,.totals a:hover span { color:#0756c7; }
.switch,.group { display:flex; align-self:stretch; gap:22px; }
.switch button { font-size:17px; position:relative; font-weight:600; }
.switch [aria-pressed=true] { color:#132a43; }
.switch [aria-pressed=true]::after { content:""; position:absolute; inset:auto 0 0; height:3px; background:#1464e4; }
.group { align-self:center; gap:1px; background:#eff4f9; padding:3px; border-radius:7px; }
.group button { padding:4px 12px; border-radius:5px; }
.group [aria-pressed=true] { background:#fff; color:#1058c9; box-shadow:0 1px 3px #0e244320; font-weight:600; }
.record { display:grid; grid-template-columns:minmax(0,1fr) 20% 16% 16%; align-items:center; padding:0 22px; font-size:14px; height:78px; border-bottom:1px solid #edf1f5; }
a.record:hover,.catalog a:hover { background:#f5faff; }
.columns { height:38px; color:#526880; font-size:13px; background:#f5f8fb; }
.name { padding-right:14px; min-width:0; }
strong,small,.bar span { overflow:hidden; text-overflow:ellipsis; display:block; white-space:nowrap; }
strong { font-weight:600; }
small { margin-top:6px; color:#60758d; font-size:12px; }
progress { width:78%; max-width:88px; display:block; height:5px; margin-top:9px; border:0; border-radius:5px; overflow:hidden; }
progress::-webkit-progress-bar,.bar div { background:#e9f0f8; }
progress::-webkit-progress-value { background:#3679e7; }
.state { display:flex; gap:6px; align-items:center; font-size:13px; color:#4e617b; }
.state::before { content:""; width:7px; height:7px; background:currentColor; border-radius:50%; }
.done { color:#007e6d; }
.failed { color:#c33934; }
.running { color:#145ed8; }
.bars { height:272px; overflow:auto; scrollbar-width:thin; scrollbar-color:#cbd8e8 transparent; padding:0 22px; }
.bar { display:grid; grid-template-columns:30% 1fr 28px; height:45px; align-items:center; gap:9px; font-size:13px; }
.bar div,.bar i { height:9px; border-radius:2px; }
.bar b { text-align:right; font-size:14px; }
.bar i { display:block; background:#3978de; }
.bar:first-child i { background:#069d9c; }
.full-ranking { max-height:60vh; overflow:auto; }
.full-ranking div { display:flex; justify-content:space-between; border-bottom:1px solid #e3ebf5; padding:10px; }
footer { margin-top:auto; height:48px; color:#62768c; }
.empty { display:grid; place-content:center; justify-items:center; gap:10px; flex:1; min-height:120px; color:#546b84; }
.scene-search { width:172px; margin-left:auto; }
.catalog { display:grid; grid-template-columns:repeat(4,1fr); padding:0 10px 12px; column-gap:18px; }
.catalog a { padding:14px; border-top:1px solid #e9eff6; justify-content:space-between; gap:6px; }
.catalog .el-icon { color:#67839c; }
@container (max-width:940px) {
 .panels { grid-template-columns:minmax(0,1.5fr) minmax(265px,1fr); }
 .totals a { padding:0 10%; }
 header,footer,.record,.bars { padding:0 14px; }
 .record { grid-template-columns:minmax(0,1fr) 21% 16% 68px; font-size:13px; }
 .catalog { grid-template-columns:repeat(3,1fr); }
}
@container (max-width:785px) {
 .panels { grid-template-columns:minmax(0,1fr); }
 .totals { grid-template-columns:repeat(3,1fr); row-gap:20px; }
 .totals a:nth-child(4) { border-left:0; }
}
@media(max-width:680px) { .desk { gap:12px; } }
@container (max-width:650px) {
 .panels { gap:12px; }
 .launch nav { width:100%; }
 .launch nav a { padding-inline:5px; }
 .launch canvas { width:76%; height:78%; }
 h1 { font-size:24px; }
 nav { gap:6px; margin-top:30px; }
 nav a { padding:0; flex:1; font-size:13px; justify-content:center; gap:5px; }
 nav .el-icon { font-size:15px; }
 .totals span { font-size:12px; gap:4px; }
 .totals .el-icon { font-size:14px; }
 .totals b { font-size:23px; margin-left:18px; }
 .totals a { padding:0 8%; }
 .catalog { grid-template-columns:repeat(2,minmax(0,1fr)); gap:0 5px; }
 .catalog a { padding:12px 5px; font-size:13px; }
 .scene-search { width:40%; }
 .record { grid-template-columns:minmax(0,1fr) 23% 60px; }
 .record > :nth-child(3) { display:none; }
 .switch { gap:16px; }
 h2,.switch button { font-size:16px; }
}
</style>
