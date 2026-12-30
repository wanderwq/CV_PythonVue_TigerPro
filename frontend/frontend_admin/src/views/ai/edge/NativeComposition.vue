<template>
  <el-button :disabled="disabled" @click="open">组合检测与复核</el-button>
  <el-dialog v-model="visible" title="组合检测与复核" width="min(590px,95vw)" append-to-body :close-on-click-modal="false">
    <div v-loading="loading" class="composer">
      <p>YOLO 和 SAM3 在盒子上检测。任一模型检测到目标后，可由 VLM 复核。只有现场人员明确同意发图并开启告警后，盒子才会向指定节点发送画面。</p>
      <p v-if="apps.some(a=>a.Contract?.Runtime==='se7-targets-v1')">当前组合无法继承目标词限制，仅列出未限定目标词的 SAM3 版本。</p>
      <p>此组合需要盒端 7.5.2 及以上。若需使用自己构建的检测模型，请从应用中心点「制作应用」，在现场参数中开启 VLM 复核。</p>
      <el-alert type="info" :closable="false" title="每个任务运行此应用占 1 路。下发按指定路数和 3 个依赖模型试算，已授权的模型不重复扣减。"/>
      <el-form v-if="data.edit" label-position="top" @submit.prevent="submit">
        <el-form-item label="应用名称" required><el-input v-model="name" placeholder="例如 仓库人员复核" maxlength="48"/></el-form-item>
        <el-form-item v-for="(slot,i) in slots" :key="slot.name" :label="slot.name" required>
          <el-select v-model="selection[i]" style="width:100%">
            <el-option v-for="a in slot.apps" :key="key(a)" :value="key(a)" :label="a.Name+' · V'+a.Version"/>
          </el-select>
        </el-form-item>
        <el-form-item label="希望 VLM 复核什么？" required>
          <el-input v-model="question" maxlength="240" placeholder="例如 有人进入黄色标线内吗？"/>
        </el-form-item>
        <el-button type="primary" native-type="submit" :loading="loading" :disabled="!complete">{{data.direct?'发布组合应用':'提交独立审核'}}</el-button>
      </el-form>
      <p v-else-if="!loading">由项目负责人或管理员提交组合方案，另一位负责人或管理员审核通过后即可下发。</p>
      <h3 v-if="data.rows?.length">本项目的组合申请</h3>
      <article v-for="row in data.rows" :key="row.id">
        <b>{{row.name}} · {{states[row.state]}}</b>
        <p>{{row.question}}</p>
        <p>{{row.components.map(pinName).join(' ＋ ')}} · {{row.vlm}}</p>
        <template v-if="row.review">
          <el-button type="primary" @click="review(row,true)" :disabled="loading">审核通过并发布</el-button>
          <el-button @click="review(row,false)" :disabled="loading">驳回</el-button>
        </template>
      </article>
      <el-alert v-if="failure" :title="failure" type="error" :closable="false"/>
    </div>
  </el-dialog>
</template>
<script setup>
import {computed,ref} from 'vue'
import {ElMessage, ElMessageBox} from 'element-plus'
import request from '../../../api/request'
import {key} from './catalog'
const props=defineProps({pid:Number,apps:Array,disabled:Boolean})
const emit=defineEmits(['refresh'])
const visible=ref(false),loading=ref(false),failure=ref(''),name=ref(''),question=ref('')
const selection=ref([]),data=ref({})
const states={pending:'等待另一位审核人',approved:'已发布',rejected:'未通过'}
const path=()=>'/ai/projects/'+props.pid+'/compositions'
const slots=computed(()=>['yolov5','sam3','vlm'].map((engine,i)=>({
  name:['高速检测 · YOLO','开放词汇检测 · SAM3','视觉复核 · VLM'][i],
  apps:props.apps.filter(a=>a.Contract?.Runtime==='se7-native-v1'&&(a.ID==='p5-native-'+engine||engine==='vlm'&&a.ID.startsWith('p5-native-vlm-'))).sort((a,b)=>b.Version-a.Version)
})))
const choices=computed(()=>slots.value.map((slot,i)=>slot.apps.find(a=>key(a)===selection.value[i])))
const complete=computed(()=>!!(name.value.trim()&&question.value.trim()&&choices.value.every(Boolean)))
const pinName=p=>(props.apps.find(a=>a.ID===p.app&&a.Version===p.version)?.Name||p.app)+' V'+p.version
async function load(action){
  if(loading.value)return
  loading.value=true;failure.value=''
  try{
    if(action)await action()
    data.value=(await request.get(path())).data
  }catch(e){failure.value=e.response?.data?.message||'操作未完成，请刷新申请状态后重试。'}
  finally{loading.value=false}
}
function open(){
  visible.value=true
  selection.value=slots.value.map(s=>s.apps.length?key(s.apps[0]):'')
  load()
}
function submit(){
  if(!complete.value)return
  load(async()=>{
    const components=choices.value.map(a=>({app:a.ID,version:a.Version,digest:a.Contract.Digest}))
    await request.post(path(),{name:name.value,question:question.value,components})
    name.value='';question.value=''
    if(data.value.direct)emit('refresh')
    ElMessage.success(data.value.direct?'组合应用已发布，可在应用列表中选择':'已提交，请另一位负责人或管理员审核')
  })
}
async function review(row,approve){
  const pid=props.pid
  try{await ElMessageBox.confirm('确认'+(approve?'发布':'驳回')+'“'+row.name+'”？发布不会自动下发或开启画面外发。','审核组合应用')}catch{return}
  if(pid!==props.pid)return
  load(async()=>{
    await request.post(path()+'/'+row.id+'/review',{digest:row.digest,approve})
    if(approve)emit('refresh')
    ElMessage.success(approve?'已发布，可在应用列表中选择':'已驳回')
  })
}
</script>
<style scoped>
.composer{max-height:68dvh;overflow:auto;min-height:150px;line-height:1.6;padding-right:6px}
.el-form{margin:16px 0}article{padding:12px 0;overflow-wrap:anywhere;border-top:1px solid var(--el-border-color)}
p{margin:4px 0 10px;color:var(--el-text-color-regular)}
</style>
