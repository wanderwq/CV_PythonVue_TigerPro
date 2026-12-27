<template>
  <div class="sample-check">
    <el-button plain size="small" :loading="testing" @click="input.click()">用图片看检测效果</el-button>
    <el-button v-if="testing" size="small" @click="clear">停止等待</el-button>
    <p v-if="testing" role="status">正在检测图片，首次加载模型可能需要约一分钟。</p>
    <input ref="input" type="file" accept="image/png,image/jpeg" hidden @change="choose"/>
    <p>单张图片仅检查目标检测，当前阈值 {{confidence}}%。现场区域、连续帧与告警规则请在盒端验证。</p>
    <p v-if="failure" role="alert" class="failure">{{failure}}</p>
    <template v-if="result">
      <div class="pair">
        <figure><img :src="original" alt="原始样本"/><figcaption>原图</figcaption></figure>
        <figure><img :src="'data:'+result.mime+';base64,'+result.image" alt="模型检测结果"/>
          <figcaption>检出 {{result.boxes?.length || 0}} 个目标</figcaption></figure>
      </div>
      <p>对照原图，检查有没有漏掉目标（漏检），或框到错误物体（误检）。</p>
    </template>
  </div>
</template>
<script setup>
import { ref, onBeforeUnmount, watch } from 'vue'
import {pipelineApi} from '../../../api/pipeline'
import { detectionSample, previewFailure } from './authoring.js'
const props=defineProps({project:Number, model:Number, confidence:{type:Number,default:50}})
const input=ref(),original=ref(''),result=ref(),testing=ref(false),failure=ref('')
let serial=0, pending
function clear(){
  pending?.abort()
  pending=null
  serial++
  if(original.value) URL.revokeObjectURL(original.value)
  original.value='';result.value=null;failure.value='';testing.value=false
}
watch(()=>[props.project,props.model,props.confidence],clear)
onBeforeUnmount(clear)
async function choose(e){
  const file=e.target.files[0]
  e.target.value=''
  if(!file)return
  clear()
  if(!['image/png','image/jpeg'].includes(file.type)||file.size>12*1024*1024){
    failure.value='请选择不超过 12 MB 的 JPG 或 PNG 图片。'
    return
  }
  const seq=serial,body=new FormData()
  body.append('file', file)
  body.append('node','model')
  body.append('dag',JSON.stringify(detectionSample(props.project,props.model,props.confidence)))
  testing.value=true
  pending=new AbortController()
  try{
    const {data}=await pipelineApi.testFrame(null,body,pending.signal)
    if(serial!==seq) return
    result.value=data
    original.value=URL.createObjectURL(file)
  }catch(err){
    if(serial===seq) failure.value=previewFailure(err)
  }finally{if(serial===seq){testing.value=false;pending=null}}
}
</script>
<style scoped>
.sample-check{margin:12px 0}.pair{display:grid;grid-template-columns:1fr 1fr;gap:8px}
p,figcaption{font-size:13px;color:var(--el-text-color-secondary);margin:6px 0;line-height:1.6}
.failure{color:var(--el-color-danger)}
figure{margin:0}img{width:100%;max-height:260px;object-fit:contain}
</style>
