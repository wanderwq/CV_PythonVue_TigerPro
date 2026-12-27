<template>
  <details class="samples" @toggle="toggle">
    <summary>预览图片和标注框</summary>
    <div v-if="expanded" v-loading="busy">
      <label>样本分组
        <select v-model="split" aria-label="样本分组" @change="index=0;load()">
          <option v-for="key in groups" :key="key" :value="key">{{names[key]}} · {{count(key)}} 张</option>
        </select>
      </label>
      <label><input v-model="show" type="checkbox">显示标注</label>
      <p v-if="error" role="alert">{{error}}</p>
      <template v-if="sample">
        <svg :viewBox="'0 0 '+sample.width+' '+sample.height" role="img" :aria-label="sample.name+' · '+sample.total+' 个框'">
          <image :href="'data:image/jpeg;base64,'+sample.jpeg" :width="sample.width" :height="sample.height"/>
          <g v-if="show">
            <g v-for="(box,i) in boxes" :key="i">
              <rect :x="box.x" :y="box.y" :width="box.width" :height="box.height" fill="none" stroke="#37ffbd" vector-effect="non-scaling-stroke" stroke-width="2"/>
              <text :x="Math.max(0,box.x)" :y="Math.max(fontSize,box.y-2)" :font-size="fontSize" fill="white" paint-order="stroke" stroke="#102633" :stroke-width="fontSize/5">{{box.className}}</text>
            </g>
          </g>
        </svg>
        <p>{{sample.name}} · {{sample.total}} 个框{{sample.total>500?'（显示前 500 个）':''}}　{{sample.reason}}</p>
      </template>
      <nav v-if="count(split)">
        <el-button size="small" :disabled="!index||busy" @click="index--;load()">上一张</el-button>
        <span>{{index+1}} / {{count(split)}}</span>
        <el-button size="small" :disabled="index+1>=count(split)||busy" @click="index++;load()">下一张</el-button>
      </nav>
    </div>
  </details>
</template>
<script setup>
import {computed,ref,onBeforeUnmount} from 'vue'
import request from '../../../api/request'
import {trainingApi} from '../../../api/ai'
const props=defineProps({draft:Number,project:Number,asset:Number,counts:Object})
const names={train:'训练集',val:'验证集',test:'测试集',flat:'未分组'}
const expanded=ref(false),show=ref(true),split=ref('train'),index=ref(0),sample=ref(),items=ref([]),busy=ref(false),error=ref('')
const count=key=>props.draft?items.value.filter(r=>(r.split||'flat')===key).length:props.counts?.[key]||0
const groups=computed(()=>Object.keys(names).filter(count))
const fontSize=computed(()=>Math.max(5,Math.min(22,sample.value.width/25)))
const boxes=computed(()=>sample.value.boxes.map(b=>({...b,x:(b.cx-b.w/2)*sample.value.width,
  y:(b.cy-b.h/2)*sample.value.height,width:b.w*sample.value.width,height:b.h*sample.value.height})))
let serial=0
async function load(){
  const id=++serial
  error.value='';busy.value=true;sample.value=null
  try{
    if(props.draft&&!items.value.length){
      const {data}=await trainingApi.annotateSamples(props.draft)
      if(id!==serial)return
      items.value=data.samples
    }
    if(!groups.value.length){error.value='暂无可预览的 YOLO 图片，请先完成导入或格式转换。';return}
    if(!count(split.value))split.value=groups.value[0]
    const entry=items.value.filter(r=>(r.split||'flat')===split.value)[index.value]
    const endpoint=props.draft?'/ai/training/datasets/'+props.draft+'/annotate/preview/'+encodeURIComponent(entry.stem)
      :'/ai/projects/'+props.project+'/builds/quality/'+props.asset+'/'+split.value+'/'+index.value
    const {data}=await request.get(endpoint)
    if(id===serial)sample.value=data
  }catch(e){if(id===serial)error.value=e.response?.data?.message||'无法预览，请检查权限和图片。'}
  finally{if(id===serial)busy.value=false}
}
function toggle(e){
  expanded.value=e.target.open
  if(expanded.value)load()
  else{serial++;sample.value=null}
}
onBeforeUnmount(()=>{serial++})
</script>
<style scoped>
.samples{margin:8px 0;max-width:100%;font-size:13px;overflow-wrap:anywhere}
summary{color:var(--el-color-primary);cursor:pointer}label{display:inline-block;margin:6px 12px 6px 0}
select{padding:4px;border-radius:4px;color:inherit;border:1px solid var(--el-border-color);background:var(--el-bg-color)}
svg{display:block;width:100%;max-height:290px;background:#132435;border-radius:6px}
nav{display:flex;align-items:center;justify-content:space-between}p{margin:4px 0}
</style>
