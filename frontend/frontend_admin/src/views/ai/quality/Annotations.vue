<template>
  <section v-loading="loading">
    <div class="q-row">
      <el-select :disabled="processing||confirming" :model-value="did" aria-label="项目数据集" filterable placeholder="选择项目数据集" @change="changeDataset">
        <el-option v-for="d in assets.datasets" :key="d.id" :value="d.id" :label="d.name+' · #'+d.id"/>
      </el-select>
      <el-button :disabled="!did||processing||confirming" @click="changeDataset(did)">重新检查</el-button>
      <router-link :to="{name:'aiTraining',query:{project:project.id}}">导入或管理数据集</router-link>
      <router-link :to="{name:'aiProjects',query:{project:project.id}}">冻结版本</router-link>
      <router-link :to="{name:'aiBuilds',query:{project:project.id}}">开始训练</router-link>
    </div>
    <p class="q-hint">先领取，再手工画框或生成建议。保存建议不会写入训练数据。由另一位数据集创建者或平台管理员独立复核后更新草稿，已冻结的版本保持不变。</p>
    <el-empty v-if="!loading&&!assets.datasets.length" description="暂无可编辑的数据集，请先将图片导入本项目。"/>
    <article v-if="roles.edit&&(report||outcomes.length)" class="q-panel predictions">
      <div class="q-row">
        <strong>批量生成建议框</strong>
        <span>已选 {{selected.length}} / {{limit}} 张</span>
        <el-button v-if="selected.length&&!processing" text :disabled="confirming" @click="resetSelection()">清空选择</el-button>
      </div>
      <p class="q-hint">逐张勾选未领取图片，每张最多 12 MB、500 框。切换筛选将清空选择。仅生成待复核建议，原标注保持不变。</p>
      <div v-if="!processing&&report" class="q-row">
        <el-select v-model="batchModel" :disabled="confirming" placeholder="选择辅助构建" aria-label="批量辅助模型">
          <el-option v-for="m in compatible" :key="m.id" :value="m.id" :label="'模型 #'+m.release+' · 构建 #'+m.id"/>
        </el-select>
        <span>置信度</span>
        <el-input-number v-model="batchThreshold" :disabled="confirming" :min=".01" :max="1" :precision="2" :step=".05" aria-label="批量置信度"/>
        <el-button type="primary" :disabled="!ready" @click="startBatch">批量生成建议</el-button>
      </div>
      <p v-if="!compatible.length" class="q-hint">未找到与当前类别同名的项目自训模型，请先训练或核对类别。</p>
      <p v-if="dirty" class="q-hint">请先保存单图建议或重新载入，再开始批量预测。</p>
      <p v-if="selectionNotice" role="status" class="q-warn">{{selectionNotice}}</p>
      <template v-if="outcomes.length">
        <div class="q-row">
          <span role="status">{{batchTitle}} · 已生成 {{successCount}} / {{outcomes.length}} 张</span>
          <el-button v-if="processing" type="danger" plain :disabled="!!stopReason" @click="stop('已手动停止')">停止后续处理</el-button>
        </div>
        <p v-if="processing" class="q-hint">正在逐张处理。停止后不再提交下一步，已发出的请求会等待结果，不自动撤销领取。</p>
        <p v-if="stopReason" role="alert" class="q-warn">{{stopReason}}</p>
        <ul>
          <li v-for="item in outcomes" :key="item.stem">
            <strong>{{item.name}}</strong>
            <span :class="{'q-warn':['failed','unknown','skipped','claimed'].includes(item.status)}">{{item.note}}</span>
            <el-button v-if="!processing&&report" link type="primary" @click="open(item.stem)">核对单图</el-button>
          </li>
        </ul>
      </template>
    </article>
    <template v-if="report">
      <details v-if="report.groups?.length">
        <summary>发现 {{report.groups.length}} 组可能同源的样本 · 仅提示，未改变划分</summary>
        <p>同一来源或相似帧请保留在同一集合。按“来源__帧号”命名后，可在冻结版本时明确选择按拍摄来源分组。相似画面由缩略图估算，需人工核实。</p>
        <div class="q-row">
          <el-select v-model="group" clearable filterable placeholder="选择建议组" aria-label="来源分组">
            <el-option v-for="g in report.groups" :key="g.id" :value="g.id"
              :label="'组 '+g.id+' · '+g.basis+' '+(g.source||'')+' · '+g.count+' 张'+(g.splits.length>1?' · 跨集合':'')"/>
          </el-select>
        </div>
      </details>
      <div class="q-row">
        <strong>{{ report.samples.length }} 张图片 · {{ risks }} 张需检查</strong>
        <el-tag v-for="c in report.classes" :key="c.name" :type="c.rare?'warning':'info'">{{c.name}} {{c.total}} 个{{c.rare?' · 样本偏少':''}}</el-tag>
        <el-checkbox v-model="filter">只看问题图片</el-checkbox>
        <el-checkbox v-model="review">只看待复核</el-checkbox>
      </div>
      <el-table :data="visible" max-height="270" empty-text="当前没有匹配的图片">
        <el-table-column v-if="roles.edit" width="74" label="批量">
          <template #default="{row}">
            <span v-if="checking===row.stem">核对中</span>
            <el-checkbox v-else :aria-label="'选择 '+row.name" :model-value="picked(row)" @change="value=>choose(row,value)"
              :disabled="processing||confirming||!!checking||!eligible(row)||(!picked(row)&&selected.length>=limit)"/>
          </template>
        </el-table-column>
        <el-table-column prop="name" label="样本" min-width="170" show-overflow-tooltip/>
        <el-table-column label="进度" width="100"><template #default="{row}">{{ states[row.status] }}</template></el-table-column>
        <el-table-column label="检查结果" min-width="180"><template #default="{row}">{{row.risks.join(' · ')||'未发现格式问题'}}</template></el-table-column>
        <el-table-column fixed="right" width="90"><template #default="{row}">
          <el-button link type="primary" :disabled="processing||confirming" @click="open(row.stem)">查看</el-button>
        </template></el-table-column>
      </el-table>
      <article class="q-panel" v-if="data&&!processing">
        <div class="q-row"><strong>{{stem}}</strong><el-tag>{{ states[task.status] }}</el-tag>
          <el-button v-if="roles.edit&&data.owner&&data.locked&&data.preview.total>500" @click="act('release')">解除超大标注旧任务</el-button>
          <el-button v-if="roles.edit&&canClaim&&data.preview.total<=500" :disabled="loading" type="primary" @click="act('claim')">领取标注</el-button>
          <el-button v-if="roles.edit&&(data.owner||task.author===data.actor)&&['proposed','claimed'].includes(task.status)" @click="giveBack">退回重标</el-button>
          <span v-if="task.author">领取人 #{{task.author}}</span>
          <el-button @click="open(stem)">重新载入</el-button>
        </div>
        <p v-if="task.reason" class="q-warn">退回意见　{{task.reason}}</p>
        <p v-if="data.preview.total>500" class="q-warn">此图超过 500 个框，请在原标注工作台处理。</p>
        <p v-if="task.source" class="q-hint">来自模型版本 #{{task.source.release}} · 构建 #{{task.source.build}} · 阈值 {{task.source.threshold}} · 忽略未映射类别 {{task.source.ignored}} 个</p>
        <p v-if="editable" class="q-hint">仅支持项目自训并验证通过的 YOLO11 检测模型。建议框将作为候选保存，不会自动修改原始标签。</p>
        <div class="q-row" v-if="editable">
          <el-select v-model="model" placeholder="辅助模型（可选）" aria-label="辅助标注构建">
            <el-option v-if="task.source&&!compatible.some(m=>m.id===task.source.build)" :value="task.source.build" :label="'原构建 #'+task.source.build+' · 现不可用'" disabled/>
            <el-option v-for="m in compatible" :key="m.id" :value="m.id" :label="'模型 #'+m.release+' · 构建 #'+m.id"/>
          </el-select>
          <span>置信度</span><el-input-number v-model="threshold" :min=".01" :max="1" :step=".05" :precision="2" aria-label="置信度"/>
          <el-button :disabled="!compatible.some(m=>m.id===model)||!validThreshold(threshold)||loading" @click="act('predict',{model,threshold})">生成建议框</el-button>
          <el-button type="primary" :disabled="loading||editor?.busy" @click="act('propose',{boxes})">保存建议 · {{boxes.length}} 个框</el-button>
        </div>
        <div v-if="task.status==='proposed'" class="q-row">
          <el-checkbox v-model="original" :disabled="dirty" @change="displayBoxes">对照原标注</el-checkbox>
          <template v-if="data.owner&&roles.edit&&task.author!==data.actor&&data.preview.total<=500">
            <el-button v-if="task.boxes.length" type="success" :disabled="original||dirty||loading" @click="approve(false)">复核通过并写入草稿</el-button>
            <el-button v-else :disabled="original||dirty||loading" @click="approve(true)">确认无目标</el-button>
          </template>
          <span v-else>请由另一位数据集负责人或平台管理员独立复核</span>
          <span v-if="dirty" class="q-warn">请先保存建议</span>
        </div>
        <BoxEditor v-if="image" :key="stem+task.generation+String(original)" ref="editor" :image="image" :classes="data.classes"
                   v-model:boxes="boxes" v-model:active-class-id="activeClass" :disabled="!editable||loading"/>
      </article>
    </template>
  </section>
</template>
<script setup>
import {ref,shallowRef,computed,onMounted,onBeforeUnmount,watch} from 'vue'
import {onBeforeRouteLeave,onBeforeRouteUpdate} from 'vue-router'
import {ElMessageBox,ElMessage} from 'element-plus'
import BoxEditor from '../training/BoxEditor.vue'
import request from '../../../api/request'
import {eligible,limit,pinSelection,planFor,runBatch,suggestedSettings,validThreshold} from './predictionBatch'
const props=defineProps({base:String,project:Object,roles:Object})
const assets=ref({datasets:[],models:[]}),did=ref(),loading=ref(false),report=ref(null),filter=ref(false),review=ref(false)
const stem=ref(''),data=ref(),image=shallowRef(),editor=ref(),boxes=ref([]),model=ref(),threshold=ref(.5),activeClass=ref(0)
const original=ref(false),saved=ref('[]')
const dirty=computed(()=>JSON.stringify(boxes.value)!==saved.value)
const group=ref()
const states={released:'旧任务已解除',open:'未领取',claimed:'已领取',proposed:'待复核',negative:'无目标',accepted:'已通过',returned:'退回重标',stale:'需要复查'}
const task=computed(()=>data.value?.task)
const risks=computed(()=>report.value.samples.filter(s=>s.risks.length).length)
const visible=computed(()=>report.value.samples.filter(s=>(!group.value||s.groups?.includes(group.value))&&(!filter.value||s.risks.length)&&(!review.value||s.status==='proposed')))
const canClaim=computed(()=>!['claimed','proposed'].includes(task.value.status))
const editable=computed(()=>!!data.value&&props.roles.edit&&task.value.author===data.value.actor&&!canClaim.value&&!original.value&&data.value.preview.total<=500)
const url=computed(()=>props.base+'/datasets/'+did.value)
const selected=shallowRef([]),checking=ref(''),selectionNotice=ref(''),outcomes=ref([])
const confirming=ref(false),processing=ref(false),stopReason=ref(''),batchTitle=ref('')
const batchModel=ref(),batchThreshold=ref(.5)
const compatible=computed(()=>{
  const ds=assets.value.datasets.find(d=>d.id===did.value)
  return assets.value.models.filter(m=>m.labels.some(name=>ds?.classes.includes(name)))
})
const picked=row=>selected.value.some(item=>item.stem===row.stem)
const successCount=computed(()=>outcomes.value.filter(item=>item.status==='done').length)
const ready=computed(()=>selected.value.length>0&&!checking.value&&!dirty.value&&!loading.value&&
  !processing.value&&!confirming.value&&!(editable.value&&editor.value?.busy)&&
  compatible.value.some(m=>m.id===batchModel.value)&&validThreshold(batchThreshold.value))
let alive=true,epoch=0
function resetSelection(reason=''){
  if(selected.value.length||checking.value)selectionNotice.value=reason
  selected.value=[]
  checking.value=''
  epoch++
}
function stop(reason){
  if(processing.value&&!stopReason.value)stopReason.value=reason
}
function leave(){
  if(processing.value||confirming.value){
    stop('已停止后续处理，正在等待当前请求结果')
    resetSelection()
    ElMessage.warning('请先核对本批结果，再切换项目或离开。后续图片不会继续提交。')
    return false
  }
  return discard()
}
watch([filter,review,group],()=>{
  stop('筛选已变化，已停止后续处理')
  resetSelection('筛选已变化，已清空勾选')
},{flush:'sync'})
onBeforeUnmount(()=>{
  alive=false
  epoch++
  if(processing.value){
    stop('页面已切换，已停止后续处理')
    ElMessage.warning('批量预测已中止。已提交的请求可能仍会完成，请返回原项目核对状态。')
  }
})
async function readSample(path,value){
  return (await request.get(path,{params:{stem:value},timeout:15000})).data
}
async function choose(row,value){
  if(processing.value||confirming.value||checking.value)return
  selectionNotice.value=''
  if(!value){
    selected.value=selected.value.filter(item=>item.stem!==row.stem)
    return
  }
  if(!eligible(row)||picked(row)||selected.value.length>=limit)return
  const stamp=epoch,path=url.value
  checking.value=row.stem
  try{
    const detail=await readSample(path,row.stem)
    if(!alive||stamp!==epoch||path!==url.value)return
    selected.value=[...selected.value,pinSelection(row,detail,props.roles.actor)]
  }catch{
    if(stamp===epoch)selectionNotice.value='未能勾选 '+row.name+'。读取失败或版本、领取状态已变化，请重新检查。'
  }finally{if(stamp===epoch)checking.value=''}
}
async function startBatch(){
  if(!ready.value)return
  let plan
  const stamp=epoch
  try{
    plan=planFor({selected:selected.value,visible:visible.value,actor:props.roles.actor,
      model:compatible.value.find(m=>m.id===batchModel.value),threshold:batchThreshold.value,url:url.value})
  }catch(e){selectionNotice.value=e.message;return}
  const title='模型 #'+plan.release+' · 构建 #'+plan.model+' · 置信度 '+plan.threshold
  confirming.value=true
  try{
    const names=plan.rows.map(row=>row.name).join('、')
    await ElMessageBox.confirm(title+'。将依次领取并预测 '+names+'。只保存建议，不会自动审核。失败后已领取的图片可在单图继续。','确认处理 '+plan.rows.length+' 张图片',
      {confirmButtonText:'领取并生成建议',cancelButtonText:'取消'})
  }catch{return}
  finally{confirming.value=false}
  if(!alive||stamp!==epoch||url.value!==plan.url||!ready.value)return
  processing.value=true
  stopReason.value=selectionNotice.value=''
  batchTitle.value=title
  data.value=image.value=null
  outcomes.value=plan.rows.map(row=>({stem:row.stem,name:row.name,status:'queued',note:'等待处理'}))
  selected.value=[]
  const current=()=>alive&&url.value===plan.url&&props.roles.actor===plan.actor
  try{
    const result=await runBatch(plan,{
      read:readSample,
      post:async(path,payload)=>(await request.post(path,payload,{timeout:35000})).data,
      stopped:()=>!current()||!!stopReason.value||epoch!==stamp,
      progress:update=>{
        if(current())Object.assign(outcomes.value.find(r=>r.stem===update.stem),update)
      }
    })
    if(!current())return
    if(result.halt)stopReason.value=result.halt
    batchTitle.value=title+' · '+(successCount.value===plan.rows.length?'处理完成':successCount.value?'部分完成':'未生成建议')
    try{
      const latest=(await request.get(plan.url,{timeout:60000})).data
      if(current())report.value=latest
    }catch{
      if(current()){
        report.value=null
        selectionNotice.value='样本列表刷新失败，请重新检查。以上显示本次提交的结果。'
      }
    }
  }finally{processing.value=false}
}
function displayBoxes(){
  boxes.value=JSON.parse(JSON.stringify(task.value.status==='proposed'&&!original.value?task.value.boxes:data.value.preview.boxes))
  saved.value=JSON.stringify(boxes.value)
}
async function discard(){
  if(!dirty.value)return true
  try{await ElMessageBox.confirm('尚未保存建议，继续会丢失本次修改。','确认离开');return true}catch{return false}
}
onBeforeRouteLeave(leave)
onBeforeRouteUpdate(leave)
async function changeDataset(value){
  if(!await discard())return
  resetSelection()
  outcomes.value=[]
  batchModel.value=undefined
  stopReason.value=''
  selectionNotice.value=''
  did.value=value
  group.value=null
  await scan()
}
async function scan(){
  resetSelection('已重新检查，请重新选择批量图片')
  loading.value=true
  data.value=report.value=null
  saved.value='[]';boxes.value=[]
  try{report.value=(await request.get(url.value,{timeout:60000})).data}
  finally{loading.value=false}
}
async function open(value){
  if(!await discard())return
  loading.value=true
  image.value=null
  try{
    const sample=(await request.get(url.value,{params:{stem:value}})).data
    const img=new Image()
    img.src='data:image/jpeg;base64,'+sample.preview.jpeg
    await img.decode()
    stem.value=value
    data.value=sample
    const settings=suggestedSettings(sample.task)
    model.value=settings.model
    threshold.value=settings.threshold
    original.value=false
    activeClass.value=0
    displayBoxes()
    image.value=img
  }catch{data.value=null}
  finally{loading.value=false}
}
async function act(action,extras={}){
  if(loading.value||processing.value||confirming.value)return
  if(action!=='propose'&&!await discard())return
  if(action==='predict'&&task.value?.status==='proposed'){
    try{await ElMessageBox.confirm('将替换本人上次保存的建议框，不会修改原标注。','重新生成建议')}catch{return}
  }
  loading.value=true
  try{
    await request.post(url.value,{...extras,stem:stem.value,action,revision:data.value.revision,generation:task.value.generation},{timeout:60000})
    ElMessage.success(['accept','negative'].includes(action)?'草稿已更新，请重新构建数据集':'标注任务已更新')
    await scan()
    await open(stem.value)
  }catch{}finally{loading.value=false}
}
async function giveBack(){
  try{
    const {value}=await ElMessageBox.prompt('说明需要重标的原因','退回重标',{inputPattern:/\S/,inputErrorMessage:'请输入原因'})
    await act('return',{reason:value})
  }catch{}
}
async function approve(empty){
  try{
    await ElMessageBox.confirm(empty?'确认画面内确实没有目标，并将此图保存为负样本？':'确认用本次建议替换当前草稿的全部标注？','复核标注')
    await act(empty?'negative':'accept',{confirmed:true})
  }catch{}
}
onMounted(async()=>{
  loading.value=true
  try{
    assets.value=(await request.get(props.base+'/assets')).data
    if(assets.value.datasets.length===1){did.value=assets.value.datasets[0].id;await scan()}
  }finally{loading.value=false}
})
</script>
<style scoped>
.predictions ul{margin:0;padding:0;list-style:none}
.predictions li{display:flex;align-items:center;gap:8px 16px;flex-wrap:wrap;border-top:1px solid var(--el-border-color-light);padding:6px 0}
.predictions li strong{max-width:100%;overflow-wrap:anywhere}
.predictions li span{flex:1 1 200px}
</style>
