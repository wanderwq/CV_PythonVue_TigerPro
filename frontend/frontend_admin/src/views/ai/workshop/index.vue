<template>
  <main class="workshop">
    <header>
      <h1>算法工坊</h1>
      <el-button v-if="canTrain" type="primary" icon="Guide" @click="router.push('/ai/training?tab=guide')">训练向导</el-button>
    </header>
    <div v-if="error" role="alert" class="empty">模型目录加载失败 <el-button @click="load">重试</el-button></div>
    <el-skeleton v-else-if="loading" :rows="10" animated />
    <template v-else>
      <section v-if="spotlight && !filtering" class="showcase" aria-label="实测精选">
        <button class="main-photo" @click="open(spotlight)" aria-label="查看完整实测结果">
          <PreviewImage :model="spotlight" part="result" />
          <span class="zoom"><el-icon><FullScreen /></el-icon></span>
        </button>
        <div class="feature">
          <span class="caption"><i></i>实测精选　/　{{ taskLabel(spotlight.task) }}</span>
          <h2>{{ spotlight.modelName }}</h2>
          <div class="details">{{ spotlight.category }} · {{ spotlight.modelKey }}</div>
          <p>{{ exampleLabel(spotlight.example) }} <template v-if="spotlight.example.confidence != null">　阈值 {{ spotlight.example.confidence }}</template></p>
          <button class="test" @click="open(spotlight)">查看并测试 <el-icon><Right /></el-icon></button>
          <div class="rail">
            <button v-for="model in featured" :key="model.id" :title="model.modelName"
              :aria-pressed="spotlight.id===model.id" @click="focusId=model.id">
              <PreviewImage :model="model" />
            </button>
          </div>
        </div>
      </section>
      <section class="filter-bar">
        <div class="tabs">
          <button v-for="item in tabs" :key="item.label" :aria-pressed="mode===item.label" @click="mode=item.label">
            {{ item.label }} <span>{{ item.total }}</span>
          </button>
        </div>
        <el-input v-model="search" clearable prefix-icon="Search" placeholder="搜索名称、标识或场景" aria-label="搜索算法" />
        <el-select v-model="task" clearable filterable placeholder="全部任务" aria-label="按任务筛选">
          <el-option v-for="t in tasks" :key="t" :value="t" :label="taskLabel(t)" />
        </el-select>
        <el-select v-model="category" clearable filterable placeholder="全部分类" aria-label="按分类筛选">
          <el-option v-for="c in categories" :key="c" :value="c" :label="c" />
        </el-select>
        <el-button v-if="filtering" text @click="reset">重置</el-button>
      </section>
      <div class="grid">
        <article v-for="model in shown" :key="model.id">
          <button class="photo" :class="{original:!model.example?.caption}" @click="open(model)" :aria-label="'查看 '+model.modelName">
            <PreviewImage v-if="model.example && (!model.example.inputOnly || model.example.hasSample)" :model="model" :part="model.example.inputOnly ? 'inputThumb' : 'thumb'" />
            <div v-else class="fallback">
              <el-icon><component :is="icon(model)" /></el-icon>
              {{ taskLabel(model.task) }}
              <small v-if="target(model)==='image'">暂无实测效果图</small>
            </div>
            <span v-if="model.example" class="count">{{ model.example.inputOnly ? '测试素材' : '实测 · ' + exampleLabel(model.example) }}</span>
          </button>
          <div class="body">
            <h3 :title="model.modelName">{{ model.modelName }}</h3>
            <div class="meta" :title="model.modelKey">{{ model.category || '未分类' }} · {{ model.modelKey }}</div>
            <footer>
              <span :class="{ready:model.state==='可测试'}">{{ model.state==='可测试' ? taskLabel(model.task) : model.state }}</span>
              <button @click="open(model)">{{ model.state==='可测试' ? '立即测试' : '查看详情' }} <el-icon><Right /></el-icon></button>
            </footer>
          </div>
        </article>
      </div>
      <div v-if="!filtered.length" class="empty">未找到对应算法 <el-button link type="primary" @click="reset">清除筛选</el-button></div>
      <el-pagination v-if="filtered.length>size" v-model:current-page="page" :page-size="size" :total="filtered.length"
        layout="total, prev, pager, next" :pager-count="5" @current-change="toGrid" />
    </template>
    <TestDialog v-if="selected" :key="selected.id" :model="selected" @close="selected=null" @published="reloadExamples" />
  </main>
</template>

<script setup>
import { ref, computed, onMounted, watch, nextTick } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { modelApi } from '../../../api/ai'
import { useUserStore } from '../../../store/user'
import { menuLinks } from '../../../layout/navigation'
import { taskLabel } from '../../dashboardCatalog'
import { stateOf, byExample, target, exampleLabel } from './catalog'
import PreviewImage from './PreviewImage.vue'
import TestDialog from './TestDialog.vue'

const router = useRouter()
const route = useRoute()
const store = useUserStore()
const canTrain = computed(()=>menuLinks(store.routers).some(item=>item.path==='/ai/training'))
const models = ref([])
const examples = ref({})
const selected = ref(null)
const loading = ref(true)
const error = ref(false)
const search = ref('')
const mode = ref('全部')
const task = ref('')
const category = ref('')
const focusId = ref(null)
const page = ref(1)
const size = 12
const rows = computed(()=>models.value.map(m=>({...m,example:examples.value[m.id]})).sort(byExample))
const tasks = computed(()=>[...new Set(rows.value.map(m=>m.task).filter(Boolean))])
const categories = computed(()=>[...new Set(rows.value.map(m=>m.category).filter(Boolean))])
const featured = computed(()=>{
  const list = rows.value.filter(m=>m.example && !m.example.inputOnly)
  const picks = ['bm-minor-helmet','yolo11n-pose','bm-animal-v2','bm-feijdc','bm-fire']
  return list.sort((a,b)=>(picks.indexOf(b.modelKey)+1)-(picks.indexOf(a.modelKey)+1)).slice(0,5)
})
const spotlight = computed(()=>featured.value.find(m=>m.id===focusId.value)||featured.value[0])
const tests = {
  '全部':()=>true,
  '有实测图':row=>!!row.example && !row.example.inputOnly,
  '可用样图':row=>row.example?.hasSample && row.state==='可测试',
  '可测试':row=>row.state==='可测试',
  '待准备':row=>row.state!=='可测试',
}
const tabs = computed(()=>Object.keys(tests).map(label=>({label,total:rows.value.filter(tests[label]).length})))
const filtering = computed(()=>!!(search.value||category.value||task.value||mode.value!=='全部'))
const filtered = computed(()=>rows.value.filter(row=>tests[mode.value](row) &&
  (!task.value||row.task===task.value) && (!category.value||row.category===category.value) &&
  [row.modelName,row.modelKey,row.category,taskLabel(row.task),row.hub].join(' ').toLowerCase().includes(search.value.trim().toLowerCase())))
const shown = computed(()=>filtered.value.slice((page.value-1)*size,page.value*size))
watch([search,category,task,mode],()=>{ page.value=1 })
function reset(){ search.value=''; category.value=''; task.value=''; mode.value='全部' }
function icon(row){
  const kind=target(row)
  if (['tts','asr'].includes(kind)) return 'Headset'
  if (['qa','ner','generate','text'].includes(kind)) return 'Document'
  return 'Picture'
}
async function toGrid(){ await nextTick(); document.querySelector('.workshop .filter-bar')?.scrollIntoView({block:'start'}) }
async function reloadExamples(){ examples.value=(await modelApi.examples()).data }
function open(model){
  if(model.state==='可测试' && target(model)!=='image' && !model.example) {
    router.push({path:'/ai/'+target(model),query:{modelId:model.id,task:model.task}})
  } else selected.value=model
}

async function load(){
  loading.value=true
  error.value=false
  try {
    const [options, first] = await Promise.all([modelApi.options(),modelApi.list({pageSize:200,pageNum:1}),reloadExamples()])
    const available = new Set(options.data.filter(m=>m.runtimeReady!==false).map(m=>m.id))
    const list = first.data.rows
    for(let i=2;list.length<first.data.total;i++){
      const more = (await modelApi.list({pageSize:200,pageNum:i})).data.rows
      if (!more.length) break
      list.push(...more)
    }
    const permitted = store.hasPerm('ai:model:query')
    models.value=list.map(row=>({...row,state:permitted ? stateOf(row,available) : '仅可浏览'}))
    const requested=rows.value.find(m=>m.id===Number(route.query.modelId))
    if(requested) { search.value=requested.modelKey; selected.value=requested }
  } catch {error.value=true}
  finally {loading.value=false}
}
onMounted(load)
</script>

<style scoped>
.workshop { margin:auto; max-width:1580px; container-type:inline-size; font-size:14px; }
h1,h2,h3,p { margin:0; }
h1 { font-size:25px; }
:where(button:not(.el-button)) { padding:0; color:inherit; font:inherit; border:none; background:none; cursor:pointer; }
header,footer,.filter-bar,.tabs,.test,.rail,.caption,footer button { display:flex; align-items:center; gap:9px; }
header,footer { justify-content:space-between; }
header { margin:2px 0 18px; }
.showcase { background:#092846; display:grid; grid-template-columns:55% 45%; color:white; border-radius:13px; overflow:hidden; }
.main-photo,.photo,.rail button { position:relative; display:grid; place-items:center; overflow:hidden; background:#07192b; }
.main-photo { min-height:280px; }
.main-photo :deep(img),.photo :deep(img),.rail :deep(img) { position:absolute; inset:0; }
.main-photo :deep(img) { object-fit:contain; }
.zoom,.count { position:absolute; right:12px; bottom:12px; border-radius:5px; color:white; background:#031528d9; font-size:12px; padding:5px 9px; }
.zoom { font-size:18px; display:flex; padding:9px; }
.feature { padding:26px 8%; overflow:hidden; }
.caption { font-size:13px; color:#70efe4; }
.caption i { width:7px; height:7px; border-radius:50%; background:currentColor; }
h2 { font-size:clamp(22px,2.35cqw,34px); line-height:1.25; margin:17px 0 9px; }
.details { color:#a9c4e1; overflow-wrap:anywhere; }
.feature p { color:#d2e5f7; margin:16px 0; }
.test { font-weight:600; background:#53ebdc; border-radius:7px; color:#092846; padding:10px 17px; }
.test:hover { background:#c4fffa; }
.rail { margin-top:23px; }
.rail button { width:19%; aspect-ratio:1.62; border:2px solid transparent; border-radius:6px; opacity:.68; }
.rail button[aria-pressed=true],.rail button:hover { border-color:#6ff3df; opacity:1; }
.rail :deep(img) { object-fit:cover; }
.photo.original :deep(img) { object-fit:cover; }
.filter-bar { margin:22px 0 16px; flex-wrap:wrap; gap:12px; scroll-margin:12px; }
.tabs { flex-wrap:wrap;gap:14px; margin-right:auto; }
.tabs button { color:#47617b; padding:10px 0; white-space:nowrap; border-bottom:2px solid transparent; }
.tabs button[aria-pressed=true] { color:#105acc; border-color:currentColor; font-weight:600; }
.tabs span { font:12px system-ui; }
.filter-bar .el-input { width:230px; }
.filter-bar .el-select { width:142px; }
.grid { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:18px; }
article { background:white; border:1px solid #d9e4ee; overflow:hidden; border-radius:11px; }
article:hover { border-color:#71a1d5; }
.photo { width:100%; aspect-ratio:1.7; }
.fallback { display:grid; place-items:center; gap:12px; color:#a7cbdc; }
.fallback .el-icon { font-size:38px; color:#55ddcf; }
.body { padding:14px 16px; }
h3 { font-size:16px; }
h3,.meta { overflow:hidden; white-space:nowrap; text-overflow:ellipsis; }
.meta { margin-top:7px; color:#5e7186; font-size:13px; }
footer { margin-top:15px; border-top:1px solid #edf1f6; padding-top:11px; }
footer span { font-size:13px; color:#74501c; }
footer .ready { color:#24616e; }
footer button { color:#125bce; font-weight:550; }
.el-pagination { margin-top:24px; justify-content:center; }
.empty { padding:50px 0; text-align:center; color:#506982; }
@container(max-width:1050px){ .grid { grid-template-columns:repeat(3,minmax(0,1fr)); } .tabs { width:100%; } }
@container(max-width:780px){ .grid { grid-template-columns:repeat(2,minmax(0,1fr)); gap:12px; } .filter-bar .el-input { width:100%; } .feature { padding:18px; } }
@container(max-width:620px){
 .showcase { grid-template-columns:100%; }
 .main-photo { min-height:0; aspect-ratio:1.85; }
 .feature p,.details { display:none; }
 .feature { padding:16px; }
 .rail { margin-top:12px; }
 h2 { font-size:20px; margin:10px 0 14px; }
 .tabs { justify-content:space-between; gap:5px; font-size:13px; }
 .tabs span { font-size:11px; }
 .filter-bar .el-select { flex:1; min-width:100px; }
 .grid { grid-template-columns:100%; }
 .el-pagination { flex-wrap:wrap; }
}
</style>
