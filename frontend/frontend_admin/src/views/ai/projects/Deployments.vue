<template>
  <div class="tools">
    <el-select style="width: 280px" v-model="version" placeholder="选择应用及固定版本" filterable>
      <el-option
        v-for="v in items.versions"
        :key="v.id"
        :value="v.id"
        :disabled="!!v.blocked"
        :label="v.name + ' · v' + v.version + ' (#' + v.id + ')' + (v.blocked ? ' · ' + v.blocked : '')"
      />
    </el-select>
    <CreateApplication v-if="!pipelineId" ref="creator" :project-id="pid" />
    <el-button v-if="!pipelineId" v-permission="'ai:pipeline:edit'" @click="creator.open()">创建应用</el-button>
    <el-button v-if="!pipelineId" :disabled="!version" @click="edit(selected)">编辑选中版本</el-button>
    <el-button v-if="!pipelineId" @click="router.push({ path: '/ai/applications', query: { project: pid } })">应用管理</el-button>
    <el-button @click="refresh">刷新实例</el-button>
  </div>
  <el-alert
    :closable="false"
    type="info"
    title="第一路用于试运行。空参数沿用节点设置，填写后覆盖该相机的检测节点。仅修改新增实例，其他应用保持运行。"
  />
  <div v-for="(c, i) in cameras" :key="i" class="tools">
    <b>{{ i === 0 ? '试运行' : '第 ' + (i + 1) + ' 路' }}</b>
    <el-select style="width: 172px" v-model="c.cameraId" filterable placeholder="选择相机">
      <el-option v-for="cam in options" :key="cam.id" :label="cam.name + ' #' + cam.id" :value="cam.id" />
    </el-select>
    <el-input-number v-model="c.conf" placeholder="置信度" :min="0" :max="1" :step="0.05" :precision="2" />
    <el-input-number v-model="c.sampleFps" placeholder="采样帧率" :min="0.5" :max="15" :step="0.5" />
    <RegionEditor v-if="c.cameraId" :camera-id="c.cameraId" v-model="c.region" />
    <el-button v-if="c.region" link @click="delete c.region">沿用区域</el-button>
    <el-button type="danger" link @click="cameras.splice(i, 1)">移除</el-button>
  </div>
  <div class="tools" v-loading="busy">
    <el-button @click="cameras.push({})" :disabled="cameras.length >= 16">添加相机</el-button>
    <el-button @click="act('check')" :disabled="!ready">1　预检 GPU</el-button>
    <el-button type="primary" plain :disabled="!pre.digest" @click="act('trial')">2　单路试运行</el-button>
    <el-button type="primary" :disabled="!trial || !pre.digest" @click="act('publish')"
      >3　确认并批量发布</el-button
    >
  </div>
  <p v-if="pre.digest">
    GPU {{ pre.gpu }} · 剩余预算 {{ pre.available }} MiB · 预估新增 {{ pre.estimate }} MiB · 当前负载
    {{ pre.load }}%
  </p>
  <el-table :data="items.bindings" empty-text="暂无部署实例">
    <el-table-column label="应用 / 相机" min-width="145"
      ><template #default="{ row }"
        >{{ items.versions.find((v) => v.pipelineId === row.pipeline)?.name }} · #{{ row.camera }}</template
      ></el-table-column
    >
    <el-table-column
      v-for="k in ['active', 'candidate']"
      :key="k"
      :label="k === 'active' ? '正式输出' : '试运行'"
      min-width="150"
      ><template #default="{ row }">
        <template v-if="row[k]">
          <el-button link type="primary" @click="view = row[k].key"
            >{{ versionLabel(row[k].version) }} · {{ row[k].running ? row[k].frames + ' 帧' : '已停止' }}</el-button
          >
          <div>{{ row[k].error }}</div>
        </template>
      </template></el-table-column
    >
    <el-table-column label="操作" min-width="260"
      ><template #default="{ row }">
        <el-button link v-if="row.candidate" @click="act('abort', row)">结束试运行</el-button>
        <el-button link type="primary" @click="feedback(row)">回流待标注</el-button>
        <el-button link v-if="row.previous && !row.candidate" type="warning" @click="act('rollback', row)"
          >恢复 {{ versionLabel(row.previous.version) }}</el-button
        >
        <el-button link type="danger" v-if="row.active" @click="act('stop', row)">停止正式实例</el-button>
      </template></el-table-column
    >
  </el-table>
  <el-dialog title="当前实例预览" :model-value="!!view" @close="view = ''" destroy-on-close append-to-body>
    <img v-if="view" :src="pipelineApi.overlayUrl(view)" alt="实例输出" style="width: 100%; max-height: 65vh; object-fit: contain" />
  </el-dialog>
</template>
<script setup>
import { computed, ref, watch, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessageBox, ElMessage } from 'element-plus'
import request from '../../../api/request'
import { pipelineApi } from '../../../api/pipeline'
import { cameraApi } from '../../../api/camera'
import CreateApplication from '../pipeline/CreateApplication.vue'
import RegionEditor from './RegionEditor.vue'
const creator = ref()
const props = defineProps({ pid: Number, pipelineId: Number, initialVersion: Number })
const emit = defineEmits(['changed'])
const router = useRouter(),
  base = '/ai/projects/' + props.pid
const items = ref({ versions: [], bindings: [] }),
  version = ref(),
  cameras = ref([{}]),
  options = ref([]),
  busy = ref(false),
  view = ref(''),
  pre = ref({}),
  trial = ref('')
const selected = computed(() => items.value.versions.find((v) => v.id === version.value))
function versionLabel(id) {
  const revision = items.value.versions.find(v => v.id === id)
  return revision ? 'v' + revision.version + ' (#' + id + ')' : '版本 #' + id
}
const ready = computed(() => selected.value && !selected.value.blocked && cameras.value.length && cameras.value.every((c) => c.cameraId))
watch(
  [version, cameras],
  () => {
    pre.value = {}
    trial.value = ''
  },
  { deep: true },
)
async function refresh() {
  const data = (await request.get(base + '/applications')).data
  if (props.pipelineId) {
    data.versions = data.versions.filter(v => v.pipelineId === props.pipelineId)
    data.bindings = data.bindings.filter(b => b.pipeline === props.pipelineId)
  }
  items.value = data
}
onMounted(async () => {
  await refresh()
  if (props.initialVersion && items.value.versions.some(v => v.id === props.initialVersion))
    version.value = props.initialVersion
  options.value = (await cameraApi.list({ pageSize: 1000, status: '0' })).data.rows
})
function edit(v) {
  router.push({ path: '/ai/pipeline', query: { project: props.pid, app: v?.pipelineId, version: v?.id } })
}
async function act(action, row) {
  if (busy.value) return
  if (['stop', 'abort', 'rollback', 'publish'].includes(action)) {
    const msg = {
      stop: '仅停止此相机的正式应用',
      abort: '结束试运行并保留正式输出',
      rollback: '恢复该相机的上一版本与参数',
      publish: '我已核对试运行画面和告警，确认切换 ' + cameras.value.length + ' 路相机',
    }
    if (
      !(await ElMessageBox.confirm(msg[action], '确认操作')
        .then(() => true)
        .catch(() => false))
    )
      return
  }
  busy.value = true
  try {
    const { data } = await request.post(
      base + '/deploy',
      {
        action,
        version: version.value,
        cameras: cameras.value,
        digest: pre.value.digest,
        trialKey: trial.value,
        binding: row?.id,
        runKey: action === 'abort' ? row?.candidate?.key : action === 'stop' ? row?.active?.key : undefined,
        confirm: action === 'publish',
      },
      { timeout: 0 },
    )
    if (action === 'check') {
      pre.value = data
      trial.value = items.value.bindings.find((b) => b.candidate?.digest === data.digest)?.candidate.key || ''
    } else if (action === 'trial') {
      trial.value = view.value = data.key
    } else {
      pre.value = {}
      trial.value = ''
    }
    if (data.paused)
      ElMessage.warning(
        '已完成 ' + data.completed.join(', ') + '，相机 ' + data.paused + ' 已暂停。' + data.error,
      )
    else ElMessage.success('操作完成')
  } finally {
    busy.value = false
    emit('changed')
    await refresh()
  }
}
async function feedback(row) {
  const res = await ElMessageBox.prompt(
    '输入本项目的派生草稿 ID，截图将在人工标注后才能发布。',
    '回流当前原图',
    { inputPattern: /^[1-9]\d*$/ },
  ).catch(() => null)
  if (!res) return
  await request.post(base + '/feedback', { binding: row.id, datasetId: +res.value })
  router.push({ path: '/ai/training', query: { tab: 'annotate', datasetId: res.value } })
}
</script>
<style scoped>
.tools {
  display: flex;
  gap: 10px;
  align-items: center;
  flex-wrap: wrap;
  margin: 16px 0;
}
.tools :deep(.el-button) {
  margin: 0;
}
.tools :deep(.el-input-number) {
  width: 144px;
}
</style>
