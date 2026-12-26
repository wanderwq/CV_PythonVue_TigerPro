<template>
  <main class="builds">
    <header>
      <div><h2>模型训练与构建</h2><p>训练 YOLO11n 检测模型，在固定验证集上对比版本，再构建边缘模型。</p></div>
      <div class="actions">
        <el-select v-model="pid" placeholder="选择客户项目" style="width:220px" @change="switchProject">
          <el-option v-for="p in projects" :key="p.id" :label="p.name" :value="p.id"/>
        </el-select>
        <el-button v-if="pid && user.hasPerm('ai:edge:list')" @click="go('edgeLicenses')">账户授权</el-button>
      </div>
    </header>
    <el-empty v-if="!pid" description="暂无可访问的客户项目"/>
    <div v-else class="workspace">
      <section>
        <h3>新建训练</h3>
        <div class="hardware"><b>YOLO11n · 640 × 640</b><p>隔离队列 · 统一导出 640 检测模型 · {{gpu?'支持 GPU 训练':'仅 CPU'}}</p></div>
        <el-form label-position="top" :disabled="busy || !canAdd">
          <el-collapse><el-collapse-item title="直接构建已审核 ONNX">
            <small>本项目静态 YOLO11 检测模型，需 names 标签元数据。CPU 试运行通过后编译 BM1684X，无需训练。</small>
            <el-select v-model="source" placeholder="选择 ONNX"><el-option v-for="a in imports" :key="a.id" :value="a.id" :label="a.name+' V'+a.version"/></el-select>
            <el-button :disabled="!source" @click="send('',{onnx:source})">加入构建队列</el-button>
          </el-collapse-item></el-collapse>
          <el-form-item label="计算资源"><el-radio-group v-model="device">
            <el-radio-button value="cpu">CPU</el-radio-button><el-radio-button v-if="gpu" value="gpu">独立 GPU · 1 卡</el-radio-button>
          </el-radio-group></el-form-item>
          <el-form-item label="数据集版本">
            <el-select v-model="dataset" placeholder="选择已授权训练的数据集" @change="parent=null">
              <el-option v-for="d in datasets" :key="d.id" :value="d.id" :label="d.name+' · V'+d.version+' (#'+d.id+')'"/>
            </el-select>
            <small v-if="selected">训练 {{selected.counts.train}} 张 · 验证 {{selected.counts.val}} 张 · {{selected.classes.length}} 类</small>
          </el-form-item>
          <el-form-item label="初始权重">
            <el-select v-model="parent" clearable placeholder="YOLO11n 预训练权重">
              <el-option v-for="w in weights" :key="'pt'+w.id" :value="'pt'+w.id" :label="'已审核 PT · '+w.name+' V'+w.version"/>
              <el-option v-for="r in parents" :key="r.id" :label="'继续迭代 #'+r.id+' · V'+r.evidence.version" :value="r.id"/>
            </el-select>
          </el-form-item>
          <el-form-item label="训练模式">
            <el-radio-group v-model="mode">
              <el-radio-button value="recommended">推荐</el-radio-button>
              <el-radio-button value="custom">自定义</el-radio-button>
              <el-radio-button value="expert">专家</el-radio-button>
            </el-radio-group>
            <small v-if="mode==='recommended'">3 轮 · SGD · 学习率 0.01</small>
          </el-form-item>
          <el-form-item v-if="mode!=='recommended'" label="训练轮数">
            <el-input-number v-model="epochs" :min="1" :max="300" :precision="0"/>
          </el-form-item>
          <template v-if="mode==='expert'">
            <el-form-item label="训练分辨率"><el-select v-model="size"><el-option v-for="n in [320,416,512,640]" :key="n" :value="n" :label="n+' × '+n"/></el-select></el-form-item>
            <el-form-item label="每批样本"><el-radio-group v-model="batch"><el-radio-button v-for="n in [2,4,8]" :key="n" :value="n">{{n}}</el-radio-button></el-radio-group></el-form-item>
            <el-form-item label="数据增强"><el-radio-group v-model="augmentation"><el-radio-button value="off">关闭</el-radio-button><el-radio-button value="standard">标准</el-radio-button><el-radio-button value="strong">加强</el-radio-button></el-radio-group></el-form-item>
            <el-form-item label="优化器"><el-select v-model="optimizer"><el-option value="SGD"/><el-option value="AdamW"/></el-select></el-form-item>
            <el-form-item label="学习率"><el-input-number v-model="lr" :step=".001" :precision="5" :min=".00001" :max=".1"/></el-form-item>
            <el-form-item label="召回率统计置信度"><el-input-number v-model="confidence" :step=".05" :min=".001" :max=".99"/></el-form-item>
            <el-form-item label="NMS 重叠阈值"><el-input-number v-model="iou" :step=".05" :min=".01" :max=".99"/></el-form-item>
          </template>
          <el-form-item label="构建目标">
            <el-select v-model="target">
              <el-option value="BM1684X" label="BM1684X · FP16（含 ONNX）"/>
              <el-option value="ONNX" label="仅导出 ONNX · FP32"/>
            </el-select>
          </el-form-item>
          <el-button type="primary" style="width:100%" :disabled="!selected" :loading="busy" @click="submit">加入训练队列</el-button>
        </el-form>
        <p v-if="!canAdd">请由项目管理员提交训练。</p>
        <el-alert v-else-if="!datasets.length && !user.hasPerm('ai:resource:list')"
          type="warning" :closable="false" title="当前账号没有资源中心查看权限"
          description="若要使用平台下发的数据集，请联系管理员为当前组织角色开通资源中心查看权限，并确认数据集已授权训练。也可以在项目中心发布自己的数据集。"/>
        <p v-else-if="!datasets.length">请先在项目中心发布数据集，或由平台下发带训练权限的数据版本。</p>
        <p v-else>GPU 按占用时长计量，CPU 不计卡时。应用下发至盒子后才占用授权。</p>
        <div v-if="!datasets.length && user.isAdmin && !user.contextOrgId && user.hasPerm('ai:resource:send')">
          <el-button text bg type="primary" :disabled="busy" @click="sample">下发合成示例数据集</el-button>
        </div>
        <el-button link type="primary" @click="go('aiProjects')">项目中心</el-button>
        <el-button v-if="user.hasPerm('ai:resource:list')" link type="primary" @click="go('resources')">资源中心</el-button>
      </section>
      <section class="runs">
        <header><h3>训练记录 <small>最近 {{runs.length}} 条</small></h3><el-button @click="load()">刷新</el-button></header>
        <el-empty v-if="!runs.length" description="提交后，可在这里跟踪训练、评测和芯片构建进度"/>
        <article v-for="r in runs" :key="r.id">
          <header>
            <b>#{{r.id}}　{{r.plan.data.name}} · V{{r.plan.data.version}}</b>
            <el-tag :type="r.error?'danger':r.state==='ready'?'success':'info'">{{status(r)}}</el-tag>
          </header>
          <p>{{new Date(r.created).toLocaleString('zh-CN',{hour12:false})}} · {{r.plan.onnx?'ONNX 直接构建':r.plan.parent?'迭代自 #'+r.plan.parent:'预训练权重'}} · {{r.plan.device?.toUpperCase()}} · {{r.plan.target}} · {{r.epoch}} / {{r.plan.epochs}} 轮</p>
          <el-progress v-if="r.state==='training'&&!r.plan.onnx" :percentage="Math.floor(r.epoch*100/r.plan.epochs)" :show-text="false"/>
          <p v-if="r.error" class="error">{{r.error}}</p>
          <div v-if="r.evidence.release" class="metrics">
            <div><small>模型版本</small><b>#{{r.evidence.family}} · V{{r.evidence.version}}</b></div>
            <div><small>验证集</small><b>{{r.evidence.images}} 张</b></div>
            <div><small>mAP@0.5</small><b>{{percent(r.evidence.map50)}}</b></div>
            <div><small>类别与解码</small><b>已校验</b></div>
          </div>
          <div class="actions">
            <el-button v-if="r.evidence.bmodel && user.hasPerm('ai:pipeline:query')" link type="primary"
              @click="router.push({name:'publications',query:{project:pid,model:r.evidence.release}})">创建应用</el-button>
            <el-button link type="primary" @click="inspect(r)">查看详情</el-button>
            <el-button v-if="canAdd && parents.some(p=>p.id===r.id)" link type="primary" @click="parent=r.id">设为迭代起点</el-button>
            <template v-if="canEdit && !r.command">
              <el-button v-for="a in controls(r)" :key="a" :disabled="busy" link :type="a==='cancel'?'danger':'primary'" @click="control(r,a)">{{actions[a]}}</el-button>
            </template>
          </div>
        </article>
      </section>
    </div>
    <el-drawer v-model="drawer" title="训练详情与同集评测" size="min(600px, 100vw)">
      <template v-if="detail">
        <h3>任务 #{{detail.id}} · {{status(detail)}}</h3>
        <p v-if="!detail.plan.onnx">{{detail.plan.size}} 像素 · 每批 {{detail.plan.batch}} 张 · {{detail.plan.optimizer}} · 学习率 {{detail.plan.lr}} · 置信度 {{detail.plan.confidence}} · NMS {{detail.plan.iou}}</p>
        <p>类别顺序　{{detail.plan.data.classes.join(' / ')}}</p>
        <small>数据快照 SHA-256</small><code>{{detail.plan.data.digest}}</code>
        <template v-if="e.release">
          <p v-if="detail.plan.onnx">直接构建 · 已通过 CPU 试运行，未测精度。</p><template v-else><h3>验证集 · {{e.images}} 张</h3>
          <el-select v-model="baseId" clearable :disabled="!matches.length" :placeholder="matches.length?'选择同集基线':'暂无数据、标签与阈值一致的基线'">
            <el-option v-for="m in matches" :key="m.id" :value="m.id" :label="'任务 #'+m.id+' · V'+m.evidence.version"/>
          </el-select>
          <p>mAP@0.5　{{percent(e.map50)}}　{{delta(e.map50,baseline?.map50)}}</p>
          <table><thead><tr><th>类别</th><th>目标数</th><th>AP50</th><th>召回率</th><th>精确率</th><th>F1</th><th>误检 / 漏检</th><th v-if="baseline">召回变化</th></tr></thead>
            <tbody><tr v-for="(v,i) in e.perClass" :key="i"><td>{{detail.plan.data.classes[i]}}</td><td>{{v.objects}}</td><td>{{percent(v.ap)}}</td><td>{{percent(v.recall)}}</td><td>{{percent(v.precision)}}</td><td>{{percent(v.f1)}}</td><td>{{v.falsePositive??"—"}} / {{v.missed??"—"}}</td><td v-if="baseline">{{delta(v.recall,baseline.perClass[i]?.recall)||'—'}}</td></tr></tbody>
          </table>
          <p v-if="e.images<10">验证样本较少，仅供流程验证，请用有代表性的数据集复测。</p>
          <p>AP 使用 101 点插值，最低分数 0.001。无标注目标的类别不参与均值。</p>
          </template><h3>导出与构建</h3>
          <p>ONNX #{{e.release}} · {{e.input.join(' × ')}} → {{e.output.join(' × ')}} · {{e.decoder}}</p>
          <p v-if="!detail.plan.onnx">PT 与 ONNX 首图最大绝对误差 {{e.maxAbsDiff.toPrecision(3)}}。边缘端解码抽检通过。</p>
          <p v-if="e.bmodel">{{e.chip}} · {{e.precision}} · {{e.compiler}} · {{e.format}} · {{(e.bytes/1e6).toFixed(2)}} MB。待 SE7 实机精度和吞吐验收。</p>
          <p v-for="(v,k) in e.runtime" :key="k">{{k}}　{{v}}</p>
        </template>
        <template v-for="k in ['initial','checkpoint','best','onnx','bmodel']" :key="k">
          <template v-if="e[k]"><small>{{titles[k]}} SHA-256</small><code>{{e[k]}}</code></template>
        </template>
      </template>
    </el-drawer>
  </main>
</template>
<script setup>
import {computed, onMounted, onUnmounted, ref} from 'vue'
import {useRoute,useRouter} from 'vue-router'
import {ElMessage,ElMessageBox} from 'element-plus'
import request from '../../api/request'
import {useUserStore} from '../../store/user'

const route=useRoute(),router=useRouter(),user=useUserStore()
const device=ref('cpu'),gpu=ref(false),weights=ref([])
const pid=ref(), projects=ref([]), datasets=ref([]), runs=ref([]), busy=ref(false)
const mode=ref('recommended'), target=ref('BM1684X'), dataset=ref(), parent=ref(null)
const source=ref(),imports=ref([]),batch=ref(2),size=ref(640),augmentation=ref("standard")
const epochs=ref(3),optimizer=ref('SGD'),lr=ref(.01),confidence=ref(.25),iou=ref(.45)
const focus=ref(), drawer=ref(false), baseId=ref()
const detail=computed(()=>runs.value.find(r=>r.id===focus.value))
const e=computed(()=>detail.value?.evidence||{})
const matches=computed(()=>runs.value.filter(r=>r.id!==focus.value && e.value.comparison && r.evidence.comparison===e.value.comparison))
const baseline=computed(()=>matches.value.find(r=>r.id===baseId.value)?.evidence)
const selected=computed(()=>datasets.value.find(d=>d.id===dataset.value))
const project=computed(()=>projects.value.find(p=>p.id===pid.value))
const canAdd=computed(()=>project.value?.manage && user.hasPerm('ai:training:add'))
const canEdit=computed(()=>project.value?.manage && user.hasPerm('ai:training:edit'))
const parents=computed(()=>runs.value.filter(r=>r.evidence.release && datasets.value.some(d=>d.id===r.plan.data.id)
  && JSON.stringify(r.plan.data.classes)===JSON.stringify(selected.value?.classes)))
const states={queued:'排队中',training:'训练中',paused:'已暂停',cancelled:'已取消',evaluating:'导出与评测中',compiling:'芯片构建中',failed:'未完成',compile_failed:'芯片构建失败',ready:'ONNX 已发布'}
const titles={initial:'初始权重',checkpoint:'训练断点',best:'最佳权重',onnx:'ONNX',bmodel:'BMODEL'}
const actions={pause:'暂停',cancel:'取消任务',resume:'继续训练',retry:'重试'}
const status=r=>r.command?actions[r.command]+'中':r.evidence.bmodel?'已构建 · 待实机验收':states[r.state]
const percent=v=>v==null?'—':(100*v).toFixed(2)+'%'
const delta=(v,b)=>v==null||b==null?'':(v>b?'+':'')+((v-b)*100).toFixed(2)+' 个百分点'
const go=name=>router.push({name,query:{project:pid.value}})
const path=()=>'/ai/projects/'+pid.value+'/builds'
function controls(r){
  if(r.state==='training' && !r.evidence.best)return r.epoch+1<r.plan.epochs?['pause','cancel']:['cancel']
  return ({queued:['cancel'],paused:['resume','cancel'],failed:['retry'],compile_failed:['retry']})[r.state]||[]
}
function inspect(r){
  focus.value=r.id
  baseId.value=matches.value.find(m=>m.id===r.plan.parent)?.id
  drawer.value=true
}
let timer,serial=0
async function load(){
  clearTimeout(timer)
  if(!pid.value)return
  const id=++serial
  const {data}=await request.get(path())
  if(serial!==id)return
  imports.value=data.onnx||[]
  if(!imports.value.some(x=>x.id===source.value))source.value=undefined
  gpu.value=data.gpu;weights.value=data.weights||[]
  datasets.value=data.datasets
  runs.value=data.runs
  if(!selected.value)dataset.value=data.datasets[0]?.id
  if(!parents.value.some(r=>r.id===parent.value)&&!weights.value.some(w=>"pt"+w.id===parent.value))parent.value=null
  if(data.runs.some(r=>['queued','training','evaluating','compiling'].includes(r.state)))timer=setTimeout(load,3000)
}
function switchProject(){
  dataset.value=parent.value=null
  runs.value=[]
  datasets.value=[]
  drawer.value=false
  router.replace({query:{project:pid.value}})
  return load()
}
async function send(suffix,body){
  busy.value=true
  try{
    await request.post(path()+suffix,body)
    ElMessage.success(suffix?'操作已提交':'已加入训练队列')
    await load()
  }finally{busy.value=false}
}
async function sample(){
  const p=project.value
  const ok=await ElMessageBox.confirm('向「'+p.name+'」下发 4 张合成指示灯图片，授予 30 天查看、使用和训练权限。确认下发？','下发示例数据集').catch(()=>false)
  if(!ok || p.id!==pid.value)return
  busy.value=true
  try{
    await request.post('/ai/projects/resources/send',{source:'data:lamp',customer:p.org,target:p.id,days:30,rights:['use','train']})
    await load()
    ElMessage.success('示例已下发，可在资源中心撤销')
  }finally{busy.value=false}
}
function submit(){
  return send('',{mode:mode.value,epochs:epochs.value,dataset:dataset.value,device:device.value,parent:typeof parent.value==="number"?parent.value:null,pt:typeof parent.value==="string"?Number(parent.value.slice(2)):null,
    batch:batch.value,size:size.value,augmentation:augmentation.value,optimizer:optimizer.value,lr:lr.value,confidence:confidence.value,iou:iou.value,target:target.value})
}
async function control(r,action){
  if(action==='cancel'){
    const ok=await ElMessageBox.confirm('取消后无法继续本次训练。确认取消任务 #'+r.id+'？','取消任务').catch(()=>false)
    if(!ok)return
  }
  await send('/'+r.id+'/control',{action})
}
onMounted(async()=>{
  projects.value=(await request.get('/ai/projects')).data.filter(p=>p.org)
  dataset.value=Number(route.query.dataset)
  pid.value=projects.value.find(p=>p.id===Number(route.query.project))?.id||projects.value[0]?.id
  await load()
})
onUnmounted(()=>{serial++;clearTimeout(timer)})
</script>
<style scoped>
.builds{color:var(--el-text-color-primary);max-width:1440px;margin:auto;padding:16px}
header,.actions{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
.actions{justify-content:flex-start;gap:8px}.actions .el-button{margin:0}
h2,h3,p{margin:0}h2{font-size:22px}h3{font-size:17px}
p,small{font-size:13px;color:var(--el-text-color-secondary);line-height:1.65;margin:6px 0}
.workspace{display:grid;grid-template-columns:minmax(310px,340px) minmax(0,1fr);gap:18px;margin-top:18px;align-items:start}
section{border:1px solid var(--el-border-color-light);border-radius:12px;padding:22px;background:var(--el-bg-color)}
.hardware,.metrics,code{background:var(--el-fill-color-light);border-radius:8px;display:block;padding:14px;margin:16px 0}
.hardware b{color:var(--el-color-primary)}.hardware p{margin-bottom:0}
article{border-top:1px solid var(--el-border-color-light);padding:20px 0;margin-top:12px;overflow-wrap:anywhere}
article:last-child{padding-bottom:0}
.metrics{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}.metrics b,small{display:block}
.error{color:var(--el-color-danger)}code,td{overflow-wrap:anywhere}
table{font-size:13px;width:100%;text-align:left;border-collapse:collapse}
th,td{border-bottom:1px solid var(--el-border-color-light);padding:10px 3px}
:deep(.el-drawer__body) h3{margin:16px 0}
@media(max-width:980px){.workspace{grid-template-columns:1fr}.metrics{grid-template-columns:repeat(2,1fr)}.builds{padding:4px}section{padding:16px}}
</style>
