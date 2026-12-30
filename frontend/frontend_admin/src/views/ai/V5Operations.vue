<template>
 <main class="ops" v-loading="busy">
  <header>
    <div><h1>{{health?'设备健康与安装':onlySop?'工位 SOP':'安防告警'}}</h1><p>{{onlySop?'按项目查看包装齐套、耗时和复核结果。':health?'检查兼容性、设备状态及分批维护结果。摄像头和任务请在盒端配置。':'在项目内接收、认领和处理告警。现场离线操作会在恢复连接后同步。'}}</p></div>
    <div class="row"><el-select v-model="pid" placeholder="选择项目" filterable aria-label="选择项目" style="width:235px" @change="select">
      <el-option v-for="p in projects" :key="p.id" :label="p.title" :value="p.id"/>
    </el-select><el-button @click="refresh" :disabled="!pid">刷新</el-button></div>
  </header>
  <el-empty v-if="!pid" description="暂无可访问的项目，请先在首页激活套餐并选择项目"/>
  <template v-else-if="health">
    <section v-if="!user.hasPerm('ai:edge:operate')">
      <h2 v-if="!user.customer">包装 SOP · 生产统计</h2>
      <SopCycles v-if="!user.customer" :key="pid" ref="sop" :base="base" :test="route.query.mode==='test'" @deploy="go('edgeDeploy')"/>
    </section>
    <section class="steps"><div><strong>首次安装 · BM1684X</strong><p>客户先安装系统与驱动，下载后解压并运行自检。保留报告，环境通过再安装。</p>
      <p>① 环境自检　 ② 安装并设置管理员　 ③ 复制注册码　 ④ 云端激活并下发应用</p>
      <details><summary>安装前需要准备什么？</summary>
        <p>请现场管理员准备 BM1684X 系统和驱动、平台运行组件 bm.so 与 vocab.gz、新的可写目录和两个相邻的空闲端口。已有站点请从维护入口升级，勿重新安装。</p>
        <p>先向服务商核对安装包摘要和云端证书指纹。解压后按 INSTALL.zh-CN.md 运行 first_install.py，检查全部通过后再安装。安装完成后在盒端「应用与授权」复制注册码，无法联网时导出申请文件。</p>
        <small v-if="info.certificate" style="overflow-wrap:anywhere">云端证书 SHA-256　{{info.certificate}}</small>
      </details>
      <p v-if="info.package===false" role="status">暂时没有可下载的安装包，请联系服务商。已安装的盒子可以直接激活。</p></div>
      <div class="row"><el-button type="primary" :disabled="!info.package" :loading="downloading" @click="download">下载安装与自检包</el-button><el-button v-if="canBind" @click="go('edgeDevices')">去激活盒子</el-button><p v-else>请由具备设备管理权限的项目负责人激活盒子。</p></div>
    </section>
    <div class="cards"><section v-for="(n,i) in deviceStats" :key="i"><small>{{['绑定盒子','在线','需要处理','待传事件'][i]}}</small><b>{{n}}</b></section></div>
    <section>
      <h2>设备状态</h2>
      <el-table :data="info.boxes||[]" row-key="device" @selection-change="rows=>chosen=rows.map(x=>x.device)" empty-text="尚未绑定盒子，完成自检后在云端激活">
        <el-table-column type="selection" v-if="info.admin"/>
        <el-table-column label="设备 / 版本" min-width="156"><template #default="{row:r}"><strong>{{r.name}}</strong><small>{{r.version}} · {{r.device.slice(-6)}}</small></template></el-table-column>
        <el-table-column label="最近心跳" min-width="160"><template #default="{row:r}"><el-tag :type="r.online?'success':'info'">{{r.online?'在线':'离线'}}</el-tag><small>{{date(r.seen)}}</small></template></el-table-column>
        <el-table-column label="相机 / 运行任务" min-width="132"><template #default="{row:r}">{{num(r.health.cameras)}} / {{num(r.health.running)}}<small>任务总数 {{num(r.health.tasks)}}</small></template></el-table-column>
        <el-table-column label="数据盘剩余" min-width="120"><template #default="{row:r}">{{num(r.health.availableMiB)}} MiB<small>待传 {{num(r.health.pending)}} 条</small></template></el-table-column>
        <el-table-column label="处理建议" min-width="200"><template #default="{row:r}">{{r.issues.join(' · ')||'未发现异常'}}<small>{{r.approved?'现场已批准 '+r.approved:'维护需现场批准'}}</small></template></el-table-column>
      </el-table>
    </section>
    <section v-if="info.admin">
     <h2>分批升级</h2><p>先选择设备与目标版本。创建计划不会下发。每次执行一台，确认签名回执和健康检查后再继续。</p>
     <div class="row"><el-select v-model="version" placeholder="选择版本" style="width:190px"><el-option v-for="v in info.versions" :key="v" :value="v" :label="v"/></el-select>
       <el-button :disabled="!version||!chosen.length" @click="post('/rollouts',{action:'plan',version,targets:chosen})">创建计划（{{chosen.length}} 台）</el-button></div>
     <div class="batch" v-for="b in info.batches" :key="b.id">
       <span>#{{b.id}}　{{b.version}}　已发 {{b.jobs.length}} / {{b.targets.length}}　{{b.state==='paused'?'已暂停':labels[b.gate]}}</span>
       <small v-for="j in b.jobs" :key="j.order">{{j.device.slice(-6)}} · {{labels[j.state]}}</small>
       <el-button v-if="b.gate!=='done'" @click="post('/rollouts',{action:b.state==='paused'?'resume':'pause',id:b.id})">{{b.state==='paused'?'继续计划':'暂停计划'}}</el-button>
       <el-button :disabled="b.gate!=='ready'||b.state==='paused'" @click="nextBox(b)">升级下一台</el-button>
     </div>
    </section>
  </template>
  <template v-else>
    <template v-if="tab!=='sop'">
      <p>正式事件统计 · 不含验收记录 · 待复核 {{info.totals?.review||0}} 条</p>
      <div class="cards"><section v-for="s in ['pending','claimed','processing','resolved']" :key="s"><small>{{labels[s]}}</small><b>{{info.totals?.[s]||0}}</b></section></div>
    </template>
    <section><el-tabs v-if="!onlySop" v-model="tab" @tab-change="refresh">
      <el-tab-pane name="events" label="项目告警"/><el-tab-pane name="notifications" :label="info.unread?'站内消息与回调（'+info.unread+' 条未读）':'站内消息与回调'"/>
      <el-tab-pane v-if="!user.customer" name="sop" label="包装 SOP"/>
      <el-tab-pane v-if="info.review" name="samples" label="样本审核"/>
    </el-tabs>
    <SopCycles v-if="tab==='sop'" :key="pid" ref="sop" :base="base" :test="route.query.mode==='test'"
      @event="open" @deploy="go('edgeDeploy')"/>
    <template v-if="tab==='events'">
      <div class="row">
       <el-input v-model="search" placeholder="搜索相机、应用、标签或处理人" style="width:245px" clearable @change="filter"/>
       <el-select v-model="state" style="width:150px" clearable placeholder="全部状态" @change="filter"><el-option v-for="s in states" :key="s" :label="labels[s]" :value="s"/></el-select>
       <el-select v-model="mode" aria-label="事件范围" style="width:135px" @change="filter">
        <el-option value="production" label="正式事件"/><el-option value="test" label="验收事件"/>
       </el-select>
       <el-checkbox v-model="conflict" @change="filter">待复核</el-checkbox>
       <el-checkbox v-model="urgent" @change="filter">仅紧急</el-checkbox>
      </div>
      <div class="mobile-cases">
       <el-empty v-if="!info.rows?.length" description="暂无匹配告警，请确认盒端任务和事件同步状态。"/>
       <article v-for="r in info.rows" :key="r.id" class="batch">
        <div><strong>{{r.label||'现场事件'}}</strong> <el-tag v-if="r.severity==='urgent'" type="danger">紧急</el-tag> · {{caseStatus(r)}}<small>{{date(r.time)}} · {{r.device.slice(-6)}} · {{r.cameraName||labelId(r.camera)}}</small></div>
        <el-button type="primary" link @click="open(r.id)">处置</el-button>
       </article>
      </div>
      <el-table class="desktop-cases" :data="info.rows||[]" empty-text="当前没有匹配的告警。请确认盒端任务已启动且事件同步正常。">
       <el-table-column label="事件 / 时间" min-width="174"><template #default="{row:r}"><strong>{{r.label||'现场事件'}}</strong> <el-tag v-if="r.test" type="info">验收</el-tag> <el-tag v-if="r.severity==='urgent'" type="danger">紧急</el-tag><small>{{date(r.time)}}</small></template></el-table-column>
       <el-table-column label="盒子 / 相机" min-width="148"><template #default="{row:r}">{{r.device.slice(-6)}}<small>{{r.cameraName||labelId(r.camera)}}</small></template></el-table-column>
       <el-table-column label="任务 / 应用" min-width="160"><template #default="{row:r}">{{r.taskName||labelId(r.task)||'现场补报'}}<small>{{r.app}} {{r.version}}</small></template></el-table-column>
       <el-table-column label="负责人" min-width="112"><template #default="{row:r}">{{r.ownerName||r.owner||'未分配'}}</template></el-table-column>
       <el-table-column label="状态" min-width="102"><template #default="{row:r}"><el-tag :type="r.conflict||r.reviewRequired?'warning':r.state==='closed'?'info':'primary'">{{caseStatus(r)}}</el-tag></template></el-table-column>
       <el-table-column label="操作" width="90" fixed="right"><template #default="{row:r}"><el-button link type="primary" @click="open(r.id)">查看处置</el-button></template></el-table-column>
      </el-table>
      <el-pagination v-if="info.total>25" v-model:current-page="page" layout="prev,pager,next" :page-size="25" :total="info.total" @current-change="refresh"/>
    </template>
    <template v-if="tab==='notifications'">
      <div class="row"><h2>项目消息</h2><el-button :disabled="!extra.rows?.length" @click="post('/notifications',{action:'read',last:extra.rows[0]?.id})">全部标为已读</el-button></div>
      <p v-if="!extra.rows?.length">暂无新消息。验收事件不发送通知。</p>
      <div v-for="n in extra.rows" :key="n.id" class="batch"><el-badge is-dot :hidden="n.id<=extra.last"><span>{{date(n.stamp)}}　设备 {{n.device.slice(-6)}}　{{noticeLabels[n.reason]||labels[n.status]}}</span></el-badge><el-button type="primary" link @click="open(n.case)">查看事件</el-button></div>
      <template v-if="info.supervisor"><h2>通用 HTTP 回调</h2><p>只发送事件摘要。接收地址须先由平台登记，消息不携带图片或摄像头地址。</p>
       <div class="row"><el-switch v-model="hook.enabled" active-text="启用"/><el-input v-model="hook.url" placeholder="接收地址" style="width:275px"/><el-input v-model="hook.key" type="password" placeholder="签名密钥（至少 24 位）" style="width:220px"/>
       <el-button @click="post('/notifications',{...hook,action:'save'})">保存</el-button><el-button :disabled="!extra.config?.enabled" @click="post('/notifications',{action:'test'})">测试投递</el-button></div>
       <p v-for="x in extra.deliveries" :key="x.id">{{date(x.stamp)}} · {{labels[x.state]}} · {{x.attempt}} 次 {{x.reason}} <el-button v-if="x.state==='failed'" @click="post('/notifications',{action:'retry',delivery:x.id})">重试</el-button></p>
      </template>
    </template>
    <template v-if="tab==='samples'">
      <div class="row"><h2>独立待审区</h2><el-checkbox v-model="pendingCleanup" @change="samplesFilter">仅待清理</el-checkbox></div><p>{{extra.count||0}} / 2,000 张　·　{{((extra.size||0)/1e6).toFixed(2)}} / 1,000 MB　·　暂存 7 天。审核并写入数据集后才计入客户存储。</p>
      <div v-for="p in extra.policies" :key="p.id" class="batch"><span>设备 {{p.device.slice(-6)}}　{{p.cameras?.join('、')}}　{{p.revoked||!p.enabled?'已关闭':'授权至 '+date(p.until)}}</span>
       <el-button v-if="info.supervisor&&p.enabled&&!p.revoked" type="danger" link @click="revoke(p)">撤销回流</el-button></div>
      <el-table :data="extra.rows||[]" empty-text="暂无候选样本。需由现场管理员指定相机、用途、时段和数量。">
       <el-table-column label="来源 / 设备" min-width="150"><template #default="{row:r}">{{labels[r.purpose]}} · {{r.device.slice(-6)}}<small>{{date(r.time)}}</small></template></el-table-column>
       <el-table-column label="相机"><template #default="{row:r}">{{r.cameraName||labelId(r.camera)}}</template></el-table-column><el-table-column prop="label" label="标签"/>
       <el-table-column label="状态"><template #default="{row:r}">{{labels[r.state]}}</template></el-table-column>
       <el-table-column label="许可与去向" min-width="155"><template #default="{row:r}">
         <span v-if="r.revoked">已撤销 · {{r.cleanup==='pending'?'待清理':'已登记处理'}}</span>
         <small v-if="r.dataset">数据集 #{{r.dataset}} · {{r.added||0}} 字节</small><small>{{r.cleanupNote||r.cleanupReason}}</small>
       </template></el-table-column>
       <el-table-column label="操作" min-width="120"><template #default="{row:r}">
         <el-button v-if="r.state==='waiting'&&!r.revoked" type="primary" link @click="preview(r)">预览审核</el-button>
         <el-button v-else-if="r.cleanup==='pending'&&(extra.cleanupAllowed||r.state==='waiting')" type="danger" link @click="cleanup(r)">{{r.state==='waiting'?'清理待审副本':'登记清理结果'}}</el-button>
       </template></el-table-column>
      </el-table>
      <el-pagination v-if="extra.total>100" v-model:current-page="samplePage" layout="prev,pager,next" :page-size="100" :total="extra.total" @current-change="refresh"/>
    </template>
   </section>
  </template>
  <el-drawer v-model="shown" title="告警详情" size="min(510px, 100%)" destroy-on-close>
    <template v-if="active">
      <h2>{{active.label||'现场事件'}} · {{caseStatus(active)}} <el-tag v-if="active.test" type="info">验收</el-tag></h2>
      <p>{{active.cameraName||labelId(active.camera)}}　{{date(active.time)}}</p>
      <p>负责人 {{active.ownerName||active.owner||'未分配'}} · 第 {{active.revision}} 版 · 事件 #{{active.id}}</p>
      <el-alert v-if="active.severity==='urgent'" type="error" :closable="false"
         :title="active.reviewedBy?'紧急事件已由 '+active.reviewedBy+' 复核':'紧急事件须在提交结论后，由项目负责人或管理员复核再关闭'"/>
      <img v-if="detail.image" :src="'data:image/jpeg;base64,'+detail.image" alt="现场授权缩略图"/><p v-else>无可用图片。请在现场核对图片授权、连接状态与保留期限。</p>
      <el-alert v-if="active.conflict" title="两端处置不一致，需项目负责人复核" type="warning" :closable="false"/>
      <p>{{active.note}}　{{labels[active.verdict]}}</p><el-input type="textarea" v-model="note" placeholder="处置意见或复核原因" maxlength="300"/>
      <el-radio-group v-if="actions.includes('resolve')||actions.includes('review')" v-model="verdict"><el-radio value="valid">有效告警</el-radio><el-radio value="false_positive">误报</el-radio><el-radio value="unknown">无法判断</el-radio></el-radio-group>
      <div class="row"><el-button v-for="a in actions" :key="a" :disabled="busy" :type="['resolve','review'].includes(a)?'primary':''" @click="act(a)">{{labels[a]}}</el-button></div>
      <template v-if="detail.handoff">
        <el-divider/>
        <strong>转交项目成员</strong>
        <p v-if="!detail.people?.length">没有其他具备处置权限的项目成员。</p>
        <div v-else class="row">
          <el-select v-model="recipient" filterable clearable placeholder="选择接手人" style="width:220px">
            <el-option v-for="u in detail.people" :key="u.id" :value="u.id" :label="u.name+' · #'+u.id"/>
          </el-select>
          <el-button :disabled="busy||!recipient" @click="act('transfer')">确认转交</el-button>
        </div>
        <small>请在上方填写转交原因。接手人将收到站内消息。</small>
      </template>
      <h2>处置记录</h2><div v-for="h in detail.history" :key="h.id" class="batch">
        {{h.actor}} · {{labels[h.action]}} {{labels[h.verdict]}} {{h.state==='conflict'?'（冲突）':''}}
        <small v-if="h.action==='transfer'">{{h.previousOwner||'未分配'}} → {{h.recipientName}}（{{h.newOwner}}）</small>
        <small>{{date(h.time||h.stamp)}} · 基于第 {{h.base}} 版　{{h.note}}</small>
      </div>
    </template>
  </el-drawer>
  <el-dialog v-model="reviewing" title="审核脱敏样本" width="min(540px, 94vw)">
   <img v-if="sample.image" :src="'data:image/jpeg;base64,'+sample.image" alt="脱敏后的候选样本"/>
   <p>请核对隐私遮挡与目标是否可用。通过后进入草稿，仍需人工标注。</p>
   <el-select v-model="dataset" placeholder="请选择可写入的数据集草稿"><el-option v-for="d in extra.targets" :key="d.id" :label="d.name" :value="d.id"/></el-select>
   <el-input v-model="note" placeholder="审核意见" maxlength="100"/>
   <template #footer><el-button :disabled="busy" @click="review('reject')">驳回</el-button><el-button type="primary" :disabled="!dataset||busy" @click="review('accept')">通过并入库</el-button></template>
  </el-dialog>
 </main>
</template>
<script setup>
import {ref,computed,onMounted,watch} from 'vue'
import {useRoute,useRouter} from 'vue-router'
import {ElMessage,ElMessageBox} from 'element-plus'
import request from '../../api/request'
import {useUserStore} from '../../store/user'
import {preferredProject,rememberProject} from './projects/history'
import SopCycles from './SopCycles.vue'
const route=useRoute(),router=useRouter(),user=useUserStore()
const onlySop=computed(()=>route.name==='enterpriseSop')
const health=computed(()=>route.name==='v5Health')
const sop=ref()
const projects=ref([]),pid=ref(),busy=ref(false),info=ref({}),extra=ref({}),tab=ref('events'),hook=ref({})
const search=ref(''),state=ref(''),conflict=ref(false),page=ref(1),note=ref(''),verdict=ref('valid')
const shown=ref(false),detail=ref({}),active=computed(()=>detail.value.case),reviewing=ref(false),sample=ref({}),dataset=ref()
const chosen=ref([]),version=ref('')
const mode=ref('production'),urgent=ref(false),recipient=ref()
const states=['pending','claimed','processing','resolved','closed']
const noticeLabels={conflict:'两端处置冲突，请复核',urgent:'已标记紧急，请跟进',review:'紧急事件已解决，请复核',transfer:'有事件转交给你'}
const caseStatus=r=>r.conflict?'冲突待复核':r.reviewRequired?'紧急待复核':labels[r.state]
const labels={escalate:'标为紧急',transfer:'转交',pending:'待认领',claimed:'已认领',processing:'处理中',resolved:'已解决',closed:'已关闭',claim:'认领',start:'开始处理',resolve:'解决',review:'确认复核',reopen:'重新打开',note:'添加备注',close:'关闭事件',valid:'有效',false_positive:'误报',unknown:'无法判断',missed:'漏报',low_confidence:'低置信度',accepted:'已入库',waiting:'待审核',rejected:'已驳回',expired:'已过期',done:'已完成',queued:'排队中',sending:'发送中',failed:'失败',cancelled:'已取消',ready:'可继续',blocked:'等待核验',unhealthy:'健康异常'}
const actions=computed(()=>{
 const c=active.value
 if(!c)return []
 if(c.conflict||c.reviewRequired)return info.value.supervisor?['note','review']:['note']
 if(c.owner&&c.owner!==detail.value.actor&&!info.value.supervisor)return ['note']
 if(c.state==='closed')return info.value.supervisor?['note','reopen']:['note']
 if(c.state==='resolved')return ['close','note']
 return [...(c.state==='pending'?['claim']:[]),...(c.state==='processing'?[]:['start']),'resolve','note',...(detail.value.handoff&&c.severity!=='urgent'?['escalate']:[])]
})
const deviceStats=computed(()=>{
 const rows=info.value.boxes||[]
 return [rows.length,rows.filter(x=>x.online).length,rows.filter(x=>x.issues.length).length,rows.reduce((n,x)=>n+(x.health.pending||0),0)]
})
const pendingCleanup=ref(false),samplePage=ref(1)
function samplesFilter(){samplePage.value=1;refresh()}
const labelId=x=>/^[a-f0-9]{24,}$/i.test(x||'')?'编号 · '+x.slice(-6):x
const num=n=>n??'—',date=s=>s?new Date(s*1000).toLocaleString('zh-CN',{hour12:false}):'暂无记录'
const base=computed(()=>'/ai/projects/'+pid.value+'/operations')
const currentProject=computed(()=>projects.value.find(p=>p.id===pid.value))
const canBind=computed(()=>currentProject.value?.manage&&user.hasPerm('ai:edge:manage'))
const go=name=>router.push({name,query:{project:pid.value,customer:currentProject.value?.org}})
let revision=0
async function refresh(){
 if(!pid.value)return
 if(tab.value==='sop'||health.value)sop.value?.reload()
 if(onlySop.value)return
 const serial=++revision
 busy.value=true
 try{
  const {data}=await request.get(base.value+(health.value?'/devices':'/events'),{params:{search:search.value,state:state.value,conflicts:conflict.value?1:undefined,mode:mode.value,urgent:urgent.value?1:undefined,page:page.value}})
  if(serial!==revision)return
  info.value=data
  if(!health.value&&['samples','notifications'].includes(tab.value)){
   const result=await request.get(base.value+'/'+tab.value,{params:tab.value==='samples'?{page:samplePage.value,cleanup:pendingCleanup.value?'pending':undefined}:{}})
   if(serial!==revision)return
   extra.value=result.data
   hook.value={enabled:false,...extra.value.config,key:''}
  }
 }finally{if(serial===revision)busy.value=false}
}
function filter(){page.value=1;refresh()}
function select(id){
 rememberProject(user,id)
 router.replace({name:route.name,query:{project:id,...(tab.value==='sop'?{tab:'sop'}:{})}})
}
async function reset(){
 ++revision
 busy.value=false
 shown.value=false;reviewing.value=false;pendingCleanup.value=false;samplePage.value=1;detail.value={};sample.value={};chosen.value=[];version.value=''
 info.value={};extra.value={};hook.value={};state.value='';search.value='';conflict.value=false;mode.value='production';urgent.value=false;tab.value='events'
 if(onlySop.value||(!user.customer&&!health.value&&route.query.tab==='sop'))tab.value='sop'
 const list=projects.value
 pid.value=route.query.project?list.find(p=>p.id===Number(route.query.project))?.id:(preferredProject(user,list)||list[0])?.id
 filter()
}
onMounted(async()=>{
 const {data}=await request.get('/ai/projects/accounts')
 projects.value=data.customers.flatMap(c=>c.projects.map(p=>({...p,org:c.id,title:c.name+' / '+p.name})))
 reset()
})
watch(()=>route.fullPath,reset)
async function post(url,data){
 const root=base.value
 busy.value=true
 try{
  const r=await request.post(root+url,data)
  if(root!==base.value)return
  if(r.data?.result==='conflict')ElMessage.warning('已保留不同意见，请项目负责人复核')
  else ElMessage.success('操作成功')
  await refresh()
  return r.data
 }finally{busy.value=false}
}
async function open(id){
 const root=base.value
 const {data}=await request.get(root+'/events/'+id)
 if(root!==base.value)return
 detail.value=data;note.value='';recipient.value=undefined;verdict.value='';shown.value=true
}
const random=()=>Array.from(crypto.getRandomValues(new Uint8Array(16)),v=>v.toString(16).padStart(2,'0')).join('')
async function act(action){
 const c=active.value
 if(busy.value)return
 if(['review','reopen','note','escalate','transfer'].includes(action)&&!note.value.trim())return ElMessage.warning('请填写处置意见或操作原因')
 if(['resolve','review'].includes(action)&&!verdict.value)return ElMessage.warning('请选择处置结论')
 if(await post('/events/'+c.id+'/actions',{id:random(),base:c.revision,action,recipient:action==='transfer'?recipient.value:undefined,note:note.value,verdict:['resolve','review'].includes(action)?verdict.value:''}))await open(c.id)
}
async function preview(item){
 const root=base.value
 const {data}=await request.get(root+'/samples/'+item.id)
 if(root!==base.value)return
 sample.value={...data,id:item.id};dataset.value=null;note.value='';reviewing.value=true
}
async function review(action){
 await post('/samples/'+sample.value.id+'/review',{action,dataset:dataset.value,digest:sample.value.digest,comment:note.value})
 reviewing.value=false;sample.value={}
}
async function revoke(p){
 await ElMessageBox.confirm('立即拒收该许可下的新样本，已入库内容保留审核记录。','撤销回流')
 await post('/policy/'+p.id+'/revoke',{epoch:p.epoch})
}
async function cleanup(r){
 const root=base.value
 if(r.state==='waiting'){
  await ElMessageBox.confirm('此许可已撤销。清理待审副本不会删除其他已入库内容。','确认清理')
  if(root===base.value)await post('/samples/'+r.id+'/review',{digest:r.digest,action:'reject',comment:'许可撤销，清理副本'})
  return
 }
 const {value:reference}=await ElMessageBox.prompt('请先核对数据集 #'+(r.dataset||'—')+' 中的文件和已派生版本，再登记处理凭证。','凭证编号')
 const {value:note}=await ElMessageBox.prompt('登记仅保留清理记录。请明确已清理的内容、范围和仍需保留的版本。','实际处理结果')
 if(root===base.value)await post('/samples/'+r.id+'/cleanup',{reference,note})
}
async function nextBox(b){
 await ElMessageBox.confirm('确认升级尾号 '+b.targets[b.jobs.length].slice(-6)+' 的设备至 '+b.version+'？测试平台将短时重启。','确认本批维护')
 await post('/rollouts',{action:'next',id:b.id,offset:b.jobs.length})
}
const downloading=ref(false)
async function download(){
 if(downloading.value||!info.value.package)return
 downloading.value=true
 const root=base.value
 try{
   const file=await request.get(root+'/installer',{responseType:'blob',timeout:90000})
   const header=new Uint8Array(await file.slice(0,2).arrayBuffer())
   if(root!==base.value||!health.value)return
   if(header[0]!==0x1f||header[1]!==0x8b)return ElMessage.error('未收到有效的安装压缩包，请刷新后重试。')
   const a=document.createElement('a');a.href=URL.createObjectURL(file);a.download='install-bm1684x.tgz';a.click()
   setTimeout(()=>URL.revokeObjectURL(a.href),30000)
 }finally{downloading.value=false}
}
</script>
<style scoped>
.ops{max-width:1510px;margin:auto;padding:20px;color:var(--el-text-color-primary)}
header,.steps,.row,.batch{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
header,.steps,.batch{justify-content:space-between}
h1{font-size:23px;margin:0 0 6px}h2{font-size:17px;margin:17px 0 11px}
p,small{color:var(--el-text-color-secondary);font-size:13px;line-height:1.65;margin:5px 0}
section{min-width:0;background:var(--el-bg-color);border:1px solid var(--el-border-color-lighter);padding:18px;border-radius:12px;margin-top:16px}
.steps{background:var(--el-color-primary-light-9)}
.cards{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px}
small{display:block}.cards b{font-size:26px}.cards section:first-child b{color:var(--el-color-primary)}
.row{margin:10px 0}.row :deep(.el-button){margin:0}
.batch{padding:12px 0;border-bottom:1px solid var(--el-border-color-lighter);overflow-wrap:anywhere}
img{display:block;max-width:100%;max-height:350px;margin:auto}
.mobile-cases{display:none}
@media(max-width:740px){.desktop-cases{display:none}.mobile-cases{display:block}.ops{padding:8px}.cards{grid-template-columns:1fr 1fr;gap:6px}section{padding:10px}.row{max-width:100%}.row>*{max-width:100%}}
</style>
