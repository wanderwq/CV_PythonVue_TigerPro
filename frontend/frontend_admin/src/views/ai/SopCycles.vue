<template>
  <div class="packing" v-loading="loading">
    <div class="filters">
      <el-radio-group v-model="mode" aria-label="作业记录范围">
        <el-radio-button value="production">正式作业</el-radio-button>
        <el-radio-button value="test">试跑与验收</el-radio-button>
      </el-radio-group>
      <el-select v-model="station" clearable filterable aria-label="选择工位" placeholder="全部工位" class="station">
        <el-option v-for="s in stations" :key="s.task" :value="s.task" :label="stationName(s)"/>
      </el-select>
      <el-date-picker v-model="day" type="date" value-format="YYYY-MM-DD" placeholder="作业日期（北京时间）" aria-label="作业日期"/>
      <template v-if="day">
        <label>起班 <el-input-number v-model="hour" :min="0" :max="23" :precision="0" size="small"/> 时 <el-input-number v-model="minute" :min="0" :max="59" :precision="0" size="small"/> 分</label>
        <label>持续 <el-input-number v-model="hours" :min="1" :max="24" :precision="0" size="small"/> 小时</label>
        <el-button v-if="report?.arbitrate" link type="primary" @click="saveShift">保存项目班次</el-button>
        <el-tag v-for="s in shifts" :key="s.name" :closable="report?.arbitrate" @close="removeShift(s)">
          <el-button link @click="hour=s.hour;minute=s.minute;hours=s.hours">{{s.name}} · {{s.hour}}:{{String(s.minute).padStart(2,'0')}} 起 {{s.hours}}h</el-button>
        </el-tag>
      </template>
      <el-button v-if="day||station" link type="primary" @click="clear">清除筛选</el-button>
    </div>
    <el-alert v-if="error" type="error" :closable="false" title="工位数据加载失败">
      <el-button link type="primary" @click="reload">重新加载</el-button>
    </el-alert>
    <template v-else-if="report">
      <div v-if="report.window">
        <div class="metrics">
          <div><small>记录轮次</small><strong>{{report.window}}</strong><small>已结束 {{report.closed}} 轮</small></div>
          <div><small>一次通过率</small><strong>{{rate}}</strong><small>一次通过 {{report.first}} 轮</small></div>
          <div><small>待现场复核</small><strong>{{report.pending}}</strong><small>含已申请与待复检</small></div>
          <div><small>整轮耗时 P50</small><strong>{{duration(report.p50)}}</strong><small>已结束轮次的中位耗时</small></div>
          <div><small>整轮耗时 P95</small><strong>{{duration(report.p95)}}</strong><small>95% 的已结束轮次不超过此值</small></div>
        </div>
        <p>按盒端作业开始时间筛选。一次通过率和耗时只统计已结束轮次，排除进行中和中断记录。{{mode==='test'?'试跑与验收数据独立展示。':''}}</p>
        <details v-if="report.waits?.length"><summary>各步骤平均等待时间（含重做，不含暂停和断流）</summary>
          <p>可并行步骤单独计时，不能相加作为整轮用时。</p>
          <div class="breakdown"><span v-for="r in report.waits" :key="r.step">{{r.step}} · {{r.count}} 次 <b>{{duration(r.average)}}</b></span></div>
        </details>
        <el-alert v-if="report.capped" type="warning" :closable="false" title="本次统计仅覆盖最近同步的 1,000 轮，建议选择工位或日期缩小范围。"/>
        <div class="summary">
          <div>
            <h3>机器判断 <small>每轮只计一次</small></h3>
            <div class="breakdown">
              <span v-for="(text,key) in statuses" :key="key">{{text}} <b>{{report.stats[key]||0}}</b></span>
            </div>
          </div>
          <div>
            <h3>异常类型 <small>同一轮的同类异常只计一次</small></h3>
            <div class="breakdown">
              <span v-for="(text,key) in issues" :key="key">{{text}} <b :class="{attention:report.byType[key]}">{{report.byType[key]||0}}</b></span>
            </div>
          </div>
        </div>
        <div class="filters">
          <h3>轮次明细</h3>
          <el-select v-model="status" clearable placeholder="全部机器判断" aria-label="筛选机器判断" style="width:158px">
            <el-option v-for="(text,key) in statuses" :key="key" :value="key" :label="text"/>
          </el-select>
          <el-select v-model="issue" clearable placeholder="全部异常类型" aria-label="筛选异常类型" style="width:158px">
            <el-option v-for="(text,key) in issues" :key="key" :value="key" :label="text"/>
          </el-select>
        </div>
        <p>共匹配 {{report.matches}} 轮，列表筛选不改变上方统计。点击轮次可查看每一步的确认时间和补做经过。</p>
        <div class="list" role="table" aria-label="工位轮次明细">
          <div class="head" role="row"><span v-for="text in headers" :key="text" role="columnheader">{{text}}</span></div>
          <div v-for="r in visible" :key="r.device+r.cycle" class="item" role="row">
            <div role="cell"><el-button link type="primary" @click="show(r)">轮次 {{r.cycle.slice(0,8)}}</el-button>
              <small>{{date(r.created)}}</small></div>
            <div role="cell">{{r.taskName||'工位 '+r.task.slice(-6)}}<small>盒子 {{r.device.slice(-6)}} · v{{r.version}}</small></div>
            <div role="cell">{{duration(r.elapsedMs)}}<small>返工 {{r.reworks}} 次</small></div>
            <div role="cell"><span class="compact">机器判断</span><el-tag :type="tone(r)">{{statuses[r.status]}}</el-tag>
              <small>{{types(r)}}</small></div>
            <div role="cell"><span class="compact">现场复核</span>{{verdict(r)}}<span class="attention" v-if="r.conflict"> · 待裁定</span><span v-else-if="r.resolution"> · 已裁定</span></div>
            <div role="cell">
              <el-button link type="primary" @click="show(r)">时间线</el-button>
              <el-button v-if="r.caseId && canOpenEvents" link type="primary" @click="openEvent(r)">关联告警</el-button>
            </div>
          </div>
        </div>
        <el-empty v-if="!filtered.length" description="最近明细中没有匹配记录，请修改筛选条件。"/>
        <el-pagination v-if="report.matches>10" v-model:current-page="page" layout="prev,pager,next" :page-size="10" :pager-count="5" :total="report.matches"/>
      </div>
      <el-empty v-else :description="station||day?'所选工位或日期暂无匹配记录。':mode==='test'?'暂无试跑或验收记录。':'暂无正式包装作业记录。'">
        <p>先向盒子下发包装齐套应用，在盒端创建任务，完成工位标定后启动。请确认设备已联网同步。</p>
        <el-button v-if="station||day" @click="clear">查看全部工位和日期</el-button>
        <el-button v-else-if="mode==='production'" @click="mode='test'">查看试跑与验收</el-button>
        <el-button v-if="user.hasPerm('ai:edge:deliver')" type="primary" link @click="emit('deploy')">前往应用下发</el-button>
      </el-empty>
    </template>
    <el-drawer v-model="shown" title="包装作业详情" size="min(550px, 100%)" destroy-on-close>
      <div v-if="selected" class="detail">
        <h3>{{stationName(selected)}} · {{date(selected.created)}}</h3>
        <p>轮次 {{selected.cycle}}</p>
        <p>应用 {{selected.app}} v{{selected.version}} · 标定 {{selected.calibration}} · {{modes[selected.mode]}}</p>
        <p>本轮用时 {{duration(selected.elapsedMs)}} · 返工 {{selected.reworks}} 次 · 画面缺失 {{duration(selected.gapMs)}}</p>
        <div class="judgment">
          <div><small>机器判断</small><strong>{{statuses[selected.status]}}</strong></div>
          <div><small>现场复核</small><strong>{{verdict(selected)}}</strong></div>
        </div>
        <p>复核意见原文留在现场。云端处置关联告警时，机器判断和现场复核记录均保留。</p>
        <p>暂停 {{duration(selected.pauseMs||0)}} · 有效作业 {{duration(selected.elapsedMs-selected.gapMs-(selected.pauseMs||0))}}</p>
        <div v-if="canOpenEvents && selected.cases?.length" class="filters">
          <el-button v-for="(c,i) in selected.cases" :key="c.id" @click="openEvent({caseId:c.id})">查看关联告警 {{i+1}} · {{cloudVerdicts[c.verdict]||'待判定'}}</el-button>
        </div>
        <el-button v-else-if="canOpenEvents && selected.caseId" type="primary" @click="openEvent(selected)">查看关联告警</el-button>
        <p v-else-if="canOpenEvents && selected.eventId && report?.operate">尚未收到关联告警，请稍后刷新。</p>
        <el-alert v-if="selected.conflict" type="warning" :closable="false" title="复核有分歧，请项目负责人或管理员核对后裁定"/>
        <p v-if="selected.resolution">裁定 · {{verdicts[selected.resolution.verdict]}} · {{selected.resolution.note}}（#{{selected.resolution.actor}}，{{date(selected.resolution.at)}}）</p>
        <div class="filters" v-if="report?.arbitrate&&selected.conflict&&selected.status!=='running'">
          <el-select v-model="finalVerdict" style="width:152px" placeholder="选择结论"><el-option v-for="k in ['confirmed','false_positive','hold']" :key="k" :value="k" :label="verdicts[k]"/></el-select>
          <el-input v-model="reason" maxlength="100" placeholder="填写裁定理由，保留两端原记录"/>
          <el-button :disabled="!reason.trim()||!finalVerdict" @click="resolve">提交裁定</el-button>
        </div>
        <h3>步骤确认 <small>时刻从本轮开始计算</small></h3>
        <div class="step" v-for="s in selected.steps" :key="s.key">
          <span>{{s.name||steps[s.key]}}{{s.optional?'（可选）':''}}</span>
          <span :class="{attention:['unknown','error'].includes(s.state)}">{{states[s.state]}}</span>
          <span>{{duration(s.atMs)}}</span>
        </div>
        <template v-if="selected.issues.length">
          <h3>异常记录</h3>
          <div v-for="(x,i) in selected.issues" :key="i" class="step">
            <span>{{selected.steps.find(s=>s.key===x.step)?.name||steps[x.step]}}</span><span class="attention">{{issues[x.type]}}</span><span>{{duration(x.atMs)}}</span>
          </div>
        </template>
        <details v-if="selected.attempts?.length"><summary>逐次确认与撤销记录</summary>
          <p v-for="a in selected.attempts" :key="a.step+a.number">{{selected.steps.find(s=>s.key===a.step)?.name}} · 第 {{a.number}} 次 · 等待 {{duration(a.waitMs)}} · {{a.revoked==null?'有效':'已于 '+duration(a.revoked)+' 撤销'}}</p>
        </details>
        <h3>工序时间线</h3>
        <ol v-if="selected.timeline.length">
          <li v-for="(e,i) in selected.timeline" :key="i"><time>{{duration(e.atMs)}}</time><span>{{e.message}}</span></li>
        </ol>
        <p v-else>此轮暂无步骤变化记录。</p>
      </div>
    </el-drawer>
  </div>
</template>

<script setup>
import {computed,ref,watch,onBeforeUnmount} from 'vue'
import {useUserStore} from '../../store/user'
const user=useUserStore()
import request from '../../api/request'

const props=defineProps({base:{type:String,required:true},test:Boolean})
const emit=defineEmits(['event','deploy','range'])
const canOpenEvents=computed(()=>user.hasPerm('ai:edge:operate') && (!user.customer||user.customer.features.includes('events')))
const mode=computed({get:()=>props.test?'test':'production',set:value=>emit('range',value)})
const day=ref(''),station=ref('')
const loading=ref(false),report=ref(null),error=ref(false),stations=ref([])
const page=ref(1),status=ref(''),issue=ref(''),selected=ref(),shown=ref(false)
const statuses={running:'进行中',completed:'已完成',corrected:'补做完成',failed:'异常结束',review:'待复核',interrupted:'已中断'}
const verdicts={requested:'已申请复核',confirmed:'确认异常',false_positive:'判为误报',corrected:'已纠正',hold:'待线下复检'}
const issues={missing:'漏步',order:'错序',timeout:'超时',unknown:'证据不足'}
const modes={trial:'试跑',silent:'静默记录',live:'实时提醒'}
const steps={box:'开箱入位',main:'主件入槽',kit:'放配件包',manual:'放说明书',closed:'合盖',label:'贴标',cycle:'整轮'}
const states={done:'已确认',waiting:'未确认',error:'异常',unknown:'待复核'}
const headers=['轮次 / 北京时间','工位 / 设备','用时 / 返工','机器判断','现场复核','操作']
const verdict=r=>verdicts[r.verdict]||'未复核'
const stationName=r=>(r.taskName||'工位 '+r.task.slice(-6))+' · '+r.device.slice(-6)
const tone=r=>({failed:'danger',completed:'success',review:'warning',interrupted:'info'}[r.status]||'primary')
const types=r=>[...new Set(r.issues.map(i=>issues[i.type]))].join('、')
const date=s=>new Date(s*1000).toLocaleString('zh-CN',{hour12:false,timeZone:'Asia/Shanghai'})
const duration=ms=>Number.isFinite(ms)?Number((ms/1000).toFixed(3))+' 秒':'—'
const rate=computed(()=>report.value?.closed?(report.value.first/report.value.closed*100).toFixed(1)+'%':'—')
const filtered=computed(()=>report.value?.rows||[])
const visible=filtered
const hour=ref(0),hours=ref(24),reason=ref(''),finalVerdict=ref(''),shifts=ref([])
const cloudVerdicts={valid:'有效',false_positive:'误报',unknown:'未知',uncertain:'不确定'}
const minute=ref(0)
async function schedule(items){
  const {data}=await request.put(props.base+'/sop/shifts',{items,revision:report.value.schedule.revision})
  report.value.schedule=data
  shifts.value=data.items
}
function removeShift(s){
  if(confirm('从本项目删除班次“'+s.name+'”？已记录轮次不受影响。'))return schedule(shifts.value.filter(x=>x.name!==s.name))
}
function saveShift(){
  const name=prompt('项目班次名称（同名更新，最多 12 个）')?.trim().slice(0,16)
  if(!name||hours.value==null||minute.value==null||hour.value==null)return
  if(shifts.value.some(s=>s.name===name)&&!confirm('更新本项目的同名班次？'))return
  return schedule([{name,hour:hour.value,minute:minute.value,hours:hours.value},...shifts.value.filter(x=>x.name!==name)])
}
async function resolve(){
  const {record,signature}=selected.value
  await request.post(props.base+'/sop/'+record+'/resolve',{signature,note:reason.value,verdict:finalVerdict.value})
  await reload()
}
function clear(){station.value=day.value=''}
function show(r){reason.value=finalVerdict.value='';selected.value=r;shown.value=true}
function openEvent(r){if(canOpenEvents.value){shown.value=false;emit('event',r.caseId)}}
let serial=0
async function reload(){
  const id=++serial
  error.value=false
  loading.value=true
  shown.value=false
  try{
    const params={hour:hour.value??0,minute:minute.value??0,hours:hours.value??24,status:status.value,issue:issue.value,page:page.value,mode:mode.value,station:station.value||undefined,day:day.value||undefined}
    const {data}=await request.get(props.base+'/sop',{params})
    if(id!==serial)return
    report.value={matches:data.rows.length,...data}
    shifts.value=data.schedule?.items||[]
    const list=data.stations||data.rows
    const choices=new Map((station.value||day.value?stations.value:[]).map(r=>[r.task,r]))
    for(const row of list)choices.set(row.task,row)
    stations.value=[...choices.values()]
  }catch{
    if(id!==serial)return
    report.value=null
    error.value=true
  }finally{if(id===serial)loading.value=false}
}
watch([status,issue,hour,minute,hours],()=>{if(page.value===1)reload();else page.value=1})
watch(page,()=>reload())
watch(mode,()=>{station.value='';stations.value=[]})
watch([mode,day,station],()=>{
  page.value=1
  status.value=issue.value=''
  report.value=null
  reload()
},{immediate:true})
onBeforeUnmount(()=>++serial)
defineExpose({reload})
</script>

<style scoped>
.packing,.detail{overflow-wrap:anywhere;font-size:14px;min-height:100px}
.filters{display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin:12px 0}
.station{width:240px;max-width:100%}
.metrics,.summary,.judgment,.breakdown{display:grid;gap:12px}
.metrics{grid-template-columns:repeat(5,minmax(0,1fr));margin-top:18px}
.metrics>div,.judgment>div{padding:14px;background:var(--el-fill-color-light);border-radius:9px}
.metrics strong,.judgment strong{display:block;margin:5px 0;font-size:21px;font-weight:600;line-height:1.3;font-variant-numeric:tabular-nums}
.metrics>div:nth-child(2) strong{color:var(--el-color-primary)}
.summary{grid-template-columns:1fr 1fr;gap:18px;margin:18px 0}
.summary>div{padding:14px;border:1px solid var(--el-border-color-lighter);border-radius:9px;min-width:0}
.breakdown{margin-top:10px;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px;font-size:13px}
.breakdown b{margin-left:4px}
.summary>div:nth-child(2) .breakdown{grid-template-columns:1fr 1fr}
.attention{color:var(--el-color-danger)}
p,small,time{color:var(--el-text-color-secondary);font-size:13px;line-height:1.65}
p{margin:8px 0}h3{font-size:16px;margin:0}h3 small{margin-left:4px;font-weight:400}
.list{margin:10px 0;line-height:1.5}
.head,.item{display:grid;grid-template-columns:1.1fr 1fr .85fr 1fr .85fr 1fr;align-items:center;gap:12px;padding:12px;border-bottom:1px solid var(--el-border-color-lighter)}
.head{background:var(--el-fill-color-light);color:var(--el-text-color-secondary);font-size:13px}
.item small{display:block}
.item:hover{background:var(--el-fill-color-lighter)}
.item .el-button{margin-left:0;margin-right:10px}
.compact{display:none}
.judgment{grid-template-columns:1fr 1fr;margin:14px 0}
.judgment strong{font-size:16px}
.detail h3:not(:first-child){margin:22px 0 7px}
.step{display:grid;grid-template-columns:1.4fr 1fr 1fr;gap:10px;border-bottom:1px solid var(--el-border-color-lighter);padding:8px 0}
.step span:last-child{text-align:right}
ol{list-style:none;padding:0}
li{display:flex;align-items:baseline;gap:14px;position:relative;padding:0 0 14px 19px;line-height:1.6}
li:before{content:'';width:8px;height:8px;border-radius:50%;background:var(--el-color-primary);position:absolute;left:1px;top:7px}
li:not(:last-child):after{content:'';position:absolute;left:4px;top:17px;bottom:-3px;border-left:2px solid var(--el-border-color)}
time{flex:none;min-width:65px}
@media(max-width:1030px){
 .metrics{grid-template-columns:repeat(3,minmax(0,1fr))}.summary{grid-template-columns:1fr}
 .item{grid-template-columns:repeat(3,minmax(0,1fr))}.head{display:none}.compact{display:block;font-size:12px;color:var(--el-text-color-secondary);margin-bottom:3px}
}
@media(max-width:730px){
 .filters{gap:8px}.filters>*{max-width:100%}.metrics,.item,.breakdown{grid-template-columns:1fr 1fr;gap:8px}
 .item{padding:14px 0}.metrics>div,.judgment>div{padding:10px}.metrics strong{font-size:18px}
 .metrics>div:last-child{grid-column:1/-1}.filters .station{width:100%}
 .item .el-button{margin-right:6px}.judgment{gap:8px}
}
</style>
