<template>
  <figure v-if="data.example">
    <img :src="'data:image/jpeg;base64,'+data.example.image" alt="此版本经平台审核的效果样例"/>
    <figcaption>平台提供的 V{{app.Version}} 样例 · {{data.example.caption}}</figcaption>
  </figure>
  <p v-else-if="loading">正在读取此版本的样例…</p>
  <p v-else-if="failure" role="alert">{{failure}}</p>
  <template v-else>
    <p>此版本还没有获准展示的实测样例。</p>
    <slot/>
  </template>
  <details v-if="data.edit">
    <summary>管理此项目的版本样例</summary>
    <p>仅限本项目与本版本，请勿上传未获授权的现场画面。</p>
    <input ref="input" type="file" accept="image/png,image/jpeg" @change="choose" aria-label="选择脱敏样例图片"/>
    <el-input v-model="caption" placeholder="简述场景和实际结果" maxlength="100"/>
    <label><input type="checkbox" v-model="approved"/>已核实本版本效果，图片已脱敏且获准展示</label>
    <div><el-button :loading="loading" :disabled="!approved||!file||!caption.trim()" @click="save">保存样例</el-button>
      <el-button v-if="data.example" type="danger" plain :disabled="loading" @click="remove">移除样例</el-button></div>
  </details>
</template>
<script setup>
import {onMounted,ref} from 'vue'
import {ElMessage,ElMessageBox} from 'element-plus'
import request from '../../../api/request'
const props=defineProps({pid:Number,app:Object})
const url='/ai/projects/'+props.pid+'/app-example/'+encodeURIComponent(props.app.ID)+'/'+props.app.Version
const file=ref(null),input=ref(),caption=ref(''),approved=ref(false),loading=ref(true),data=ref({}),failure=ref('')
function choose(e){
  approved.value=false
  file.value=e.target.files?.[0]
  if(file.value?.size>2*1024*1024){e.target.value='';file.value=null;ElMessage.warning('请选择小于 2 MB 的图片')}
}
async function load(update){
  loading.value=true
  failure.value=''
  try{
    if(update)await update()
    data.value=(await request.get(url)).data
    if(update){
      approved.value=false;file.value=null;caption.value=''
      if(input.value)input.value.value=''
      ElMessage.success('样例已更新')
    }
  }catch{failure.value='无法更新或读取此版本的样例，请重试。';ElMessage.warning(failure.value)}
  finally{loading.value=false}
}
function save(){
  const body=new FormData()
  body.append('image',file.value)
  body.append('caption',caption.value)
  body.append('approved','yes')
  load(()=>request.put(url,body))
}
async function remove(){
  try{await ElMessageBox.confirm('移除本项目看到的这张示例图？','移除样例')}catch{return}
  load(()=>request.delete(url))
}
onMounted(()=>load())
</script>
<style scoped>
figure{margin:8px 0}img{display:block;width:100%;max-height:290px;object-fit:contain}
figcaption,p{font-size:13px;color:var(--el-text-color-regular);margin:8px 0}
summary{cursor:pointer;color:var(--el-color-primary)}
details>*{display:block;margin:8px 0;max-width:100%}
</style>
