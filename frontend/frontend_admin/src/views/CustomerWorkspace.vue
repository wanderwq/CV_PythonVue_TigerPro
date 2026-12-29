<template>
  <main class="workspace" :aria-busy="busy">
    <header>
      <div class="title">
        <h1>{{ organization }}</h1>
        <el-tag v-if="workspace" :type="workspace.active ? 'success' : 'warning'">
          {{ workspace.active ? '套餐已生效' : workspace.until ? '套餐已到期' : '待激活' }}
        </el-tag>
      </div>
      <div class="actions">
        <span v-if="expiry">{{ expiry }} 到期</span>
        <router-link :to="license()">套餐与用量</router-link>
        <el-button text :loading="busy" @click="refresh" aria-label="刷新工作区"><el-icon><Refresh /></el-icon></el-button>
      </div>
    </header>

    <section v-if="!workspace" class="panel" role="status">
      <el-skeleton v-if="busy" :rows="3" animated />
      <template v-else>
        <h2>暂时无法读取工作区</h2>
        <p>请检查网络并重试。套餐和项目状态仍未确认。</p>
        <el-button type="primary" @click="refresh">重新加载</el-button>
      </template>
    </section>

    <section v-else-if="!workspace.active" class="panel first">
      <el-icon class="symbol"><Key /></el-icon>
      <h2>{{ workspace.until ? '续费套餐，继续训练与下发' : '激活套餐，开始使用云平台' }}</h2>
      <p v-if="workspace.until">已下发的应用可以在盒子上继续运行。续费后可新增训练、激活设备、下发应用和增加路数。</p>
      <p v-else>请准备好服务商提供的套餐授权码。盒子上的设备注册码用于稍后激活盒子。</p>
      <router-link v-if="store.hasPerm('ai:edge:activate')" class="primary" :to="license(true)">
        {{ workspace.until ? '续费套餐' : '激活套餐' }} <el-icon><ArrowRight /></el-icon>
      </router-link>
      <p v-else>当前账号无权激活套餐，请联系客户管理员办理。</p>
      <p v-if="!workspace.until" class="hint">激活后，可直接使用现成应用，也可以自己训练模型。</p>
    </section>

    <template v-else>
      <div class="heading">
        <h2>今天想做什么？</h2>
        <span v-if="projects.length === 1 && project" class="single"><el-icon><FolderOpened /></el-icon>{{ project.name }}</span>
      </div>

      <el-alert v-if="!project" type="info" :closable="false"
                :title="projects.length ? '请在页面顶部选择工作项目，后续操作会自动带入选择。'
                : workspace.unavailable === 'no-access' ? '当前账号还未加入项目，请联系项目负责人添加成员。'
                : '客户尚未创建项目，请联系有应用下发或项目创建权限的负责人进入首页。'" />

      <div v-if="intent" class="panel actions">
        <span v-if="intent.unavailable">原链接的项目不可访问，请核对工作组织和项目权限。</span>
        <router-link v-else :to="intent.target" @click="dismissIntent">继续前往{{ intent.label }} →</router-link>
        <el-button text @click="dismissIntent">忽略</el-button>
      </div>
      <section v-if="project && (draft || project.orders || project.running)" class="panel pending">
        <h3>继续办理</h3>
        <router-link v-if="draft" :to="resume">
          <span>应用下发草稿 · 已选版本 V{{ draft.version }}</span><b>继续上次操作 →</b>
        </router-link>
        <router-link v-if="project.orders" :to="target('edgeDevices')">
          <span>有 {{ project.orders }} 笔盒子订单等待完成</span><b>查看订单 →</b>
        </router-link>
        <router-link v-if="project.running" :to="target('aiBuilds')">
          <span>有 {{ project.running }} 条训练或构建记录正在排队或处理</span><b>查看进度 →</b>
        </router-link>
      </section>

      <div class="paths">
        <section class="panel">
          <el-icon class="symbol"><Grid /></el-icon>
          <h2>使用现成应用</h2>
          <p>选择收到的应用或已发布的版本，指定盒子和路数，核对授权后下发。</p>
          <router-link v-if="project?.manage && store.hasPerm('ai:edge:deliver')" class="primary" :to="target('edgeDeploy')">
            选择应用 <el-icon><ArrowRight /></el-icon>
          </router-link>
          <p v-else-if="project" class="hint">当前账号仅可查看，请联系有下发权限的项目负责人。</p>
        </section>
        <section class="panel">
          <el-icon class="symbol"><TrendCharts /></el-icon>
          <h2>自己训练模型</h2>
          <p>上传数据或选择已有的数据版本，训练后检查效果，用模板制作应用。</p>
          <router-link v-if="canTrain && project?.manage && store.hasPerm('ai:training:add')" class="primary" :to="target('aiBuilds')">
            开始训练 <el-icon><ArrowRight /></el-icon>
          </router-link>
          <p v-else-if="project" class="hint">请联系有训练权限的项目负责人提交训练。</p>
        </section>
      </div>

      <section v-if="project" class="panel next">
        <h3>当前项目 · {{ project.name }}</h3>
        <nav aria-label="当前项目快捷入口">
          <router-link v-if="store.hasPerm('ai:edge:list')" :to="target('v5Health')">首次安装与设备自检</router-link>
          <router-link :to="target('edgeDevices')">激活或查看盒子</router-link>
          <router-link :to="target('edgeTasks')">查看任务状态</router-link>
          <router-link v-if="store.hasPerm('ai:edge:operate')" :to="target('v5Events')">处理项目告警</router-link>
          <router-link v-if="canTrain" :to="target('aiBuilds')">
            训练与构建记录 {{ project.builds }} 条{{ project.failed ? ' · 未完成 ' + project.failed + ' 条' : '' }}
          </router-link>
          <router-link v-if="canTrain" :to="target('aiProjects')">项目中心</router-link>
        </nav>
        <p class="hint">安装完成后，请在现场登录盒子的边缘平台，添加摄像头、创建任务并启动检测。</p>
      </section>
    </template>
  </main>
</template>

<script setup>
import { computed, inject, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import request from '../api/request'
import { useUserStore } from '../store/user'
import { preferredProject, rememberProject } from './ai/projects/history'
import { forgetIntent, loadIntent } from './ai/projects/resume'
import { readDraft } from './ai/edge/delivery'
import { formatExpiry } from './ai/accountUsage.js'

const store = useUserStore()
const route = useRoute()
const homeProjects = inject('customerHomeProjects', ref([]))
const customer = store.contextOrgId
const organization = store.contexts.find(c => c.orgId === customer)?.orgName || '我的工作区'
const canTrain = store.hasPerm('ai:training:list')
const workspace = ref(null)
const busy = ref(false)
const pid = ref(null)
const projects = computed(() => workspace.value?.projects || [])
const project = computed(() => projects.value.find(p => p.id === pid.value))
const dismissed = ref(false)
const intent = computed(() => dismissed.value ? null : loadIntent(store, projects.value, project.value))
function dismissIntent() {
  forgetIntent(store)
  dismissed.value = true
}
const expiry = computed(() => formatExpiry(workspace.value?.until))
const draft = computed(() => project.value?.manage && store.hasPerm('ai:edge:deliver')
  ? readDraft(store, customer, pid.value) : null)

function license(activate = false) {
  return { name:'edgeLicenses', query:{ customer, ...(activate && { activate:'1' }) } }
}
function target(name) {
  return { name, query:{ customer, project:pid.value } }
}
const resume = computed(() => {
  const { app, version } = draft.value
  return { name:'edgeDeploy', query:{customer, project:pid.value, app, version, resume:'1'} }
})
function selectProject() {
  const explicit = projects.value.find(p => String(p.id) === route.query.project)
  pid.value = (explicit || preferredProject(store, projects.value))?.id
  if (explicit) rememberProject(store, explicit.id, 0)
}
watch(() => route.query.project, selectProject)
async function refresh() {
  if (busy.value) return
  busy.value = true
  try {
    const { data } = await request.post('/ai/projects/accounts/' + customer + '/workspace')
    workspace.value = data
    homeProjects.value = data.active ? data.projects : []
    selectProject()
  } catch {
    workspace.value = null
    homeProjects.value = []
  } finally {
    busy.value = false
  }
}
onMounted(refresh)
</script>

<style scoped>
.workspace {
  display:grid; gap:22px; grid-template-columns:minmax(0,1fr); margin:6px auto; max-width:1180px;
  color:var(--el-text-color-primary); --link:#165cba; --sub:#536980; font-size:15px; line-height:1.6;
}
html.dark .workspace { --link:#86baff; --sub:#bbcedf }
header,.title,.actions,.heading,nav,.pending a { display:flex; flex-wrap:wrap; align-items:center; gap:14px }
header,.heading,.pending a { justify-content:space-between }
header { border-bottom:1px solid var(--el-border-color); padding-bottom:18px }
h1,h2,h3,p { margin:0; overflow-wrap:anywhere }
h1 { font-size:26px; font-weight:650 }
h2 { font-size:22px; line-height:1.4; font-weight:650 }
h3 { font-size:17px }
p { margin:10px 0 20px; color:var(--sub) }
a { text-decoration:none; color:var(--link); font-weight:550 }
a:hover { text-decoration:underline }
.actions,.single { color:var(--sub); font-size:14px }
.single { display:flex; gap:8px; align-items:center; overflow-wrap:anywhere; min-width:0 }

.panel { border:1px solid var(--el-border-color-light); background:var(--el-bg-color); border-radius:12px; padding:24px }
.first { padding:clamp(24px,5vw,66px); text-align:center }
.first h2 { font-size:clamp(22px,2.3vw,30px) }
.first p { max-width:620px; margin:14px auto 24px }
.paths { display:grid; gap:18px; grid-template-columns:repeat(2,minmax(0,1fr)) }
.paths section { display:flex; flex-direction:column; align-items:flex-start }
.symbol { background:var(--el-color-primary-light-9); color:var(--link); border-radius:10px; width:46px; height:46px; font-size:24px; margin-bottom:18px }
.primary { background:#145ed8; display:inline-flex; gap:8px; align-items:center; color:#fff; padding:10px 20px; border-radius:7px; margin-top:auto }
.primary:hover { text-decoration:none; background:#104da7 }
.hint { color:var(--sub); font-size:14px; margin:14px 0 0 }
.first .hint { margin:20px auto 0 }
.next nav { gap:12px 28px; margin-top:12px }
.pending a { font-size:14px; padding-top:7px; color:var(--sub) }
.pending b { color:var(--link); font-weight:550 }
@media (max-width:850px) {
  .paths { grid-template-columns:minmax(0,1fr) }
  .workspace { gap:16px }
  .panel { padding:18px }
  h1,h2 { font-size:20px }
}
</style>
