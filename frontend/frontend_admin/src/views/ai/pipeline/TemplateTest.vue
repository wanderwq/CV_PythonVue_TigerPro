<template>
  <el-dialog
    v-model="visible"
    width="min(1120px, 96vw)"
    align-center
    append-to-body
    destroy-on-close
    class="template-test"
    :close-on-click-modal="false"
    @close="dispose"
  >
    <template #header>
      <div class="heading">
        <strong>应用测试</strong><span>{{ name }}</span
        ><el-tag size="small" type="info">{{ revision }}</el-tag>
      </div>
    </template>
    <div class="test-layout">
      <section class="workspace">
        <div class="sources">
          <button
            v-for="s in modes"
            :key="s.key"
            :aria-pressed="mode === s.key"
            :disabled="running"
            @click="switchMode(s.key)"
          >
            <el-icon><component :is="s.icon" /></el-icon>{{ s.label }}
          </button>
        </div>
        <div class="picker">
          <template v-if="fileMode">
            <el-button :icon="Upload" :disabled="running" @click="picker.click()">{{
              mode === 'image' ? '选择图片' : '选择视频'
            }}</el-button>
            <input
              ref="picker"
              type="file"
              hidden
              :accept="mode === 'image' ? 'image/jpeg,image/png,image/webp,image/bmp' : 'video/*'"
              @change="pick"
            />
            <span class="truncate">{{
              file?.name ||
              (mode === 'image'
                ? 'JPG、PNG、WebP、BMP · 最大 12 MB'
                : '选择浏览器可播放的视频，建议 MP4 / H.264')
            }}</span>
          </template>
          <template v-else-if="mode === 'camera'">
            <el-select
              v-model="camera"
              @change="reset"
              filterable
              placeholder="请选择平台摄像头"
              aria-label="平台摄像头"
              :disabled="running"
              :loading="loadingSources"
            >
              <el-option
                v-for="c in cameras"
                :key="c.id"
                :value="c.id"
                :label="c.name + ' · ' + c.sourceType"
              />
            </el-select>
          </template>
          <span v-else>开始测试时向浏览器申请相机权限，仅采集画面。</span>
          <el-select
            v-if="mode !== 'image'"
            v-model="fps"
            aria-label="采样帧率"
            :disabled="running"
            style="width: 112px; flex: none"
          >
            <el-option v-for="f in [1, 2, 5, 10, 15]" :key="f" :label="f + ' 帧/秒'" :value="f" />
          </el-select>
        </div>
        <div class="stage">
          <video
            v-show="(mode === 'video' || mode === 'webcam') && !result && (url || running)"
            ref="video"
            muted
            playsinline
            preload="auto"
            @loadeddata="loaded"
            @error="mediaError"
          />
          <img v-if="result" :src="resultUrl" alt="测试结果" />
          <img v-else-if="mode === 'image' && url" :src="url" alt="测试原图" />
          <div v-else-if="!url && !running" class="empty-stage">
            <el-icon><component :is="modes.find((s) => s.key === mode).icon" /></el-icon>
            <span>{{ fileMode ? '选择测试素材，预览识别效果' : '开始测试后显示实时识别画面' }}</span>
          </div>
          <span class="state" :class="{ active: running }"><i />{{ status }}</span>
          <span v-if="running && !result" class="waiting"
            ><el-icon class="is-loading"><Loading /></el-icon>正在获取首帧</span
          >
          <span class="waiting" v-if="result && !result.ready">本帧未产生节点输出</span>
        </div>
        <div v-if="mode === 'video' && duration" class="progress">
          <span>{{ position.toFixed(1) }} / {{ duration.toFixed(1) }} 秒</span>
          <el-progress
            :percentage="Math.min(100, Math.round((position / duration) * 100))"
            :show-text="false"
          />
        </div>
        <div class="toolbar">
          <el-button v-if="running" type="danger" plain :icon="VideoPause" @click="stop">停止测试</el-button>
          <el-button v-else type="primary" :icon="VideoPlay" :disabled="!canStart" @click="start">{{
            result ? '重新测试' : '开始测试'
          }}</el-button>
          <a
            v-if="result"
            :href="resultUrl"
            :download="'测试结果-' + result.frame + (result.mime === 'image/png' ? '.png' : '.jpg')"
            >保存当前帧</a
          >
          <span>仅在训练平台测试，不写入告警或调用外部服务。</span>
        </div>
        <el-alert
          v-if="error || problem"
          type="warning"
          :closable="false"
          show-icon
          :title="error || problem"
        />
      </section>
      <aside v-loading="loading">
        <div class="panel-title">测试配置</div>
        <div v-for="n in missing" :key="n.id" class="setting">
          <label>{{ label(n.id) }} · 临时模型</label>
          <el-select
            v-model="choices[n.id]"
            @change="reset"
            :disabled="running"
            filterable
            :placeholder="dag.projectId ? '选择授权模型版本' : '选择本地模型'"
            aria-label="临时模型"
          >
            <el-option v-for="m in models" :key="m.id" :value="m.id" :label="m.label" />
          </el-select>
        </div>
        <div class="setting">
          <label>预览节点</label>
          <el-select :model-value="node" aria-label="预览节点" @change="changeNode">
            <el-option v-for="n in dag.nodes" :key="n.id" :value="n.id" :label="label(n.id)" />
          </el-select>
        </div>
        <div class="summary">
          <div>
            <span>已测帧数</span><b>{{ result?.frame ?? 0 }}</b>
          </div>
          <div>
            <span>当前目标</span><b>{{ result?.ready ? result.boxes.length : '—' }}</b>
          </div>
          <div>
            <span>耗时 / ms</span><b>{{ result?.ms ?? '—' }}</b>
          </div>
        </div>
        <div class="panel-title">节点结果</div>
        <div class="nodes">
          <button
            v-for="n in dag.nodes"
            :key="n.id"
            :class="{ chosen: n.id === node }"
            @click="changeNode(n.id)"
          >
            <span class="truncate">{{ label(n.id) }}</span>
            <em v-if="stats(n.id)?.skipped" :title="stats(n.id).skipped">已跳过</em>
            <span v-else-if="stats(n.id)?.ready">{{ stats(n.id).count }} 个 · {{ stats(n.id).ms }} ms</span>
            <span v-else>{{ result ? '未输出' : '—' }}</span>
          </button>
        </div>
        <details v-if="result">
          <summary>识别明细</summary>
          <pre>{{
            JSON.stringify({ boxes: result.boxes, report: result.report, nodes: result.nodes }, null, 2)
          }}</pre>
        </details>
        <p v-if="missing.length">所选模型仅本次测试有效，不改动编排。</p>
        <p v-if="mode === 'video'">按视频时间抽帧，处理速度取决于推理耗时。</p>
      </aside>
    </div>
  </el-dialog>
</template>

<script setup>
import { computed, ref, onBeforeUnmount } from 'vue'
import {
  Picture,
  VideoCamera,
  Camera,
  Monitor,
  Upload,
  VideoPlay,
  VideoPause,
  Loading,
} from '@element-plus/icons-vue'
import { pipelineApi } from '../../../api/pipeline'
import { modelApi } from '../../../api/ai'
import { cameraApi } from '../../../api/camera'
import request from '../../../api/request'
import { useUserStore } from '../../../store/user'

const user = useUserStore()
const modes = [
  { key: 'image', label: '图片', icon: Picture },
  { key: 'video', label: '视频', icon: VideoCamera },
  { key: 'camera', label: '平台摄像头', icon: Monitor },
  { key: 'webcam', label: '本机摄像头', icon: Camera },
]
const visible = ref(false),
  name = ref(''),
  revision = ref(''),
  dag = ref({ nodes: [] }),
  meta = ref({}),
  node = ref('')
const choices = ref({}),
  models = ref([]),
  loading = ref(false),
  loadingSources = ref(false)
const mode = ref('image'),
  fps = ref(5),
  file = ref(),
  picker = ref(),
  url = ref(''),
  video = ref()
const camera = ref(),
  cameras = ref([]),
  duration = ref(0),
  position = ref(0)
const error = ref(''),
  status = ref('待测试'),
  running = ref(false),
  result = ref()
const fileMode = computed(() => ['image', 'video'].includes(mode.value))
const resultUrl = computed(() =>
  result.value ? 'data:' + result.value.mime + ';base64,' + result.value.image : '',
)
const missing = computed(() =>
  dag.value.nodes.filter(
    (n) =>
      meta.value[n.type]?.model &&
      !(dag.value.projectId ? n.config?.releaseId : n.config?.modelId || n.config?.modelKey),
  ),
)
const problem = computed(() => {
  if (loading.value) return ''
  if (dag.value.nodes.some((n) => n.type === 'composite.mtmc'))
    return '跨镜流程需要多路同步输入，暂不支持单路测试'
  if (dag.value.nodes.some((n) => n.type.startsWith('detect.') && meta.value[n.type]?.remote))
    return '该模板依赖外部推理服务，请先在编排中选择本地推理组件'
  if (mode.value === 'camera' && !loadingSources.value && !cameras.value.length)
    return '请先配置可用摄像头，并确认有列表和查看权限'
  if (mode.value === 'webcam' && !navigator.mediaDevices?.getUserMedia)
    return '浏览器未开放本机相机，请通过 HTTPS 或 localhost 访问，或使用平台摄像头'
  if (missing.value.length && !models.value.length)
    return dag.value.projectId ? '项目中暂无可使用的模型版本' : '没有可用本地权重，请检查模型配置和权限'
  return ''
})
const canStart = computed(
  () =>
    !loading.value &&
    Object.keys(meta.value).length &&
    !problem.value &&
    node.value &&
    missing.value.every((n) => choices.value[n.id]) &&
    (!fileMode.value || file.value) &&
    (mode.value !== 'camera' || camera.value) &&
    (mode.value !== 'video' || duration.value),
)
const label = (id) => {
  const n = dag.value.nodes.find((n) => n.id === id)
  return n ? (meta.value[n.type]?.label || n.type) + ' · ' + id : ''
}
const stats = (id) => result.value?.nodes[id]
let current = null,
  generation = 0,
  stream = null
function message(e) {
  return e.response?.data?.message || e.message || '测试失败，请重试'
}
async function open(graph, title, version) {
  const epoch = ++generation
  dag.value = JSON.parse(JSON.stringify(graph))
  name.value = title
  revision.value = version
  choices.value = {}
  models.value = []
  meta.value = {}
  camera.value = undefined
  cameras.value = []
  const nodes = dag.value.nodes
  node.value =
    nodes.find((n) => n.type === 'output.image')?.id ||
    nodes.find((n) => n.type === 'logic.result')?.id ||
    nodes.find((n) => n.type === 'sink.overlay')?.id ||
    nodes.find((n) => n.type.startsWith('detect.'))?.id ||
    nodes.at(-1)?.id
  loadingSources.value = false
  loading.value = true
  visible.value = true
  switchMode('image')
  try {
    const types = (await pipelineApi.nodeTypes()).data.rows
    if (epoch !== generation) return
    meta.value = Object.fromEntries(types.map((t) => [t.type, t]))
    if (!missing.value.length) return
    if (graph.projectId) {
      const data = (await request.get('/ai/projects/' + graph.projectId)).data
      if (epoch === generation)
        models.value = data.assets
          .filter((a) => a.kind === 'model' && a.rights.includes('use'))
          .map((a) => ({ id: a.id, label: a.family + ' · v' + a.version + ' #' + a.id }))
    } else if (user.hasPerm('ai:model:list')) {
      const { data } = await modelApi.options()
      if (epoch === generation)
        models.value = data
          .filter(
            (m) =>
              m.filePath &&
              [
                'object-detection',
                'pose-estimation',
                'image-classification',
                'instance-segmentation',
                'image-segmentation',
                'oriented-object-detection',
              ].includes(m.task),
          )
          .map((m) => ({ id: m.id, label: m.modelName + ' · ' + m.modelKey }))
    }
  } catch (e) {
    if (epoch === generation) error.value = message(e)
  } finally {
    if (epoch === generation) loading.value = false
  }
}
defineExpose({ open })
function reset() {
  result.value = null
  error.value = ''
  position.value = 0
  status.value = '待测试'
}
function clearSource() {
  if (video.value) {
    video.value.pause()
    video.value.srcObject = null
    video.value.removeAttribute('src')
    video.value.load()
  }
  if (url.value) URL.revokeObjectURL(url.value)
  file.value = null
  url.value = ''
  duration.value = 0
}
async function switchMode(value) {
  if (running.value || (mode.value === value && file.value)) return
  clearSource()
  reset()
  mode.value = value
  if (value === 'camera' && user.hasPerm('camera:list') && user.hasPerm('camera:query')) {
    const epoch = generation
    loadingSources.value = true
    try {
      const items = (await cameraApi.list({ pageSize: 1000, status: '0' })).data.rows
      if (epoch === generation) cameras.value = items
    } catch (e) {
      if (epoch === generation && mode.value === 'camera') error.value = message(e)
    } finally {
      if (epoch === generation) loadingSources.value = false
    }
  }
}
function pick(event) {
  const item = event.target.files[0]
  event.target.value = ''
  if (!item) return
  clearSource()
  reset()
  if (mode.value === 'image' && item.size > 12 * 1024 * 1024) {
    error.value = '图片不能超过 12 MB'
    return
  }
  file.value = item
  url.value = URL.createObjectURL(item)
  if (mode.value === 'video') video.value.src = url.value
}
function loaded() {
  if (mode.value !== 'video' || !video.value || !url.value) return
  if (!Number.isFinite(video.value.duration) || video.value.duration <= 0 || video.value.duration > 86400) {
    error.value = '请选择时长有效且不超过 24 小时的视频'
    return
  }
  duration.value = video.value.duration
}
function mediaError() {
  if (mode.value === 'video' && url.value)
    error.value = '浏览器无法解码此视频，请选择 MP4 / H.264 等可播放文件'
}
function changeNode(id) {
  if (id === node.value) return
  node.value = id
  const repeat = !running.value && result.value && mode.value === 'image'
  result.value = null
  if (!running.value) reset()
  if (repeat) start()
}
function dispose() {
  generation++
  stop()
  clearSource()
  reset()
}
onBeforeUnmount(dispose)
function stop() {
  if (!current) return
  const run = current
  current = null
  running.value = false
  run.controller.abort()
  if (run.id) pipelineApi.stopTest(run.id).catch(() => {})
  if (stream) {
    stream.getTracks().forEach((t) => t.stop())
    stream = null
  }
  if (video.value?.srcObject) video.value.srcObject = null
  status.value = '已停止'
}
function waitForSeek(el, seconds, signal) {
  if (Math.abs(el.currentTime - seconds) < 0.00001 && el.readyState >= 2) return
  return new Promise((resolve, reject) => {
    function finish() {
      clearTimeout(timer)
      el.removeEventListener('seeked', ok)
      signal.removeEventListener('abort', fail)
    }
    function ok() {
      finish()
      resolve()
    }
    function fail() {
      finish()
      reject(new Error('视频取帧超时，请检查文件'))
    }
    const timer = setTimeout(fail, 8000)
    el.addEventListener('seeked', ok, { once: true })
    signal.addEventListener('abort', fail, { once: true })
    el.currentTime = seconds
  })
}
async function capture(el, canvas) {
  if (!el.videoWidth || !el.videoHeight || (el.ended && mode.value === 'webcam'))
    throw new Error('摄像头或视频没有有效画面')
  const scale = Math.min(1, 1920 / Math.max(el.videoWidth, el.videoHeight))
  canvas.width = Math.round(el.videoWidth * scale)
  canvas.height = Math.round(el.videoHeight * scale)
  canvas.getContext('2d').drawImage(el, 0, 0, canvas.width, canvas.height)
  const frame = await new Promise((resolve) => canvas.toBlob(resolve, 'image/jpeg', 0.9))
  if (!frame) throw new Error('无法读取测试画面')
  return frame
}
async function start() {
  if (!canStart.value || running.value) return
  reset()
  const run = { controller: new AbortController() }
  current = run
  running.value = true
  status.value = '测试中'
  const signal = run.controller.signal
  const graph = JSON.parse(JSON.stringify(dag.value))
  for (const n of graph.nodes) {
    if (choices.value[n.id])
      (n.config ??= {})[graph.projectId ? 'releaseId' : 'modelId'] = choices.value[n.id]
  }
  let end = '已完成'
  try {
    const el = video.value
    if (mode.value === 'webcam') {
      const media = await navigator.mediaDevices.getUserMedia({ video: true, audio: false })
      if (current !== run) {
        media.getTracks().forEach((t) => t.stop())
        return
      }
      stream = media
      media.getVideoTracks()[0].onended = () => {
        if (current === run) {
          stop()
          error.value = '相机已断开，请检查设备和浏览器权限'
        }
      }
      el.srcObject = media
      await el.play()
      if (current !== run) return
    }
    if (mode.value !== 'image') {
      const { data } = await pipelineApi.startTest({
        mode: mode.value,
        dag: graph,
        cameraId: mode.value === 'camera' ? camera.value : undefined,
      })
      if (current !== run) {
        pipelineApi.stopTest(data.id).catch(() => {})
        return
      }
      run.id = data.id
    }
    const canvas = document.createElement('canvas')
    for (let index = 0; current === run; index++) {
      const started = performance.now()
      const body = new FormData()
      const seconds = index / fps.value
      if (mode.value === 'image') {
        body.append('file', file.value)
        body.append('dag', JSON.stringify(graph))
      } else if (mode.value !== 'camera') {
        if (mode.value === 'video') {
          if (seconds >= duration.value) {
            position.value = duration.value
            break
          }
          await waitForSeek(el, seconds, signal)
          body.append('position', String(seconds))
        }
        if (signal.aborted) return
        body.append('file', await capture(el, canvas), 'frame.jpg')
      }
      if (signal.aborted) return
      const target = node.value
      body.append('node', target)
      const { data } = await pipelineApi.testFrame(run.id, body, signal)
      if (signal.aborted) return
      // 单图没有下一帧，等待当前推理结束后只补测最后选中的节点。
      if (mode.value === 'image' && node.value !== target) continue
      if (node.value === target) result.value = data
      if (mode.value === 'image') break
      if (mode.value === 'video') position.value = seconds
      const delay = 1000 / fps.value - (performance.now() - started)
      if (delay > 0) await new Promise((resolve) => setTimeout(resolve, delay))
    }
  } catch (e) {
    if (current !== run) return
    end = '测试失败'
    error.value = e.name === 'NotAllowedError' ? '浏览器未授予相机权限，请允许访问后重试' : message(e)
  } finally {
    if (current === run) {
      stop()
      status.value = end
    }
  }
}
</script>
<style scoped>
.heading,
.sources,
.picker,
.toolbar,
.state,
.progress,
.waiting,
.empty-stage,
.nodes button {
  display: flex;
  gap: 10px;
  align-items: center;
}
.heading {
  padding-right: 24px;
  min-width: 0;
}
.heading strong {
  font-size: 18px;
  color: #102644;
  flex: none;
}
.heading > span,
.truncate {
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.test-layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 304px;
  gap: 20px;
  max-height: 78dvh;
  overflow: auto;
  overscroll-behavior: contain;
}
.test-layout > * {
  min-width: 0;
}
.workspace {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.sources {
  flex-wrap: wrap;
  gap: 6px;
}
.sources button,
.nodes button {
  font: inherit;
  cursor: pointer;
  color: #536880;
  background: transparent;
  border: none;
  border-radius: 7px;
}
.sources button {
  display: flex;
  gap: 6px;
  align-items: center;
  padding: 9px 14px;
  background: #f1f5fb;
  font-weight: 500;
}
.sources button[aria-pressed='true'] {
  background: #116af0;
  color: white;
}
.sources button:disabled {
  cursor: default;
}
.picker,
.toolbar,
.progress {
  color: #647790;
  font-size: 13px;
}
.picker {
  min-height: 32px;
  justify-content: space-between;
}
.picker .truncate {
  flex: 1;
}
.progress .el-progress {
  flex: 1;
}
.stage {
  position: relative;
  display: grid;
  place-items: center;
  aspect-ratio: 16/9;
  border-radius: 10px;
  background: #0c182b;
  color: white;
  overflow: hidden;
}
.stage > img,
.stage > video {
  position: absolute;
  width: 100%;
  height: 100%;
  object-fit: contain;
}
.empty-stage {
  flex-direction: column;
  color: #9caec9;
}
.empty-stage .el-icon {
  font-size: 42px;
}
.state,
.waiting {
  position: absolute;
  padding: 6px 10px;
  border-radius: 6px;
  background: #0f1c30dd;
  font-size: 12px;
}
.state {
  top: 12px;
  left: 12px;
}
.state i {
  height: 7px;
  width: 7px;
  background: #9cb1cc;
  border-radius: 50%;
}
.state.active i {
  background: #22e3af;
}
.waiting {
  bottom: 16px;
}
.toolbar {
  flex-wrap: wrap;
}
.toolbar a {
  color: #1468d5;
  text-decoration: none;
}
.toolbar span {
  margin-left: auto;
}
aside {
  padding: 14px;
  background: #f6f8fc;
  border: 1px solid #e2e9f4;
  border-radius: 10px;
  overflow: auto;
  max-height: 72dvh;
}
.panel-title {
  font-size: 14px;
  font-weight: 650;
  color: #173152;
}
.setting {
  margin: 12px 0;
}
.setting label {
  display: block;
  margin-bottom: 6px;
  color: #61728a;
  font-size: 12px;
}
.summary {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 6px;
  margin: 18px 0;
}
.summary div {
  font-size: 12px;
  color: #6b7e96;
}
.summary b {
  display: block;
  color: #143454;
  font-size: 19px;
  font-variant-numeric: tabular-nums;
  line-height: 1.7;
}
.nodes {
  margin: 8px 0;
}
.nodes button {
  width: 100%;
  padding: 9px 7px;
  justify-content: space-between;
  font-size: 12px;
}
.nodes button.chosen,
.nodes button:hover {
  background: #e3efff;
  color: #1261ca;
}
.nodes button > span:last-child,
.nodes em {
  flex: none;
  font-variant-numeric: tabular-nums;
}
.nodes em {
  color: #997127;
  font-style: normal;
}
summary {
  cursor: pointer;
  font-size: 13px;
  color: #1261ca;
}
pre {
  overflow: auto;
  font-size: 11px;
  max-height: 200px;
}
aside p {
  font-size: 12px;
  color: #62738c;
  line-height: 1.6;
  margin: 10px 0 0;
}
@media (max-width: 840px) {
  .test-layout {
    grid-template-columns: 1fr;
  }
  .sources button {
    font-size: 12px;
    padding: 8px;
  }
  .toolbar span {
    margin: 0;
  }
  .picker {
    flex-wrap: wrap;
  }
  .picker .el-select {
    flex: 1;
    min-width: 120px;
  }
  aside {
    max-height: none;
  }
}
</style>
