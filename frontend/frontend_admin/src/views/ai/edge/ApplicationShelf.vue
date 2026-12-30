<template>
  <section class="shelf">
    <div class="filters">
      <h2>选择应用</h2>
      <NativeComposition v-if="apps.some(a=>a.ID.startsWith('p5-native-vlm'))" :key="pid" :pid="pid" :apps="apps" :disabled="disabled" @refresh="$emit('refresh')"/>
      <el-input v-model="text" clearable aria-label="搜索应用" placeholder="按名称搜索"/>
      <el-select v-model="source" aria-label="选择来源">
        <el-option v-for="s in ['全部来源','收到的应用','自己发布','标准应用']" :key="s" :value="s"/>
      </el-select>
    </div>
    <p>先选择一个已发布版本，再为盒子分配路数。每路可同时运行一份该应用。</p>
    <el-alert v-if="missing" title="原版本不在当前可用列表中，请检查项目、授权和设备构建状态，或重新选择版本。" type="warning" :closable="false"/>
    <p v-if="drafts.length" class="sub">{{drafts.length}} 个草稿或待审版本暂时不能下发。<router-link :to="publication(drafts[0])">继续制作或查看审核</router-link></p>
    <div class="cards" v-if="entries.length">
      <article v-for="a in entries" :key="key(a)" :class="{picked:key(a)===picked}">
        <small>{{origin(a)}}　·　V{{a.Version}}</small>
        <b>{{a.Name}}</b>
        <p>{{summary(a)}}</p>
        <small>{{a.Models.length}} 个模型　·　{{a.Chip}}</small>
        <el-button link type="primary" @click="detail=a">查看效果与版本差异</el-button>
        <el-button :type="key(a)===picked?'primary':'default'" :disabled="disabled" @click="$emit('select',a)">
          {{key(a)===picked?'继续下发':'选择此版本'}}
        </el-button>
      </article>
    </div>
    <el-button v-if="filtered.length>entries.length" text type="primary" @click="limit+=6">查看更多版本（剩余 {{filtered.length-entries.length}}）</el-button>
    <el-dialog :model-value="!!detail" @close="detail=null" title="应用详情" width="min(536px,94vw)" align-center destroy-on-close>
      <div v-if="detail" class="description">
        <h3>{{detail.Name}} · V{{detail.Version}}</h3>
        <p>{{summary(detail)}}</p>
        <p v-if="detail.Contract.Runtime==='se7-review-v1'">需盒端 7.10.0 或以上版本。现场人员授权后，命中告警规则的画面才会送往指定节点。断网或超时无法完成复核。</p>
        <p v-if="detail.Contract.Runtime==='se7-review-v2'">每个任务可选不同条件。核对完整问题并在现场授权后，画面才会送往指定节点。断网或超时无法完成复核。</p>
        <p v-if="detail.Mix">复核条件为“{{detail.Mix.question}}”。仅在盒端现场授权后向指定节点发送候选帧。模型按账号去重。</p>
        <p>{{origin(detail)}}　·　适配 {{detail.Chip}}　·　{{detail.Models.join('、')}}</p>
        <ApplicationExample :key="pid+':'+key(detail)" :pid="pid" :app="detail">
        <figure v-if="!detail.ID.includes('native-vlm')">
          <svg viewBox="0 0 360 100" width="100%" role="img" aria-label="检测框与应用规则示意">
            <rect width="360" height="100" rx="6" fill="#18344c"/>
            <path d="M0 78 H360 M122 0 L0 96 M238 0 L360 96" stroke="#43758d" fill="none"/>
            <g v-for="x in (mode===3?3:2)" :key="x" :transform="'translate('+(x*80-12)+' 24)'">
              <circle cx="16" cy="13" r="7" fill="#bad0dd"/>
              <path d="M6 43 V29 Q16 18 26 29 V43 M12 40 V51 M20 40 V51" stroke-width="5" stroke="#bad0dd" fill="none"/>
              <rect width="32" height="56" :rx="detail.ID.includes('sam3-seg')?14:2" fill="#42daaf22" stroke="#65ebbb" stroke-width="2"/>
            </g>
            <path v-if="mode===2" d="M0 50 H360" stroke="#ffd269" stroke-width="2"/>
            <text x="14" y="17" fill="#93eed2" font-size="12">{{mode===4?'目标数量 2':mode===3?'聚集提醒':mode===2?'越线监测':'目标位置'}}</text>
          </svg>
          <figcaption>规则示意图，实际效果以模型和现场画面为准</figcaption>
        </figure>
        </ApplicationExample>
        <router-link v-if="published" :to="publication(published)">进入此版本，用自己的图片检查检测效果 →</router-link>
        <p v-if="detail.Contract.Confidence">默认置信度 {{detail.Contract.Confidence.Default}}% · 告警间隔 {{detail.Contract.Interval.Default}} 秒</p>
        <template v-if="previous"><h4>与可用版本 V{{previous.Version}} 相比</h4>
          <p v-for="v in versionChanges(detail,previous)" :key="v">{{v}}</p>
        </template>
        <p v-else>当前没有更早的可用版本。</p>
        <el-button type="primary" :disabled="disabled" @click="$emit('select',detail);detail=null">使用这个版本</el-button>
      </div>
    </el-dialog>
    <el-empty v-if="!entries.length" :image-size="58" :description="empty">
      <el-button v-if="apps.length || text || source!=='全部来源'" @click="text='';source='全部来源'">清空筛选</el-button>
    </el-empty>
  </section>
</template>
<script setup>
import {computed,ref,onMounted} from 'vue'
import {describeRelease,versionChanges} from './delivery'
import request from '../../../api/request'
import {useUserStore} from '../../../store/user'
import {key} from './catalog'
import ApplicationExample from './ApplicationExample.vue'
import NativeComposition from './NativeComposition.vue'
const summary=a=>a.Mix?'YOLO 与 SAM3 检测，'+a.Mix.vlm+' 复核。每个运行任务占 1 路。':describeRelease(a)
const props=defineProps({apps:Array,pid:Number,picked:String,missing:Boolean,disabled:Boolean})
defineEmits(['select','refresh'])
const user=useUserStore(),detail=ref(null),versions=ref([]),failed=ref(false)
const publication=v=>({name:'publications',query:{project:props.pid,version:v.id}})
const drafts=computed(()=>versions.value.filter(v=>!v.digest))
const mode=computed(()=>detail.value?.Contract?.Advanced?.Mode?.Default)
const published=computed(()=>versions.value.find(v=>v.digest&&'p5-'+v.app===detail.value?.ID&&v.version===detail.value?.Version))
const previous=computed(()=>props.apps.filter(a=>a.ID===detail.value?.ID&&a.Version<detail.value?.Version).sort((a,b)=>b.Version-a.Version)[0])
const empty=computed(()=>{
  if(text.value.trim())return '当前筛选条件没有匹配的应用，试试其他名称。'
  if(source.value==='收到的应用'||!props.apps.length&&!user.hasPerm('ai:resource:list'))return user.hasPerm('ai:resource:list')?'暂未收到可下发的应用，请联系服务商分发或检查授权期限。':'没有查看接收资源的权限，请联系客户管理员。'
  if(failed.value)return '未能核实发布记录，请刷新后重试。'
  if(source.value==='自己发布'&&!user.hasPerm('ai:pipeline:query'))return '没有查看发布版本的权限，请联系项目负责人。'
  if(drafts.value.length&&source.value!=='标准应用')return '当前仅有草稿或待审版本，请完成审核和发布。'
  return '还没有可用版本，请联系服务商或完成设备构建并发布。'
})
onMounted(async()=>{
  if(!user.hasPerm('ai:pipeline:query'))return
  try{versions.value=(await request.get('/ai/projects/'+props.pid+'/publications')).data.versions}
  catch{failed.value=true}
})
const text=ref(''),source=ref('全部来源'),limit=ref(6)
const origin=a=>a.Policy?'收到的应用':a.Mix?'自己发布':a.ID.startsWith('p5-native-')?'标准应用':'自己发布'
const filtered=computed(()=>props.apps.filter(a=>(source.value==='全部来源'||origin(a)===source.value)&&a.Name.toLowerCase().includes(text.value.trim().toLowerCase()))
  .sort((a,b)=>Number(key(b)===props.picked)-Number(key(a)===props.picked)||b.Version-a.Version))
const entries=computed(()=>filtered.value.slice(0,limit.value))
</script>
<style scoped>
.shelf{margin-bottom:22px;padding-bottom:16px;border-bottom:1px solid var(--el-border-color)}
.description{max-height:68dvh;overflow:auto;padding:0 4px}.description figure{margin:8px 0}.description figcaption{font-size:12px;color:var(--el-text-color-secondary)}article .el-button{margin:8px 0 0}
.filters{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
h2{font-size:18px;margin:0 auto 0 0}.el-input{width:190px}.el-select{width:144px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(215px,100%),1fr));gap:12px}
article{padding:14px;border:1px solid var(--el-border-color);border-radius:10px;overflow-wrap:anywhere;display:flex;flex-direction:column;align-items:flex-start}
article.picked{border-color:var(--el-color-primary);background:var(--el-color-primary-light-9)}
b{font-size:15px;margin-top:6px;flex:1}small,p{color:var(--el-text-color-regular);font-size:13px}
</style>
