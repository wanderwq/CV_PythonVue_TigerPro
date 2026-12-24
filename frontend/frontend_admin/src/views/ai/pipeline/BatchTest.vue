<template>
  <el-dialog
    v-model="visible"
    width="min(1280px, 97vw)"
    align-center
    append-to-body
    destroy-on-close
    :close-on-click-modal="false"
    @close="dispose"
    :title="'应用批量测试 · ' + app.name"
  >
    <div class="batch" v-loading="busy">
      <div class="bar">
        <el-select v-model="selected" aria-label="批测记录" class="history" @change="select">
          <el-option label="新建批量测试" value="" />
          <el-option v-for="j in options.jobs" :key="j.id" :value="j.id" :label="title(j)" />
        </el-select>
        <el-button @click="open(app)">刷新</el-button>
        <el-button v-if="selected" type="primary" plain @click="select('')">新建批量测试</el-button>
        <span class="spacer" />
        <span>仅验证集 · 不发布、不触发告警</span>
      </div>
      <el-alert v-if="problem" type="error" :closable="false" :title="problem" />
      <template v-if="!selected && !problem">
        <el-empty v-if="!options.datasets.length && !busy" description="本项目暂无含验证图的固定数据版本" />
        <div v-else class="setup">
          <h3>选择验证集与应用版本</h3>
          <label
            >验证集
            <el-select v-model="dataId" aria-label="验证集" placeholder="请选择验证集">
              <el-option
                v-for="d in options.datasets"
                :key="d.id"
                :value="d.id"
                :label="d.name + ' · #' + d.id + ' · ' + d.count + ' 张'"
              />
            </el-select>
          </label>
          <div class="bar">
            <el-switch
              v-model="compare"
              :disabled="options.versions.length < 2"
              active-text="同时对比另一个版本"
            />
            <small>按版本号从小到大串行运行，旧版作为基准</small>
          </div>
          <div v-for="(slot, i) in picked" :key="i" class="bar">
            <label
              >{{ i ? '对比版本' : '应用版本' }}
              <el-select v-model="slot.id" :aria-label="i ? '对比版本' : '应用版本'" @change="choose(slot)">
                <el-option
                  v-for="v in options.versions"
                  :key="v.id"
                  :value="v.id"
                  :label="'V' + v.version"
                  :disabled="!v.outputs.length || (i === 1 && v.id === slots[0].id)"
                />
              </el-select>
            </label>
            <label
              >计分输出节点
              <el-select v-model="slot.output" :aria-label="'输出节点' + (i + 1)">
                <el-option v-for="key in version(slot)?.outputs" :key="key" :label="key" :value="key" />
              </el-select>
            </label>
          </div>
          <p>只统计所选图像输出节点的框。使用已保存的置信度和 NMS 设置，按同类、IoU ≥ 0.50 一对一匹配。</p>
          <p>
            适用于已绑定固定模型版本的单帧目标检测。类别和顺序需一致。时序、外发等不支持的节点会提示原因。
          </p>
          <el-button type="primary" :loading="starting" :disabled="!valid" @click="start"
            >开始批量测试</el-button
          >
        </div>
      </template>
      <template v-else-if="job && selected">
        <div class="bar meta">
          <strong>{{ job.dataset }} · #{{ job.dataId }}</strong>
          <span>{{ job.count }} 张 · {{ job.backend?.toUpperCase() || '未记录后端' }}</span>
          <span v-for="s in job.versions" :key="s.versionId">V{{ s.version }} / {{ s.output }}</span>
          <small>记录 {{ job.id.slice(0, 8) }}</small>
        </div>
        <div v-if="job.state === 'running'">
          <div class="bar">
            <strong>正在检测 V{{ job.version || job.versions[0].version }}</strong>
            <span>{{ completed }} / {{ job.total }} 次 · 关闭窗口后继续运行</span>
            <el-button type="danger" plain size="small" :disabled="stopping" @click="stop">{{
              stopping ? '正在停止' : '停止测试'
            }}</el-button>
          </div>
          <el-progress :percentage="Math.floor((completed * 100) / job.total)" />
        </div>
        <el-alert
          v-else-if="job.state !== 'done'"
          :closable="false"
          type="warning"
          :title="
            job.state === 'cancelled'
              ? '已取消，不计入对比'
              : ['测试失败', job.position && '第 ' + job.position + ' 张', job.error]
                  .filter(Boolean)
                  .join(' · ')
          "
        />
        <BatchResults v-else :key="job.id" :job="job" :base="base" />
      </template>
    </div>
  </el-dialog>
</template>

<script setup>
import { computed, ref, onBeforeUnmount } from 'vue'
import request from '../../../api/request'
import BatchResults from './BatchResults.vue'

const empty = () => ({ versions: [], datasets: [], jobs: [] })
const visible = ref(false),
  busy = ref(false),
  app = ref({}),
  options = ref(empty())
const starting = ref(false),
  stopping = ref(false),
  selected = ref(''),
  job = ref(null),
  problem = ref('')
const compare = ref(false),
  dataId = ref(),
  slots = ref([])
const base = computed(
  () => '/ai/projects/' + app.value.projectId + '/applications/' + app.value.id + '/batches',
)
const picked = computed(() => slots.value.slice(0, compare.value ? 2 : 1))
const valid = computed(
  () =>
    dataId.value &&
    picked.value.length &&
    picked.value.every((s) => s.id && s.output) &&
    (!compare.value || slots.value[0].id !== slots.value[1].id),
)
const completed = computed(() => job.value.done + Math.max(0, (job.value.position || 1) - 1))
const version = (slot) => options.value.versions.find((v) => v.id === slot.id)
const title = (j) =>
  [
    new Date(j.started).toLocaleString(),
    j.versions.map((v) => 'V' + v.version).join(' / '),
    j.dataset,
    { running: '进行中', done: '已完成', cancelled: '已取消', failed: '失败' }[j.state],
  ].join(' · ')
let timer,
  token = 0

function choose(slot) {
  const outputs = version(slot)?.outputs || []
  slot.output = outputs.includes('output') ? 'output' : outputs.length === 1 ? outputs[0] : undefined
}
function dispose() {
  token++
  clearTimeout(timer)
  selected.value = ''
  job.value = null
  problem.value = ''
  stopping.value = starting.value = busy.value = false
}
async function open(row, recordId) {
  dispose()
  app.value = row
  options.value = empty()
  slots.value = []
  visible.value = busy.value = true
  const current = token
  try {
    const { data } = await request.get(base.value)
    if (token !== current) return
    options.value = data
    slots.value = [0, 1].map((i) => ({ id: data.versions[i]?.id }))
    slots.value.forEach(choose)
    compare.value = false
    dataId.value = data.versions[0]?.dataId ?? data.datasets[0]?.id
    busy.value = false
    if (recordId && !data.jobs.some((j) => j.id === recordId)) {
      problem.value = '当前账号下没有该记录，请刷新查看自己的测试'
    } else if (data.jobs.length) select(recordId || data.jobs[0].id)
  } catch {
    if (token === current) {
      busy.value = false
      problem.value = '批测列表加载失败，请刷新'
    }
  }
}
function select(id) {
  dispose()
  selected.value = id
  if (id) {
    busy.value = true
    poll(token)
  }
}
async function poll(current) {
  try {
    const { data } = await request.get(base.value + '/' + selected.value)
    if (token !== current) return
    job.value = data
    const index = options.value.jobs.findIndex((j) => j.id === data.id)
    if (index >= 0) options.value.jobs[index] = data
    if (data.state === 'running') timer = setTimeout(() => poll(current), 1500)
  } catch {
    if (token === current) problem.value = '读取结果失败，请刷新重试'
  } finally {
    if (token === current) busy.value = false
  }
}
async function start() {
  if (!valid.value || starting.value) return
  const current = token
  starting.value = true
  try {
    const versions = [...picked.value].sort((a, b) => version(a).version - version(b).version)
    const { data } = await request.post(base.value, { dataId: dataId.value, versions })
    if (token !== current) return
    options.value.jobs.unshift(data)
    select(data.id)
  } catch {
    // The API interceptor shows the exact validation failure.
  } finally {
    if (current === token) starting.value = false
  }
}
async function stop() {
  const current = token
  stopping.value = true
  try {
    await request.post(base.value + '/' + selected.value + '/stop')
  } catch {
    if (current === token) stopping.value = false
  }
}
defineExpose({ open })
onBeforeUnmount(dispose)
</script>

<style scoped>
.batch {
  min-height: 240px;
  max-height: 78vh;
  overflow: auto;
  padding: 2px 6px 12px;
  color: #344863;
  font-size: 13px;
}
.bar {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 12px;
}
.history {
  width: min(520px, 100%);
}
.spacer {
  flex: 1;
}
.meta {
  background: #f2f6fb;
  padding: 10px 14px;
  border-radius: 6px;
}
small,
.spacer + span {
  color: #62738a;
  font-size: 12px;
}
.setup {
  margin: 24px auto;
  max-width: 640px;
}
.setup h3 {
  font-size: 18px;
}
.setup label {
  display: block;
  flex: 1;
  min-width: 180px;
  line-height: 30px;
  margin-bottom: 8px;
}
.setup p {
  color: #596c85;
  line-height: 1.7;
}
</style>
