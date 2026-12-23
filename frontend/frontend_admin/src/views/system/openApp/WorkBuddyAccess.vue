<template>
  <div class="skill-actions">
    <el-button type="primary" plain :icon="Download" :loading="downloading" @click="downloadSkill">
      下载 WorkBuddy Skill v{{ skillVersion }}
    </el-button>
    <el-button v-permission="'system:openapp:add'" type="primary" :icon="Key"
               :disabled="!available.length" @click="open">
      一键生成 WorkBuddy 配置
    </el-button>
  </div>

  <el-dialog v-model="visible" :title="issued ? 'WorkBuddy 接入凭据已生成' : '生成 WorkBuddy 接入配置'"
             width="min(560px, 94vw)" append-to-body destroy-on-close
             :close-on-click-modal="false" :close-on-press-escape="!busy && !issued"
             :show-close="!busy && !issued" @closed="clear">
    <template v-if="issued">
      <p class="intro">
        <el-link type="primary" :disabled="downloading" @click="downloadSkill">下载接入包</el-link>
        后解压，在本机运行 <code>scripts/setup.command</code>，按提示分别粘贴以下两项。
      </p>
      <el-form label-position="top" @submit.prevent>
        <el-form-item label="App ID">
          <el-input readonly :model-value="issued.appId">
            <template #append>
              <el-button :icon="CopyDocument" aria-label="复制 App ID" @click="copy(issued.appId)">复制</el-button>
            </template>
          </el-input>
        </el-form-item>
        <el-form-item label="API Key">
          <el-input readonly type="password" show-password autocomplete="off" :model-value="issued.apiKey">
            <template #append>
              <el-button :icon="CopyDocument" aria-label="复制 API Key" @click="copy(issued.apiKey)">复制</el-button>
            </template>
          </el-input>
        </el-form-item>
      </el-form>
      <el-alert type="warning" :closable="false" show-icon
                title="密钥仅在本次显示，关闭后无法再次查看。请勿将密钥发到聊天窗口。" />
    </template>
    <template v-else>
      <p class="intro">将新建独立应用 <strong>{{ NAME }}</strong>，自动签发一把密钥并配置 {{ scopes.length }} 项权限。</p>
      <div class="scopes">
        <div v-for="(items, group) in groups" :key="group" class="scope-row">
          <strong>{{ group }}</strong>
          <div><code v-for="item in items" :key="item">{{ item }}</code></div>
        </div>
      </div>
      <el-alert v-if="problem || missing.length" type="error" :closable="false" show-icon
                :title="problem || '平台缺少必要权限，请核对接口目录'" :description="missing.join('、')" />
      <el-alert v-else type="warning" :closable="false" show-icon
                title="请仅用于可信工具"
                description="每把密钥均可将指定画面发送到云端，可能产生费用。分析记录按密钥隔离。只能修改和删除本密钥创建的数据集与模型。编排权限另含启动、发布和删除应用。" />
    </template>
    <template #footer>
      <el-button v-if="issued" type="primary" @click="visible = false">已保存，关闭</el-button>
      <el-button v-else-if="problem" type="primary" @click="showApps">查看开放应用</el-button>
      <template v-else>
        <el-button :disabled="busy" @click="visible = false">取消</el-button>
        <el-button type="primary" :loading="busy" :disabled="!!missing.length" @click="generate">确认生成</el-button>
      </template>
    </template>
  </el-dialog>
</template>

<script setup>
import { computed, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { CopyDocument, Download, Key } from '@element-plus/icons-vue'
import { openAppApi } from '../../../api/system'
import { downloadSkill, downloading, skillVersion } from '../../../utils/workbuddyDownload'
import groups from './workbuddyScopes.json'

const props = defineProps({ available: { type: Array, required: true } })
const emit = defineEmits(['show-apps'])
const NAME = 'WorkBuddy V2'
const APP_ID = 'workbuddy_v2'
const scopes = Object.values(groups).flat()
const missing = computed(() => scopes.filter(scope => !props.available.includes(scope)))
const visible = ref(false)
const busy = ref(false)
const issued = ref(null)
const problem = ref('')

function clear() {
  issued.value = null
  problem.value = ''
}

function open() {
  if (busy.value || visible.value) return
  clear()
  visible.value = true
}

function showApps() {
  visible.value = false
  emit('show-apps')
}

async function generate() {
  if (busy.value || issued.value || problem.value || missing.value.length) return
  busy.value = true
  try {
    // A stable, unique ID prevents duplicate apps after a timeout or another tab's submission.
    const { data } = await openAppApi.add({
      name: NAME, appId: APP_ID, category: 'ai', scopes,
      qpsLimit: 20, dailyLimit: 10000, createKey: true, keyName: NAME
    })
    if (data?.appId !== APP_ID || !data.apiKey) {
      problem.value = '未收到完整凭据，请先检查应用列表，避免重复签发。'
      return
    }
    issued.value = { appId: data.appId, apiKey: data.apiKey }
    emit('show-apps')
  } catch (error) {
    problem.value = error.response?.status === 409
      ? '已存在 workbuddy_v2，原有权限和密钥未变。需要新密钥时请进入该应用的「详情」签发。'
      : '未能确认生成结果，请先检查应用列表，再决定是否重试。'
  } finally {
    busy.value = false
  }
}

async function copy(value) {
  try {
    await navigator.clipboard.writeText(value)
    ElMessage.success('已复制')
  } catch {
    ElMessage.warning('浏览器不允许自动复制，请在输入框内全选后复制。')
  }
}
</script>

<style scoped>
.skill-actions { display: flex; flex-wrap: wrap; gap: 10px; }
.skill-actions .el-button { margin: 0; }
.intro { margin: 0 0 16px; color: var(--el-text-color-regular); line-height: 1.7; }
.scopes { margin-bottom: 16px; padding: 4px 14px; border: 1px solid var(--el-border-color-light); border-radius: 8px; }
.scope-row { display: flex; flex-wrap: wrap; gap: 8px; padding: 10px 0; }
.scope-row + .scope-row { border-top: 1px solid var(--el-border-color-lighter); }
.scope-row strong { line-height: 24px; font-weight: 500; }
.scope-row div { display: flex; flex: 1 1 240px; flex-wrap: wrap; gap: 6px; }
.scope-row code { font-size: 12px; color: var(--el-color-primary); background: var(--el-color-primary-light-9); padding: 4px 7px; border-radius: 4px; }
</style>
