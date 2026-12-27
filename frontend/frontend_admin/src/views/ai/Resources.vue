<template>
  <main class="hub" v-loading="busy">
    <header>
      <div><h1>资源中心</h1><p>{{platform?'选择客户和项目，授权使用指定版本。':'查看项目收到的数据集、模型和应用。'}} 接收资源不扣设备、应用或模型额度。</p></div>
      <div class="tools">
        <el-button @click="load">刷新</el-button>
        <el-button v-if="canImport" @click="startImport">导入模型</el-button>
        <el-button v-if="platform" type="primary" @click="startSend">定向下发</el-button>
      </div>
    </header>
    <div class="cards">
      <button v-for="(label,k) in kinds" :key="k" :class="{chosen:kind===k}" @click="selectKind(k)">
        <el-icon><component :is="icons[k]"/></el-icon>
        <span>{{label}}<small>有效授权</small></span>
        <b>{{received.filter(r=>(!project||r.target===project)&&r.kind===k&&r.active).length}}</b>
      </button>
    </div>
    <section>
      <el-tabs v-model="tab">
        <el-tab-pane name="grants" :label="platform?'下发记录':'收到的资源'"/>
        <el-tab-pane name="reviews" :label="'模型审核 · '+reviews.filter(r=>r.status==='pending').length+' 待审'"/>
      </el-tabs>
      <div class="filters">
        <el-select v-model="project" @change="remember" placeholder="全部项目" filterable clearable>
          <el-option v-for="p in projects" :key="p.id" :label="projectName(p)" :value="p.id"/>
        </el-select>
        <el-select v-if="tab==='grants'" v-model="kind" clearable placeholder="全部资源类型">
          <el-option v-for="(name,k) in kinds" :key="k" :label="name" :value="k"/>
        </el-select>
        <el-input v-model.trim="search" clearable placeholder="搜索资源名称"/>
      </div>
      <p v-if="project && !byId(project)">该项目已不可见，请重新选择有权限的项目。</p>
      <p v-if="!filtered.length && (kind||search)">没有符合条件的资源。<el-button link type="primary" @click="kind='';search=''">清空筛选</el-button></p>
      <el-table v-if="tab==='grants'" :data="filtered" :empty-text="platform?'暂无下发记录，点击「定向下发」选择客户和版本。':'暂无可见资源，请核对项目或联系服务商确认授权。'">
        <el-table-column label="资源 / 版本" min-width="185"><template #default="{row}"><strong>{{row.name}}</strong><small>{{kinds[row.kind]}} · V{{row.version}}</small></template></el-table-column>
        <el-table-column label="客户 / 项目" min-width="160"><template #default="{row}">{{byId(row.target)?.company}}<small>{{byId(row.target)?.name}}</small><small v-if="row.members?.length">仅账号 #{{row.members.join("、#")}}</small></template></el-table-column>
        <el-table-column label="权限" min-width="154"><template #default="{row}">{{row.rights.map(k=>rights[k]).join('、')}}</template></el-table-column>
        <el-table-column label="授权有效期" width="156"><template #default="{row}">
          <el-tag :type="row.active?'success':'info'" size="small">{{row.active?'有效':row.revoked?'已撤销':'已失效'}}</el-tag>
          <small>{{date(row.expires)}}</small></template></el-table-column>
        <el-table-column label="操作" min-width="158"><template #default="{row}">
          <el-button link type="primary" @click="detail=row">详情</el-button>
          <el-button v-if="row.active&&canUse(row)" link type="primary" @click="use(row)">{{row.kind==='app'?'下发到盒子':'进项目'}}</el-button>
          <el-button v-if="row.kind==='data' && row.active && row.rights.includes('train') && canUse(row)" link type="primary"
            @click="router.push({name:'aiBuilds',query:{project:row.target,dataset:row.asset}})">去训练</el-button>
          <el-button v-if="row.active&&platform" link type="danger" @click="revoke(row)">撤销</el-button>
        </template></el-table-column>
      </el-table>
      <template v-else>
        <p>仅接受 PT 纯张量归档或单文件 ONNX。通过隔离检查后，由另一名有审核权限的人员确认摘要。通过审核才会进入项目模型版本库。</p>
        <el-table :data="filtered" empty-text="暂无送审模型">
          <el-table-column label="模型 / 提交人" min-width="180"><template #default="{row}">{{row.name}}<small>用户 #{{row.author}} · {{date(row.created)}}</small></template></el-table-column>
          <el-table-column label="项目" min-width="160"><template #default="{row}">{{byId(row.project)?.name}}</template></el-table-column>
          <el-table-column label="检查结果" min-width="170"><template #default="{row}">{{row.report.format||'未通过'}} · {{(row.size/1048576).toFixed(2)}} MB<small>{{row.report.reason||row.report.mode}}</small></template></el-table-column>
          <el-table-column label="状态" width="108"><template #default="{row}"><el-tag :type="colors[row.status]">{{statuses[row.status]}}</el-tag></template></el-table-column>
          <el-table-column label="操作" width="165"><template #default="{row}">
            <el-button link type="primary" @click="note='';detail=row">{{reviewable(row)?'审核':'详情'}}</el-button>
            <small v-if="row.self&&row.status==='pending'">等待其他人审核</small>
          </template></el-table-column>
        </el-table>
      </template>
    </section>

    <el-dialog :model-value="dialog==='send'" title="定向下发" width="min(580px,94vw)" @close="dialog=''" :close-on-click-modal="false">
      <el-form label-position="top" :disabled="busy">
        <el-form-item label="接收客户"><el-select v-model="form.customer" filterable placeholder="选择客户" @change="form.target=null">
          <el-option v-for="c in customers" :key="c.customer" :label="c.company" :value="c.customer"/>
        </el-select></el-form-item>
        <el-form-item label="接收项目"><el-select v-model="form.target" @change="form.members=[]" placeholder="选择客户下的项目" filterable>
          <el-option v-for="p in projects.filter(p=>p.customer===form.customer)" :key="p.id" :value="p.id" :label="p.name"/>
        </el-select></el-form-item>
        <el-form-item label="接收成员（留空即全项目）">
          <el-select multiple clearable v-model="form.members" placeholder="全部项目成员">
            <el-option v-for="m in byId(form.target)?.members" :key="m" :value="m" :label="'账号 #'+m"/>
          </el-select>
          <small>限定原始资源的访问和使用。复制、下载和训练产生的派生文件由接收项目管理。</small>
        </el-form-item>
        <el-form-item label="资源类型"><el-radio-group v-model="sendKind" @change="form.source='';form.rights=[]">
          <el-radio-button v-for="(name,k) in kinds" :key="k" :value="k">{{name}}</el-radio-button>
        </el-radio-group></el-form-item>
        <el-form-item label="指定版本"><el-select v-model="form.source" filterable placeholder="选择可分发版本" @change="form.rights=[]">
          <el-option v-for="s in sources.filter(s=>s.kind===sendKind)" :key="s.key" :label="s.label" :value="s.key"/>
        </el-select></el-form-item>
        <el-form-item label="开放权限">
          <el-checkbox :model-value="true" disabled>查看</el-checkbox>
          <el-checkbox-group v-model="form.rights" @change="syncRights">
            <el-checkbox v-for="k in options" :key="k" :value="k">{{rights[k]}}</el-checkbox>
          </el-checkbox-group>
        </el-form-item>
        <p v-if="sendKind==='app'">仅勾选「下发设备」可隐藏编排。客户实际向盒子下发时才核算授权。</p>
        <p v-else-if="form.source?.startsWith('public:')">公共模型保持只读，定向使用不开放权重下载或复制。</p>
        <p v-else>复制允许建立可独立修改的副本。撤销无法收回已下载或复制的内容。</p>
        <el-form-item label="授权天数"><el-input-number :min="1" :max="3650" :precision="0" v-model="form.days"/></el-form-item>
        <div class="summary">{{byId(form.target)?.company||'待选客户'}} · {{byId(form.target)?.name||'待选项目'}}<br/>{{selected?.label||'请选择版本'}} · {{form.days}} 天</div>
      </el-form>
      <template #footer><el-button @click="dialog=''">取消</el-button><el-button type="primary" :loading="busy" :disabled="!form.source||!form.target||!form.days" @click="send">确认下发</el-button></template>
    </el-dialog>
    <el-dialog :model-value="dialog==='import'" title="导入模型并送审" width="min(520px,94vw)" @close="dialog=''" destroy-on-close>
      <el-form label-position="top" :disabled="busy">
        <el-form-item label="所属项目"><el-select v-model="form.target" filterable>
          <el-option v-for="p in projects" :key="p.id" :value="p.id" :label="projectName(p)"/>
        </el-select></el-form-item>
        <el-form-item label="模型系列名称"><el-input v-model.trim="form.name" maxlength="100" placeholder="同一系列使用相同名称"/></el-form-item>
        <el-form-item label="待检查文件"><input type="file" :accept="formats.join(',')" @change="file=$event.target.files[0]"/></el-form-item>
        <p>已授权格式 {{formats.join(' / ')}}，单文件上限 256 MB。含自定义代码或外部权重的模型会被拦截。</p>
      </el-form>
      <template #footer><el-button @click="dialog=''">取消</el-button><el-button type="primary" :loading="busy" :disabled="!form.target||!form.name||!file" @click="upload">提交检查</el-button></template>
    </el-dialog>
    <el-dialog :model-value="!!detail" width="min(620px,94vw)" :title="detail?.name" @close="detail=null">
      <template v-if="detail">
        <p>{{byId(detail.target||detail.project)?.company}} · {{byId(detail.target||detail.project)?.name}}</p>
        <small>SHA-256 摘要</small><code>{{detail.digest}}</code>
        <template v-if="detail.report">
          <p>{{statuses[detail.status]}} · {{detail.report.reason||detail.report.mode}}</p>
          <p v-if="detail.report.operators">算子 · {{detail.report.operators.join('、')}}</p>
          <p v-if="detail.note">审核人 #{{detail.reviewer}} · {{detail.note}}</p>
          <template v-if="reviewable(detail)">
            <el-input type="textarea" v-model.trim="note" placeholder="填写审核意见" maxlength="400"/>
            <div class="tools"><el-button :disabled="!note||busy" type="danger" @click="decide(false)">驳回</el-button><el-button :disabled="!note||busy" type="primary" @click="decide(true)">审核通过</el-button></div>
          </template>
        </template>
        <template v-else>
          <p>下发人 #{{detail.issuer}} · {{date(detail.created)}} 至 {{date(detail.expires)}}</p>
          <p>版本 V{{detail.version}} · {{detail.rights.map(k=>rights[k]).join('、')}}</p>
          <div v-if="detail.quality"><h3>冻结版本质量</h3>
            <div v-for="(v,k) in detail.quality" :key="k" class="evidence"><b>{{k}}</b><span>{{v||'未评估'}}</span></div>
          </div>
          <template v-if="detail.graph">
            <p v-if="detail.graph.steps">编排步骤 · {{detail.graph.steps.join(' → ')}}</p>
            <template v-else>
              <p>应用结构 · 只展示节点与连接，隐藏配置和权重</p>
              <div v-for="n in detail.graph.nodes" :key="n.index" class="evidence">
                <b>{{n.index+1}} · {{n.type}}</b>
                <span>{{detail.graph.edges?.filter(e=>e[0]===n.index).map(e=>'→ '+(e[1]+1)).join('、')}}</span>
              </div>
            </template>
          </template>
        </template>
      </template>
    </el-dialog>
  </main>
</template>
<script setup>
import {deliveredAppQuery} from './pipeline/authoring.js'
import {preferredProject,rememberProject} from './projects/history.js'
import {ref,computed,onMounted} from 'vue'
import {useRoute,useRouter} from 'vue-router'
import {ElMessage,ElMessageBox} from 'element-plus'
import request from '../../api/request'
import {useUserStore} from '../../store/user'
const user=useUserStore(),router=useRouter(),route=useRoute()
const kinds={data:'数据集',model:'模型',app:'应用'},icons={data:'Coin',model:'Box',app:'Grid'}
const rights={view:'查看',use:'使用',train:'训练 / 微调',copy:'复制并修改',download:'下载',graph:'查看编排',deploy:'下发设备'}
const statuses={pending:'待审核',approved:'已通过',blocked:'检查拦截',rejected:'已驳回'}
const colors={pending:'warning',approved:'success',blocked:'danger',rejected:'info'}
const api='/ai/projects/resources'
const busy=ref(false),tab=ref('grants'),kind=ref(Object.hasOwn(kinds,route.query.kind) ? route.query.kind : ''),project=ref(Number(route.query.project)||null),search=ref('')
const platform=ref(false),projects=ref([]),sources=ref([]),received=ref([]),reviews=ref([])
const dialog=ref(''),form=ref({rights:[],source:''}),sendKind=ref('data'),file=ref(),detail=ref(),note=ref('')
const formats=computed(()=>['pt','onnx'].filter(k=>user.hasPerm('ai:resource:'+k)).map(k=>'.'+k))
const canImport=computed(()=>formats.value.length>0&&projects.value.length>0)
const byId=id=>projects.value.find(p=>p.id===id)
const date=v=>new Date(v).toLocaleString('zh-CN',{hour12:false})
const projectName=p=>p.company+' · '+p.name
const customers=computed(()=>[...new Map(projects.value.map(p=>[p.customer,p])).values()])
const selected=computed(()=>sources.value.find(s=>s.key===form.value.source))
const options=computed(()=>{
  if(!selected.value)return []
  if(sendKind.value==='app')return ['deploy','graph']
  if(form.value.source.startsWith('public:'))return ['use','deploy']
  return ['use',...(sendKind.value==='model'?['deploy']:[]),...(sendKind.value==='data'||selected.value.trainable?['train']:[]),'copy','download']
})
const filtered=computed(()=>(tab.value==='grants'?received.value:reviews.value).filter(r=>
  (!project.value||project.value===(r.target||r.project))&&(!r.kind||!kind.value||r.kind===kind.value)&&
  r.name.toLowerCase().includes(search.value.toLowerCase())))
const reviewable=r=>r.status==='pending'&&!r.self&&user.hasPerm('ai:resource:review')
const canUse=r=>r.kind==='app'?r.rights.includes('deploy')&&user.hasPerm('ai:edge:deliver')&&user.hasPerm('ai:edge:list'):user.hasPerm('ai:training:list')
async function use(r){
  if(r.kind!=='app')return router.push({name:'aiProjects',query:{project:r.target,tab:r.kind==='data'?0:2}})
  busy.value=true
  try{
    const {data}=await request.get('/ai/projects/accounts/'+r.customer+'/'+r.target)
    const query=deliveredAppQuery(r,data.Apps||[])
    if(!query)return ElMessage.warning('该授权版本暂不可安装，请联系发布方核对授权和设备构建。')
    return router.push({name:'edgeDeploy',query})
  }finally{busy.value=false}
}
function remember(){
  if(byId(project.value))rememberProject(user,project.value,0)
}
function selectKind(k){tab.value='grants';kind.value=kind.value===k?'':k}
async function load(){
  busy.value=true
  try{
    const {data}=await request.get(api)
    platform.value=data.platform;projects.value=data.projects;sources.value=data.sources
    received.value=data.deliveries;reviews.value=data.reviews
  }finally{busy.value=false}
}
function startSend(){
  sendKind.value=kind.value||'data'
  form.value={customer:byId(project.value)?.customer,target:project.value,days:30,members:[],source:'',rights:[]}
  dialog.value='send'
}
function startImport(){
  form.value={name:'',target:project.value||undefined,rights:[]}
  file.value=null;dialog.value='import'
}
async function post(path,body,message,view='grants'){
  if(busy.value)return
  busy.value=true
  try{
    const {data}=await request.post(api+path,body,{timeout:90000})
    if(data.status==='blocked')ElMessage.error(data.report.reason)
    else ElMessage.success(message)
    dialog.value='';detail.value=null;tab.value=view;search.value='';kind.value='';project.value=data.target||data.project
    await load()
  }finally{busy.value=false}
}
function syncRights(values){
  if(sendKind.value!=='app' && (values.includes('deploy')||values.includes('train'))&&!values.includes('use')){
    form.value.rights=[...values,'use']
  }
}
function send(){
  const data={...form.value}
  if((data.rights.includes('train')||(sendKind.value==='model'&&data.rights.includes('deploy')))&&!data.rights.includes('use'))data.rights=[...data.rights,'use']
  return post('/send',data,'资源已下发，可在接收项目中查看')
}
async function revoke(r){
  try{await ElMessageBox.confirm('撤销「'+r.name+'」的新增使用权限？已安装应用仍可运行，已复制或下载的内容不会被收回。','撤销授权',{confirmButtonText:'确认撤销',cancelButtonText:'取消'})}catch{return}
  return post('/'+r.id+'/revoke',{},'授权已撤销')
}
function upload(){
  if(file.value.size>256*1024**2)return ElMessage.warning('文件超过 256 MB')
  const data=new FormData()
  data.append('name',form.value.name);data.append('file',file.value)
  return post('/'+form.value.target+'/imports',data,'已送交独立审核','reviews')
}
function decide(approve){
  return post('/imports/'+detail.value.id+'/decision',{approve,digest:detail.value.digest,note:note.value},approve?'版本已发布':'已驳回','reviews')
}
onMounted(async()=>{
  await load()
  if(route.query.project==null)project.value=preferredProject(user,projects.value)?.id
  remember()
})
</script>
<style scoped>
.hub{display:grid;grid-template-columns:minmax(0,1fr);gap:20px;color:var(--el-text-color-primary)}
header,.tools,.filters,.evidence,.cards button{display:flex;gap:12px;align-items:center;flex-wrap:wrap}
header,.evidence{justify-content:space-between}
h1{font-size:24px;margin:0}p,small{color:var(--el-text-color-regular);line-height:1.65}
small{display:block;font-size:12px;color:var(--el-text-color-secondary);margin-top:5px}
header p{margin:7px 0 0;font-size:14px}
.tools .el-button{margin-left:0}.tools{margin:10px 0}
section,.cards button{background:var(--el-bg-color);border:1px solid var(--el-border-color-lighter);border-radius:12px}
section{padding:10px 22px 24px;min-width:0}
.cards{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px}
.cards button{cursor:pointer;padding:18px 20px;text-align:left;color:inherit;font:inherit}
.cards button:hover,.cards button.chosen{border-color:var(--el-color-primary)}
.cards .el-icon{font-size:22px;padding:11px;border-radius:10px;background:var(--el-color-primary-light-9);color:var(--el-color-primary)}
.cards b{font-size:28px;margin-left:auto}.filters{margin:8px 0 18px}.filters .el-select{width:244px}.filters .el-input{width:210px}
.summary,code{display:block;padding:14px;border-radius:8px;background:var(--el-fill-color-light);line-height:1.7;overflow-wrap:anywhere}
.evidence{padding:10px 0;border-bottom:1px solid var(--el-border-color-lighter);font-size:14px}
.el-checkbox-group{display:flex;flex-wrap:wrap}
@media(max-width:700px){.cards{gap:6px}.cards button{padding:10px;gap:4px}.cards .el-icon{display:none}.cards b{font-size:20px}section{padding:8px}}
</style>
