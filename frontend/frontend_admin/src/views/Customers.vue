<script setup>
import {computed,onMounted,ref} from 'vue'
import {useRouter} from 'vue-router'
import {ElMessage,ElMessageBox} from 'element-plus'
import request from '../api/request'
import {useUserStore} from '../store/user'
import {customerLinks} from '../layout/customerLinks'
const user=useUserStore(), router=useRouter()
const platform=computed(()=>user.isAdmin&&!user.contextOrgId)
const catalog=ref({}),detail=ref(null),sales=ref(null),busy=ref(false),error=ref('')
const org=ref(user.contextOrgId),work=ref(null),dialog=ref(''),form=ref({}),preview=ref(null),secret=ref(null),legacy=ref(null)
const password=ref(''),repeat=ref(''),q=ref('')
const labels=computed(()=>detail.value?.labels||catalog.value.labels||{})
const metrics={Hours:'训练小时',GB:'存储 GB',Devices:'设备台数',Streams:'应用路数',Models:'模型个数'}
const states={filed:'已建档',draft:'待收款',paid:'待确认发码',issuing:'结果待确认',issued:'已发码待激活',activated:'已激活',voided:'已作废',approved:'待发码',rejected:'已退回',disputed:'待核对'}
const rows=computed(()=>(catalog.value.rows||[]).filter(r=>(r.company+r.username+r.number).includes(q.value.trim())))
const base=()=>'/customers/'+org.value
const names=f=>f.map(k=>labels.value[k]).join('、')||'未开放业务功能'
const scope=p=>p.all?'本企业全部项目':(detail.value.projects.filter(x=>p.projects.includes(x.id)).map(x=>x.name).join('、')||'无可访问项目')
const choices=computed(()=>customerLinks(user.customer||{features:[]}).slice(1))
const get=async path=>(await request.get(path)).data
async function run(fn){
  if(busy.value)return
  busy.value=true;error.value=''
  try{await fn()}catch(e){if(!['cancel','close'].includes(e))error.value=e.response?.data?.message||e.message||'操作失败，请刷新核对'}
  finally{busy.value=false}
}
async function load(){
  if(user.customer?.reset)return
  if(platform.value)catalog.value=await get('/customers')
  if(user.customer){
    work.value=(await request.post('/ai/projects/accounts/'+org.value+'/workspace')).data
    if(!user.customer.manager && work.value.active && choices.value.length===1) return router.replace(choices.value[0].path)
  }
  if(org.value && (user.isAdmin||user.customer?.manager))await open(org.value)
}
async function open(id){
  org.value=id
  sales.value=null
  detail.value=await get(base())
  if(platform.value){
    sales.value=await get('/v5/contracts/'+id)
    const item=catalog.value.rows.find(c=>c.org===id)
    if(item&&sales.value.rows.length)item.status=sales.value.rows[0].status
  }
}
function create(){
  form.value={features:['events','sop','devices','deliver'],delivery:'在线交付',Months:12,
    Limits:{Hours:0,GB:0,Devices:0,Streams:0,Models:0},purpose:'开通',order:true}
  dialog.value='新增客户'
}
function template(id){
  const t=catalog.value.templates.find(t=>t.id===id)
  if(t)Object.assign(form.value,{Months:t.Months,Limits:{...t.Limits}})
}
function member(m){
  form.value=m?{id:m.id,version:m.version,name:m.name,username:m.username,features:[...m.features],projects:[...m.projects],all:m.all,enabled:m.enabled}:
    {features:[],projects:[],all:true,enabled:true}
  dialog.value=m?'修改权限':'添加成员'
}
async function save(){
  const f=form.value
  if(dialog.value==='新增客户'){
    if(f.order&&(!f.start||!f.end||!f.number))return ElMessage.warning('请填写合同日期及编号，或选择仅建档')
    const data=(await request.post('/customers',{...f,owner:f.name,service:f.delivery})).data
    secret.value=data;org.value=data.org
  }else if(dialog.value==='新建项目'){
    await request.post(base()+'/projects',f)
  }else{
    const data=(await request.post(base()+'/members',f)).data
    if(data.password)secret.value=data
  }
  dialog.value='';form.value={};ElMessage.success('已保存')
  await user.loadInfo()
  await load()
}
async function issue(row){
  await ElMessageBox.confirm(detail.value.company.company+' · '+row.number+' · '+row.purpose+' '+row.Months+' 个月，凭证 '+row.proof+'。'+
    Object.entries(metrics).map(([k,v])=>v+' '+(row.Limits[k]===-1?'不限':row.Limits[k])).join('，')+'。确认收款并按原单办理？','确认发码',{confirmButtonText:'确认发码'})
  try{
    secret.value=(await request.post(base()+'/issue',{number:row.number,version:row.version,confirm:true})).data
  }finally{await open(org.value)}
}
async function changePassword(){
  if(password.value!==repeat.value)return ElMessage.warning('两次输入不一致')
  await request.post('/customers/password',{password:password.value})
  user.logout();ElMessage.success('密码已设置，请使用新密码登录');await router.replace('/login')
}
async function status(){
  const c=detail.value.company, enabled=c.enabled===false
  const {value}=await ElMessageBox.prompt('请输入企业全名 '+c.company+'。不改变已下发应用或套餐记录。',enabled?'恢复企业登录':'停用企业全部账号')
  await request.post(base()+'/status',{enabled,confirm:value,version:c.version})
  await load()
}
async function manage(){
  await user.switchContext(org.value)
  await router.replace('/enterprise')
}
onMounted(()=>run(load))
</script>

<template>
<main class="customers" v-loading="busy">
  <el-alert v-if="error" :title="error" type="error" @close="error=''"/>
  <section v-if="user.customer?.reset" class="reset">
    <h1>首次登录，请设置新密码</h1><p>{{user.userInfo?.username}} · 修改后初始密码失效</p>
    <el-form label-position="top" @submit.prevent="run(changePassword)">
      <el-form-item label="新密码 · 10 至 100 位"><el-input type="password" autocomplete="new-password" v-model="password" show-password/></el-form-item>
      <el-form-item label="再次输入"><el-input type="password" autocomplete="new-password" v-model="repeat" show-password/></el-form-item>
      <el-button type="primary" native-type="submit">设置密码并重新登录</el-button>
    </el-form>
  </section>
  <template v-else-if="platform&&!detail">
    <header><div><h1>客户管理</h1><p>建档、办理套餐、交付授权码和核对用量</p></div>
      <el-button @click="router.push('/ai/contracts')">合同与对账</el-button>
      <el-button @click="run(async()=>legacy=(await get('/customers/migration')).rows)">旧账号清单</el-button>
      <el-button type="primary" @click="create">新增客户</el-button></header>
    <section>
      <el-input v-model="q" placeholder="搜索客户、账号或合同编号" clearable style="max-width:380px"/>
      <el-table :data="rows" empty-text="暂无新版客户。已有客户可在合同与对账中查看。">
        <el-table-column label="企业名称" prop="company" min-width="170"/>
        <el-table-column label="管理员账号" prop="username" min-width="138"/>
        <el-table-column label="最近合同" prop="number" min-width="128"/>
        <el-table-column label="办理进度" min-width="150"><template #default="{row}">{{row.enabled===false?'已停用':states[row.status]||row.status}}</template></el-table-column>
        <el-table-column fixed="right" label="操作"><template #default="{row}"><el-button link type="primary" @click="run(()=>open(row.org))">客户详情</el-button></template></el-table-column>
      </el-table>
    </section>
  </template>
  <template v-else>
    <header>
      <div><el-button v-if="platform" link @click="org=null;detail=null;sales=null">← 全部客户</el-button>
        <h1>{{detail?.company.company||user.contexts.find(c=>c.orgId===org)?.orgName}}</h1>
        <p v-if="detail">管理员 {{detail.company.username}}　·　{{detail.company.delivery}}　·　{{names(detail.company.features)}}</p>
      </div>
      <el-button v-if="platform&&detail" @click="run(status)">{{detail.company.enabled===false?'恢复登录':'停用客户'}}</el-button>
      <el-button v-if="platform" @click="run(manage)">进入企业管理</el-button>
      <el-button v-if="platform" @click="router.push({path:'/ai/contracts',query:{customer:org}})">合同、续费与对账</el-button>
    </header>
    <section v-if="work">
      <h2>{{work.active?'开始工作':work.until?'套餐已到期':'请先激活套餐'}}</h2>
      <p v-if="!work.active">{{user.customer.manager?'请使用平台交付的授权码核对额度与有效期。':'请联系企业管理员办理套餐。'}}</p>
      <el-button v-if="!work.active && user.customer.manager" type="primary" @click="router.push('/ai/edge-licenses')">激活套餐</el-button>
      <p v-if="work.active&&!work.projects.length">暂无可访问项目，请联系企业管理员。</p>
      <div v-else-if="work.active" class="actions">
        <el-button v-for="x in choices" :key="x.path" @click="router.push({path:x.path,query:x.query})">{{x.path.endsWith('edge-deploy')?'使用现成应用':x.path.endsWith('builds')?'自己训练模型':x.name}}</el-button>
      </div>
    </section>
    <section v-if="sales">
      <h2>套餐交付</h2>
      <p>套餐到期日　{{sales.account.Until?new Date(sales.account.Until*1000).toLocaleDateString():'尚未激活'}}　·　训练模型数仅统计</p>
      <p v-if="!sales.rows.length">已建档。通过「合同、续费与对账」补充合同和收款信息。</p>
      <article v-for="r in sales.rows" :key="r.number">
        <div><b>{{r.number}}　{{states[r.status]||r.status}}</b>　{{r.purpose}} · {{r.Months}} 个月　{{r.suffix?'尾号 '+r.suffix:''}}
        <p>合同期 {{r.start}} 至 {{r.end}}　·　收款凭证 {{r.proof||'未登记'}}</p></div>
        <el-button v-if="['paid','approved','issuing'].includes(r.status)" type="primary" @click="run(()=>issue(r))">{{r.status==='issuing'?'核对原单':'确认发码'}}</el-button>
      </article>
    </section>
    <template v-if="detail">
      <section>
        <header><h2>企业成员</h2><el-button type="primary" @click="member()">添加成员</el-button></header>
        <article v-for="m in detail.members" :key="m.id">
          <div><b>{{m.name}} · {{m.username}}</b>　{{m.manager?'企业管理员':'普通成员'}}　<el-tag :type="m.active?'success':'info'">{{!m.active?'已停用':m.reset?'待首登':'正常'}}</el-tag>
            <p>{{scope(m)}}　·　{{names(m.features)}}</p></div>
          <el-button @click="preview=m">预览成员</el-button>
          <el-button v-if="!m.manager" link type="primary" @click="member(m)">修改权限</el-button>
        </article>
      </section>
      <section><header><h2>企业项目</h2><el-button @click="form={};dialog='新建项目'">新建项目</el-button></header>
        <el-tag v-for="p in detail.projects" :key="p.id">{{p.name}}</el-tag>
      </section>
    </template>
  </template>
  <el-dialog :model-value="!!dialog" @close="dialog=''" :title="dialog" width="min(680px,95vw)" :close-on-click-modal="false" destroy-on-close>
    <el-form label-position="top" @submit.prevent>
      <template v-if="dialog==='新增客户'">
        <el-form-item label="企业名称"><el-input v-model.trim="form.company" maxlength="64"/></el-form-item>
        <el-radio-group v-model="form.delivery"><el-radio value="在线交付">在线交付</el-radio><el-radio value="离线交付">离线交付</el-radio></el-radio-group>
      </template>
      <div v-if="!form.id" class="pair">
        <el-form-item :label="dialog==='新建项目'?'项目名称':dialog==='新增客户'?'管理员姓名':'姓名'"><el-input v-model.trim="form.name"/></el-form-item>
        <el-form-item v-if="dialog!=='新建项目'" label="登录名"><el-input v-model.trim="form.username" placeholder="字母开头，至少 3 位"/></el-form-item>
      </div>
      <template v-if="dialog==='新增客户'">
        <el-switch v-model="form.order" active-text="登记合同和收款" inactive-text="仅建档"/>
        <template v-if="form.order">
          <div class="pair"><el-form-item label="合同编号"><el-input v-model.trim="form.number"/></el-form-item>
          <el-form-item label="线下收款凭据编号"><el-input v-model.trim="form.proof" placeholder="留空可保存合同草稿"/></el-form-item></div>
          <div class="pair"><el-form-item label="合同开始"><el-date-picker v-model="form.start" value-format="YYYY-MM-DD"/></el-form-item>
          <el-form-item label="合同结束"><el-date-picker v-model="form.end" value-format="YYYY-MM-DD"/></el-form-item></div>
          <el-select v-model="form.templateId" clearable placeholder="自定义套餐" @change="template"><el-option v-for="t in catalog.templates" :key="t.id" :label="t.name" :value="t.id"/></el-select>
          <p>授权期限（个月）<el-input-number v-model="form.Months" :min="1" :max="120" :disabled="!!form.templateId"/></p>
          <p>各项可填 -1 表示不限，0 表示不增加。训练模型数仅统计。</p>
          <div class="pair"><label v-for="(title,k) in metrics" :key="k">{{title}} <el-input-number v-model="form.Limits[k]" :min="-1" :precision="0" :disabled="!!form.templateId"/></label></div>
        </template>
      </template>
      <template v-if="form.features">
        <h3>可用功能</h3>
        <template v-if="detail">
          <el-button v-for="(items,k) in detail.presets" :key="k" size="small" @click="form.features=items.filter(i=>detail.company.features.includes(i))">{{k}}</el-button>
        </template>
        <el-checkbox-group v-model="form.features"><el-checkbox v-for="(n,k) in labels" :key="k" :value="k" :disabled="!!detail&&!detail.company.features.includes(k)">{{n}}</el-checkbox></el-checkbox-group>
        <template v-if="detail">
          <el-radio-group v-model="form.all"><el-radio :value="true">全部项目（含以后新建）</el-radio><el-radio :value="false">仅选定项目</el-radio></el-radio-group>
          <el-checkbox-group v-if="!form.all" v-model="form.projects"><el-checkbox v-for="p in detail.projects" :key="p.id" :value="p.id">{{p.name}}</el-checkbox></el-checkbox-group>
          <p v-if="form.id"><el-switch v-model="form.enabled" active-text="启用" inactive-text="停用"/></p>
          <el-alert :closable="false" :title="form.enabled?scope(form)+' · '+names(form.features):'停用后将无法登录，已运行的任务继续执行'"/>
        </template>
      </template>
    </el-form>
    <template #footer><el-button @click="dialog=''">取消</el-button><el-button type="primary" :loading="busy" @click="run(save)">{{dialog==='新增客户'?'保存客户，下一步核对':'保存'}}</el-button></template>
  </el-dialog>
  <el-dialog :model-value="!!preview" title="只读预览" @close="preview=null" width="min(520px,94vw)">
    <template v-if="preview"><b>{{preview.name}} · {{scope(preview)}}</b><p>{{preview.active?'允许的功能：'+names(preview.features):'已停用，不能登录'}}</p>
      <p v-if="preview.active">登录后菜单　{{customerLinks(preview).map(x=>x.name).join(' / ')}}</p>
      <p v-if="!preview.features.includes('events')">尚未开通安防告警，请联系企业管理员。</p>
      <p v-if="!preview.features.includes('images')">不可查看告警图片。查看图片还需现场许可。</p>
    </template>
    <template #footer><el-button @click="preview=null">退出预览</el-button></template>
  </el-dialog>
  <el-dialog :model-value="!!secret" @close="secret=null" :close-on-click-modal="false" title="请单独保存交付信息" width="min(460px,94vw)">
    <p>仅本次显示，请通过安全方式交付。</p>
    <p v-if="secret?.code">授权码　<code>{{secret.code}}</code></p>
    <template v-else><p>账号　{{secret?.username}}</p><p>初始密码　<code>{{secret?.password}}</code></p><p>首次登录必须修改密码。</p></template>
  </el-dialog>
  <el-dialog :model-value="!!legacy" title="旧账号清单 · 只读" @close="legacy=null" width="min(640px,94vw)">
    <article v-for="r in legacy" :key="r.username"><b>{{r.username}} · {{r.enabled?'有效':'已停用'}}</b><p>{{r.projects.map(p=>p.name).join('、')||'无项目'}} · {{r.change}}</p></article>
  </el-dialog>
</main>
</template>
<style scoped>
.customers{padding:clamp(12px,2vw,30px);max-width:1250px;margin:auto}
header,article,.actions{display:flex;gap:12px;align-items:center;flex-wrap:wrap}
header>:first-child,article>div{flex:1;min-width:185px}
h1,h2{margin:0;font-size:22px}h2{font-size:17px}
section{margin:18px 0;padding:22px;background:var(--el-bg-color);border:1px solid var(--el-border-color-lighter);border-radius:12px}
section.reset{max-width:460px;margin:6vh auto}
article{padding:16px 0;border-bottom:1px solid var(--el-border-color-lighter)}
p{color:var(--el-text-color-secondary);font-size:14px;line-height:1.6;overflow-wrap:anywhere}
.pair{display:grid;grid-template-columns:repeat(auto-fit,minmax(205px,1fr));gap:8px 18px;margin-top:14px}
.el-button+.el-button{margin-left:0}.el-tag{margin:6px}code{overflow-wrap:anywhere;color:var(--el-color-primary)}
</style>
