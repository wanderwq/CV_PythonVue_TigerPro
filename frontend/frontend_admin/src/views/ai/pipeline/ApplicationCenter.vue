<template>
  <main class="center">
    <header>
      <div>
        <h1>应用中心</h1>
        <p>选择版本并下发到盒子。摄像头、检测区域与运行计划在现场设置。</p>
      </div>
      <div class="actions">
        <el-select v-if="!advanced" :model-value="pid" placeholder="选择项目" aria-label="应用所属项目"
          filterable style="width:220px" @change="change">
          <el-option v-for="p in projects" :key="p.id" :value="p.id" :label="p.name" />
        </el-select>
        <el-button v-if="canEdit && !advanced" type="primary" @click="make()">制作应用</el-button>
        <NativeComposition v-if="!advanced && canEdit && available.some(a=>a.ID.startsWith('p5-native-vlm'))"
          :key="pid" :pid="pid" :apps="available" :disabled="busy" @refresh="load"/>
        <el-button link type="primary" @click="toggle">{{advanced?'返回应用中心':'高级管理'}}</el-button>
      </div>
    </header>
    <Applications v-if="advanced" :key="route.fullPath"/>
    <section v-else v-loading="busy">
      <el-alert v-if="failed" type="error" :closable="false" :title="failed"/>
      <el-empty v-if="!project && !busy" description="请选择一个可用项目。独立应用可在高级管理中查看。"/>
      <template v-if="project">
        <div class="bar">
          <el-radio-group v-model="mode" aria-label="版本范围">
            <el-radio-button v-for="item in tabs" :key="item.key" :value="item.key">{{item.name}} · {{item.count}}</el-radio-button>
          </el-radio-group>
          <el-input v-model.trim="text" clearable aria-label="搜索应用" placeholder="按名称或检测能力搜索" style="width:236px"/>
          <el-button :disabled="busy" @click="load">刷新</el-button>
        </div>
        <p v-if="mode==='available'">只列出本项目可下发的版本。外接视觉模型须在盒端选定节点并确认发图范围。</p>
        <p v-else>向导和高级编排共用版本。已发布版本只读，修改后需要保存为新版本。</p>
        <ul v-if="visible.length">
          <li v-for="r in visible" :key="r.key">
            <div class="row">
              <h2>{{r.name}}</h2><span>V{{r.version}}</span>
              <el-tag :type="r.enabled?'success':'info'" size="small">{{r.status}}</el-tag>
            </div>
            <p>{{r.kind}} · {{r.chip}}<template v-if="r.minimum"> · 盒端 ≥ {{r.minimum}}</template></p>
            <p v-if="r.uses">{{r.uses.join(' / ')}} · {{r.count}} 个模型</p>
            <p v-if="r.external" class="external">现场确认后向指定节点发图。超时或断网时无法完成复核。</p>
            <small v-if="r.expires">项目资源授权至 {{new Date(r.expires).toLocaleString()}}</small>
            <details v-if="r.deploy">
              <summary>版本清单 · {{r.deploy.Contract.Digest.slice(0,8)}}</summary>
              <p>来源 · {{r.deploy.Policy?'项目定向授权':r.deploy.Mix||r.source?'企业自建':'平台提供'}}</p>
              <p>计量模型 · {{r.deploy.Models.map(modelName).join('、')}}</p>
              <p v-if="r.deploy.Targets">默认目标 · {{r.deploy.Targets.default}}。{{r.deploy.Targets.editable?'现场可选 1 至 5 个目标，限于 '+r.deploy.Targets.allowed.join('、'):'已锁定，现场不可更改。'}}</p>
              <p v-if="r.deploy.Mix">任一模型命中后复核 · {{r.deploy.Mix.question}}</p>
              <template v-else-if="r.source?.verification?.variables">
                <p>默认复核问题 · {{previewQuestion(r.source.verification)}}（现场仅可选择下列选项）</p>
                <p v-for="field in r.source.verification.variables" :key="field.name">{{field.name}} · {{field.options.join('、')}}</p>
              </template>
              <p v-else-if="r.source?.verification">触发告警后复核 · {{r.source.verification.question}}（{{r.source.verification.editable?'现场可调':'云端已锁定'}}）</p>
              <p v-if="r.deploy.Contract.Confidence&&!r.deploy.ID.startsWith('p5-native-vlm')">置信度 {{r.deploy.Contract.Confidence.Default}}% · {{r.deploy.Contract.Confidence.Editable?'现场可调':'云端已锁定'}}</p>
              <small>版本摘要 · {{r.deploy.Contract.Digest}}</small>
            </details>
            <div class="actions">
              <el-button v-if="r.source" link type="primary" @click="make(r.source)">{{r.source.digest?'查看版本':'继续制作或审核'}}</el-button>
              <el-button v-if="r.deploy" type="primary" plain @click="deliver(r.deploy)">下发到盒子</el-button>
              <small v-else-if="r.source?.digest && canDeliver">请在版本中核对状态与授权</small>
            </div>
          </li>
        </ul>
        <el-empty v-else-if="!busy&&!failed" :description="text?'没有匹配的应用':'该范围暂无应用'"/>
      </template>
    </section>
  </main>
</template>
<script setup>
import {computed,ref,onMounted,watch} from 'vue'
import {useRoute,useRouter} from 'vue-router'
import {useUserStore} from '../../../store/user'
import request from '../../../api/request'
import {previewQuestion} from './reviewQuestion.js'
import Applications from './Applications.vue'
import NativeComposition from '../edge/NativeComposition.vue'
import {preferredProject,rememberProject} from '../projects/history.js'

const modelName=id=>id.replace(/^native-(vlm-)?/,'')
const user=useUserStore(),route=useRoute(),router=useRouter()
const projects=ref([]),versions=ref([]),available=ref([]),pid=ref(),text=ref(''),busy=ref(true),failed=ref('')
const advanced=computed(()=>!!route.query.app||route.query.tab==='advanced')
const project=computed(()=>projects.value.find(p=>p.id===pid.value))
const canEdit=computed(()=>project.value?.manage && user.hasPerm('ai:pipeline:edit'))
const canDeliver=computed(()=>user.hasPerm('ai:edge:list') && user.hasPerm('ai:edge:deliver'))
const mode=ref(canDeliver.value?'available':'mine')
const cards=computed(()=>available.value.map(a=>{
  const c=a.Capabilities
  const source=versions.value.find(v=>'p5-'+v.app===a.ID&&v.version===a.Version&&v.digest===a.Contract.Digest)
  return {key:a.ID+':'+a.Version,name:a.Name,version:a.Version,enabled:true,
    status:a.Policy?'定向授权':a.Mix||source?'项目发布':'标准应用',kind:c.name,
    count:c.models,uses:c.uses,minimum:c.minimum,external:c.external,chip:c.chip,source,deploy:a,
    expires:a.Policy?.Expires?a.Policy.Expires*1000:null}
}))
const own=computed(()=>[
  ...versions.value.filter(v=>v.version>0).map(v=>{
    const entry=cards.value.find(a=>a.source===v)
    return {...entry,key:'version-'+v.id,name:v.name,version:v.version,source:v,enabled:!!v.digest&&v.active,
      kind:entry?.kind||(v.sop?'工位 SOP':v.verification?'专用检测 + VLM 复核':'项目应用'),
      chip:entry?.chip||v.chip||'待核对设备',external:entry?.external||!!v.verification,
      status:!v.active?'已停用':v.digest?'已发布':v.review?.state==='pending'?'待审核':'草稿'}
  }),
  ...cards.value.filter(a=>a.deploy.Mix)
])
const published=computed(()=>own.value.filter(r=>r.source?.digest||r.deploy?.Mix))
const tabs=computed(()=>[
  ...(canDeliver.value?[{key:'available',name:'可使用',count:cards.value.length}]:[]),
  {key:'mine',name:'我制作的',count:own.value.filter(r=>r.source?.mine||r.deploy?.Mine).length},
  {key:'released',name:'已发布',count:published.value.length},
  {key:'project',name:'项目全部',count:own.value.length}
])
const visible=computed(()=>{
  const list=mode.value==='available'?cards.value:mode.value==='mine'?own.value.filter(r=>r.source?.mine||r.deploy?.Mine):mode.value==='released'?published.value:own.value
  return list.filter(r=>(r.name+' '+r.kind).toLowerCase().includes(text.value.toLowerCase()))
})
let epoch=0
async function load(){
  const seq=++epoch
  busy.value=true;failed.value='';available.value=[];versions.value=[]
  try{
    if(!project.value)return
    const base='/ai/projects/'+pid.value+'/publications'
    const [v,a]=await Promise.all([request.get(base),canDeliver.value?request.get(base+'/available'):null])
    if(seq!==epoch)return
    versions.value=v.data.versions
    available.value=a?.data??[]
  }catch(e){if(seq===epoch)failed.value=e.response?.data?.message||'应用清单读取失败，请刷新重试。'}
  finally{if(seq===epoch)busy.value=false}
}
async function initialize(){
  const seq=++epoch
  if(advanced.value)return
  busy.value=true;projects.value=[];versions.value=[];available.value=[]
  try{
    const {data}=await request.get('/ai/projects/publication-projects')
    if(seq!==epoch)return
    projects.value=data
    pid.value=route.query.project!=null?projects.value.find(p=>String(p.id)===route.query.project)?.id:preferredProject(user,projects.value)?.id
    await load()
  }catch{if(seq!==epoch)return;failed.value='项目清单读取失败，请检查访问权限。';busy.value=false}
}
function change(id){
  text.value='';rememberProject(user,id,0)
  router.replace({name:'aiApplications',query:{project:id}})
}
function toggle(){router.push({name:'aiApplications',query:{project:pid.value||route.query.project,tab:advanced.value?undefined:'advanced'}})}
function make(v){router.push({name:'publications',query:{project:pid.value,version:v?.id,create:v?undefined:'1'}})}
function deliver(a){router.push({name:'edgeDeploy',query:{project:pid.value,app:a.ID,version:a.Version}})}
onMounted(initialize)
watch(()=>route.fullPath,initialize)
</script>
<style scoped>
.center{max-width:1500px;margin:auto;padding:18px;color:var(--el-text-color-primary)}
header,.bar,.actions,.row{display:flex;flex-wrap:wrap;align-items:center;gap:10px}
header{justify-content:space-between;margin-bottom:20px}
h1{font-size:23px;margin:0}h2{font-size:17px;margin:0;overflow-wrap:anywhere}p,small,.row span{font-size:13px;color:var(--el-text-color-regular)}
.bar .el-radio-group{margin-right:auto}.actions :deep(.el-button){margin-left:0}
ul{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,335px),1fr));gap:14px;padding:0}
li{list-style:none;border:1px solid var(--el-border-color);border-radius:12px;background:var(--el-bg-color);padding:18px;display:flex;flex-direction:column;gap:10px}
summary{cursor:pointer;color:var(--el-color-primary);font-size:13px}
details{overflow-wrap:anywhere}details[open] summary{margin-bottom:6px}
li p{margin:0;line-height:1.6}.external{color:var(--el-color-warning-dark-2)}li .actions{margin-top:auto;padding-top:8px}
</style>
