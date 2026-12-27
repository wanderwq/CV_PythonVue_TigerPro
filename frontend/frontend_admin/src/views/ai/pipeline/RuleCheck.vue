<template>
  <details class="rules">
    <summary>验证应用规则 · 连续图片</summary>
    <p>选择同一场景的 2 至 60 张 JPG 或 PNG，按文件名中的序号依次检测。设置采样帧率后，可查看越线、目标数、持续时间和告警间隔如何影响结果。</p>
    <p>按当前模型和任务默认参数模拟。自定义节点、多个模型联动、现场多边形和真实告警需在盒端核对。不会连接摄像头或发送告警。</p>
    <label>每秒取样
      <el-input-number v-model="fps" :min="0.1" :max="30" :precision="1" :step="1" size="small"/> 帧
    </label>
    <el-button v-if="!busy" size="small" type="primary" plain @click="input.click()">选择连续图片</el-button>
    <el-button v-else size="small" @click="clear">停止验证（{{frames.length}} / {{total}}）</el-button>
    <input ref="input" type="file" accept="image/png,image/jpeg" multiple hidden @change="choose"/>
    <p v-if="failure" role="alert" class="failure">{{failure}}</p>
    <template v-if="timeline.length">
      <p>已检测 {{timeline.length}} 帧，{{timeline.filter(r=>r.triggered).length}} 帧触发告警。调整规则或采样帧率可重新计算，置信度变化时需重新上传。</p>
      <el-table :data="timeline" size="small" max-height="310">
        <el-table-column label="文件" prop="name" min-width="110" show-overflow-tooltip/>
        <el-table-column label="时刻（秒）" width="95"><template #default="{row}">{{row.time.toFixed(2)}}</template></el-table-column>
        <el-table-column label="命中数" prop="selected" width="72"/>
        <el-table-column label="连续帧" prop="count" width="72"/>
        <el-table-column label="判断" min-width="130"><template #default="{row}">
          <b v-if="row.triggered" class="ok">{{row.reason}}</b><span v-else>{{row.reason}}</span>
        </template></el-table-column>
      </el-table>
    </template>
  </details>
</template>
<script setup>
import {computed,ref,onBeforeUnmount,watch} from 'vue'
import request from '../../../api/request'
import {detectionSample} from './authoring.js'
import {normalizedDetections,checkSequence} from './alertRules.js'
const props=defineProps({project:Number,model:Number,fields:Object})
const input=ref(),frames=ref([]),total=ref(0),fps=ref(5),failure=ref(''),busy=ref(false)
const timeline=computed(()=>fps.value>0?checkSequence(frames.value,props.fields,fps.value):[])
let pending
function clear(){
  pending?.abort()
  pending=null;busy.value=false;failure.value='';frames.value=[]
}
watch(()=>[props.project,props.model,props.fields.Confidence.Default],clear)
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
  try{
    const dag=JSON.stringify(detectionSample(props.project,props.model,props.fields.Confidence.Default))
    for(const file of files){
      const body=new FormData()
      body.append('file',file);body.append('node','model');body.append('dag',dag)
      const {data}=await request.post('/ai/pipeline/preview',body,{timeout:60000,signal:controller.signal})
      if(controller!==pending)return
      frames.value.push({name:file.name,boxes:normalizedDetections(data)})
    }
  }catch(e){
    if(pending===controller){
      failure.value='第 '+(frames.value.length+1)+' 帧验证失败，请核对模型权限和图片后重试。'
      frames.value=[]
    }
  }finally{if(pending===controller)busy.value=false}
}
</script>
<style scoped>
.rules{margin:8px 0 16px;font-size:13px;line-height:1.65}
summary{cursor:pointer;color:var(--el-color-primary)}
p{margin:6px 0;color:var(--el-text-color-secondary)}
label{display:inline-block;margin:0 12px 8px 0}
.failure{color:var(--el-color-danger)}.ok{color:var(--el-color-success)}
</style>
