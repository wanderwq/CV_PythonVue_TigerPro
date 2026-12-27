<template>
  <el-dialog :model-value="true" :title="metric.name + '明细'" width="min(880px,96vw)" top="6vh"
             @close="$emit('close')" class="account-detail">
    <div class="detail">
      <div class="summary">
        <b>{{ customer.name }}</b>
        <span>{{ metric.stat ? '已训练' : '已用' }} {{ quantity(metric.used) }} {{ metric.unit }}</span>
        <span v-if="hardware">已预留 {{ quantity(metric.held) }} {{ metric.unit }}</span>
        <span :class="{warn:metric.invalid || metric.left < 0}">{{ metric.status }}</span>
      </div>
      <p>总量由客户账户共享。下方只显示你有权查看的明细，可能少于账户总量。</p>
      <p v-if="metric.invalid || metric.left < 0" class="warn">请核对实际用量和待完成的订单。若记录有误，请将订单号或任务编号交给管理员核实，避免重复办理。</p>
      <template v-if="metric.key === 'Hours'">
        <h3>最近 100 条可见的 GPU 训练记录</h3>
        <p>卡时按实际训练时长乘卡数累计，排队和 CPU 训练不计卡时。历史任务删除后，已消耗的卡时不会返还。</p>
        <el-table :data="state.UsageRecords" empty-text="暂无可查看的 GPU 训练记录">
          <el-table-column label="项目" prop="Project" min-width="110"/>
          <el-table-column label="任务" prop="Job" min-width="100"/>
          <el-table-column label="开始时间" min-width="170"><template #default="{row}">{{ new Date(row.Start).toLocaleString('zh-CN',{hour12:false}) }}</template></el-table-column>
          <el-table-column label="卡数" prop="Cards" width="64"/>
          <el-table-column label="运行秒数" prop="Seconds" min-width="90"/>
          <el-table-column label="卡时"><template #default="{row}">{{quantity(row.Cards*row.Seconds/3600)}}</template></el-table-column>
          <el-table-column label="状态"><template #default="{row}">{{row.Closed?'已结算':'未结算'}}</template></el-table-column>
        </el-table>
      </template>
      <template v-else-if="metric.key === 'GB'">
        <h3>全账户存储分类</h3>
        <p>公共基础模型引用不计费。压缩包和解压后保存的文件分别占用空间。</p>
        <div class="breakdown">
          <span v-for="(value,key) in state.StorageBreakdown" :key="key">{{kinds[key]}}　<b>{{quantity(value/1e9)}} GB</b></span>
        </div>
        <h3>占用空间最多的 100 项可见资源</h3>
        <el-table :data="state.StorageDetails" empty-text="暂无可查看的存储记录">
          <el-table-column label="来源" prop="project" min-width="120"/>
          <el-table-column label="资源名称" prop="name" min-width="160"/>
          <el-table-column label="分类" min-width="114"><template #default="{row}">{{kinds[row.kind]}}</template></el-table-column>
          <el-table-column label="占用空间" min-width="114"><template #default="{row}">{{quantity(row.bytes/1e9)}} GB</template></el-table-column>
          <el-table-column label="字节数" min-width="116"><template #default="{row}">{{row.bytes.toLocaleString()}}</template></el-table-column>
        </el-table>
      </template>
      <template v-else-if="metric.key === 'Trained'">
        <h3>最近 100 条可见的训练成果</h3>
        <p>云端训练只计成果数量。模型随应用安装到盒子后才占用模型授权。</p>
        <el-table :data="state.TrainingDetails" empty-text="暂无可查看的训练成果">
          <el-table-column label="项目" prop="project" min-width="120"/>
          <el-table-column label="任务" prop="name" min-width="140"/>
          <el-table-column label="数据集 / 来源" prop="dataset" min-width="130"/>
          <el-table-column label="训练轮次" width="88"><template #default="{row}">{{row.epochs ?? '—'}}</template></el-table-column>
          <el-table-column label="计算资源" prop="device" min-width="105"/>
        </el-table>
      </template>
      <el-skeleton v-else-if="loading" :rows="4" animated/>
      <el-alert v-else-if="error" type="warning" :closable="false" :title="error"/>
      <template v-else-if="report">
        <template v-if="metric.key === 'Models'">
          <h3>已占用模型与共享关系</h3>
          <p>同一模型跨应用、盒子和版本只占 1 个授权。最后一个引用解除后返还。下列引用数是全账户已装应用数。</p>
          <div v-for="model in report.models" :key="model.name" class="entry">
            <b>{{model.name}}　·　占用 1 个</b>　{{model.total ?? '待核对'}} 个应用引用
            <p v-for="(use,i) in model.uses" :key="i">{{use.projectName}}　/　{{use.device}}（尾号 {{use.deviceId.slice(-6)}}）　/　{{use.app}} V{{use.version}}</p>
            <p v-if="model.total > model.uses.length">另有引用的项目详情仅对有权限的成员可见。</p>
          </div>
          <p v-if="!report.models.length">暂无可查看的模型引用。</p>
        </template>
        <template v-else>
          <h3>{{metric.key === 'Devices'?'已激活的盒子':'已分配的应用路数'}}</h3>
          <p>{{metric.key === 'Devices'?'成功绑定后每台占用 1 个设备名额，完成解绑后返还。':'停止任务只释放盒端运行路数。卸载或解绑收到有效回执后，才返还云端分配的路数。'}}</p>
          <div v-for="box in boxes" :key="box.id" class="entry">
            <b>{{box.name}} · 尾号 {{box.id.slice(-6)}}</b>　{{box.projectName}} / {{box.group}}
            <p v-if="metric.key === 'Devices'">设备 1 台　·　已安装 {{box.apps.length}} 个应用</p>
            <p v-for="app in box.apps" v-else :key="app.id">{{app.name}} V{{app.version}}　·　已分配 {{app.streams}} 路</p>
            <router-link :to="devices(box.project,box.id)">查看盒子 →</router-link>
          </div>
          <p v-if="!boxes.length">暂无可查看的占用记录。</p>
        </template>
        <h3>待完成的订单</h3>
        <p>预留会减少可用额度。模型预留按全账户去重，多笔订单含相同模型时不能相加。卸载或解绑单待确认期间，原占用仍有效。</p>
        <div v-for="order in orders" :key="order.id" class="entry">
          <b>{{order.projectName}}　/　{{order.deviceName || '设备'}} · 尾号 {{order.device.slice(-6)}}</b>
          <p>{{opNames[order.op]}} {{order.app}} {{order.version ? 'V'+order.version : ''}}　·　{{status[order.state]}}
            {{ order.due ? ' · 预约 '+new Date(order.due*1000).toLocaleString('zh-CN') : '' }}</p>
          <p v-if="order.devices == null">预留结果待核对，请查看原订单。</p>
          <p v-else-if="order.op==='bind'">设备预留 {{order.devices}} 台</p>
          <p v-else-if="['deploy','rollback'].includes(order.op)">应用预留 {{order.streams}} 路　·　涉及预留模型 {{order.models.join('、') || '无'}}</p>
          <p v-else>完成后按实际释放量返还。</p>
          <router-link :to="devices(order.project,order.device,order.id)">查看原订单 · {{order.id}} →</router-link>
        </div>
        <p v-if="!orders.length">{{metric.held?'账户有预留，当前未查到有权查看的对应订单。请刷新或联系管理员核对。':'暂无可查看的待完成订单。'}}</p>
      </template>
    </div>
    <template #footer>
      <el-button v-if="hardware" :loading="loading" @click="$emit('refresh')">刷新账户与明细</el-button>
      <el-button type="primary" @click="$emit('close')">关闭</el-button>
    </template>
  </el-dialog>
</template>
<script setup>
import {computed,ref,watch} from 'vue'
import request from '../../api/request'
import {quantity,matchingOrders} from './accountUsage.js'

const props = defineProps({customer:Object, metric:Object, state:Object})
defineEmits(['close','refresh'])
const kinds = {Datasets:'数据集',Models:'已登记模型',Weights:'训练权重',Runs:'训练与构建',Versions:'项目版本',PendingModels:'待审模型'}
const opNames = {bind:'激活',deploy:'下发或增配',rollback:'回滚',unbind:'解绑',uninstall:'卸载'}
const status = {preparing:'准备中',queued:'等待盒子领取',sent:'等待盒子确认',offline:'等待离线回执'}
const report=ref(null), loading=ref(false), error=ref('')
const hardware=computed(()=>['Devices','Streams','Models'].includes(props.metric.key))
const boxes=computed(()=>report.value.devices.filter(b=>props.metric.key==='Devices'||b.apps.length))
const orders=computed(()=>matchingOrders(props.metric.key, report.value.orders))
function devices(project,device,order) {
  return {name:'edgeDevices', query:{customer:props.customer.id,project,device,order}}
}
watch(()=>props.state, async (state, previous, onCleanup)=>{
  if(!hardware.value) return
  let active=true
  onCleanup(()=>{active=false})
  loading.value=true
  report.value=null
  error.value=''
  try {
    const {data}=await request.get('/ai/projects/accounts/'+props.customer.id+'/occupancy',{params:{revision:state.Revision}})
    if(active)report.value=data
  } catch(e) {
    if(active)error.value=e.response?.data?.message || '暂时无法加载明细，请刷新后重试。'
  } finally {
    if(active)loading.value=false
  }
},{immediate:true})
</script>
<style scoped>
.detail {max-height:65dvh;overflow:auto;line-height:1.65;color:var(--el-text-color-primary);font-size:14px;overflow-wrap:anywhere}
.detail h3 {margin:18px 0 6px;font-size:16px}
.detail p {color:var(--el-text-color-regular);margin:5px 0}
.entry,.summary,.breakdown {padding:14px;border-radius:8px;margin:10px 0;background:var(--el-fill-color-light)}
.summary,.breakdown {display:flex;flex-wrap:wrap;gap:8px 22px}
.summary {margin-top:0}
a {text-decoration:none;color:var(--el-color-primary)}
a:hover {text-decoration:underline}
.warn {color:var(--el-color-danger)}
</style>
