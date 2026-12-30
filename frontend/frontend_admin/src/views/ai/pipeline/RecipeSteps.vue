<template>
  <el-button v-if="!spec.parts&&!locked" plain @click="convert">自定义物料与前置工序</el-button>
  <fieldset v-if="spec.parts" :disabled="locked">
    <legend>自定义包装 · 盒端 7.8.0 起</legend>
    <p>开箱后依次检查所选前置条件。没有前置要求的物料可换序。勾选重放后，返工开箱时须先取出再放回。</p>
    <div class="grid">
      <label v-for="(title,key) in fixed" :key="key">{{title}}
        <select :value="spec.labels[key]" @change="assign(key,$event.target.value)">
          <option value="">选择模型类别</option>
          <option v-for="v in options" :key="v">{{v}}</option>
        </select>
      </label>
    </div>
    <article v-for="(r,i) in spec.parts" :key="r.key" @dragover.prevent @drop.prevent="move(dragging,i)">
      <header><b :draggable="!locked" @dragstart="dragging=i" @dragend="dragging=null" title="拖动调整顺序">{{locked?'':'⠿ '}}物料 {{i+1}}</b>
        <button type="button" :disabled="!i||r.requires.includes(spec.parts[i-1]?.key)" @click="move(i)">上移</button>
        <button v-if="r.key!=='main'" type="button" :disabled="used(r)" @click="remove(i)">删除</button>
      </header>
      <div class="grid">
        <label>物料名称<input maxlength="20" :value="r.name" @change="patch(i,{name:$event.target.value.trim()})"></label>
        <label>模型编号 / 类别<select :value="spec.labels[r.key]" @change="assign(r.key,$event.target.value)">
          <option value="">选择模型类别</option>
          <option v-for="v in options" :key="v">{{v}}</option>
        </select></label>
        <label v-for="[k,title,min,max] in fields" :key="k">{{title}}
          <input type="number" :value="r[k]" :min="min" :max="max" @change="patch(i,{[k]:+$event.target.value})">
        </label>
      </div>
      <div class="line">前置条件
        <label v-for="p in spec.parts.slice(0,i).filter(x=>!x.optional)" :key="p.key">
          <input type="checkbox" :checked="r.requires.includes(p.key)" @change="patch(i,{requires:$event.target.checked?[...r.requires,p.key]:r.requires.filter(k=>k!==p.key)})">{{p.name}}
        </label>
        <span v-if="!r.requires.length">开箱即可</span>
        <label><input type="checkbox" :disabled="r.key==='main'||used(r)" :checked="r.optional" @change="patch(i,{optional:$event.target.checked})">选放</label>
        <label><input type="checkbox" :checked="r.repeat" @change="patch(i,{repeat:$event.target.checked})">返工须重放</label>
      </div>
    </article>
    <el-button v-if="!locked" :disabled="spec.parts.length>=8" @click="add">添加物料</el-button>
    <p>最多 8 种，每种占一个槽位。需要更多模型时，请在高级编排连接不同的检测模型，每个模型至少绑定一个类别。</p>
  </fieldset>
</template>
<script setup>
import {ElMessage} from 'element-plus'
import {computed,ref} from 'vue'
const props=defineProps({modelValue:Object,locked:Boolean,sources:Array})
const spec=computed(()=>props.modelValue)
const emit=defineEmits(['update:modelValue'])
const fields=[['qty','件数',1,12],['seconds','时限（秒）',1,3600],['stableMs','稳定（毫秒）',200,3000]]
const fixed={open:'开箱',closed:'合盖',label:'标签',empty:'可见空槽'}
const options=computed(()=>props.sources.flatMap(m=>m.labels.map(l=>m.id+'/'+l)))
const used=r=>spec.value.parts.some(p=>p.requires.includes(r.key))
function set(x){if(!props.locked)emit('update:modelValue',{...spec.value,...x})}
const part=(key,name,requires=[])=>({key,name,requires,qty:1,seconds:spec.value.stepSeconds,stableMs:spec.value.stableMs,repeat:false,optional:false})
function convert(){
  const {labels,order,optionalManual}=spec.value
  const a=part('main','主件'),b=part('kit','配件包',['main']),c=part('manual','说明书',['main'])
  c.optional=optionalManual
  if(order==='kit-first')c.requires.push('kit')
  if(order==='manual-first'&&!optionalManual)b.requires.push('manual')
  set({parts:order==='manual-first'?[a,c,b]:[a,b,c],schema:2,order:'either',optionalManual:false,
    labels:Object.fromEntries(Object.entries(labels).map(([k,v])=>[k,options.value.find(n=>n.endsWith('/'+v))||'']))})
}
function patch(i,x){set({parts:spec.value.parts.map((p,j)=>j===i?{...p,...x}:p)})}
function assign(k,v){set({labels:{...spec.value.labels,[k]:v}})}
const dragging=ref(null)
function move(i,target=i-1){
  if(props.locked||i==null||i===target||target<0)return
  const parts=[...spec.value.parts]
  parts.splice(target,0,...parts.splice(i,1))
  const prior=new Set()
  for(const p of parts){
    if(p.requires.some(k=>!prior.has(k)))return ElMessage.warning('请先调整前置条件，不能把物料放到它依赖的步骤之前。')
    prior.add(p.key)
  }
  set({parts})
}
function remove(i){
  const parts=[...spec.value.parts],labels={...spec.value.labels}
  delete labels[parts.splice(i,1)[0].key]
  set({parts,labels})
}
function add(){
  const {parts,labels}=spec.value
  let i=1
  while(labels['part'+i]!==undefined)i++
  const k='part'+i
  set({parts:[...parts,part(k,'物料'+i,['main'])],labels:{...labels,[k]:''}})
}
</script>
<style scoped>
fieldset{border:0;padding:4px 0;min-width:0;font-size:13px}
legend{font-weight:600}article{padding:12px;background:var(--el-fill-color-light);border-radius:8px;margin:10px 0}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(126px,1fr));gap:9px}
.grid label{display:grid;min-width:0;gap:5px}
select,input:not([type=checkbox]),button{min-width:0;background:var(--el-bg-color);color:var(--el-text-color-primary);border:1px solid var(--el-border-color);border-radius:4px;padding:7px}
header,.line{display:flex;align-items:center;flex-wrap:wrap;gap:9px;margin:7px 0}
b{margin-right:auto}b[draggable=true]{cursor:grab}button:disabled{opacity:.55}p{line-height:1.65;color:var(--el-text-color-secondary)}
</style>
