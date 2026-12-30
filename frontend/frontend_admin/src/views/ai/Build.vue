<template>
  <main class="builds">
    <header>
      <div><h2>模型训练与构建</h2><p>选择已发布的数据 → 训练目标检测模型 → 检查效果 → 制作应用</p></div>
      <div class="actions">
        <el-select :model-value="pid" :disabled="busy" placeholder="选择客户项目" style="width:220px" @change="switchProject">
          <el-option v-for="p in projects" :key="p.id" :label="p.name" :value="p.id"/>
        </el-select>
        <el-button v-if="pid && user.hasPerm('ai:edge:list')" @click="go('edgeLicenses')">套餐与用量</el-button>
      </div>
    </header>
    <el-empty v-if="!pid" :description="!projects.length?'暂无可访问的客户项目，请联系管理员':$route.query.project?'链接中的项目不可用，请重新选择项目':'请在右上角选择训练项目'" />
    <div v-else class="workspace">
      <section>
        <h3>准备训练数据</h3>
        <p>上传新数据后，先检查标注并在项目中发布版本。也可以直接选用已获授权的版本。</p>
        <div class="actions">
          <el-button v-if="canAdd" plain @click="go('aiTraining',{tab:'dataset'})">上传与标注</el-button>
          <el-button plain @click="go('aiProjects',{tab:0})">已发布版本</el-button>
          <el-button v-if="user.hasPerm('ai:resource:list')" link type="primary" @click="go('resources',{kind:'data'})">收到的数据集</el-button>
        </div>
        <el-alert v-if="notice" :title="notice" type="warning" :closable="false"/>
        <div class="hardware"><b>目标检测 · YOLO11n</b><p>默认使用推荐基础模型，适合识别画面中的目标位置与类别。</p></div>
        <el-form label-position="top" :disabled="busy || !canAdd">
          <el-form-item label="数据集版本">
            <el-select v-model="dataset" placeholder="选择已授权训练的数据集" @change="chooseData">
              <el-option v-for="d in datasets" :key="d.id" :value="d.id" :label="d.name+' · V'+d.version+' (#'+d.id+')'"/>
            </el-select>
            <small v-if="selected">训练 {{selected.counts.train}} 张 · 验证 {{selected.counts.val}} 张 · {{selected.classes.length}} 类<br/>{{selected.classes.slice(0,6).join("、")}}{{selected.classes.length>6?"…":""}}</small>
          </el-form-item>
          <TrainingQuality v-if="selected" :key="pid+'-'+selected.id" :project="pid" :asset="selected.id" :counts="selected.counts" :preview="user.hasPerm('ai:training:query')"
            :editable="canAdd&&canEdit&&user.hasPerm('ai:training:query')" @checked="qualityOk=$event"/>
          <el-form-item label="基础模型">
            <el-select v-model="parent" clearable placeholder="推荐 · YOLO11n">
              <el-option v-for="w in weights" :key="'pt'+w.id" :value="'pt'+w.id" :label="'已审核 PT · '+w.name+' V'+w.version"/>
              <el-option v-for="r in parents" :key="r.id" :label="'继续迭代 #'+r.id+' · V'+r.evidence.version" :value="r.id"/>
            </el-select>
          </el-form-item>
          <details class="base-models" v-if="catalog.length">
            <summary>公共基础模型推荐 · {{recommended.filter(m=>m.granted).length}} 个已授权</summary>
            <p>优先显示已获使用与部署权限的模型，再按类别名称匹配。公共 ONNX 可直接构建，不能用作训练起点。需要训练时请选择上方推荐模型或已审核的 PT。</p>
            <el-input v-model="modelSearch" placeholder="搜索模型、分类或标识" clearable/>
            <div v-for="m in recommended.slice(0,6)" :key="m.id">
              <b>{{m.name}}</b> · {{m.hits.length?'匹配 '+m.hits.join('、'):m.category||'目标检测'}}
              <el-button link type="primary" size="small" @click="useCatalog(m)">{{m.granted?'使用模型':'查看授权要求'}}</el-button>
            </div>
            <p v-if="!recommended.length">没有匹配的基础模型，请调整关键词。</p>
            <el-button link type="primary" @click="go('aiModel')">查看全部模型</el-button>
          </details>
          <el-form-item label="计算资源"><el-radio-group v-model="device">
            <el-radio-button value="cpu">CPU</el-radio-button><el-radio-button v-if="gpu" value="gpu">独立 GPU · 1 卡</el-radio-button>
          </el-radio-group></el-form-item>
          <el-form-item label="训练模式">
            <el-radio-group v-model="mode">
              <el-radio-button value="recommended">推荐</el-radio-button>
              <el-radio-button value="custom">自定义</el-radio-button>
              <el-radio-button value="expert">专家</el-radio-button>
            </el-radio-group>
            <small v-if="mode==='recommended'">用 3 轮快速检查检测效果，更多设置请选“专家”</small>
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
            <details class="base-models"><summary>专家参数如何调整？</summary>
              <p>分辨率以像素为单位。提高到 640 可保留小目标细节，降低可节省显存。每批样本是每次更新使用的图片数，显存不足先减到 2 张。</p>
              <p>数据增强用来模拟现场变化。光照和视角变化大可试加强，细节敏感场景建议从标准开始。优化器决定如何更新权重，建议先用 SGD，收敛慢时小幅降低学习率并试用 AdamW。</p>
              <p>学习率控制每次更新的步长，损失震荡可减半。置信度是 0 至 1 的分数，调高会过滤低分预测。NMS 是重叠框去重，降低重叠阈值可减少重复框，密集场景可适度调高。</p>
            </details>
          </template>
          <el-form-item label="训练完成后">
            <el-select v-model="target">
              <el-option value="BM1684X" label="生成盒子可用版本（BM1684X）"/>
              <el-option value="ONNX" label="仅导出 ONNX，稍后再构建"/>
            </el-select>
          </el-form-item>
          <p>{{device==='gpu'?quotaHint(quota)+'。使用 1 张卡，排队不计时，按实际训练时长计量。':'CPU 训练不消耗 GPU 卡时，可能需要更长时间。'}}</p>
          <el-button type="primary" style="width:100%" :disabled="!selected||!qualityOk" :loading="busy" @click="submit">核对并开始训练</el-button>
          <el-collapse v-model="extra"><el-collapse-item name="build" title="已有模型，跳过训练直接构建">
            <small>本项目已审核或训练导出的 ONNX 模型需要包含类别名称，构建后可以制作应用。</small>
            <el-select v-model="source" placeholder="选择 ONNX"><el-option v-for="a in imports" :key="a.id" :value="a.id" :label="a.name+' V'+a.version"/></el-select>
            <el-button :disabled="!source" @click="buildExisting">加入构建队列</el-button>
          </el-collapse-item></el-collapse>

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
      <section ref="runPanel" class="runs" tabindex="-1">
        <header><h3>盒子模型训练与构建 <small>{{project.name}} · 最近 {{runs.length}} 条 · {{updated}}</small></h3><el-button @click="load()">刷新</el-button></header>
        <p>此处记录盒子模型的训练、评测和构建。<el-button link type="primary" @click="go('aiProjects',{tab:1})">查看常规项目训练</el-button></p>
        <el-empty v-if="!runs.length" description="提交后，可在这里跟踪训练、评测和芯片构建进度"/>
        <article v-for="r in runs" :key="r.id" :data-run="r.id" :class="{located:focus===r.id}" tabindex="-1">
          <header>
            <b>#{{r.id}}　{{r.plan.data.name}} · V{{r.plan.data.version}}</b>
            <el-tag :type="r.error?'danger':r.state==='ready'?'success':'info'">{{status(r)}}</el-tag>
          </header>
          <p>{{new Date(r.created).toLocaleString('zh-CN',{hour12:false})}} · {{r.plan.onnx?'已有模型直接构建':r.plan.parent?'迭代自 #'+r.plan.parent:'使用基础模型'}} · {{r.plan.target}} <span v-if="!r.plan.onnx"> · {{r.plan.device?.toUpperCase()}} · {{r.epoch}} / {{r.plan.epochs}} 轮</span></p>
          <p v-if="r.evidence.release">{{r.plan.onnx?'模型已导入':'模型已导出'}}　·　{{r.evidence.bmodel?'盒子版本已就绪':r.state==='compile_failed'?'构建失败，可重试':r.plan.target==='ONNX'?'尚未构建盒子版本':'等待完成设备构建'}}</p>
          <el-progress v-if="r.state==='training'&&!r.plan.onnx" :percentage="Math.floor(r.epoch*100/r.plan.epochs)" :show-text="false"/>
          <div v-if="chipProgress(r)" class="chip-progress">
            <small>设备构建 · {{chipProgress(r).message}} · 已完成 {{chipProgress(r).done}} / 4 步</small>
            <el-progress :percentage="25*chipProgress(r).done" :status="r.state==='compile_failed'?'exception':r.evidence.bmodel?'success':undefined" :show-text="false"/>
          </div>
          <p v-if="r.error" class="error">{{r.error}}</p>
          <div v-if="r.evidence.release" class="metrics">
            <div><small>模型版本</small><b>#{{r.evidence.family}} · V{{r.evidence.version}}</b></div>
            <div><small>验证集</small><b>{{r.plan.onnx?'未评估':r.evidence.images+' 张'}}</b></div>
            <div><small>平均精度 mAP50</small><b>{{percent(r.evidence.map50)}}</b></div>
            <div><small>类别与解码</small><b>已校验</b></div>
          </div>
          <p v-if="!r.plan.onnx&&r.evidence.images!=null&&r.evidence.images<10">验证样本较少，此结果仅供流程验证，请在代表性数据上复测。</p>
          <div class="actions">
            <el-button v-if="r.evidence.bmodel && user.hasPerm('ai:pipeline:query')" link type="primary"
              @click="router.push({name:'publications',query:{project:pid,model:r.evidence.release}})">用这个模型制作应用</el-button>
            <el-button v-if="!r.evidence.bmodel&&canAdd&&imports.some(x=>x.id===r.evidence.release)&&!runs.some(x=>x.plan.onnx===r.evidence.release&&!['failed','compile_failed','cancelled'].includes(x.state))" link type="primary" @click="source=r.evidence.release;buildExisting()">构建盒子版本</el-button>
            <el-button link type="primary" @click="inspect(r)">{{r.evidence.release?'看效果与详情':'查看详情'}}</el-button>
            <el-button v-if="canAdd && parents.some(p=>p.id===r.id)" link type="primary" @click="parent=r.id;ElMessage.success('已选任务 #'+r.id+' 作为起点，请核对数据并开始训练')">调整后再训</el-button>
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
        <SampleCheck v-if="e.release&&user.hasPerm('ai:pipeline:edit')" :model="e.release" :project="pid" :confidence="Math.round((detail.plan.confidence??.5)*100)"/>
        <p v-if="!detail.plan.onnx">{{detail.plan.size}} 像素 · 每批 {{detail.plan.batch}} 张 · {{detail.plan.optimizer}} · 学习率 {{detail.plan.lr}} · 置信度 {{detail.plan.confidence}} · NMS {{detail.plan.iou}}</p>
        <p>类别顺序　{{detail.plan.data.classes.join(' / ')}}</p>
        <details><summary>数据快照摘要</summary><code>{{detail.plan.data.digest}}</code></details>
        <template v-if="e.release">
          <p v-if="detail.plan.onnx">直接构建 · 已通过 CPU 试运行，未测精度。</p><template v-else><h3>验证集 · {{e.images}} 张</h3>
          <el-select v-model="baseId" clearable :disabled="!matches.length" :placeholder="matches.length?'选择同集基线':'暂无数据、标签与阈值一致的基线'">
            <el-option v-for="m in matches" :key="m.id" :value="m.id" :label="'任务 #'+m.id+' · V'+m.evidence.version"/>
          </el-select>
          <p>mAP@0.5　{{percent(e.map50)}}　{{delta(e.map50,baseline?.map50)}}</p>
          <p>召回率低代表漏掉的目标较多，精确率低代表误检较多。</p>
          <table><thead><tr><th>类别</th><th>目标数</th><th>AP50</th><th>召回率</th><th>精确率</th><th>F1</th><th>误检 / 漏检</th><th v-if="baseline">召回变化</th></tr></thead>
            <tbody><tr v-for="(v,i) in e.perClass" :key="i"><td>{{detail.plan.data.classes[i]}}</td><td>{{v.objects}}</td><td>{{percent(v.ap)}}</td><td>{{percent(v.recall)}}</td><td>{{percent(v.precision)}}</td><td>{{percent(v.f1)}}</td><td>{{v.falsePositive??"—"}} / {{v.missed??"—"}}</td><td v-if="baseline">{{delta(v.recall,baseline.perClass[i]?.recall)||'—'}}</td></tr></tbody>
          </table>
          <p v-if="e.images<10">验证样本较少，仅供流程验证，请用有代表性的数据集复测。</p>
          <p>平均精度综合多个置信度计算，最低分数 0.001。召回、精确率和误检漏检使用本次训练阈值 {{detail.plan.confidence}}，两者可能差异很大。</p>
          </template><h3>导出与构建</h3>
          <p>ONNX #{{e.release}} · {{e.input.join(' × ')}} → {{e.output.join(' × ')}} · {{e.decoder}}</p>
          <p v-if="!detail.plan.onnx">PT 与 ONNX 首图最大绝对误差 {{e.maxAbsDiff.toPrecision(3)}}。边缘端解码抽检通过。</p>
          <p v-if="e.bmodel">{{e.chip}} · {{e.precision}} · {{e.compiler}} · {{e.format}} · {{(e.bytes/1e6).toFixed(2)}} MB。待 SE7 实机精度和吞吐验收。</p>
          <p v-for="(v,k) in e.runtime" :key="k">{{k}}　{{v}}</p>
        </template>
        <details><summary>查看文件校验信息</summary>
        <template v-for="k in ['initial','checkpoint','best','onnx','bmodel']" :key="k">
          <template v-if="e[k]"><small>{{titles[k]}} SHA-256</small><code>{{e[k]}}</code></template>
        </template>
        </details>
      </template>
    </el-drawer>
  </main>
</template>
<script setup>
import {preferredProject,rememberProject} from './projects/history.js'
import {requestedItem,quotaHint} from './pipeline/authoring.js'
import SampleCheck from './pipeline/SampleCheck.vue'
import TrainingQuality from './training/TrainingQuality.vue'
import {recommendations, chipProgress} from './training/baseModels.js'
import {computed, nextTick, onMounted, onUnmounted, ref, watch} from 'vue'
import {useRoute,useRouter} from 'vue-router'
import {ElMessage,ElMessageBox} from 'element-plus'
import request from '../../api/request'
import {useUserStore} from '../../store/user'

const route=useRoute(),router=useRouter(),user=useUserStore()
const device=ref('cpu'),gpu=ref(false),weights=ref([])
const runPanel=ref(),quota=ref(),notice=ref(""),extra=ref([]),updated=ref(""),pid=ref(), projects=ref([]), datasets=ref([]), runs=ref([]), busy=ref(false)
const mode=ref('recommended'), target=ref('BM1684X'), dataset=ref(), parent=ref(null)
const source=ref(),imports=ref([]),batch=ref(2),size=ref(640),augmentation=ref("standard")
const epochs=ref(3),optimizer=ref('SGD'),lr=ref(.01),confidence=ref(.25),iou=ref(.45)
const focus=ref(), drawer=ref(false), baseId=ref()
const detail=computed(()=>runs.value.find(r=>r.id===focus.value))
const e=computed(()=>detail.value?.evidence||{})
const matches=computed(()=>runs.value.filter(r=>r.id!==focus.value && e.value.comparison && r.evidence.comparison===e.value.comparison))
const baseline=computed(()=>matches.value.find(r=>r.id===baseId.value)?.evidence)
const selected=computed(()=>datasets.value.find(d=>d.id===dataset.value))
const qualityOk=ref(false),catalog=ref([]),modelSearch=ref('')
watch(()=>[pid.value,selected.value?.id].join('/'),()=>{qualityOk.value=false},{flush:'sync'})
const recommended=computed(()=>recommendations(catalog.value,imports.value,selected.value?.classes||[],modelSearch.value))
async function useCatalog(m){
  const project=pid.value
  const {data}=await request.get(path()+'/model/'+m.id,{timeout:60000})
  if(project!==pid.value)return
  if(data.action==='wizard')return go('publications',{model:data.release})
  if(data.action==='build'){
    source.value=data.release
    extra.value=['build']
    return buildExisting()
  }
  ElMessageBox.alert('请联系平台管理员，将「'+m.name+'」下发给当前项目，并同时授予使用与部署权限。','尚未获得构建授权')
}
const project=computed(()=>projects.value.find(p=>p.id===pid.value))
const canAdd=computed(()=>project.value?.manage && user.hasPerm('ai:training:add'))
const canEdit=computed(()=>project.value?.manage && user.hasPerm('ai:training:edit'))
const parents=computed(()=>runs.value.filter(r=>r.evidence.release && datasets.value.some(d=>d.id===r.plan.data.id)
  && JSON.stringify(r.plan.data.classes)===JSON.stringify(selected.value?.classes)))
const states={queued:'排队中',training:'训练中',paused:'已暂停',cancelled:'已取消',evaluating:'导出与评测中',compiling:'芯片构建中',failed:'未完成',compile_failed:'芯片构建失败',ready:'ONNX 已发布'}
const titles={initial:'初始权重',checkpoint:'训练断点',best:'最佳权重',onnx:'ONNX',bmodel:'BMODEL'}
const actions={pause:'暂停',cancel:'取消任务',resume:'继续训练',retry:'重试'}
const status=r=>r.command?actions[r.command]+'中':r.evidence.bmodel?'已构建 · 可制作应用':states[r.state]
const percent=v=>v==null?'—':(100*v).toFixed(2)+'%'
const delta=(v,b)=>v==null||b==null?'':(v>b?'+':'')+((v-b)*100).toFixed(2)+' 个百分点'
const go=(name,query={})=>router.push({name,query:{project:pid.value,...query}})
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
  const raw=route.query.run
  const run=Number(route.query.project)===pid.value&&typeof raw==='string'&&/^[1-9]\d*$/.test(raw)&&Number.isSafeInteger(+raw)?+raw:undefined
  const {data}=await request.get(path(),{params:{run}})
  if(serial!==id)return
  imports.value=data.onnx||[]
  catalog.value=data.catalog||[]
  if(!imports.value.some(x=>x.id===source.value))source.value=undefined
  gpu.value=data.gpu;weights.value=data.weights||[]
  if(!gpu.value)device.value="cpu"
  datasets.value=data.datasets
  runs.value=data.runs
  updated.value=new Date().toLocaleTimeString('zh-CN',{hour12:false})+' 更新'
  if(!selected.value){
    if(dataset.value!=null)notice.value='所选数据版本已失效或未授权训练，请重新选择。'
    dataset.value=dataset.value==null&&!notice.value&&data.datasets.length===1?data.datasets[0].id:undefined
  }
  if(!parents.value.some(r=>r.id===parent.value)&&!weights.value.some(w=>"pt"+w.id===parent.value))parent.value=null
  if(data.runs.some(r=>['queued','training','evaluating','compiling'].includes(r.state)))timer=setTimeout(load,3000)
}
function chooseData(){
  notice.value='';parent.value=null
  router.replace({query:{project:pid.value,dataset:dataset.value}})
}
function refreshQuota(){
  quota.value=null
  const org=project.value?.org
  if(org&&user.hasPerm('ai:edge:list'))request.get('/ai/projects/accounts/'+org+'/0').then(({data})=>{
    if(org===project.value?.org)quota.value=data
  }).catch(()=>{})
}
const trainingChoices=new Map()
function switchProject(next){
  if(next===pid.value)return
  const values=[dataset,parent,source,extra,device,mode,target,batch,size,augmentation,epochs,optimizer,lr,confidence,iou]
  if(pid.value){
    trainingChoices.set(pid.value,values.map(item=>item.value))
    ElMessage.info('未提交的配置仅保留在本页原项目内，离开本页后需重新填写。')
  }
  pid.value=next
  dataset.value=parent.value=null;catalog.value=[];modelSearch.value=''
  notice.value='';source.value=undefined;imports.value=[];weights.value=[];extra.value=[];device.value='cpu';gpu.value=false
  const saved=trainingChoices.get(next)||[null,null,undefined,[],'cpu','recommended','BM1684X',2,640,'standard',3,'SGD',.01,.25,.45]
  values.forEach((item,index)=>{ item.value=saved[index] })
  rememberProject(user,pid.value,0)
  refreshQuota()
  runs.value=[]
  datasets.value=[]
  drawer.value=false;focus.value=undefined
  router.replace({query:{project:pid.value}})
  return load()
}
async function send(suffix,body){
  busy.value=true
  try{
    await request.post(path()+suffix,body,{timeout:suffix?10000:120000})
    ElMessage.success(suffix?'操作已提交':body.onnx?'已加入构建队列':'已加入训练队列')
    await load()
    if(!suffix){
      await nextTick()
      runPanel.value?.focus({preventScroll:true})
      runPanel.value?.scrollIntoView({block:'start'})
    }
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
async function buildExisting(){
  const current=imports.value.find(x=>x.id===source.value),id=pid.value
  if(!current)return
  const ok=await ElMessageBox.confirm('项目「'+project.value.name+'」将为 '+current.name+' V'+current.version+' 生成 BM1684X 版本，本次无需重新训练。','核对构建',{confirmButtonText:'开始构建'}).catch(()=>false)
  if(ok&&id===pid.value&&source.value===current.id&&!busy.value)return send('',{onnx:current.id})
}
async function submit(){
  const id=pid.value,data=selected.value,initial=parent.value
  if(!data||!qualityOk.value||busy.value)return
  const message=['项目「'+project.value.name+'」',data.name+' V'+data.version+'（#'+data.id+'）',
    (mode.value==='recommended'?3:epochs.value)+' 轮',device.value==='gpu'?'单卡训练，按实际占用计量。'+quotaHint(quota.value):'CPU 训练，不计 GPU 卡时',
    target.value==='ONNX'?'仅导出模型':'同时构建盒子版本'].join(' · ')
  const ok=await ElMessageBox.confirm(message,'核对训练配置',{confirmButtonText:'开始训练',cancelButtonText:'返回调整'}).catch(()=>false)
  if(!ok||!qualityOk.value||busy.value)return
  if(id!==pid.value||data.id!==selected.value?.id||initial!==parent.value)return ElMessage.warning('配置已改变，请重新核对')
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
  pid.value=(route.query.project!=null?requestedItem(projects.value,route.query.project):preferredProject(user,projects.value))?.id
  if(!pid.value)return
  rememberProject(user,pid.value,0)
  if(route.query.dataset!=null)dataset.value=Number(route.query.dataset)
  refreshQuota()
  await load()
  if(route.query.run!=null){
    const match=Number(route.query.project)===pid.value&&requestedItem(runs.value,route.query.run)
    if(!match){notice.value='此训练记录已失效或不属于当前项目。请核对账单上的项目与任务编号。';return}
    focus.value=match.id
    await nextTick()
    const card=runPanel.value?.querySelector('[data-run="'+match.id+'"]')
    card?.focus({preventScroll:true})
    card?.scrollIntoView({block:'center'})
    inspect(match)
    return
  }
  if(route.query.model!=null){
    const item=requestedItem(imports.value,route.query.model)
    if(item){extra.value=['build'];source.value=item.id}
    else if(requestedItem(weights.value,route.query.model))parent.value='pt'+Number(route.query.model)
    else notice.value='所选模型不可直接构建，请确认审核状态、项目权限或已有构建记录。'
  }
})
onUnmounted(()=>{serial++;clearTimeout(timer)})
</script>
<style scoped>
.runs article.located{outline:2px solid var(--el-color-primary);outline-offset:-2px}
.base-models{font-size:13px;line-height:1.7;margin:0 0 14px;overflow-wrap:anywhere}
.base-models summary{cursor:pointer;color:var(--el-color-primary)}
.base-models>div{margin:6px 0}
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
summary{font-size:13px;cursor:pointer;color:var(--el-color-primary);margin:10px 0}
table{font-size:13px;width:100%;text-align:left;border-collapse:collapse}
th,td{border-bottom:1px solid var(--el-border-color-light);padding:10px 3px}
:deep(.el-drawer__body) h3{margin:16px 0}
@media(max-width:980px){.workspace{grid-template-columns:1fr}.metrics{grid-template-columns:repeat(2,1fr)}.builds{padding:4px}section{padding:16px}}
</style>
