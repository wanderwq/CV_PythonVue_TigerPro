<template>
  <el-dialog
    v-model="visible"
    width="min(1220px, calc(100vw - 24px))"
    title="应用测试"
    align-center
    append-to-body
    destroy-on-close
    class="template-test"
    :close-on-click-modal="false"
    @close="dispose"
  >
    <template #header="{ titleId }">
      <div class="heading">
        <h2 :id="titleId">应用测试</h2>
        <div class="app-identity">
          <span class="truncate" :title="name">{{ name }}</span>
          <el-tag size="small" type="info" effect="plain">{{ revision }}</el-tag>
        </div>
      </div>
    </template>
    <div class="test-layout">
      <section class="workspace">
        <div class="sources" role="group" aria-label="测试输入方式">
          <button
            v-for="s in modes"
            :key="s.key"
            :aria-pressed="mode === s.key"
            :disabled="running || loadingSample"
            @click="switchMode(s.key)"
          >
            <el-icon><component :is="s.icon" /></el-icon>{{ s.label }}
          </button>
        </div>
        <div class="picker">
          <template v-if="fileMode">
            <el-button :icon="Upload" :disabled="running || loadingSample" @click="picker.click()">{{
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
            class="sample-rate"
          >
            <el-option v-for="f in [1, 2, 5, 10, 15]" :key="f" :label="f + ' 帧/秒'" :value="f" />
          </el-select>
        </div>
        <ValidationPicker v-if="visible && mode === 'image' && dag.projectId && user.hasPerm('ai:training:query') && user.hasPerm('ai:pipeline:query')"
          :key="dag.projectId" :dag="dag" :disabled="running || loading" @pick="useFile" @busy="loadingSample = $event" />
        <div class="preview-panel">
          <div class="preview-header">
            <span>{{ result ? '识别画面' : '画面预览' }}</span>
            <span
              class="state"
              :class="{ active: running, complete: status === '已完成', failed: status === '测试失败' }"
              role="status"
            >
              <i aria-hidden="true" />{{ status }}
            </span>
          </div>
          <div
            class="stage"
            :class="{ 'is-empty': !result && !url && !running }"
            :aria-busy="running && !result"
          >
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
              <div class="empty-icon">
                <el-icon><component :is="modes.find((s) => s.key === mode).icon" /></el-icon>
              </div>
              <strong>{{
                mode === 'image' ? '选择一张图片' : mode === 'video' ? '选择一段视频' : '等待摄像头画面'
              }}</strong>
              <span>{{ fileMode ? '选择素材后点击「开始测试」' : '开始测试后显示实时识别画面' }}</span>
            </div>
            <span v-if="running && !result" class="waiting"
              ><el-icon class="is-loading"><Loading /></el-icon>正在获取首帧</span
            >
            <span class="waiting" v-if="result && !result.ready">本帧未产生节点输出</span>
          </div>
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
            ><el-icon><Download /></el-icon>保存当前帧</a
          >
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
        <h3 class="panel-title">测试配置</h3>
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
        <p v-if="missing.length" class="panel-note">所选模型仅本次测试有效，不改动编排。</p>
        <div class="summary">
          <div>
            <span>已测帧数</span><b>{{ result?.frame ?? 0 }}</b>
          </div>
          <div>
            <span>当前目标</span><b>{{ result?.ready ? result.boxes.length : '—' }}</b>
          </div>
          <div>
            <span>推理耗时</span><b>{{ result?.ms ?? '—' }}<small v-if="result"> ms</small></b>
          </div>
        </div>
        <GeometryResult :stats="stats(node)" />
        <ReviewResult :stats="stats(node)" />
        <section v-for="n in conditions" :key="n.id" class="condition-check">
          <strong>{{ label(n.id) }} · 模拟判断</strong>
          <div v-if="mode === 'image' && n.type !== 'logic.classes'">{{ result?.candidateView ? "画面仅展示候选框，未触发。" : "" }}单图只能检查位置，请用视频或摄像头验证时序。</div>
          <template v-if="result">
            <div v-if="!stats(n.id)?.ready">当前帧未采样或上游未输出</div>
            <div v-else-if="n.type === 'logic.classes'">
              {{ n.config.classes.join('、') }} · {{ stats(n.id).count ? '类别命中 ' + stats(n.id).count + ' 个' : '未检测到符合类别和置信度的目标' }}
            </div>
            <div v-else-if="!stats(n.id).observations?.length">无匹配轨迹，连续丢失 3 秒将重置</div>
            <div v-for="o in stats(n.id)?.observations" :key="o.trackId" :class="{hit:o.hit}">
              {{ o.label }} #{{ o.trackId }} · {{ o.inside ? '区内' : '区外' }}
              <template v-if="n.type === 'logic.zone_dwell'"> · {{ o.seconds }} / {{ n.config.seconds }} 秒</template>
              <span v-if="mode !== 'image'"> · {{ o.reason }}</span>
            </div>
          </template>
        </section>
        <h3 class="panel-title">节点结果</h3>
        <div class="nodes">
          <button v-for="n in dag.nodes" :key="n.id" :aria-pressed="n.id === node" @click="changeNode(n.id)">
            <span class="node-label truncate" :title="label(n.id)">{{ label(n.id) }}</span>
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
      </aside>
      <div class="test-note">
        <el-icon><InfoFilled /></el-icon>
        <span
          >测试结果仅在训练平台预览，告警与外部服务已禁用。<template v-if="mode === 'video'">
            视频按时间抽帧，处理速度取决于推理耗时。</template
          ></span
        >
      </div>
    </div>
  </el-dialog>
</template>

<script setup>
import GeometryResult from './GeometryResult.vue'
import ValidationPicker from './ValidationPicker.vue'
import ReviewResult from './ReviewResult.vue'
import { computed, ref, onBeforeUnmount } from 'vue'
import {
  Picture,
  VideoCamera,
  Camera,
  Monitor,
  Upload,
  Download,
  InfoFilled,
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
const loadingSample = ref(false)
const canStart = computed(
  () =>
    !loading.value && !loadingSample.value &&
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
  if (!n) return ''
  const input = dag.value.edges?.find(e => e.target === id && e.sourceHandle?.startsWith('out-'))
  const source = input && dag.value.nodes.find(s => s.id === input.source)
  const branch = source && meta.value[source.type]?.branchLabels?.[input.sourceHandle.slice(4)]
  return [meta.value[n.type]?.label || n.type, branch, id].filter(Boolean).join(' · ')
}
const conditions = computed(() => dag.value.nodes.filter(n =>
  ['logic.zone_enter', 'logic.zone_dwell', 'logic.classes'].includes(n.type)))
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
    nodes.find((n) => n.type === 'logic.confidence_bands')?.id ||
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
      if (epoch === generation) {
        cameras.value = items
        const cid = dag.value.nodes.find(n => n.type === 'source.rtsp')?.config.cameraId
        if (items.some(c => c.id === cid)) camera.value = cid
      }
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
  if (item) useFile(item)
}
function useFile(item) {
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
  const repeat = !running.value && !loadingSample.value && result.value && mode.value === 'image'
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
.condition-check { padding:10px 12px; font-size:13px; background:#f0f6ff; line-height:1.75; color:#344b6d; border-radius:8px; margin:8px 0; max-height:152px; overflow:auto }
.condition-check .hit {color:#087555; font-weight:600}
:global(.el-dialog.template-test) {
  --test-ink: #172e48;
  --test-muted: #536b84;
  --test-line: #dbe4ee;
  --test-accent: #145ed8;
  --test-workspace: #f1f5f9;
  --el-dialog-padding-primary: 0;
  padding: 0;
  border-radius: 14px;
  overflow: hidden;
}

:global(.template-test .el-dialog__header) {
  margin: 0;
  padding: 16px 56px 16px 22px;
  border-bottom: 1px solid var(--test-line);
}

:global(.template-test .el-dialog__headerbtn) {
  width: 44px;
  height: 44px;
  top: 10px;
  right: 10px;
}

.heading,
.app-identity,
.picker,
.toolbar,
.state,
.progress,
.waiting,
.test-note {
  display: flex;
  align-items: center;
  gap: 10px;
}

.heading {
  gap: 16px;
  min-height: 30px;
}

.heading h2 {
  flex: none;
  white-space: nowrap;
  margin: 0;
  color: var(--test-ink);
  font-size: 18px;
  font-weight: 650;
}

.app-identity {
  min-width: 0;
  padding-left: 16px;
  border-left: 1px solid var(--test-line);
  color: var(--test-muted);
  font-size: 13px;
}

.app-identity .el-tag {
  flex-shrink: 0;
}

.truncate {
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

.test-layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 310px;
  align-items: start;
  gap: 16px 18px;
  max-height: min(80dvh, calc(100dvh - 88px));
  padding: 18px 22px 0;
  overflow: auto;
  overscroll-behavior: contain;
  scrollbar-color: #b9c9dc transparent;
}

.test-layout > * {
  min-width: 0;
}

.workspace {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.sources {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 4px;
  background: var(--test-workspace);
  padding: 4px;
  border-radius: 9px;
}

.sources button,
.nodes button {
  min-width: 0;
  font: inherit;
  cursor: pointer;
  color: var(--test-muted);
  background: transparent;
  border: 1px solid transparent;
  border-radius: 7px;
}

.sources button {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  min-height: 36px;
  padding: 5px 8px;
  font-size: 13px;
  font-weight: 550;
  white-space: nowrap;
}

.sources button:not(:disabled):hover,
.nodes button:hover {
  background: #edf4fe;
  color: var(--test-accent);
}

.sources button[aria-pressed='true'] {
  color: var(--test-accent);
  border-color: #d4e1f3;
  background: #fff;
}

.sources button:disabled {
  cursor: default;
}

.sources button:disabled[aria-pressed='false'] {
  opacity: 0.65;
}

.sources button:focus-visible,
.nodes button:focus-visible,
summary:focus-visible,
.toolbar a:focus-visible {
  outline: 2px solid var(--test-accent);
  outline-offset: 2px;
}

.picker,
.toolbar,
.progress,
.test-note {
  color: var(--test-muted);
  font-size: 13px;
}

.picker {
  min-height: 36px;
  justify-content: space-between;
}

.picker .truncate {
  flex: 1;
}

.picker .sample-rate {
  width: 112px;
  flex: none;
}

.preview-panel {
  border-radius: 11px;
  background: #f0f5fc;
  color: #172e48;
  overflow: hidden;
}

.preview-header {
  box-sizing: border-box;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  min-height: 41px;
  padding: 6px 14px;
  border-bottom: 1px solid #dbe4ee;
  font-size: 13px;
  font-weight: 550;
}

.state {
  gap: 6px;
  border-radius: 6px;
  padding: 3px 8px;
  background: #e0eaf6;
  color: #38536d;
  font-weight: 500;
  font-size: 12px;
}

.state i {
  height: 7px;
  width: 7px;
  background: currentColor;
  border-radius: 50%;
}

.state.active,
.state.complete {
  color: #087e69;
}

.state.failed {
  color: #ab3b31;
}

.stage {
  position: relative;
  display: grid;
  place-items: center;
  aspect-ratio: 16/9;
  min-height: 182px;
  max-height: 49dvh;
  overflow: hidden;
}

.stage.is-empty {
  background: radial-gradient(ellipse at center, #e0efff 0, transparent 74%), #f0f5fc;
}

.stage > img,
.stage > video {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: contain;
}

.empty-stage {
  display: grid;
  justify-items: center;
  gap: 8px;
  padding: 16px;
  text-align: center;
  color: #536b84;
  font-size: 13px;
}

.empty-stage strong {
  color: #172e48;
  font-weight: 600;
  font-size: 16px;
}

.empty-icon {
  display: grid;
  place-items: center;
  width: 52px;
  height: 52px;
  margin-bottom: 4px;
  border-radius: 11px;
  border: 1px solid #bfd7e7;
  color: #087e69;
  font-size: 24px;
}

.waiting {
  position: absolute;
  bottom: 12px;
  padding: 5px 9px;
  border-radius: 6px;
  background: #e0ecf9;
  font-size: 12px;
}

.progress span {
  font-variant-numeric: tabular-nums;
}

.progress .el-progress {
  flex: 1;
}

.toolbar {
  flex-wrap: wrap;
}

.toolbar .el-button--primary {
  --el-button-bg-color: var(--test-accent);
  --el-button-border-color: var(--test-accent);
  --el-button-hover-bg-color: #104eac;
  --el-button-hover-border-color: #104eac;
}

.toolbar a {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 36px;
  padding: 0 10px;
  border-radius: 7px;
  color: var(--test-accent);
}

.toolbar a:hover {
  background: #edf4fe;
}

aside {
  padding: 14px;
  border: 1px solid var(--test-line);
  border-radius: 11px;
  background: #f8fafc;
}

.panel-title {
  margin: 0;
  font-size: 14px;
  font-weight: 650;
  color: var(--test-ink);
}

.setting {
  display: grid;
  gap: 5px;
  margin-top: 12px;
}

.setting label,
.panel-note {
  color: var(--test-muted);
  font-size: 12px;
}

.panel-note {
  margin: 8px 0 0;
}

.summary {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  margin: 14px 0;
  padding: 10px 0;
  border-block: 1px solid var(--test-line);
}

.summary div {
  padding-inline: 8px;
  font-size: 12px;
  color: var(--test-muted);
}

.summary div + div {
  border-left: 1px solid var(--test-line);
}

.summary b {
  display: block;
  margin-top: 5px;
  color: var(--test-ink);
  font-size: 18px;
  font-weight: 650;
  font-variant-numeric: tabular-nums;
  overflow-wrap: anywhere;
}

.summary small {
  font-size: 11px;
  font-weight: 550;
}

.nodes {
  display: grid;
  gap: 3px;
  max-height: min(28dvh, 250px);
  margin: 8px 0;
  overflow: auto;
  padding: 3px;
}

.nodes button {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  min-height: 34px;
  padding: 6px 8px;
  text-align: left;
  font-size: 12px;
}

.nodes button[aria-pressed='true'] {
  background: #e8f1ff;
  border-color: #c8daf4;
  color: #104eac;
}

.node-label {
  flex: 1;
}

.nodes button > span:last-child,
.nodes em {
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.nodes em {
  color: #7d5316;
  font-style: normal;
}

summary {
  width: fit-content;
  cursor: pointer;
  font-size: 13px;
  color: var(--test-accent);
}

pre {
  max-height: 200px;
  overflow: auto;
  font-size: 12px;
  padding: 10px;
  border-radius: 7px;
  background: var(--test-workspace);
}

.test-note {
  grid-column: 1 / -1;
  gap: 7px;
  margin-inline: -22px;
  padding: 10px 22px;
  border-top: 1px solid var(--test-line);
  background: #f8fafc;
  line-height: 1.5;
}

.test-note .el-icon {
  flex: none;
}

@media (max-width: 860px) {
  .test-layout {
    grid-template-columns: minmax(0, 1fr);
    padding-inline: 14px;
  }

  .nodes {
    max-height: 220px;
  }

  .test-note {
    margin-inline: -14px;
    padding-inline: 14px;
  }
}

@media (max-width: 490px) {
  :global(.template-test .el-dialog__header) {
    padding-left: 14px;
  }

  .heading {
    gap: 9px;
  }

  .app-identity {
    gap: 6px;
    padding-left: 9px;
  }

  .sources {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .picker {
    flex-wrap: wrap;
  }

  .picker .el-select:not(.sample-rate) {
    flex: 1;
    min-width: 140px;
  }
}
</style>
