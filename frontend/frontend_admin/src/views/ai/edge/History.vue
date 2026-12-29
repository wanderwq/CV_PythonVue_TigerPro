<template>
  <el-table :data="events.slice((page-1)*8,page*8)" empty-text="暂无操作记录">
    <el-table-column label="时间" min-width="174"><template #default="{row}">{{new Date(row.Time*1000).toLocaleString('zh-CN',{hour12:false})}}</template></el-table-column>
    <el-table-column label="操作" min-width="158"><template #default="{row}">{{labels[row.Action]}} {{row.Offline?'· 离线':''}}</template></el-table-column>
    <el-table-column label="变动" min-width="220"><template #default="{row}">{{row.Name}} {{delta(row)}}
      <details v-if="row.Rows">
        <summary>已下发 {{row.Count}} 台，跳过 {{row.Rows.length-row.Count}} 台</summary>
        <div v-for="item in row.Rows" :key="item.Device">{{item.Name}} · {{item.Accepted?item.Current+' → '+item.Streams+' 路':item.Reason}}</div>
      </details></template></el-table-column>
    <el-table-column label="操作人 ID" prop="Actor" width="104"/>
    <el-table-column label="请求号" prop="Request" min-width="126" show-overflow-tooltip/>
  </el-table>
  <el-pagination v-if="events.length>8" v-model:current-page="page" layout="prev,pager,next" :total="events.length" :page-size="8"/>
</template>
<script setup>
import {ref, watch} from 'vue'
import {labels,fields} from './catalog.js'
import {formatExpiry} from '../accountUsage.js'
const props=defineProps({events:{type:Array,required:true}})
const page=ref(1)
watch(()=>props.events.length,()=>page.value=1)
function delta(row){
  if(row.Action==='activate'){
    const changes=fields.filter(([k])=>row.Added?.[k]).map(([k,name,unit])=>
      name+(row.Added[k]===-1?'无限制':' +'+row.Added[k]+unit))
    return ['续期 '+row.Months+' 个月，至 '+(formatExpiry(row.Until)||'—'),...changes].join(' · ')
  }
  return fields.filter(([k])=>row.Delta[k]).map(([k,name])=>name+' '+(row.Delta[k]>0?'+':'')+row.Delta[k]).join(' · ')||'—'
}
</script>
<style scoped>summary{cursor:pointer;color:var(--el-color-primary)}</style>
