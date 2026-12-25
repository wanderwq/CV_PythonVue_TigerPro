<template>
  <section class="fleet panel">
    <div class="line">
      <div><h2>现场设备 · {{ boxes.length }} 台</h2>
        <p>激活占用 1 台设备。应用安装后按路数占用额度，同一客户下的相同模型只占用一次。</p>
      </div>
      <el-button v-if="can('manage')" type="primary" @click="open('bind')">激活实机</el-button>
    </div>
    <el-empty v-if="!boxes.length&&!jobs.some(j=>j.op==='bind'&&['queued','sent','offline'].includes(j.state))" description="在盒端安装并登记设备证书，复制 SE7 注册码，然后选择在线或离线激活。"/>
    <div v-if="boxes.length" class="line">
      <el-select v-model="chosen" class="chooser" placeholder="选择设备">
        <el-option v-for="b in boxes" :key="b.ID" :value="b.ID" :label="b.Name+' · '+b.Group"/>
      </el-select>
      <span><el-tag :type="node.online?'success':'info'">{{ node.online?'在线':'离线' }}</el-tag> {{ box.SN }} · {{ status.version }} · 上次心跳 {{ stamp(node.seen) }}</span>
    </div>
    <template v-if="box">
      <div class="metrics" v-if="node.online">
        <div v-for="(label,k) in metrics" :key="k">{{ label }}<strong>{{ status[k] }}{{ k==='temperature'?' °C':'%' }}</strong></div>
        <div>TPU<strong>{{ status.tpu }}</strong></div>
      </div>
      <el-alert v-if="status.error||node.pending" :title="status.error||'正在等待设备回执，操作进度见下方记录。'" :closable="false" type="warning"/>
      <fieldset :disabled="!!node.pending||busy">
        <template v-if="mode!=='tasks'">
        <div class="line">
          <h3>应用与路数</h3>
          <el-button type="primary" v-if="can('deliver')" @click="open('deploy')">下发应用</el-button>
        </div>
        <div class="row" v-for="a in box.Apps" :key="a.ID">
          <b>{{a.Name}} · v{{a.Version}}</b>
          <span>已运行 {{ slots(a.ID) }} / {{a.Streams}} 路 · {{a.Models.length}} 个模型</span>
          <div v-if="can('deliver')">
            <el-button text @click="open('deploy',a)">增配或升级</el-button>
            <el-button text v-if="box.Previous?.[a.ID]" @click="open('rollback',a)">回滚</el-button>
            <el-button text type="danger" :disabled="!!slots(a.ID)" @click="open('uninstall',a)">卸载</el-button>
          </div>
        </div>
        </template>
        <template v-if="mode!=='deploy'">
        <div class="line">
          <h3>摄像头 · {{Object.keys(box.Cameras).length}} / {{box.Capacity}}</h3>
          <el-button v-if="can('operate')" @click="open('camera')">添加摄像头</el-button>
        </div>
        <div class="row" v-for="(name,ID) in box.Cameras" :key="ID">
          <b>{{name}}</b><span>{{status.sources?.[ID]}}</span>
          <div v-if="can('operate')">
            <el-button text @click="open('probe',{ID})">测试连接</el-button>
            <el-button text @click="open('editCamera',{ID,Name:name})">修改</el-button>
            <el-button text type="danger" @click="open('deleteCamera',{ID})">删除</el-button>
          </div>
        </div>
        <div class="line">
          <h3>推理任务</h3>
          <div v-if="can('operate')">
            <el-button :disabled="!node.online" @click="open('watch')">预览 60 秒</el-button>
            <el-button @click="open('task')">创建任务</el-button>
          </div>
        </div>
        <div class="row" v-for="t in box.Tasks" :key="t.ID">
          <div><b>{{t.Name}} · {{box.Cameras[t.Camera]}}</b>
            <p>{{Object.keys(t.Settings).map(k=>box.Apps[k]?.Name).join('、')}}</p>
            <p v-if="t.Issues">{{ Object.values(t.Issues).join('、') }}</p>
            <img v-if="node.online&&status.preview?.[t.ID]" :src="'data:image/jpeg;base64,'+status.preview[t.ID]" alt="任务画面">
          </div>
          <span>{{ !t.Running?'已停止':!node.online?'状态未知':!status.error&&status.frames?.[t.ID]&&now-status.lastFrame<12?'推理中 · '+status.frames[t.ID]+' 帧':'等待有效帧' }}</span>
          <div v-if="can('operate')">
            <el-button text type="primary" @click="open(t.Running?'stop':'start',t)">{{t.Running?'停止':'启动'}}</el-button>
            <el-button text :disabled="t.Running" @click="open('task',t)">编辑</el-button>
            <el-button text type="danger" :disabled="t.Running" @click="open('deleteTask',t)">删除</el-button>
          </div>
        </div>
        <details v-if="status.events?.length"><summary>最近告警 · {{status.events.length}}</summary>
          <div class="line">
            <el-select v-model="filterApp" placeholder="全部应用" clearable><el-option v-for="a in box.Apps" :key="a.ID" :label="a.Name" :value="a.ID"/></el-select>
            <el-select v-model="filterTask" placeholder="全部来源" clearable><el-option v-for="t in box.Tasks" :key="t.ID" :label="t.Name" :value="t.ID"/></el-select>
            <el-date-picker type="datetimerange" v-model="dates" start-placeholder="开始" end-placeholder="结束"/>
          </div>
          <div class="row" v-for="e in filtered" :key="e.time+e.task+e.app">
            <img :src="'data:image/jpeg;base64,'+e.image" alt="告警图">
            {{stamp(e.time)}} · {{box.Tasks[e.task]?.Name}} · {{box.Apps[e.app]?.Name}} · {{e.objects.map(x=>x.label).join('、')}}
            <el-button v-if="data.review&&can('operate')" @click="review(e)">复核脱敏样本</el-button>
          </div>
        </details>
        </template>
        <div class="line" v-if="mode==='devices'&&can('manage')">
          <h3>设备维护</h3>
          <div><el-button text @click="open('group')">调整分组</el-button>
            <template v-if="data.admin">
              <el-button text @click="open('upgrade')">升级平台</el-button>
              <el-button text @click="open('restore')">回退平台</el-button>
              <el-button text @click="open('reboot')">重启设备</el-button>
            </template>
            <el-button text type="danger" @click="open('unbind')">解绑</el-button>
          </div>
        </div>
      </fieldset>
    </template>
    <template v-if="jobs.length">
      <h3>操作记录</h3>
      <div class="row" v-for="j in jobs.slice(0,limit)" :key="j.id">
        <span>{{stamp(j.created)}} · {{j.device.slice(0,10)}} · {{names[j.op]}} · 操作人 #{{j.author}}</span>
        <b :class="{failed:j.state==='failed'}">{{ j.due>now?'预约 '+stamp(j.due):stages[j.state] }} {{j.reason}}</b>
        <el-button v-if="j.state==='preparing'" @click="retry(j)">恢复交付</el-button>
        <div v-if="j.state==='offline'">
          <el-button text type="primary" @click="download(j)">下载离线包</el-button>
          <label>上传回执 <input type="file" accept=".cms" @change="receipt($event,j)"></label>
        </div>
      </div>
      <el-button v-if="limit<jobs.length" text @click="limit+=10">查看更多</el-button>
    </template>
    <el-dialog v-model="reviewing" title="复核脱敏样本" width="min(480px,94vw)" @closed="sample=null">
      <template v-if="sample">
        <img :src="'data:image/jpeg;base64,'+sample.image" alt="模糊处理后的样本">
        <p>请确认画面不含敏感信息。样本将写入本项目派生草稿，需后续标注。</p>
        <el-input-number v-model="draft" placeholder="派生草稿编号" :min="1"/>
        <el-button type="primary" :disabled="!draft" @click="approve">已复核，加入草稿</el-button>
      </template>
    </el-dialog>
    <el-dialog v-if="form" v-model="visible" :title="names[form.op]" width="min(540px,94vw)" :close-on-click-modal="false" @closed="form=null">
      <el-form label-position="top" :disabled="busy" @submit.prevent>
        <template v-if="form.op==='bind'">
          <el-form-item label="设备注册码"><el-input v-model.trim="form.device" placeholder="在盒端复制 SE7- 开头的完整注册码"/></el-form-item>
          <p>盒子激活成功后占用 1 台设备额度。</p>
        </template>
        <p v-else>{{box?.Name}} · {{box?.SN}} {{subject}}</p>
        <el-form-item v-if="['bind','camera','editCamera','task'].includes(form.op)" label="名称"><el-input v-model.trim="form.Name"/></el-form-item>
        <el-form-item v-if="['bind','group'].includes(form.op)" label="设备分组"><el-input v-model.trim="form.Group"/></el-form-item>
        <el-form-item v-if="['camera','editCamera'].includes(form.op)" label="盒端视频源别名">
          <el-input v-model.trim="form.source" placeholder="输入盒端登记的别名，sample 为测试画面"/>
          <p>连接地址和密码留在盒端。新增及修改会先测试能否读取画面。</p>
        </el-form-item>
        <template v-if="form.op==='deploy'">
          <el-form-item label="发布版本">
            <el-select v-model="release" placeholder="从应用发布中选择已构建版本">
              <el-option v-for="a in choices" :key="key(a)" :value="key(a)" :label="a.Name+' · v'+a.Version"/>
            </el-select>
          </el-form-item>
          <el-form-item label="每台设备分配路数"><el-input-number v-model="streams" :min="minStreams" :max="16"/></el-form-item>
          <el-form-item label="目标设备">
            <el-checkbox-group v-model="targets"><el-checkbox v-for="b in boxes" :key="b.ID" :value="b.ID" :label="b.ID">{{b.Name}}</el-checkbox></el-checkbox-group>
          </el-form-item>
          <p>已安装应用只能增配。批量任务逐台预留，结果按设备分别记录。</p>
          <el-form-item v-if="!form.offline" label="预约下发（留空立即执行）"><el-date-picker type="datetime" v-model="due" placeholder="选择本地时间"/></el-form-item>
        </template>
        <template v-if="form.op==='task'">
          <el-form-item label="摄像头"><el-select v-model="form.Camera"><el-option v-for="(n,id) in box.Cameras" :key="id" :label="n" :value="id"/></el-select></el-form-item>
          <p>选择应用并分别设置参数。每个应用在启动后占用 1 路，停止后释放。</p>
          <div v-for="a in box.Apps" :key="a.ID">
            <el-checkbox :model-value="!!form.Settings[a.ID]" @change="toggle(a,$event)">{{a.Name}} · 已用 {{slots(a.ID)}} / {{a.Streams}} 路</el-checkbox>
            <div v-if="form.Settings[a.ID]">
              <el-form-item v-for="k in ['Confidence','Interval','Region']" :label="fields[k]" :key="k">
                <el-select v-if="k==='Region'" v-model="form.Settings[a.ID][k]" :disabled="!a.Contract[k].Editable">
                  <el-option v-for="r in a.Contract[k].Options" :key="r" :label="regions[r]" :value="r"/>
                </el-select>
                <el-input-number v-else v-model="form.Settings[a.ID][k]" :min="a.Contract[k].Min" :max="a.Contract[k].Max" :disabled="!a.Contract[k].Editable"/>
              </el-form-item>
            </div>
          </div>
        </template>
        <p v-if="form.op==='watch'">需现场开启预览许可。此次访问会记录操作人和时间。</p>
        <p v-if="form.op==='uninstall'">盒端完成卸载后返还应用路数，最后一次模型引用移除后返还模型授权。</p>
        <p v-if="form.op==='unbind'">请先卸载全部应用。完成解绑后设备额度返还，盒端任务和摄像头配置将清空。</p>
        <template v-if="maintenance">
          <p>仅在线设备可维护，指令 2 分钟内有效。操作可能中断任务。当前运行任务为 {{running||'无'}}。</p>
          <el-form-item :label="'再次输入设备编号确认 '+box.ID"><el-input v-model.trim="form.confirm"/></el-form-item>
        </template>
        <el-checkbox v-else-if="form.op!=='watch'" v-model="form.offline">离线交付，手动导入包并上传回执</el-checkbox>
        <p v-if="form.offline">下载离线包，在现场管理页导入并下载回执，再回到本页上传。回执确认前保留原有占用或预留，设备暂时不能接收新操作。</p>
      </el-form>
      <template #footer>
        <el-button :disabled="busy" @click="visible=false">取消</el-button>
        <el-button type="primary" :loading="busy" @click="submit">确认{{names[form.op]}}</el-button>
      </template>
    </el-dialog>
  </section>
</template>
<script setup>
import {computed,onMounted,onBeforeUnmount,ref} from 'vue'
import {ElMessage} from 'element-plus'
import request from '../../../api/request'
import {key,labels,makeRequest} from './catalog'
const props=defineProps({state:Object,pid:Number,can:Function,mode:String})
const emit=defineEmits(['refresh'])
const data=ref({nodes:{},jobs:[]}),chosen=ref(''),busy=ref(false),limit=ref(8),now=ref(Date.now()/1000)
const visible=ref(false),form=ref(null),subject=ref(''),release=ref(''),targets=ref([]),due=ref(null),streams=ref(1)
const names={...labels,camera:'添加摄像头',editCamera:'修改摄像头',deleteCamera:'删除摄像头',probe:'测试连接',watch:'预览任务',reboot:'整机重启',upgrade:'升级平台',restore:'回退平台'}
const stages={preparing:'准备中',queued:'等待设备',offline:'等待离线回执',sent:'等待执行结果',done:'已完成',failed:'失败'}
const fields={Confidence:'置信度（%）',Interval:'告警间隔（秒）',Region:'检测区域'}
const regions={full:'全画面',left:'左半区',right:'右半区',top:'上半区',bottom:'下半区'}
const metrics={cpu:'CPU',memory:'内存',disk:'数据分区',root:'系统分区',temperature:'温度'}
const url='/ai/projects/'+props.pid+'/fleet'
const boxes=computed(()=>props.state.Boxes.filter(b=>b.Real))
const box=computed(()=>boxes.value.find(b=>b.ID===chosen.value)||boxes.value[0])
const node=computed(()=>data.value.nodes[box.value?.ID]||{})
const status=computed(()=>node.value.status||{})
const jobs=computed(()=>data.value.jobs)
const choices=computed(()=>props.state.Apps.filter(a=>a.Contract&&(!form.value?.ID||a.ID===form.value.ID)&&a.Version>=(box.value?.Apps[a.ID]?.Version||0)))
const selected=computed(()=>choices.value.find(a=>key(a)===release.value))
const minStreams=computed(()=>Math.max(1,...boxes.value.filter(b=>targets.value.includes(b.ID)).map(b=>b.Apps[selected.value?.ID]?.Streams||1)))
const running=computed(()=>Object.values(box.value?.Tasks||{}).filter(t=>t.Running).map(t=>t.Name).join('、'))
const maintenance=computed(()=>['reboot','upgrade','restore'].includes(form.value?.op))
const slots=id=>Object.values(box.value.Tasks).filter(t=>t.Running&&t.Settings[id]).length
const stamp=v=>v?new Date(v*1000).toLocaleString('zh-CN'):'暂无'
const filterApp=ref(''), filterTask=ref(''), dates=ref(null), sample=ref(null), reviewing=ref(false), draft=ref()
const filtered=computed(()=>(status.value.events||[]).filter(e=>
  (!filterApp.value||e.app===filterApp.value)&&(!filterTask.value||e.task===filterTask.value)&&
  (!dates.value||(e.time*1000>=dates.value[0]&&e.time*1000<=dates.value[1]))))
async function review({app,task,time}){
  const body={app,task,time,device:box.value.ID}
  const r=await request.post(url+'/sample',body)
  sample.value={...r.data,body}
  reviewing.value=true
}
async function approve(){
  await request.post(url+'/sample',{...sample.value.body,draft:draft.value,approved:sample.value.digest})
  reviewing.value=false
  ElMessage.success('样本已加入派生草稿')
}
let timer,closed=false,signature
async function load(){
  clearTimeout(timer)
  if(closed)return
  try {
    const res=await request.get(url)
    if(closed)return
    data.value=res.data
    now.value=Date.now()/1000
    const sig=jobs.value.map(j=>j.id+j.state).join()+Object.values(data.value.nodes).map(n=>n.localRevision).join()
    if(signature!==undefined&&signature!==sig)emit('refresh')
    signature=sig
    if(box.value)chosen.value=box.value.ID
  }finally{
    if(!closed)timer=setTimeout(load,status.value.preview?1600:4500)
  }
}
onMounted(load)
onBeforeUnmount(()=>{closed=true;clearTimeout(timer)})
function open(op,item={}){
  const b=box.value
  form.value={op,request:makeRequest(),device:op==='bind'?'':b.ID,ID:item.ID||'',Name:item.Name||'',Group:b?.Group||'默认组',
    source:status.value.sources?.[item.ID]||'',Camera:item.Camera||'',Settings:JSON.parse(JSON.stringify(item.Settings||{})),offline:false,seq:node.value.seq||0,localRevision:node.value.localRevision||0}
  if(op==='rollback')form.value.App={ID:item.ID,Version:b.Previous[item.ID].Version,Streams:item.Streams}
  subject.value=item.Name||''
  targets.value=b?[b.ID]:[]
  streams.value=item.Streams||1
  release.value=item.Streams?key(item):''
  due.value=null
  visible.value=true
}
function toggle(a,on){
  const s=form.value.Settings
  if(!on){delete s[a.ID];return}
  s[a.ID]=Object.fromEntries(Object.keys(fields).map(k=>[k,a.Contract[k].Default]))
}
async function submit(){
  const f=form.value
  let list=[f]
  if(f.op==='deploy'){
    const a=selected.value
    if(!a||!targets.value.length)return ElMessage.warning('请选择版本和目标设备')
    list=targets.value.map((device,i)=>({...f,device,request:i?makeRequest():f.request,seq:data.value.nodes[device]?.seq,localRevision:data.value.nodes[device]?.localRevision,
      App:{ID:a.ID,Version:a.Version,Streams:streams.value},due:!f.offline&&due.value?Math.floor(due.value.getTime()/1000):0}))
  }
  let sent=0
  busy.value=true
  try{
    for(const body of list){
      try{await request.post(url,body,{timeout:90000});sent++}catch{if(list.length===1)return}
    }
    if(sent===list.length)ElMessage.success('已提交，请查看盒端执行结果')
    else ElMessage.warning('已提交 '+sent+' / '+list.length+' 台，请检查失败设备')
    visible.value=false
  }finally{busy.value=false;await load();emit('refresh')}
}
async function retry(j){
  await request.post(url+'/'+j.id+'/retry',{}, {timeout:90000})
  await load()
}
async function download(j){
  const blob=await request.get(url+'/'+j.id+'/file',{responseType:'blob',timeout:60000})
  const a=document.createElement('a')
  a.href=URL.createObjectURL(blob);a.download='SE7-'+j.id+'.cms';a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),30000)
}
async function receipt(e,j){
  const file=e.target.files[0]
  e.target.value=''
  if(!file)return
  if(!file.size||file.size>2000000)return ElMessage.warning('请选择有效的 CMS 回执，大小不超过 2 MB')
  const packet=await file.arrayBuffer()
  await request.post(url+'/'+j.id+'/file',packet,{headers:{'Content-Type':'application/octet-stream'}})
  await load()
  emit('refresh')
}
</script>
<style scoped>
.fleet{color:var(--el-text-color-primary)}
.fleet h2,.fleet h3,.fleet p{margin:0}
.fleet p{color:var(--el-text-color-secondary);font-size:13px;line-height:1.65;margin:5px 0}
.line,.row,.metrics{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
.line{margin:12px 0}.row{font-size:14px;border-bottom:1px solid var(--el-border-color-lighter);padding:10px 0}
.metrics{background:var(--el-fill-color-light);padding:15px;border-radius:8px;font-size:13px}
.metrics strong{display:block;margin-top:6px;font-size:16px}
.chooser{max-width:310px}.failed{color:var(--el-color-danger)}
fieldset{min-width:0;border:0;padding:0}fieldset:disabled{opacity:.68;pointer-events:none}
img{max-width:280px;width:100%;border-radius:6px}
details{margin-block:16px}summary{cursor:pointer}input{max-width:160px}
</style>
