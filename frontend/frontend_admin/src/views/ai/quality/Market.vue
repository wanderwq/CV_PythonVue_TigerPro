<template>
  <section v-loading="loading">
    <div v-if="section==='live'" class="shelf-entry">
      <div>
        <strong>使用项目已有应用</strong>
        <div class="q-hint" v-if="shelf">到下发页选择收到的应用、标准应用或已发布版本，再选择盒子并核对额度。</div>
        <div class="q-hint" v-else>{{ project.manage?'当前身份缺少盒子查看或应用下发权限，请联系管理员。':'请联系项目负责人选择应用并下发到盒子。' }}</div>
      </div>
      <router-link v-if="shelf" :to="shelf">选择已有应用</router-link>
    </div>
    <div class="q-row">
      <el-radio-group v-model="section">
        <el-radio-button value="live">已上架 {{ live.length }}</el-radio-button>
        <el-radio-button value="draft" v-if="roles.platform||project.manage">候选与审核 {{ drafts.length }}</el-radio-button>
        <el-radio-button value="retired">维护告知</el-radio-button>
      </el-radio-group>
      <el-select v-model="scene" clearable placeholder="全部场景" aria-label="场景">
        <el-option v-for="s in scenes" :key="s" :value="s"/>
      </el-select>
      <el-input v-model="search" clearable style="width:min(100%,240px)" placeholder="按名称或适用条件搜索" aria-label="搜索应用"/>
    </div>
    <p class="q-hint" v-if="section==='live'">仅展示本项目有权使用且通过实机评测审核的版本。取得应用免费，分配到盒子时再核对路数和新增模型。</p>
    <p class="q-hint" v-else-if="section==='draft'">先核对适用场景和依赖，再由项目负责人提交实测报告，平台独立审核。模型库里的权重不会直接上架。</p>
    <p class="q-hint" v-else>下架只停止新安装。请根据维护说明安排现有盒子的升级或回退。</p>
    <el-empty v-if="!loading&&!visible.length" :image-size="76"
              :description="failed?'商城清单读取失败':scene||search?'没有匹配的版本':section==='live'?'当前项目暂无审核上架的应用':'暂无此类应用'">
      <el-button v-if="failed" @click="load">重新加载</el-button>
      <el-button v-else-if="scene||search" @click="scene='';search=''">清空筛选</el-button>
    </el-empty>
    <div class="q-grid">
      <article v-for="item in visible" :key="item.key" class="q-panel offer">
        <div class="q-row"><el-tag :type="item.error?'danger':isLive(item)?'success':'info'">{{ states[item.entry.state] }}</el-tag>
          <small>{{ item.source }} · {{ item.entry.scene||'待确定场景' }}</small></div>
        <h3>{{ item.app.Name }} · V{{ item.app.Version }}</h3>
        <div>{{ item.entry.use||item.app.Chip+' · '+item.app.Models.length+' 个依赖模型' }}</div>
        <p v-if="item.entry.packing" class="q-hint">包装齐套 · 盒端 ≥ {{item.entry.packing.minimum}} · 最低 {{item.entry.packing.rate}} 帧/秒<br>{{item.entry.packing.parts.join('、')}} · 先标定试跑</p>
        <p v-if="item.entry.limits" class="q-hint">不适用情形　{{ item.entry.limits }}</p>
        <p v-if="item.error||item.entry.notice" class="q-warn">{{ item.error||item.entry.notice }}</p>
        <div class="q-row actions">
          <el-button @click="open(item)">查看条件与证据</el-button>
          <el-button v-if="item.entry.state==='listed'&&project.manage" type="primary" :disabled="!!item.error" @click="transition(item,'acquire')">取得应用</el-button>
          <el-button v-if="item.entry.state==='acquired'&&shelf" type="primary" :disabled="!target(item)" @click="deliver(item)">预检下发</el-button>
          <el-button v-if="roles.evaluation&&section==='draft'" @click="$emit('navigate','evaluation',item.key)">业务评测</el-button>
        </div>
      </article>
    </div>
    <el-drawer v-model="drawer" :title="selected?.app.Name+' · V'+selected?.app.Version" size="min(620px,95vw)" destroy-on-close>
      <template v-if="selected">
        <p>{{ selected.source }} · {{ states[entry.state] }} · {{ selected.app.Chip }}</p>
        <template v-if="entry.scene">
          <h3>{{ entry.scene }} · {{ entry.use }}</h3>
          <p>通过案例　{{ entry.success }}</p><p>失败案例　{{ entry.failure }}</p>
          <p>适用限制　{{ entry.limits }}</p><p>回退方案　{{ entry.fallback }}</p>
          <p v-if="entry.rights">授权依据　{{ entry.rights }}</p>
          <p v-if="entry.review">审核意见　{{ entry.review }}</p>
          <p v-if="entry.notice" class="q-warn">{{ entry.notice }}</p>
          <Metrics v-if="entry.metrics" :data="entry.metrics"/>
          <p class="q-hint">匹配窗口 {{ entry.window }} 秒。指标仅适用于已评测样本和环境。</p>
        </template>
        <ApplicationExample v-if="selected" :key="selected.key" :pid="project.id" :app="selected.app"/>
        <p class="q-hint">此处展示经审核的固定样例。未运行现场推理，不发图、不发通知、不占路数。</p>
        <template v-if="selected.execution">
          <p>执行节点　{{ selected.execution.nodes.map(n=>n.type).join(' → ') }}</p>
          <p>依赖模型　{{ selected.execution.models.join('、') }}</p>
          <el-alert v-if="selected.execution.external" type="warning" title="需现场明确允许向指定节点发送图片，未授权时不可视为外部复核通过。" :closable="false"/>
          <details><summary>查看执行清单和可调参数</summary><pre>{{ selected.execution }}</pre></details>
        </template>
        <p v-else class="q-warn">{{ selected.error }}</p>
        <template v-if="entry.state==='pending'&&roles.platform">
          <h3>独立核查</h3>
          <el-button v-if="roles.evaluation" @click="$emit('navigate','evaluation',selected.key)">复核原始评测 #{{ entry.report }}</el-button>
          <el-input v-model="review" maxlength="180" placeholder="审核意见或退回原因"/>
          <div class="q-row">
            <el-button :disabled="loading||!review.trim()" type="primary" @click="transition(selected,'approve',{review})">审核上架</el-button>
            <el-button :disabled="loading||!review.trim()" @click="transition(selected,'reject',{review})">退回</el-button>
          </div>
        </template>
        <template v-if="project.manage&&!roles.platform&&roles.evaluation&&['candidate','retired','rejected'].includes(entry.state)">
          <h3>申请在本项目上架</h3>
          <el-alert v-if="!reports.length" type="info" title="需先归档达标的现场评测，并绑定本版本的成功部署回执。" :closable="false"/>
          <el-button v-if="!reports.length" @click="$emit('navigate','evaluation',selected.key)">开展业务评测</el-button>
          <el-form v-else label-position="top">
            <el-form-item label="实测报告"><el-select v-model="form.report">
              <el-option v-for="r in reports" :key="r.id" :value="r.id" :label="'#'+r.id+' · '+new Date(r.created).toLocaleString()"/>
            </el-select></el-form-item>
            <el-form-item label="场景"><el-select v-model="form.scene"><el-option v-for="s in scenes" :key="s" :value="s"/></el-select></el-form-item>
            <el-form-item v-for="(label,k) in fields" :label="label" :key="k"><el-input v-model="form[k]" maxlength="180"/></el-form-item>
            <el-checkbox v-model="form.verified">已核对许可、真值、环境和模型依赖</el-checkbox>
            <el-button :disabled="loading||!form.verified||!form.report" type="primary" @click="transition(selected,'submit',form)">提交平台审核</el-button>
          </el-form>
        </template>
        <template v-if="roles.platform&&isLive(selected)">
          <h3>停止新装</h3>
          <el-input v-model="notice" placeholder="向存量用户说明原因和维护安排" maxlength="160"/>
          <el-button :disabled="loading||!notice.trim()" type="danger" plain @click="transition(selected,'retire',{notice})">确认下架</el-button>
        </template>
      </template>
    </el-drawer>
  </section>
</template>
<script setup>
import {ref,computed,onMounted} from 'vue'
import {useRouter} from 'vue-router'
import {ElMessage,ElMessageBox} from 'element-plus'
import ApplicationExample from '../edge/ApplicationExample.vue'
import request from '../../../api/request'
import {useUserStore} from '../../../store/user'
import {marketDelivery} from './marketDelivery'
import Metrics from './Metrics.vue'

const props=defineProps({base:String,project:Object,roles:Object})
defineEmits(['navigate'])
const router=useRouter()
const user=useUserStore()
const target=item=>marketDelivery(user,props.project,props.roles,item)
const shelf=computed(()=>target())
const loading=ref(false),failed=ref(false),items=ref([]),reports=ref([]),selected=ref(),drawer=ref(false)
const section=ref('live'),scene=ref(''),search=ref(''),form=ref({}),review=ref(''),notice=ref('')
const entry=computed(()=>selected.value?.entry)
const fields={rights:'授权来源与范围',use:'适用条件与机位',limits:'不适用条件与替代建议',success:'通过案例',failure:'失败案例',fallback:'可回退版本或首次安装处置'}
const scenes=['园区与工地','工厂与仓储']
const states={candidate:'候选',pending:'待审核',listed:'已上架',acquired:'已取得',rejected:'退回',retired:'已下架'}
const isLive=item=>['listed','acquired'].includes(item.entry.state)
const live=computed(()=>items.value.filter(isLive))
const drafts=computed(()=>items.value.filter(i=>!isLive(i)&&i.entry.state!=='retired'))
const visible=computed(()=> (section.value==='live'?live.value:section.value==='draft'?drafts.value:items.value.filter(i=>i.entry.state==='retired'))
  .filter(i=>(!scene.value||scene.value===i.entry.scene)&&[i.app.Name,i.entry.use].join(' ').toLowerCase().includes(search.value.trim().toLowerCase())))
async function load(){
  loading.value=true
  failed.value=false
  try{items.value=(await request.get(props.base+'/market',{timeout:60000})).data}
  catch{failed.value=true;items.value=[]}
  finally{loading.value=false}
}
async function open(item){
  selected.value=item
  drawer.value=true
  reports.value=[]
  form.value={}
  review.value=notice.value=''
  if(props.roles.evaluation&&props.project.manage&&!props.roles.platform){
    const {data}=await request.get(props.base+'/reports')
    if(item.key===selected.value.key)reports.value=data.filter(r=>r.key===item.key&&r.actor===props.roles.actor&&!r.blocked.length&&r.evidence)
  }
}
async function transition(item,action,extras={}){
  if(loading.value)return
  if(['retire','approve','submit'].includes(action)){
    const note={retire:'下架将停止新装，保留现有设备运行。',approve:'确认已核对现场效果、授权与适用环境，允许此项目取得该版本。',submit:'送审将暂停此版本新装，审核上架后需先取得应用。'}
    try{await ElMessageBox.confirm(note[action],'确认版本操作')}catch{return}
  }
  loading.value=true
  try{
    const {data}=await request.post(props.base+'/market',{...extras,key:item.key,action,generation:item.entry.generation},{timeout:60000})
    drawer.value=false
    ElMessage.success(states[data.state])
    if(['listed','acquired'].includes(data.state))section.value='live'
    await load()
  }catch{}finally{loading.value=false}
}
function deliver(item){
  const to=target(item)
  if(to)router.push(to)
}
onMounted(load)
</script>
<style scoped>
.shelf-entry{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:12px;margin-bottom:18px;padding:14px 16px;background:var(--el-color-primary-light-9);border-radius:10px}
.shelf-entry>div{flex:1 1 280px;min-width:0}
.shelf-entry a{box-sizing:border-box;color:var(--el-color-white);background:var(--el-color-primary);border-radius:6px;padding:8px 16px;text-align:center;text-decoration:none}
.shelf-entry a:hover{background:var(--el-color-primary-dark-2)}
@media(max-width:520px){.shelf-entry a{width:100%}}
.offer{display:flex;flex-direction:column}
.offer>.actions{margin:auto 0 0;padding-top:16px}
:deep(.el-drawer__body){overflow-wrap:anywhere}
:deep(.el-drawer__body .el-input){margin:8px 0}
</style>
