<template>
  <div class="quality" v-loading="checking">
    <header>
      <b>训练前检查</b>
      <el-button size="small" link type="primary" @click="check">重新检查</el-button>
    </header>
    <template v-if="report">
      <p>{{report.images}} 张图片 · {{report.boxes}} 个框 · {{report.errors ? report.errors+' 项需修复':'无阻塞问题'}}</p>
      <SampleLabels v-if="preview" :project="project" :asset="asset" :counts="counts"/>
      <details v-if="report.total" :open="!!report.errors">
        <summary>{{report.total}} 项需核对，含空标注和重复框</summary>
        <p>{{report.canCopy?'已发布版本不可修改。修复将在派生草稿中进行，请修复后重新发布数据版本。':'请联系提供方修复原始数据并下发新版本。'}}</p>
        <div v-for="(file,i) in report.files.slice((page-1)*6,page*6)" :key="i">
          <strong>{{file.name}}</strong> · {{file.reason}}
          <el-button v-if="report.canCopy&&editable&&file.stem" size="small" link type="primary" :loading="copying" @click="repair(file)">派生草稿并修复</el-button>
        </div>
        <el-pagination v-if="report.total>6" v-model:current-page="page" small layout="prev,pager,next" :page-size="6" :total="report.total"/>
      </details>
    </template>
    <span v-else-if="!checking">未能验证此数据版本，请重新检查或更换版本。</span>
  </div>
</template>
<script setup>
import {ref, onMounted, onBeforeUnmount} from 'vue'
import SampleLabels from './SampleLabels.vue'
import {useRouter} from 'vue-router'
import {ElMessageBox} from 'element-plus'
import request from '../../../api/request'
const props=defineProps({project:Number,asset:Number,editable:Boolean,preview:Boolean,counts:Object})
const emit=defineEmits(['checked'])
const router=useRouter(),page=ref(1),checking=ref(false),copying=ref(false),report=ref()
let active=true
const path='/ai/projects/'+props.project
async function check(){
  if(checking.value)return
  checking.value=true
  emit('checked',false)
  report.value=null
  try{
    const {data}=await request.get(path+'/builds/quality/'+props.asset,{timeout:120000})
    if(!active)return
    report.value=data
    page.value=1
    emit('checked',data.errors===0)
  }finally{checking.value=false}
}
async function repair(file){
  const ok=await ElMessageBox.confirm('按分组复制全部图片和标注，会额外占用存储空间。原始版本保留。修正独立测试标注后需发布到新数据系列。','修复 '+file.name).catch(()=>false)
  if(!ok||!active||copying.value)return
  copying.value=true
  try{
    const {data}=await request.post(path+'/fork/'+props.asset,{repair:true}, {timeout:120000})
    if(active)router.push({name:'aiTraining',query:{project:props.project,tab:'annotate',datasetId:data.datasetId,stem:file.stem,repairFrom:props.asset}})
  }finally{copying.value=false}
}
onMounted(check)
onBeforeUnmount(()=>{active=false})
</script>
<style scoped>
.quality{padding:10px 12px;margin:0 0 16px;border:1px solid var(--el-border-color-lighter);border-radius:7px;font-size:13px;line-height:1.65;overflow-wrap:anywhere}
header{display:flex;justify-content:space-between}p{margin:4px 0}summary{cursor:pointer;color:var(--el-color-warning-dark-2)}
</style>
