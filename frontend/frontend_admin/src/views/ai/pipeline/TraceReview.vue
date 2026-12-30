<template>
  <details class="trace">
    <summary>发布前回放与真值比对</summary>
    <p>视频只在本机播放。系统按人工标注的检测结果重放规则，不会上传视频，也不评估模型识别精度。</p>
    <div class="row">
      <el-button v-for="(v,k) in cases" :key="k" :loading="busy" @click="example(k)">{{v}}</el-button>
    </div>
    <label>本地视频<input type="file" accept="video/*" @change="video"></label>
    <video v-if="url" ref="player" :src="url" controls muted playsinline/>
    <label>导入标注和人工结论（JSON）<input type="file" accept=".json" @change="upload"></label>
    <p>每次一轮。点击样例获取格式。ms 为持续毫秒，counts 为可见件数，未填写表示明确为空，null 表示遮挡。lost 表示断流，overlap 表示两件交叠。</p>
    <el-input :disabled="busy" type="textarea" v-model="raw" :rows="5" aria-label="回放真值" @input="result=null"/>
    <div class="row">
      <el-button type="primary" :disabled="!raw||busy" @click="compare">按当前规则回放</el-button>
      <el-button v-if="raw" @click="download">导出标注</el-button>
    </div>
    <p v-if="error" role="alert">{{error}}</p>
    <template v-if="result">
      <el-alert :type="result.match?'success':'warning'" :closable="false"
        :title="(result.match?'一致':'不一致')+' · 真值 '+names[result.expected]+' / 回放 '+(names[result.trace.status]||'未结算')+' · 结算 '+result.cycles+' 轮'"/>
      <div class="row"><button type="button" v-for="(e,i) in result.trace.timeline" :key="i" :disabled="!url"
        @click="player.currentTime=(e.atMs+result.start)/1000">{{(e.atMs+result.start)/1000}} 秒 · {{e.message}}</button></div>
    </template>
  </details>
</template>
<script setup>
import {ref,watch,onBeforeUnmount} from 'vue'
import request from '../../../api/request'
const props=defineProps({project:[String,Number],spec:Object})
const cases={normal:'正常装箱',missing:'漏装',repair:'补做',order:'错序',early:'提前贴标'}
const names={completed:'完成',corrected:'补做完成',failed:'异常',review:'待复核',interrupted:'中止'}
const url=ref(''),player=ref(),raw=ref(''),error=ref(''),result=ref(null),busy=ref(false)
function video(e){
  URL.revokeObjectURL(url.value)
  url.value=e.target.files[0]?URL.createObjectURL(e.target.files[0]):''
}
onBeforeUnmount(()=>URL.revokeObjectURL(url.value))
let epoch=0
watch(()=>props.spec,()=>{epoch++;result.value=null},{deep:true})
async function upload(e){
  const f=e.target.files[0]
  if(!f)return
  result.value=null
  if(f.size>128*1024){error.value='文件过大，请按单轮拆分';return}
  raw.value=await f.text()
}
function download(){
  const a=document.createElement('a')
  a.href=URL.createObjectURL(new Blob([raw.value],{type:'application/json'}))
  a.download='packing-truth.json'
  a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),1000)
}
async function example(k){
  const id=++epoch
  busy.value=true
  error.value=''
  result.value=null
  try{
    const body={spec:props.spec}
    if(!k){
      const s=JSON.parse(raw.value)
      body.sample={expected:s.expected,stages:s.stages.map(({box,ms,counts,label})=>({box,ms,counts,label}))}
    }
    const {data}=await request.post('/ai/projects/'+props.project+'/operations/sop/replay',body)
    if(epoch!==id)return
    if(k&&!data[k])error.value='此工序没有必做物料之间的先后要求，无对应错序样例。'
    else if(k)raw.value=JSON.stringify(data[k],null,2)
    else result.value=data
  }catch(e){error.value=e instanceof SyntaxError||e instanceof TypeError?'请核对 JSON 标注格式':e.message}
  finally{busy.value=false}
}
function compare(){return example(null)}
</script>
<style scoped>
.trace{border-top:1px solid var(--el-border-color);padding:12px 0;font-size:13px}
summary{cursor:pointer;color:var(--el-color-primary)}
.row{display:flex;gap:8px;flex-wrap:wrap;margin:10px 0}
.row>*{margin:0}
label{display:flex;gap:10px;margin:10px 0;flex-wrap:wrap}
video{width:100%;max-height:320px;background:#111}
button:not(.el-button){padding:6px;background:var(--el-fill-color-light);color:inherit;border:none}
p[role=alert]{color:var(--el-color-danger)}
</style>
