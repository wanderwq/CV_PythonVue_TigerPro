<template>
  <section v-loading="loading">
    <div class="q-row">
      <el-select v-model="key" filterable placeholder="选择已授权的应用版本" aria-label="应用版本" @change="select">
        <el-option v-for="row in items" :key="row.key" :value="row.key" :label="row.app.Name+' · V'+row.app.Version"/>
      </el-select>
      <el-select v-model="job" clearable placeholder="关联同版本部署回执" aria-label="部署回执">
        <el-option v-for="j in current?.jobs" :key="j.id" :value="j.id" :label="new Date(j.created*1000).toLocaleString()+' · '+j.device.slice(-8)"/>
      </el-select>
      <el-button @click="$emit('navigate','market')">返回应用商城</el-button>
    </div>
    <p class="q-hint">基于连续视频中的人工真值和实际告警记录评测。系统只计算导入记录，不会在浏览器运行盒端算法。没有同版本部署回执、训练源清单或有效现场样本时不能上架。</p>
    <div class="q-grid">
      <article class="q-panel">
        <h3>1　准备评测记录</h3>
        <div class="q-row">
          <el-button @click="loadDemo">加载演示样本</el-button>
          <el-button @click="download(example,'评测模板')">下载 JSON 模板</el-button>
          <el-button @click="inputFile.click()">导入评测表</el-button>
          <input ref="inputFile" hidden type="file" accept=".json" aria-label="导入评测表" @change="read"/>
        </div>
        <details open>
          <summary>评测表与字段说明</summary>
          <p class="q-hint">每段记录同一机位、工位与来源组。start 是绝对起始秒，片段内时间为相对秒。source 填完整原视频组的 SHA-256，trainSources 列出所有训练源组。offline 填离线起止，相机、片段和离线区间不可重叠。</p>
          <p class="q-hint">truth 记录触发条件满足时间，alerts 记录触发与本地落库时间。按同摄像头、事件类型和区域，在指定窗口内一一匹配。计数场景用 count 类型，并提供等长片段的 actual、predicted、wrongDirection 和对应验收门槛。</p>
          <p class="q-hint">criteria 需按该场景签字门槛填写。示例值仅用于演示。现场数据使用 field，合成数据使用 synthetic，禁止上传图片、姓名或网络地址。</p>
          <el-input type="textarea" :rows="8" v-model="raw" aria-label="评测输入 JSON" placeholder="可先加载演示样本，尝试计算。" @input="clearResult"/>
        </details>
        <p class="q-row">
          <el-button type="primary" :disabled="!raw" @click="calculate">计算指标</el-button>
          <el-button :disabled="!raw" @click="saveInput">导出当前输入</el-button>
        </p>
      </article>
      <article class="q-panel">
        <h3>2　核对片段与错例</h3>
        <p class="q-hint">可选本机视频定位事件，视频仅在浏览器播放。请确保所选文件与片段时间轴一致。点击记录可跳转到对应位置。</p>
        <input type="file" accept="video/*" @change="chooseVideo" aria-label="选择本地视频"/>
        <video v-if="url" :src="url" ref="video" controls playsinline preload="metadata"/>
        <template v-if="source?.clips?.length">
          <el-select v-model="clipIndex" aria-label="选择片段">
            <el-option v-for="(c,i) in source.clips" :key="i" :value="i" :label="'片段 '+(i+1)+' · '+c.camera+' · '+c.light+' · '+c.station"/>
          </el-select>
          <p v-if="clip">{{clip.duration}} 秒 · {{clip.occlusion}} · 真值 {{clip.truth.length}} 条 · 告警 {{clip.alerts.length}} 条</p>
          <div class="examples">
            <p v-if="!errors">当前片段无错例。</p>
            <template v-for="(label,k) in {missed:'漏报',extra:'误报'}" :key="k">
              <el-button v-for="(e,i) in errors?.[k]" :key="i" :disabled="!url" @click="jump(e.time)">
                {{label}} · {{e.area}} {{e.type}} · {{e.time}} 秒
              </el-button>
            </template>
            <p v-if="errors?.count">人工计数 {{errors.count.actual}} · 预测 {{errors.count.predicted}} · 方向错误 {{errors.count.wrongDirection}}</p>
          </div>
        </template>
      </article>
    </div>
    <article class="q-panel" v-if="result">
      <div class="q-row">
        <h3>{{ title||'本次评测' }}</h3>
        <el-tag :type="source.origin==='field'?'primary':'warning'">{{source.origin==='field'?'人工导入现场记录':'合成演示，不作效果证明'}}</el-tag>
        <span>匹配窗口 {{source.window}} 秒 · {{ result.algorithm }}</span>
        <el-button :disabled="!current||!project.manage||!!current.error||!!archived" type="primary" @click="archive">归档报告</el-button>
        <el-button @click="download({result,input:source,archive:archived},'业务评测')">导出报告</el-button>
      </div>
      <el-alert :title="result.blocked.length?reasons(result.blocked):!proof?'缺少实机回执，只能用于研究对比':'达到本次填写的标准，仍需平台独立审核'" :closable="false" :type="result.blocked.length||!proof?'warning':'success'"/>
      <Metrics :data="result.metrics"/>
      <p v-if="proof" class="q-hint">回执 {{ proof.job||proof.id }} · 设备 {{proof.device}}</p>
      <p class="q-hint">实测 {{source.environment.fps}} 帧/秒 · 并发 {{source.environment.concurrency}} 个应用 · {{source.environment.resolution}} · 丢帧 {{source.environment.dropped}} · 负载 {{source.environment.load}}% · {{source.environment.hardware}} · {{source.environment.software}}</p>
      <p class="q-hint">输入摘要　{{ result.digest }}<br>真值摘要　{{ result.truthDigest }}</p>
      <div class="q-row"><span v-for="(n,k) in source.criteria" :key="k">{{metricNames[k]}} {{['hours','cameras','events','recall','segments'].includes(k)?'≥':'≤'}} {{format(k,n)}}</span></div>
      <el-table :data="result.groups" max-height="320">
        <el-table-column label="分组" min-width="160"><template #default="{row}">{{groupNames[row.by]}} · {{ row.name }}</template></el-table-column>
        <el-table-column v-for="k in columns" :key="k" :label="metricNames[k]" min-width="126">
          <template #default="{row}">{{format(k,row[k])}}</template>
        </el-table-column>
      </el-table>
      <div class="q-row compare">
        <el-select v-model="compareId" clearable placeholder="选择相同真值的历史报告" aria-label="对比报告">
          <el-option v-for="r in comparable" :key="r.id" :value="r.id" :label="'#'+r.id+' · '+r.name+' V'+r.version"/>
        </el-select>
        <span v-if="!comparable.length" class="q-hint">尚无相同真值、来源和时间窗口的其他报告。</span>
      </div>
      <div v-if="comparison">
        <p>历史基线 · {{ comparison.name }} V{{comparison.version}} · #{{comparison.id}}</p>
        <Metrics :data="comparison.metrics"/>
        <div class="q-row"><span v-for="k in columns" :key="k">{{metricNames[k]}} 变化 {{delta(k)}}</span></div>
        <p class="q-hint">差值为本次减历史基线。比较前请核实设备条件和检测频率一致。</p>
      </div>
    </article>
    <h3>项目近期归档</h3>
    <el-table :data="history" empty-text="尚无历史报告" max-height="360">
      <el-table-column label="编号" prop="id" width="80"/>
      <el-table-column label="应用版本" min-width="170"><template #default="{row}">{{ row.name }} · V{{row.version}}</template></el-table-column>
      <el-table-column label="归档时间" min-width="170"><template #default="{row}">{{new Date(row.created).toLocaleString()}}</template></el-table-column>
      <el-table-column label="状态" min-width="165"><template #default="{row}">{{row.blocked.length?'未达标':row.evidence?'达标，待核验':'无设备回执'}}</template></el-table-column>
      <el-table-column width="120" fixed="right"><template #default="{row}"><el-button link type="primary" @click="replay(row)">复算与查看</el-button></template></el-table-column>
    </el-table>
  </section>
</template>
<script setup>
import {computed,ref,onMounted,onBeforeUnmount} from 'vue'
import {useRoute} from 'vue-router'
import {ElMessage,ElMessageBox} from 'element-plus'
import request from '../../../api/request'
import Metrics from './Metrics.vue'
import {format,metricNames,reasons} from './metrics'
const props=defineProps({base:String,project:Object,roles:Object})
defineEmits(['navigate'])
const route=useRoute()
const groupNames={camera:'机位',light:'光照',occlusion:'遮挡',station:'工位'}
const truth={type:'区域入侵',area:'入口',time:12}
const example={origin:'synthetic',kind:'event',window:5,trainSources:[],
  criteria:{cameras:3,hours:72,events:100,recall:.9,falsePerDay:2,p95:3},
  environment:{fps:5,concurrency:1,resolution:'1920×1080',dropped:0,load:40,hardware:'BM1684X',software:'演示'},
  clips:[{camera:'A',station:'东门',light:'白天',occlusion:'无',source:'0'.repeat(64),start:0,duration:1800,offline:[[200,230]],
    truth:[truth,{...truth,time:50}],alerts:[{...truth,time:13,stored:14},{...truth,time:109,stored:110}],count:null}]}
const raw=ref(''),source=ref(),result=ref(),history=ref([]),items=ref([]),key=ref(),job=ref(),loading=ref(false),archived=ref()
const inputFile=ref(),video=ref(),url=ref(),clipIndex=ref(0),compareId=ref(),title=ref('')
const current=computed(()=>items.value.find(r=>r.key===key.value))
const proof=computed(()=>archived.value?archived.value.evidence:current.value?.jobs.find(j=>j.id===job.value))
const comparable=computed(()=>history.value.filter(r=>r.truthDigest===result.value?.truthDigest&&r.id!==archived.value?.id))
const comparison=computed(()=>comparable.value.find(r=>r.id===compareId.value))
const clip=computed(()=>source.value?.clips[clipIndex.value])
const errors=computed(()=>result.value?.errors.find(e=>e.index===clipIndex.value))
const columns=computed(()=>['events','missed','recall','falsePerDay','p95','hours',...(result.value?.metrics.segments?['mae','wrongDirection']:[])])
function delta(k){
  const a=result.value.metrics[k],b=comparison.value.metrics[k]
  return a==null||b==null?'无法计算':(a>b?'+':'')+format(k,a-b)
}
function select(){job.value=null;clearResult()}
function clearResult(){result.value=null;source.value=null;archived.value=null;clipIndex.value=0;compareId.value=null;title.value=''}
function loadDemo(){clearResult();raw.value=JSON.stringify(example,null,2);calculate()}
function release(){if(url.value)URL.revokeObjectURL(url.value)}
function chooseVideo(e){
  const file=e.target.files?.[0]
  if(!file)return
  release()
  url.value=URL.createObjectURL(file)
}
function jump(time){if(video.value){video.value.pause();video.value.currentTime=time}}
onBeforeUnmount(release)
function download(value,name){
  const a=document.createElement('a')
  a.download=name+'.json'
  a.href=URL.createObjectURL(new Blob([JSON.stringify(value,null,2)],{type:'application/json'}))
  a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),1000)
}
async function read(e){
  const file=e.target.files?.[0]
  e.target.value=''
  if(!file)return
  if(file.size>=1024*1024)return ElMessage.warning('请使用小于 1 MB 的评测表')
  clearResult()
  raw.value=await file.text()
}
function parse(){
  try{return JSON.parse(raw.value)}catch{ElMessage.warning('评测表不是正确的 JSON 格式，请核对模板')}
}
function saveInput(){const value=parse();if(value)download(value,'评测输入')}
async function calculate(){
  const input=parse()
  if(!input)return
  clearResult()
  loading.value=true
  try{
    const {data}=await request.post(props.base+'/reports',{preview:true,input})
    source.value=input
    result.value=data
  }finally{loading.value=false}
}
async function archive(){
  if(!result.value||!key.value)return
  try{await ElMessageBox.confirm('归档将保存该项目的评测数据和来源。请确认素材获准使用，现场与合成记录已如实区分。','确认归档')}catch{return}
  loading.value=true
  try{
    const {data}=await request.post(props.base+'/reports',{key:key.value,job:job.value,input:source.value},{timeout:60000})
    await loadHistory()
    archived.value=data
    title.value='已归档 #'+data.id
  }finally{loading.value=false}
}
async function replay(row){
  loading.value=true
  try{
    const {data}=await request.get(props.base+'/reports/'+row.id)
    if(!data.reproduced)return ElMessage.error('复算结果不同，请暂停使用此报告')
    clearResult()
    source.value=data.input
    raw.value=JSON.stringify(source.value,null,2)
    result.value=data.result
    key.value=data.key
    job.value=data.evidence?.job
    archived.value=row
    title.value='复算一致 · #'+row.id
  }finally{loading.value=false}
}
async function loadHistory(){history.value=(await request.get(props.base+'/reports')).data}
onMounted(async()=>{
  loading.value=true
  try{
    const [{data}]=await Promise.all([request.get(props.base+'/market',{timeout:60000}),loadHistory()])
    items.value=data
    const row=data.find(x=>x.key===route.query.key)
    if(row){
      key.value=row.key
      const report=history.value.find(r=>r.id===row.entry.report)
      if(report)await replay(report)
    }
  }finally{loading.value=false}
})
</script>
<style scoped>
video{width:100%;display:block;max-height:290px;background:#10151d;margin:12px 0}
input{max-width:100%;margin-bottom:12px}
.examples{display:flex;flex-wrap:wrap;gap:8px;max-height:180px;overflow:auto}
.examples>.el-button{margin:0}
.compare{margin-top:16px}
</style>
