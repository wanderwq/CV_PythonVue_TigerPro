<script setup>
import {computed} from 'vue'
import {changeMode,previewQuestion,questionIssue,renameVariable} from './reviewQuestion.js'
const props=defineProps({modelValue:{type:Object,required:true},locked:Boolean})
const emit=defineEmits(['update:modelValue'])
const value=computed(()=>props.modelValue)
const mode=computed(()=>value.value.variables?'choices':value.value.editable?'free':'fixed')
const issue=computed(()=>questionIssue(value.value))
function update(next){
  if(!props.locked)emit('update:modelValue',next)
}
function setMode(next){
  if(next!==mode.value)update(changeMode(value.value,next))
}
function setOptions(index,text){
  const variables=value.value.variables.map((v,i)=>i===index?{...v,options:text.split(/[,，、]/u)}:v)
  update({...value.value,variables})
}
function add(){
  const {variables,question}=value.value
  const name=['区域','目标','颜色'].find(n=>!variables.some(v=>v.name===n))
  const options={区域:['警戒区','出入口'],目标:['行人','车辆'],颜色:['红色','黄色']}[name]
  const token='{'+name+'}'
  update({...value.value,variables:[...variables,{name,options}],question:question.includes(token)?question:question+token})
}
function remove(index){
  const {variables,question}=value.value, v=variables[index]
  update({...value.value,variables:variables.filter((_,i)=>i!==index),question:question.replace('{'+v.name+'}',v.options[0])})
}
</script>

<template>
  <div class="question-editor">
    <el-radio-group :model-value="mode" :disabled="locked" aria-label="复核问题编辑权限" @change="setMode">
      <el-radio value="fixed">固定问题</el-radio>
      <el-radio value="choices">仅允许选择选项</el-radio>
      <el-radio value="free">允许修改全文</el-radio>
    </el-radio-group>
    <el-input :model-value="value.question" aria-label="复核问题" :disabled="locked" maxlength="240" show-word-limit
      placeholder="例如，画面中是否有人进入警戒区？" @update:model-value="question=>update({...value,question})"/>
    <template v-if="mode==='choices'">
      <p>用花括号标出现场可选的内容，例如「是否有人进入{区域}？」。每个变量只写一次，选项用逗号分隔，首项为默认值。</p>
      <div v-for="(item,i) in value.variables" :key="i" class="variable">
        <el-input :model-value="item.name" :aria-label="'变量名称 '+(i+1)" :disabled="locked" maxlength="12" placeholder="变量名称"
          @update:model-value="name=>update(renameVariable(value,i,name))"/>
        <el-input :model-value="item.options.join(',')" :aria-label="'选项 '+(i+1)" :disabled="locked" placeholder="警戒区,出入口"
          @update:model-value="text=>setOptions(i,text)" @change="text=>setOptions(i,text.split(/[,，、]/u).map(s=>s.trim()).join(','))"/>
        <el-button v-if="!locked && value.variables.length>1" text type="danger" @click="remove(i)">移除</el-button>
      </div>
      <div v-if="!locked">
        <el-button v-if="value.variables.length<3" plain size="small" @click="add">添加变量</el-button>
        <small> 最多 3 个变量，每个 2 至 12 个选项。切换模式会将变量替换成默认值。</small>
      </div>
      <p v-if="!issue" class="preview"><strong>默认问题</strong>　{{previewQuestion(value)}}</p>
    </template>
    <p v-if="issue" class="issue" role="alert">{{issue}}</p>
  </div>
</template>

<style scoped>
.question-editor{display:grid;gap:8px;min-width:0}
.question-editor p,.question-editor small{margin:0;line-height:1.6;overflow-wrap:anywhere}
.variable{display:flex;gap:8px;align-items:center}
.variable .el-input:first-child{flex:0 0 26%}
.preview{border-left:3px solid var(--el-color-primary);padding:5px 9px;background:var(--el-bg-color)}
.question-editor .issue{color:var(--el-color-danger)}
@media(max-width:600px){.variable{flex-wrap:wrap}.variable .el-input:first-child{flex-basis:100%}.variable .el-input{flex:1}}
</style>
