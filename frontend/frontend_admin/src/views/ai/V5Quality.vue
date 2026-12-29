<template>
  <main class="quality" v-loading="loading">
    <div class="q-row">
      <h2>应用商城与质量</h2>
      <el-select aria-label="当前项目" placeholder="选择项目" filterable :model-value="project?.id" @change="id=>navigate(tab,id)">
        <el-option v-for="p in projects" :key="p.id" :value="p.id" :label="p.name+' · #'+p.id"/>
      </el-select>
      <el-button @click="reload">刷新</el-button>
    </div>
    <el-alert v-if="failed" type="error" :title="failed" :closable="false"/>
    <el-empty v-else-if="!loading&&!project" :description="projects.length?'请选择有权限的项目':'暂无可访问的项目，请先在首页选择使用方式'">
      <router-link to="/index">返回首页</router-link>
    </el-empty>
    <template v-if="project">
      <p v-if="!roles.market&&(!route.query.tab||route.query.tab==='market')" class="q-hint">当前身份没有应用下发权限，无法查看商城。请联系管理员开通，或使用下方已授权的功能。</p>
      <el-tabs :model-value="tab" @update:model-value="name=>navigate(name,project.id)">
        <el-tab-pane v-for="t in tabs" :key="t.id" :name="t.id" :label="t.label"/>
      </el-tabs>
      <component :is="active" :key="project.id+'-'+tab+'-'+generation" :project="project" :roles="roles"
                 :base="'/ai/v5/quality/'+project.id" @navigate="(next,key)=>navigate(next,project.id,key)"/>
    </template>
  </main>
</template>
<script setup>
import {computed,ref,watch} from 'vue'
import {useRouter,useRoute} from 'vue-router'
import request from '../../api/request'
import {useUserStore} from '../../store/user'
import {preferredProject,rememberProject} from './projects/history'
import Market from './quality/Market.vue'
import Annotations from './quality/Annotations.vue'
import Reports from './quality/Reports.vue'
import Compatibility from './quality/Compatibility.vue'

const user=useUserStore(), route=useRoute(), router=useRouter()
const loading=ref(false),failed=ref(''),projects=ref([]),roles=ref({}),generation=ref(0)
const project=computed(()=>route.query.project==null?preferredProject(user,projects.value):
  projects.value.find(p=>String(p.id)===route.query.project))
const tabs=computed(()=>[
  {id:'market',label:'应用商城',component:Market},{id:'annotations',label:'辅助标注',component:Annotations},
  {id:'evaluation',label:'业务评测',component:Reports},{id:'compat',label:'编排检查',component:Compatibility}
].filter(t=>roles.value[t.id]))
const tab=computed(()=>tabs.value.find(t=>t.id===route.query.tab)?.id||tabs.value[0]?.id)
const active=computed(()=>tabs.value.find(t=>t.id===tab.value)?.component)
function navigate(next,id,key){
  rememberProject(user,id,0)
  router.push({name:'v5Quality',query:{project:id,tab:next,key}})
}
async function reload(){
  const stamp=++generation.value
  loading.value=true
  projects.value=[]
  failed.value=''
  try{
    const {data}=await request.get('/ai/v5/quality/projects')
    if(stamp!==generation.value)return
    roles.value=data.roles
    projects.value=data.projects
  }catch(error){
    if(stamp===generation.value)failed.value=error.response?.status===403
      ?'当前身份无权访问商城与质量功能，请切换工作组织或联系管理员开通权限。'
      :'无法读取项目列表，请检查连接后刷新。'
  }
  finally{if(stamp===generation.value)loading.value=false}
}
watch(()=>user.contextRevision,reload,{immediate:true})
</script>
<style scoped>
.quality{padding:clamp(12px,2vw,26px);background:var(--el-bg-color);border-radius:12px;min-height:340px;color:var(--el-text-color-primary);font-size:14px;line-height:1.65}
h2{font-size:21px;margin:0 auto 0 0}
.quality :deep(.q-row){display:flex;flex-wrap:wrap;align-items:center;gap:10px;margin-bottom:14px}
.quality :deep(.q-row>.el-select){width:min(280px,100%)}
.quality :deep(.q-row>.el-button){margin:0}
.quality :deep(.q-grid){display:grid;gap:16px;grid-template-columns:repeat(auto-fit,minmax(min(320px,100%),1fr))}
.quality :deep(.q-panel){border:1px solid var(--el-border-color);padding:16px;border-radius:12px;min-width:0;margin-bottom:14px;overflow-wrap:anywhere}
.quality :deep(.q-panel>h3){margin:0 0 10px;font-size:16px}
.quality :deep(.q-hint){color:var(--el-text-color-regular);font-size:13px}
.quality :deep(.q-metrics){display:flex;flex-wrap:wrap;gap:12px 24px;padding:12px 0}
.quality :deep(.q-metrics strong){display:block;font-size:18px;font-variant-numeric:tabular-nums}
.quality :deep(.q-warn){color:var(--el-color-danger)}
.quality :deep(summary){cursor:pointer;color:var(--el-color-primary)}
.quality :deep(pre){max-height:360px;overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere;background:var(--el-fill-color-light);padding:12px;border-radius:6px}
</style>
