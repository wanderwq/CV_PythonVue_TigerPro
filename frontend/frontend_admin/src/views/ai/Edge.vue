<template>
  <main class="edge" v-loading="busy">
    <header>
      <div><h1>{{ licenses ? '设备授权' : '边缘设备' }}</h1>
        <p>隔离测试 · 仅模拟 BM1684X 设备，不连接现场盒子。授权回执只确认许可安装。</p>
      </div>
      <div class="tools">
        <el-select :model-value="pid" placeholder="选择企业项目" filterable :disabled="busy || !!form" @change="select">
          <el-option v-for="p in projects" :key="p.id" :label="p.name + ' · #' + p.id" :value="p.id" />
        </el-select>
        <el-button :disabled="busy || !pid" @click="load">刷新</el-button>
      </div>
    </header>
    <el-empty v-if="!data && !busy" :description="empty" />
    <template v-if="data">
      <div v-for="item in data.pending" :key="item.request" class="pending">
        <span>{{ labels[item.action] }} · 请求 {{ item.request.slice(0,8) }} 待确认</span>
        <el-button v-if="can(item.action)" link type="primary" @click="reconcile(item)">核对并重试</el-button>
      </div>
      <section class="summary">
        <div><small>登记设备</small><strong>{{ data.devices.length }}</strong> 台</div>
        <div><small>项目可用路数</small><strong>{{ data.pool - data.used }}</strong> / {{ data.pool }} 路</div>
        <div><small>已占用（含冻结）</small><strong>{{ data.used }}</strong> 路</div>
        <div><small>待收回执</small><strong>{{ data.devices.filter(d => d.applied !== d.version).length }}</strong> 台</div>
      </section>
      <section class="panel">
        <div class="bar">
          <h2>{{ licenses ? '项目许可' : '设备清单' }}</h2>
          <div class="tools">
            <el-select v-if="data.devices.length" v-model="group" clearable placeholder="全部分组" style="width:148px">
              <el-option v-for="name in groups" :key="name" :value="name" :label="name" />
            </el-select>
            <el-button @click="router.push({name:licenses?'edgeDevices':'edgeLicenses',query:{project:pid}})">
              {{ licenses ? '设备清单' : '设备授权' }}
            </el-button>
            <el-button v-if="can('pool') && (licenses || !data.pool)" :type="data.pool ? 'default' : 'primary'" @click="edit('pool')">设置项目额度</el-button>
            <el-button v-if="can('register') && data.pool && !licenses" type="primary" @click="edit('register')">登记模拟设备</el-button>
          </div>
        </div>
        <el-empty v-if="!data.devices.length" :image-size="84" :description="data.pool ? '项目暂无设备，请在设备清单登记模拟设备。' : '请由平台管理员先设置本项目的测试路数。'" />
        <el-table v-else :data="rows" row-key="id">
          <el-table-column label="设备 / 分组" min-width="190">
            <template #default="{row:d}"><b>{{ d.name }}</b><small>{{ d.group }} · {{ d.chip }}</small></template>
          </el-table-column>
          <el-table-column v-if="!licenses" prop="serial" label="模拟设备编号" min-width="218" show-overflow-tooltip />
          <el-table-column label="分配 / 占用" width="116">
            <template #default="{row:d}">{{ d.streams }} / {{ d.reserved }} 路</template>
          </el-table-column>
          <el-table-column label="许可截止时间" min-width="158">
            <template #default="{row:d}">{{ date(d.end) }}<small v-if="d.end && d.end <= data.now">已过期</small></template>
          </el-table-column>
          <el-table-column label="离线交付" min-width="162">
            <template #default="{row:d}">
              <el-tag :type="d.applied === d.version ? 'success' : d.exported ? 'warning' : 'info'">
                {{ d.applied === d.version ? '已回执' : d.exported ? '待回执' : '待导出' }}
              </el-tag>
              <small>签发 v{{ d.version }} · 回执 {{ d.applied ? 'v'+d.applied : '暂无' }}</small>
            </template>
          </el-table-column>
          <el-table-column v-if="project?.manage" label="操作" :min-width="licenses ? 244 : 88" fixed="right">
            <template #default="{row:d}">
              <template v-if="licenses">
                <el-button v-if="can('grant')" link type="primary" @click="edit('grant',d)">签发</el-button>
                <el-button v-if="can('export') && d.applied !== d.version" link type="primary" @click="edit(d.exported?'receipt':'export',d)">{{ d.exported ? '模拟回执' : '导出离线包' }}</el-button>
                <el-button v-if="can('revoke') && d.streams" link type="danger" @click="edit('revoke',d)">撤销</el-button>
              </template>
              <el-button v-else-if="can('group')" link type="primary" @click="edit('group',d)">调整分组</el-button>
            </template>
          </el-table-column>
        </el-table>
        <p>仅统计授权路数，含等待撤销或减配回执的冻结量。更新时间 {{ date(data.now) }} · 修订 {{ data.revision }}</p>
      </section>
      <section class="panel history">
        <el-tabs v-model="tab">
          <el-tab-pane label="授权与登记记录" name="history">
            <el-table :data="data.events.slice((page-1)*8,page*8)" empty-text="暂无操作记录">
              <el-table-column label="时间" min-width="166"><template #default="{row}">{{ date(row.at) }}</template></el-table-column>
              <el-table-column label="操作" min-width="138"><template #default="{row}">{{ labels[row.action] }}</template></el-table-column>
              <el-table-column label="设备与修订" min-width="210"><template #default="{row}">{{ row.device ? row.name+' · '+row.group+' · v'+row.version : '项目额度' }}</template></el-table-column>
              <el-table-column label="路数" width="70"><template #default="{row}">{{ row.streams ?? row.pool }}</template></el-table-column>
              <el-table-column prop="actor" label="操作人 ID" width="100" />
              <el-table-column prop="request" label="请求号" min-width="164" show-overflow-tooltip />
            </el-table>
            <el-pagination v-if="data.events.length>8" v-model:current-page="page" layout="prev,pager,next" :total="data.events.length" :page-size="8" />
          </el-tab-pane>
          <el-tab-pane label="模型与应用交付" name="orders">
            <el-table :data="data.orders" empty-text="暂无模型或应用交付记录">
              <el-table-column prop="id" label="交付单" />
              <el-table-column prop="device" label="设备" />
              <el-table-column prop="build" label="构建版本" />
              <el-table-column prop="state" label="交付状态" />
              <el-table-column prop="reported" label="回执修订" />
            </el-table>
          </el-tab-pane>
        </el-tabs>
      </section>
    </template>
    <el-dialog :model-value="!!form" :title="labels[form?.action]" width="min(440px,94vw)" :close-on-click-modal="false" :show-close="!busy" @close="!busy && (form=null)">
      <el-form v-if="form" label-position="top" @submit.prevent>
        <p>{{ project.name }}{{ target ? ' · '+target.name+' · v'+target.version : '' }}</p>
        <el-form-item v-if="'name' in form" label="模拟设备名称"><el-input v-model.trim="form.name" maxlength="60" /></el-form-item>
        <el-form-item v-if="'group' in form" label="设备分组"><el-input v-model.trim="form.group" maxlength="60" /></el-form-item>
        <el-form-item v-if="'streams' in form" label="授权路数"><el-input-number v-model="form.streams" :min="1" :max="form.action==='pool'?256:data.pool" :precision="0" /></el-form-item>
        <el-form-item v-if="form.action==='grant'" label="截止时间（本地时区）"><el-date-picker v-model="until" type="datetime" /></el-form-item>
        <p>{{ hints[form.action] }}</p>
      </el-form>
      <template #footer><el-button :disabled="busy" @click="form=null">取消</el-button>
        <el-button type="primary" :loading="busy" @click="submit">确认</el-button></template>
    </el-dialog>
  </main>
</template>
<script setup>
import { ref, computed, onMounted, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import request from '../../api/request'
import { useUserStore } from '../../store/user'
const store=useUserStore(), route=useRoute(), router=useRouter()
const labels={pool:'设置项目额度', register:'登记模拟设备', group:'调整分组', grant:'签发测试授权', revoke:'撤销测试授权', export:'导出离线包', receipt:'模拟回执'}
const hints={pool:'额度只在当前测试项目内使用。', register:'生成独立的模拟身份，初始授权为 0 路。', grant:'生成新修订，上一修订未使用的离线包将失效。', revoke:'收到停用回执后才释放路数。', export:'离线包仅保存在隔离账本内，供模拟设备导入。', receipt:'模拟设备将导入离线包并提交签名回执。'}
const projects=ref([]), pid=ref(), data=ref(), busy=ref(false), group=ref(''), form=ref(), target=ref(), until=ref()
const empty=ref('暂无可访问的企业项目'), tab=ref('history'), page=ref(1)
const licenses=computed(()=>route.name==='edgeLicenses')
const project=computed(()=>projects.value.find(p=>p.id===pid.value))
const groups=computed(()=>[...new Set(data.value?.devices.map(d=>d.group))])
const rows=computed(()=>data.value?.devices.filter(d=>!group.value||d.group===group.value))
const can=op=>project.value?.manage && (op!=='pool'||store.isAdmin) && store.hasPerm('ai:edge:'+({pool:'pool',group:'manage',register:'manage',grant:'issue',revoke:'issue',export:'deliver',receipt:'deliver'})[op])
const date=ts=>ts ? new Date(ts*1000).toLocaleString('zh-CN',{hour12:false}) : '—'
let serial=0
async function load(){
  const key=++serial
  data.value=null
  if (!pid.value) return
  busy.value=true
  try {
    const res=await request.get('/ai/projects/'+pid.value+'/edge/devices')
    if(key!==serial) return
    data.value=res.data
    page.value=1
    if (!groups.value.includes(group.value)) group.value=''
  } catch { empty.value='授权服务暂不可用，请刷新重试' }
  finally { if(key===serial) busy.value=false }
}
function select(id){router.replace({query:{project:id}})}
function sync(){
  form.value=null
  group.value=''
  pid.value=route.query.project ? projects.value.find(p=>String(p.id)===route.query.project)?.id : projects.value[0]?.id
  empty.value=route.query.project ? '当前身份无法访问此项目，请重新选择' : '暂无可访问的企业项目'
  load()
}
watch(()=>route.query.project,sync)
onMounted(async()=>{
  busy.value=true
  try { projects.value=(await request.get('/ai/projects/edge/projects')).data }
  catch {empty.value='项目加载失败，请刷新页面';return}
  finally {busy.value=false}
  sync()
})
function edit(action,d){
  target.value=d
  const values={action, revision:data.value.revision, request:Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,'0')).join('')}
  if(d) Object.assign(values,{device:d.id,version:d.version})
  if(action==='pool') values.streams=data.value.pool||4
  if(action==='register') Object.assign(values,{name:'',group:'默认分组'})
  if(action==='group') values.group=d.group
  if(action==='grant'){
    values.streams=d.streams||1
    until.value=new Date((Math.max(data.value.now,d.end)+30*86400)*1000)
  }
  form.value=values
}
function submit(){
  const command={...form.value}
  if(command.action==='grant') command.end=Math.floor(+until.value/1000)
  if(['name','group','streams','end'].some(k=>k in command&&!command[k])) return ElMessage.warning('请填写完整信息')
  send(command)
}
async function reconcile(item){
  const id=pid.value, revision=store.contextRevision
  try { await ElMessageBox.confirm('如果授权服务未收到原请求，将按原参数重试。确认继续？',labels[item.action]) } catch { return }
  if(id===pid.value && revision===store.contextRevision) send(item)
}
async function send(command){
  if(busy.value)return
  busy.value=true
  const id=pid.value
  try {
    await request.post('/ai/projects/'+id+'/edge/license-requests',command)
    ElMessage.success(labels[command.action]+'成功')
  } catch { /* The request interceptor reports the server message. */ }
  finally {form.value=null; if(pid.value===id) await load()}
}
</script>
<style scoped>
.edge{display:grid;gap:18px;color:var(--el-text-color-primary);min-width:0;grid-template-columns:minmax(0,1fr)}
header,.tools,.bar,.pending{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
header,.bar,.pending{justify-content:space-between}
h1,h2{margin:0;font-weight:600}h1{font-size:24px}h2{font-size:17px}
.tools .el-select{width:240px;max-width:100%}.tools .el-button{margin:0}
p,small{display:block;font-size:13px;color:var(--el-text-color-secondary);line-height:1.6}p{margin:6px 0 0}
.summary,.panel,.pending{background:var(--el-bg-color);border:1px solid var(--el-border-color-lighter);border-radius:12px;padding:20px;min-width:0}
.pending{background:var(--el-color-warning-light-9);font-size:14px}
.summary{display:grid;grid-template-columns:repeat(4,1fr);font-size:13px}
.summary div{padding-left:22px;border-left:1px solid var(--el-border-color-lighter)}
.summary div:first-child{border:0;padding:0}
strong{font-size:27px;font-weight:600;display:inline-block;margin-top:6px}
.bar,.el-form p{margin-bottom:18px}.panel>p,.el-pagination{margin-top:16px}.history{padding-top:8px}
@media(max-width:760px){.summary{grid-template-columns:repeat(2,1fr);gap:16px}.summary div{border:0;padding:0}.summary,.panel{padding:12px}.tools{gap:8px}.tools .el-select{width:192px}}
</style>
