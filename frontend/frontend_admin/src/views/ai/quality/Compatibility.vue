<template>
  <section v-loading="loading">
    <div class="q-row">
      <el-select v-model="selected" placeholder="请选择已保存的版本" aria-label="应用版本" filterable @change="inspect">
        <el-option v-for="v in versions" :key="v.id" :value="v.id" :label="v.name+' · V'+v.version"/>
      </el-select>
      <el-button :disabled="!selected" @click="inspect">重新检查</el-button>
      <router-link :to="{name:'publications',query:{project:project.id,version:selected}}">返回模板与发布</router-link>
      <router-link :to="{name:'aiPipeline',query:{project:project.id}}">高级编排</router-link>
    </div>
    <p class="q-hint">检查已保存的编排、类别、模型、构建与参数。此处不启动任务，不触发告警或外发图片。设备可用路数与算力以下发预检为准。</p>
    <el-empty v-if="!versions.length&&!loading" description="本项目暂无可检查的编排版本。先使用模板保存应用，再检查盒端能否运行。"/>
    <template v-if="result">
      <el-alert :type="result.problems.length?'error':'success'" :closable="false"
        :title="result.problems.length?'存在 '+result.problems.length+' 项阻塞，请先修复':result.published?'已发布版本的执行清单匹配':'编排和依赖检查通过，尚需审核发布'"/>
      <ul v-if="result.problems.length"><li v-for="problem in result.problems" :key="problem">{{problem}}</li></ul>
      <div class="q-row" v-if="result.actions.length">
        <router-link v-if="has('build')" :to="{name:'aiBuilds',query:{project:project.id}}">构建 BM1684X 产物</router-link>
        <router-link v-if="has('grant')" :to="{name:'resources',query:{project:project.id}}">核实授权</router-link>
      </div>
      <h3>节点兼容性 · {{result.chip}}</h3>
      <el-table :data="result.nodes">
        <el-table-column prop="id" label="节点" min-width="140"/>
        <el-table-column prop="type" label="类型" min-width="145"/>
        <el-table-column label="盒端检查" min-width="250"><template #default="{row}">
          <span :class="{'q-warn':!row.supported||row.problems.length}">{{ row.problems.join(' · ')||(!row.supported?'暂不支持':'支持此节点类型') }}</span>
        </template></el-table-column>
      </el-table>
      <article class="q-panel" v-if="result.execution">
        <h3>可执行清单 · {{ result.execution.runtime }}</h3>
        <p>{{ result.execution.models.length }} 个逻辑模型 · 每路运行一份应用 · 摄像头与任务由现场配置</p>
        <p v-for="d in result.execution.dependencies" :key="d.id">{{ d.model }} · V{{d.version}} · 构建 #{{d.build}} · {{d.precision}}</p>
        <p>执行清单摘要　{{result.digest}}</p>
        <details><summary>查看执行顺序和依赖清单</summary><pre>{{ result.execution }}</pre></details>
      </article>
      <details><summary>现场可调参数与边界</summary><pre>{{result.fields}}</pre></details>
    </template>
    <p v-if="roles.market" class="q-hint">原生组合应用按专用执行清单核对。外接 VLM 必须在盒端明确授权，未执行的分支不能计为复核通过。
      <el-button link type="primary" @click="$emit('navigate','market')">查看商城清单</el-button>
    </p>
  </section>
</template>
<script setup>
import {ref,onMounted} from 'vue'
import request from '../../../api/request'
const props=defineProps({base:String,project:Object,roles:Object})
defineEmits(['navigate'])
const versions=ref([]),loading=ref(false),selected=ref(),result=ref()
const has=kind=>result.value.actions.some(a=>a.kind===kind)
async function inspect(){
  loading.value=true
  result.value=null
  try{result.value=(await request.get(props.base+'/compat/'+selected.value,{timeout:60000})).data}
  finally{loading.value=false}
}
onMounted(async()=>{
  loading.value=true
  try{
    versions.value=(await request.get('/ai/projects/'+props.project.id+'/publications')).data.versions
    if(versions.value.length===1){selected.value=versions.value[0].id;await inspect()}
  }finally{loading.value=false}
})
</script>
