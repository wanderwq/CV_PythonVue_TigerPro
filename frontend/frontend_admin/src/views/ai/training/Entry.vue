<script setup>
import {ref,onMounted} from 'vue'
import {useRouter,useRoute} from 'vue-router'
import {useUserStore} from '../../../store/user'
import request from '../../../api/request'
import {preferredProject,rememberProject} from '../projects/history'
import Training from './index.vue'
const user=useUserStore(),route=useRoute(),router=useRouter()
const projects=ref([]),loading=ref(false)
function open(item){
  rememberProject(user,item.id)
  router.replace({path:route.path,query:{...route.query,project:item.id}})
}
onMounted(async()=>{
  if(!user.customer || route.query.project)return
  loading.value=true
  try{
    const {data}=await request.get('/ai/projects/accounts')
    projects.value=data.customers.find(c=>c.id===user.contextOrgId)?.projects||[]
    const existing=preferredProject(user,projects.value)
    if(existing)open(existing)
  }finally{loading.value=false}
})
</script>
<template>
  <Training v-if="!user.customer || route.query.project"/>
  <el-card v-else v-loading="loading">
    <h2>选择工作项目</h2><p>数据集、标注和训练记录会保存在所选项目中。</p>
    <el-button v-for="p in projects" :key="p.id" @click="open(p)">{{p.name}}</el-button>
    <el-empty v-if="!loading&&!projects.length" description="暂无可用项目，请联系企业管理员"/>
  </el-card>
</template>
