<template>
  <details class="rules">
    <summary>验证应用规则 · 连续图片</summary>
    <p>选择同一场景的 2 至 60 张 JPG 或 PNG。按文件名顺序运行 {{plan.length}} 组检测，沿下方编排逐节点判断。可以展开每帧查看命中或拦截的位置。</p>
    <p>用云端模型模拟这份应用的检测、类别过滤、区域、连续帧与告警间隔。结果可能与设备精度有差异，不会连接摄像头或发送告警。</p>
    <label>每秒取样
      <select v-model.number="fps" aria-label="每秒取样">
        <option v-for="rate in [1,2,5]" :key="rate" :value="rate">{{rate}} 帧</option>
      </select>
    </label>
    <el-button v-if="!busy" size="small" type="primary" plain @click="input.click()">选择连续图片</el-button>
    <el-button v-else size="small" @click="clear">停止验证（{{frames.length}} / {{total}}）</el-button>
    <input ref="input" type="file" accept="image/png,image/jpeg" multiple hidden @change="choose"/>
    <p v-if="busy" role="status">正在验证第 {{frames.length+1}} 帧。首次加载模型可能需要约一分钟。</p>
    <p v-if="failure" role="alert" class="failure">{{failure}}</p>
    <template v-if="frames.length">
      <div class="sample">
        <svg :viewBox="'0 0 '+frame.width+' '+frame.height" :style="{aspectRatio:frame.width+'/'+frame.height}"
          :class="{drawing:custom}" role="img" aria-label="检测结果及模拟区域" @click="place">
          <image :href="frame.url" :width="frame.width" :height="frame.height"/>
          <g :transform="'scale('+frame.width+' '+frame.height+')'">
            <g v-for="(items,key) in frame.predictions" :key="key">
              <rect v-for="(item,i) of items" :key="i" :x="item.box[0]" :y="item.box[1]"
                :width="item.box[2]-item.box[0]" :height="item.box[3]-item.box[1]" :stroke="colorOf(key)"
                fill="none" stroke-width="2" vector-effect="non-scaling-stroke"/>
            </g>
            <line v-if="fields.Advanced?.Mode?.Default===2" x1="0" x2="1" :y1="line" :y2="line" stroke="#ff9933" stroke-width="2" vector-effect="non-scaling-stroke"/>
            <polygon v-if="custom&&points.length" :points="points.map(p=>p.join(',')).join(' ')" fill="#ffc10044" stroke="#ffd63c" stroke-width="2" vector-effect="non-scaling-stroke"/>
            <circle v-for="(point,i) of custom?points:[]" :key="i" :cx="point[0]" :cy="point[1]" r=".012" fill="#ffcc33"/>
          </g>
        </svg>
        <div>
          <b>原始检测框 · {{frame.name}}</b>
          <p v-for="(items,id) in frame.predictions" :key="id"><i :style="{background:colorOf(id)}"></i>{{id}}　{{items.length}} 个</p>
          <el-checkbox v-if="canDraw" v-model="custom">模拟现场多边形</el-checkbox>
          <p v-else>启用“检测区域”的现场可调和自定义多边形后，可在这里试画。</p>
          <template v-if="custom">
            <p>点击图片描出 3 至 32 个顶点。试画仅用于此处模拟，现场按摄像头另行配置。</p>
            <el-button size="small" @click="points.pop()" :disabled="!points.length">撤销一点</el-button>
            <el-button size="small" @click="points=[]">重画</el-button>
            <p v-if="!polygonOK" class="failure">请画出至少三点且边不相交的区域。</p>
          </template>
        </div>
      </div>
      <p v-if="timeline.length">已检测 {{timeline.length}} 帧，{{timeline.filter(r=>r.triggered).length}} 帧触发告警。点击表格切换画面。修改规则或取样帧率可重新计算，改变置信度后需重新上传。</p>
      <el-table v-if="timeline.length" :data="timeline" size="small" highlight-current-row max-height="330" @row-click="showFrame">
        <el-table-column type="expand"><template #default="{row}">
          <ol><li v-for="s in row.steps" :key="s.id">{{titles[s.type]||s.type}} · {{s.id}}　输入 {{s.received}}，通过 {{s.passed}}　{{s.reason}}</li></ol>
        </template></el-table-column>
        <el-table-column label="文件" prop="name" min-width="110" show-overflow-tooltip/>
        <el-table-column label="时刻（秒）" width="95"><template #default="{row}">{{row.time.toFixed(2)}}</template></el-table-column>
        <el-table-column label="检测命中" prop="selected" width="80"/>
        <el-table-column label="连续帧" prop="count" width="72"/>
        <el-table-column label="事件目标" prop="eventCount" width="80"/>
        <el-table-column label="判断" min-width="130"><template #default="{row}">
          <b v-if="row.triggered" class="ok">{{row.reason}}</b><span v-else>{{row.reason}}</span>
        </template></el-table-column>
      </el-table>
    </template>
  </details>
</template>
<script setup>
import {computed,ref,shallowRef,onBeforeUnmount,watch} from 'vue'
import {pipelineApi} from '../../../api/pipeline'
import {detectionSample,previewFailure} from './authoring.js'
import {normalizedDetections,checkGraphSequence,detectors,validPolygon} from './alertRules.js'
const props=defineProps({project:Number,fields:Object,graph:Object,dependencies:Array,titles:Object})
const input=ref(),frames=shallowRef([]),total=ref(0),fps=ref(5),failure=ref(''),busy=ref(false)
const custom=ref(false),points=ref([]),selected=ref(0),frame=computed(()=>frames.value[selected.value]||frames.value[0])
const canDraw=computed(()=>props.fields.Region.Editable&&props.fields.Region.Options.includes('polygon'))
const line=computed(()=>(props.fields.Advanced?.LineY?.Default??50)/100)
const polygonOK=computed(()=>!custom.value||validPolygon(points.value))
const plan=computed(()=>detectors(props.graph))
const timeline=computed(()=>polygonOK.value?checkGraphSequence(frames.value,props.fields,fps.value,
  props.graph,custom.value?points.value:null):[])
const colors=['#00ed93','#37c9ff','#ee84ff','#ff784e']
function colorOf(key){return colors[plan.value.findIndex(m=>m.nodes.includes(key))%colors.length]}
function showFrame(row){
  // Element Plus may wrap the row in a proxy. Sample times uniquely identify frames.
  const index=timeline.value.findIndex(item=>item.time===row.time)
  if(index!==-1)selected.value=index
}
function place(e){
  if(!custom.value||points.value.length>=32)return
  const svg=e.currentTarget, cursor=svg.createSVGPoint()
  cursor.x=e.clientX;cursor.y=e.clientY
  const local=cursor.matrixTransform(svg.getScreenCTM().inverse())
  const point=[local.x/frame.value.width,local.y/frame.value.height].map(v=>Math.round(v*1000)/1000)
  if(point.every(v=>v>=0&&v<=1))points.value.push(point)
}
let pending
function releaseImages(){
  for(const item of frames.value)URL.revokeObjectURL(item.url)
  frames.value=[];points.value=[];selected.value=0;custom.value=false
}
function clear(){
  pending?.abort()
  pending=null;busy.value=false;failure.value=''
  releaseImages()
}
watch(canDraw,enabled=>{if(!enabled)custom.value=false})
watch(()=>[props.project,props.graph,props.fields.Confidence.Default],clear)
onBeforeUnmount(clear)
async function choose(event){
  const files=[...event.target.files].sort((a,b)=>a.name.localeCompare(b.name,'zh-CN',{numeric:true}))
  event.target.value=''
  clear()
  if(files.length<2||files.length>60||files.some(f=>!['image/png','image/jpeg'].includes(f.type)||f.size>12*1024*1024)){
    failure.value='请选择 2 至 60 张图片，每张不超过 12 MB。'
    return
  }
  const controller=new AbortController()
  pending=controller
  total.value=files.length
  busy.value=true
  let current
  try{
    if(!plan.value.length)throw new Error('无检测模型')
    for(const file of files){
      const predictions=Object.create(null)
      let width,height
      for(const detector of plan.value){
        current=detector
        const dep=props.dependencies.find(d=>d.id===detector.id)
        if(!dep)throw new Error('请重新预检')
        const dag=detectionSample(props.project,detector.id,props.fields.Confidence.Default)
        dag.nodes[1].config.nms=detector.nms
        const body=new FormData()
        body.append('file',file);body.append('node','model');body.append('dag',JSON.stringify(dag))
        const {data}=await pipelineApi.testFrame(null,body,controller.signal)
        if(controller!==pending)return
        width=data.width;height=data.height
        const boxes=normalizedDetections(data).map(b=>({...b,label:dep.labels[b.id]||b.label}))
        for(const id of detector.nodes)predictions[id]=boxes
      }
      frames.value=[...frames.value,{name:file.name,predictions,width,height,url:URL.createObjectURL(file)}]
    }
  }catch(e){
    if(pending===controller){
      failure.value='第 '+(frames.value.length+1)+' 帧 '+(current?.nodes||[]).join('、')+' 验证失败。'+previewFailure(e)
      releaseImages()
    }
  }finally{if(pending===controller)busy.value=false}
}
</script>
<style scoped>
.rules{margin:8px 0 16px;font-size:13px;line-height:1.65;overflow-wrap:anywhere}
summary{cursor:pointer;color:var(--el-color-primary)}
p{margin:6px 0;color:var(--el-text-color-secondary)}
label{display:inline-block;margin:0 12px 8px 0}select{padding:4px 8px;color:inherit;background:var(--el-bg-color);border:1px solid var(--el-border-color)}
.failure{color:var(--el-color-danger)}.ok{color:var(--el-color-success)}
.sample{display:grid;grid-template-columns:minmax(0,1fr) minmax(160px,35%);gap:12px;margin-top:10px}
.sample svg{display:block;width:100%;max-height:285px;background:#1c2e41}
.drawing{cursor:crosshair;touch-action:manipulation}
i{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:5px}
@media(max-width:620px){.sample{display:block}}
</style>
