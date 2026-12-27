<template>
  <section class="shelf">
    <div class="filters">
      <h2>选择应用</h2>
      <el-input v-model="text" clearable aria-label="搜索应用" placeholder="按名称搜索"/>
      <el-select v-model="source" aria-label="选择来源">
        <el-option v-for="s in ['全部来源','收到的应用','自己发布','标准应用']" :key="s" :value="s"/>
      </el-select>
    </div>
    <p>先选择一个已发布版本，再为盒子分配路数。每路可同时运行一份该应用。</p>
    <el-alert v-if="missing" title="原版本不在当前可用列表中，请检查项目、授权和设备构建状态，或重新选择版本。" type="warning" :closable="false"/>
    <div class="cards" v-if="entries.length">
      <article v-for="a in entries" :key="key(a)" :class="{picked:key(a)===picked}">
        <small>{{origin(a)}}　·　V{{a.Version}}</small>
        <b>{{a.Name}}</b>
        <p>{{a.Models.length}} 个模型　·　{{a.Chip}}</p>
        <el-button :type="key(a)===picked?'primary':'default'" :disabled="disabled" @click="$emit('select',a)">
          {{key(a)===picked?'继续下发':'选择此版本'}}
        </el-button>
      </article>
    </div>
    <el-button v-if="filtered.length>entries.length" text type="primary" @click="limit+=6">查看更多版本（剩余 {{filtered.length-entries.length}}）</el-button>
    <el-empty v-if="!entries.length" :image-size="58" :description="apps.length?'没有匹配的应用':'还没有可下发的版本，请联系服务商分发应用或先完成发布和构建'">
      <el-button v-if="apps.length" @click="text='';source='全部来源'">清空筛选</el-button>
    </el-empty>
  </section>
</template>
<script setup>
import {computed,ref} from 'vue'
import {key} from './catalog'
const props=defineProps({apps:Array,picked:String,missing:Boolean,disabled:Boolean})
defineEmits(['select'])
const text=ref(''),source=ref('全部来源'),limit=ref(6)
const origin=a=>a.Policy?'收到的应用':a.ID.startsWith('p5-native-')?'标准应用':'自己发布'
const filtered=computed(()=>props.apps.filter(a=>(source.value==='全部来源'||origin(a)===source.value)&&a.Name.toLowerCase().includes(text.value.trim().toLowerCase()))
  .sort((a,b)=>Number(key(b)===props.picked)-Number(key(a)===props.picked)||b.Version-a.Version))
const entries=computed(()=>filtered.value.slice(0,limit.value))
</script>
<style scoped>
.shelf{margin-bottom:22px;padding-bottom:16px;border-bottom:1px solid var(--el-border-color)}
.filters{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
h2{font-size:18px;margin:0 auto 0 0}.el-input{width:190px}.el-select{width:144px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(215px,100%),1fr));gap:12px}
article{padding:14px;border:1px solid var(--el-border-color);border-radius:10px;overflow-wrap:anywhere;display:flex;flex-direction:column;align-items:flex-start}
article.picked{border-color:var(--el-color-primary);background:var(--el-color-primary-light-9)}
b{font-size:15px;margin-top:6px;flex:1}small,p{color:var(--el-text-color-regular);font-size:13px}
</style>
