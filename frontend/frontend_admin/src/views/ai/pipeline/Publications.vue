<template>
  <main class="publish" v-loading="loading">
    <header>
      <div><h2>应用发布</h2><p>选择 EVA 版本，核对模型依赖并设置现场可调参数。发布不占用授权。</p></div>
      <div class="actions">
        <el-select v-model="pid" aria-label="客户项目" placeholder="选择客户项目" style="width:220px" @change="changeProject">
          <el-option v-for="p in projects" :key="p.id" :value="p.id" :label="p.name"/>
        </el-select>
        <el-button v-if="canEdit" type="primary" @click="createDialog=true">创建指示灯应用</el-button>
      </div>
    </header>
    <el-empty v-if="!project" description="请选择一个有权限的客户项目"/>
    <div v-else class="workspace">
      <aside>
        <header><h3>应用版本</h3><el-button link @click="load(vid)">刷新</el-button></header>
        <button v-for="r in versions" :key="r.id" class="revision" :class="{chosen:r.id===vid}" @click="pick(r)">
          <strong>{{r.name}}</strong>
          <span><b>V{{r.version}} · #{{r.app}}</b><el-tag size="small" :type="r.digest&&r.active?'success':'info'">{{!r.active?'已停用':r.digest?'已发布':r.review?.state==='pending'?'待审核':'待发布'}}</el-tag></span>
        </button>
        <p v-if="!versions.length">项目内暂无已保存的 EVA 版本。</p>
        <el-button link type="primary" @click="go('aiApplications')">进入应用管理</el-button>
      </aside>
      <div v-if="current" class="detail">
        <section>
          <header>
            <div><h3>{{current.name}} · V{{current.version}}</h3>
              <p>BM1684X　·　每个任务绑定一个摄像头</p>
            </div>
            <div class="actions">
              <el-button @click="go('aiPipeline',{app:current.app,version:vid,from:'apps'})">查看编排</el-button>
              <el-button v-if="current.digest && user.hasPerm('ai:edge:deliver')" type="primary" :disabled="!ready" @click="go('edgeDeploy',{customer:project.org,app:manifest.app,version:current.version})">前往下发</el-button>
            </div>
          </header>
          <el-alert v-for="issue in report?.issues" :key="issue" :title="issue" type="warning" :closable="false" show-icon/>
          <template v-if="manifest">
            <div class="diagram">
              <svg :width="diagram.width" :height="diagram.height" role="img" aria-label="编排分支">
                <defs><marker id="tip" markerWidth="8" markerHeight="8" refX="7" refY="3" orient="auto"><path d="M0,0 L7,3 L0,6" fill="#8ba1bc"/></marker></defs>
                <path v-for="(line,i) in diagram.lines" :key="i" :d="line" fill="none" stroke="#8ba1bc" stroke-width="1.5" marker-end="url(#tip)"/>
                <g v-for="n in diagram.nodes" :key="n.id" :transform="'translate('+n.x+','+n.y+')'">
                  <rect width="124" height="52" rx="7" fill="var(--el-bg-color)" stroke="var(--el-border-color)"/>
                  <text x="62" y="21" text-anchor="middle" font-size="13" fill="var(--el-text-color-primary)">{{titles[n.type]}}</text>
                  <text x="62" y="39" text-anchor="middle" font-size="11" fill="var(--el-color-primary)">{{n.id.slice(0,16)}}</text>
                </g>
              </svg>
            </div>
            <h4>模型依赖 · {{manifest.models.length}} 个授权标识</h4>
            <div v-for="m in manifest.dependencies" :key="m.id" class="model">
              <b>{{m.model}} · V{{m.version}}　构建 #{{m.build}}</b><el-tag type="success" size="small">{{m.precision}} 已校验</el-tag>
              <p>{{m.decoder}} · {{m.input.join(' × ')}} · {{m.labels.join(' / ')}}</p>
              <small>BMODEL　{{m.bmodel}}</small><small>ONNX　{{m.digest}}</small>
            </div>
            <p>边缘运行时　{{manifest.runtime}} · BM1684X</p>
          </template>
        </section>
        <section v-if="fields">
          <h3>现场参数</h3>
          <p v-if="current.review">提交人 #{{current.review.actor}} · {{pending?'待其他管理员审核':current.review.state==='approved'?'审核通过':current.review.state==='rejected'?'已退回':'已撤回'}} {{current.review.note}}</p>
          <p>可调项由每个任务单独保存。关闭开关后，盒子只能使用云端默认值。</p>
          <p>规则模式 1 常规检测 · 2 越过水平线 · 3 聚集 · 4 目标计数。持续时间与连续帧作用于告警节点。多边形由现场绘制，请在检测区域中加入该选项并保留常规默认值。</p>
          <el-checkbox v-for="(v,k) in extra" :key="k" :disabled="locked" :model-value="!!fields.Advanced?.[k]" @change="toggleRule(k,$event)">{{v[0]}}</el-checkbox>
          <div class="scroll">
            <table>
              <thead><tr><th>参数</th><th>默认值</th><th>允许范围</th><th>现场可调</th></tr></thead>
              <tbody>
                <tr v-for="(name,k) in numeric" :key="k"><td>{{name}}</td>
                  <td><el-input-number v-model="fields[k].Default" :aria-label="name+'默认值'" :disabled="locked" :controls="false" :precision="0"/></td>
                  <td><el-input-number v-model="fields[k].Min" :disabled="locked" :controls="false" :precision="0"/> 至
                    <el-input-number v-model="fields[k].Max" :disabled="locked" :controls="false" :precision="0"/></td>
                  <td><el-switch v-model="fields[k].Editable" :disabled="locked"/></td></tr>
                <tr v-for="(rule,k) in fields.Advanced" :key="k"><td>{{extra[k][0]}}</td>
                  <td><el-input-number v-model="rule.Default" :disabled="locked" :min="rule.Min" :max="rule.Max" :controls="false" :precision="0"/></td>
                  <td><el-input-number v-model="rule.Min" :disabled="locked" :min="extra[k][1]" :max="rule.Max" :controls="false" :precision="0"/> 至
                    <el-input-number v-model="rule.Max" :disabled="locked" :min="rule.Min" :max="extra[k][2]" :controls="false" :precision="0"/></td>
                  <td><el-switch v-model="rule.Editable" :disabled="locked"/></td></tr>
                <tr><td>检测区域</td>
                  <td><el-select v-model="fields.Region.Default" :disabled="locked" style="width:112px"><el-option v-for="k in fields.Region.Options" :key="k" :value="k" :label="regions[k]"/></el-select></td>
                  <td><el-select multiple collapse-tags collapse-tags-tooltip v-model="fields.Region.Options" :disabled="locked" style="width:200px">
                    <el-option v-for="(name,k) in regions" :key="k" :value="k" :label="name"/></el-select></td>
                  <td><el-switch v-model="fields.Region.Editable" :disabled="locked"/></td></tr>
              </tbody>
            </table>
          </div>
          <small v-if="report?.digest">清单 SHA-256　{{report.digest}}</small>
          <header class="bottom">
            <el-tag :type="ready?'success':'warning'">{{ready?(current.digest?'已发布 · 依赖有效':'预检通过'):report?.issues.length?'预检未通过':'请重新预检'}}</el-tag>
            <div class="actions">
              <el-button @click="check">重新预检</el-button>
              <template v-if="canEdit&&!current.digest">
                <template v-if="pending">
                  <el-button v-if="current.review.mine" @click="decide('withdraw')">撤回送审</el-button>
                  <template v-else>
                    <el-button @click="decide('reject')">退回修改</el-button>
                    <el-button type="primary" :disabled="!publishable" @click="publish">审核并发布</el-button>
                  </template>
                </template>
                <template v-else>
                  <el-button type="primary" :disabled="!ready" @click="decide('submit')">提交审核</el-button>
                  <el-button v-if="direct&&!current.review" :disabled="!publishable" @click="publish">平台直接发布</el-button>
                </template>
              </template>
              <el-button v-if="canEdit&&current.digest" @click="go('aiPipeline',{app:current.app,from:'apps'})">编辑并保存新版本</el-button>
            </div>
          </header>
        </section>
      </div>
      <section v-else class="intro">
        <h3>从指示灯巡检开始</h3>
        <p>使用已构建的 YOLO11n 模型创建应用，或在应用管理中创建 BM1684X 应用并保存编排。</p>
        <ol><li>在模型训练与构建中生成 BM1684X FP16 文件。</li><li>创建应用，核对检测、告警与画面输出分支。</li><li>设定现场可调范围，预检通过后发布到部署中心。</li></ol>
        <el-button v-if="!models.length" type="primary" @click="go('aiBuilds')">前往模型训练与构建</el-button>
        <el-button v-else-if="canEdit" type="primary" @click="createDialog=true">使用已构建模型</el-button>
      </section>
    </div>
    <el-dialog v-model="createDialog" title="创建指示灯应用" width="min(490px,94vw)">
      <p>将生成摄像头输入、目标检测、告警、叠加画面与事件记录分支。请选用已训练的指示灯检测模型。</p>
      <el-form v-if="models.length" label-position="top">
        <el-form-item label="应用名称"><el-input v-model="name" maxlength="80"/></el-form-item>
        <el-form-item label="BM1684X 构建"><el-select v-model="model">
          <el-option v-for="m in models" :key="m.id" :value="m.id" :label="'构建 #'+m.build+' · V'+m.version+' · '+m.labels.join(' / ')"/>
        </el-select></el-form-item>
      </el-form>
      <el-alert v-else title="项目暂无 BM1684X 构建，请先完成模型训练与构建。" type="info" :closable="false"/>
      <template #footer><el-button @click="createDialog=false">取消</el-button>
        <el-button v-if="models.length" type="primary" :loading="loading" :disabled="!model||!name.trim()" @click="create">保存编排版本</el-button>
        <el-button v-else type="primary" @click="go('aiBuilds')">前往构建</el-button>
      </template>
    </el-dialog>
  </main>
</template>
<script setup>
import {ref,computed,onMounted} from 'vue'
import {canPublish} from './publicationAccess.js'
import {useRoute,useRouter} from 'vue-router'
import {ElMessage,ElMessageBox} from 'element-plus'
import request from '../../../api/request'
import {useUserStore} from '../../../store/user'
const user=useUserStore(),router=useRouter(),route=useRoute()
const pid=ref(),vid=ref(),projects=ref([]),models=ref([]),versions=ref([]),loading=ref(false)
const createDialog=ref(false),name=ref('指示灯巡检'),model=ref(),fields=ref(),report=ref(),snapshot=ref('')
const titles={'source.rtsp':'摄像头输入','detect.yolo':'目标检测','logic.alert':'告警判断','logic.classes':'类别过滤','track.bytetrack':'目标跟踪','sink.db':'事件记录','sink.overlay':'画面叠加'}
const numeric={Confidence:'置信度（%）',Interval:'告警间隔（秒）'}
const regions={full:'全画面',left:'左半区',right:'右半区',top:'上半区',bottom:'下半区',polygon:'自定义多边形'}
const extra={MinFrames:['连续帧',1,300,1],Duration:['持续秒数',0,3600,0],MinObjects:['最少目标',1,300,1],TrackAge:['轨迹保留帧',1,300,15],LineY:['水平线高度 %',0,100,50],MinArea:['最小面积 %',0,100,0],Mode:['规则模式',1,4,1]}
function toggleRule(k,on){
  const f=fields.value
  if(!on){delete f.Advanced[k];if(!Object.keys(f.Advanced).length)delete f.Advanced;return}
  f.Advanced??={}
  const [,Min,Max,Default]=extra[k]
  f.Advanced[k]={Min,Max,Default,Editable:true}
}
const project=computed(()=>projects.value.find(p=>p.id===pid.value))
const current=computed(()=>versions.value.find(r=>r.id===vid.value))
const canEdit=computed(()=>project.value?.manage&&user.hasPerm('ai:pipeline:edit'))
const direct=ref(false)
const pending=computed(()=>current.value?.review?.state==='pending')
const locked=computed(()=>pending.value||!!current.value?.digest||!canEdit.value)
const manifest=computed(()=>report.value?.manifest)
const ready=computed(()=>manifest.value&&!report.value.issues.length&&snapshot.value===JSON.stringify(fields.value))
const publishable=computed(()=>canPublish(current.value,canEdit.value,direct.value,ready.value))
const path=()=>'/ai/projects/'+pid.value+'/publications'
const go=(target,extra={})=>router.push({name:target,query:{project:pid.value,...extra}})
const diagram=computed(()=>{
  const {nodes,edges}=manifest.value.graph
  const positions=new Map(), rows=[]
  for(const node of nodes){
    const col=Math.max(0,...edges.filter(e=>e[1]===node.id).map(e=>positions.get(e[0]).col+1))
    const row=rows[col]||0
    rows[col]=row+1
    positions.set(node.id,{...node,col,x:10+col*166,y:row*72+10})
  }
  const height=Math.max(...rows)*72
  for(const n of positions.values())n.y+=(height-rows[n.col]*72)/2
  const lines=edges.map(([a,b])=>{
    const s=positions.get(a),t=positions.get(b)
    return 'M'+(s.x+124)+' '+(s.y+26)+' C'+(s.x+150)+' '+(s.y+26)+' '+(t.x-26)+' '+(t.y+26)+' '+t.x+' '+(t.y+26)
  })
  return {width:rows.length*166-20,height,nodes:[...positions.values()],lines}
})
async function check(){
  report.value=null
  const value=JSON.stringify(fields.value),id=vid.value
  const {data}=await request.post(path()+'/'+id+'/check',{fields:fields.value},{timeout:40000})
  if(id===vid.value){snapshot.value=value;report.value=data}
}
async function pick(r){
  vid.value=r?.id
  fields.value=r?JSON.parse(JSON.stringify(r.fields)):null
  report.value=null
  if(r)await check()
}
async function load(id){
  if(!pid.value)return
  loading.value=true
  try{
    const {data}=await request.get(path())
    versions.value=data.versions
    direct.value=data.direct
    models.value=data.models
    if(!models.value.some(m=>m.id===model.value))model.value=models.value[0]?.id
    await pick(versions.value.find(r=>r.id===id)||versions.value[0])
  }finally{loading.value=false}
}
function changeProject(){
  versions.value=[];models.value=[];report.value=null
  router.replace({query:{project:pid.value}})
  return load()
}
async function create(){
  loading.value=true
  try{
    const {data}=await request.post(path()+'/indicator',{name:name.value,model:model.value})
    createDialog.value=false
    await load(data)
  }finally{loading.value=false}
}
async function decide(action){
  const id=vid.value
  const body={action,digest:current.value.review?.digest}
  if(action==='submit'){
    if(!ready.value)return
    Object.assign(body,{fields:fields.value,digest:report.value.digest})
  }else{
    body.note=(await ElMessageBox.prompt('请填写原因',action==='reject'?'退回修改':'撤回送审').catch(()=>null))?.value
    if(!body.note?.trim())return
  }
  loading.value=true
  try{
    await request.post(path()+'/'+id+'/review',body,{timeout:40000})
    await load(id)
  }finally{loading.value=false}
}
async function publish(){
  if(!publishable.value)return
  const projectId=pid.value, versionId=vid.value, digest=report.value.digest
  const ok=await ElMessageBox.confirm('发布后此版本的编排、依赖与参数不可更改。需要调整时请保存新版本。','发布 '+current.value.name+' V'+current.value.version).catch(()=>false)
  if(!ok)return
  if(projectId!==pid.value || versionId!==vid.value || !publishable.value || digest!==report.value.digest){
    ElMessage.warning('应用版本或预检结果已更新，请重新确认')
    return
  }
  loading.value=true
  try{
    await request.post(path()+'/'+versionId+'/publish',{fields:fields.value,digest},{timeout:40000})
    ElMessage.success('已发布，可在部署中心选择该版本')
    await load(vid.value)
  }finally{loading.value=false}
}
onMounted(async()=>{
  projects.value=(await request.get('/ai/projects/publication-projects')).data.filter(p=>p.org)
  pid.value=projects.value.find(p=>p.id===Number(route.query.project))?.id||projects.value[0]?.id
  model.value=Number(route.query.model)
  await load(Number(route.query.version))
  if(route.query.model && canEdit.value && model.value===Number(route.query.model))createDialog.value=true
})
</script>
<style scoped>
.publish{max-width:1500px;margin:auto;padding:16px;color:var(--el-text-color-primary)}
header,.actions,.revision span,.model{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
header,.revision span{justify-content:space-between}
.actions .el-button{margin:0}
h2,h3,h4{margin:0}h2{font-size:22px}h3{font-size:17px}h4{margin-top:16px}
p,small,li{font-size:13px;line-height:1.7;color:var(--el-text-color-secondary);margin:6px 0;overflow-wrap:anywhere}
.workspace{display:grid;grid-template-columns:250px minmax(0,1fr);gap:18px;margin-top:18px;align-items:start}
aside,section{background:var(--el-bg-color);border:1px solid var(--el-border-color-light);border-radius:12px;padding:20px}
.revision{border:1px solid var(--el-border-color-light);width:100%;background:transparent;color:inherit;border-radius:8px;cursor:pointer;text-align:left;padding:13px;margin:7px 0}
.revision strong{display:block;margin-bottom:8px;overflow-wrap:anywhere;font-size:15px}
.revision span{color:var(--el-text-color-secondary);font-size:12px}
.revision.chosen,.revision:hover{border-color:var(--el-color-primary);background:var(--el-color-primary-light-9)}
.detail{display:grid;gap:16px;min-width:0}.detail section{min-width:0}
.model{padding:14px;background:var(--el-fill-color-light);border-radius:8px;gap:6px;margin:12px 0}
.model p,small{width:100%;display:block;margin:0;font-size:12px}
small{font-family:monospace}
.scroll,.diagram{overflow:auto}.diagram{background:var(--el-fill-color-light);border-radius:8px;margin:14px 0}
.diagram svg{display:block;margin:auto}
table{width:100%;min-width:590px;border-collapse:collapse;font-size:14px;text-align:left;margin-bottom:12px}
td,th{padding:10px 6px;border-bottom:1px solid var(--el-border-color-light)}
td .el-input-number{width:80px}
.bottom{margin-top:14px}.intro{padding:30px}.intro li{font-size:15px;margin:14px 0}
@media(max-width:950px){.workspace{grid-template-columns:1fr}.publish{padding:4px}.revision{max-width:240px;margin-right:8px}}
</style>
