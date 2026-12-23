<template>
  <section class="sheet">
    <div class="vl-row between">
      <el-radio-group :disabled="busy" v-model="source" @change="reset">
        <el-radio-button value="image">上传图片</el-radio-button>
        <el-radio-button value="camera" :disabled="!cameraAccess">摄像头抓拍</el-radio-button>
        <el-radio-button value="video">视频抽帧</el-radio-button>
      </el-radio-group>
      <input
        hidden
        ref="input"
        type="file"
        :accept="source === 'video' ? 'video/*' : 'image/jpeg,image/png,image/webp'"
        @change="($event) => { pick($event.target.files[0]); $event.target.value = '' }"
      />
      <el-button v-if="source !== 'camera'" icon="Upload" :disabled="busy" @click="input.click()">{{
        url ? '更换文件' : '选择文件'
      }}</el-button>
    </div>
    <div v-if="source === 'camera'" class="vl-row">
      <select aria-label="摄像头" v-model="camera" :disabled="busy" @change="startCamera">
        <option value="">选择已授权机位</option>
        <option v-for="c in cameras" :key="c.id" :value="c.id">{{ c.name }}</option>
      </select>
      <el-button :disabled="busy || !camera" @click="frames.length ? startCamera() : snap()">{{
        frames.length ? '返回实时预览' : '抓拍一帧'
      }}</el-button>
    </div>
    <div v-if="source === 'video' && url" class="stack">
      <video
        controls
        playsinline
        muted
        preload="auto"
        ref="video"
        :src="url"
        @loadedmetadata="($event) => { duration = $event.target.duration; end = Math.min(duration, interval * limit) }"
        @error="fail('浏览器无法解码，请换用 MP4 视频')"
      />
      <div class="vl-row">
        <label
          >起始秒<input
            type="number"
            min="0"
            :max="duration"
            v-model.number="start"
            @change="clearFrames"
            :disabled="busy || extracting"
        /></label>
        <label
          >结束秒<input
            type="number"
            min="0"
            :max="duration"
            v-model.number="end"
            @change="clearFrames"
            :disabled="busy || extracting"
        /></label>
        <label
          >间隔秒<input
            type="number"
            min="1"
            v-model.number="interval"
            @change="clearFrames"
            :disabled="busy || extracting"
        /></label>
        <el-button :loading="extracting" :disabled="busy || !duration" @click="sample">抽帧预览</el-button>
      </div>
      <small>每次最多 {{ limit }} 帧。仅抽取所选区间，不含终点。未抽取时段可能存在遗漏。</small>
    </div>
    <div
      v-if="source !== 'video' || frames.length"
      class="stage"
      @dragover.prevent
      @drop.prevent="pick($event.dataTransfer.files[0])"
    >
      <div
        v-if="frames.length"
        class="photo" :class="{ whole: wholeFrame }"
        @pointerdown="down"
        @pointermove="move"
        @pointerup="up"
        @pointercancel="cancel"
      >
        <img :src="frames[index].src" draggable="false" alt="待识别画面" />
        <i v-if="rect" :style="boxStyle(rect)"></i>
      </div>
      <img
        v-else-if="source === 'camera' && live"
        :key="live"
        :src="live"
        alt="实时预览"
        ref="stream"
        @error="fail('预览失败，请检查摄像头后重试')"
      />
      <button v-else-if="source !== 'camera'" class="empty" @click="input.click()">
        <el-icon size="32"><UploadFilled /></el-icon>
        <b>{{ source === 'image' ? '点击或拖入图片' : '点击或拖入视频' }}</b>
        <small>{{ source === 'image' ? 'JPG / PNG / WebP · 最大 12 MB' : '浏览器本地抽帧，推荐 MP4' }}</small>
      </button>
      <small v-else>选择摄像头后抓拍，不会连续发送视频</small>
    </div>
    <div class="strip" v-if="source === 'video' && frames.length">
      <div v-for="(f, i) in frames" :key="i">
        <button :class="{ chosen: i === index }" @click="index = i">
          <img :src="f.src" alt="抽帧预览" />
        </button>
        <label><input v-model="f.checked" type="checkbox" :disabled="busy" />{{ f.time }} 秒</label>
      </div>
    </div>
    <div v-if="frames.length" class="vl-row between">
      <small class="wrap">{{ frames[index].name }}</small
      ><el-button v-if="roi" link type="primary" :disabled="busy" @click="emit('area', null)"
        >清除选区</el-button
      >
      <small v-else-if="!wholeFrame">在预览图上拖动框选区域</small>
    </div>
    <slot />
  </section>
</template>
<script setup>
import { ref, computed, onBeforeUnmount, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { cameraApi } from '../../../api/camera'
import { useUserStore } from '../../../store/user'
import { boxStyle } from './util'
const props = defineProps({ limit: Number, busy: Boolean, roi: Array, wholeFrame: Boolean })
const emit = defineEmits(['area', 'frames'])
const store = useUserStore()
const cameraAccess = computed(() => store.hasPerm('camera:list') && store.hasPerm('camera:query'))
const source = ref('image'),
  camera = ref(''),
  cameras = ref([]),
  stream = ref(),
  input = ref(),
  video = ref(),
  live = ref('')
const url = ref(''),
  frames = ref([]),
  index = ref(0),
  start = ref(0),
  end = ref(0),
  duration = ref(0),
  interval = ref(5),
  extracting = ref(false)
const draft = ref(null),
  rect = computed(() => draft.value || props.roi)
let epoch = 0,
  origin
watch(
  frames,
  () =>
    emit(
      'frames',
      frames.value.filter((f) => f.checked),
    ),
  { deep: true },
)
function clearFrames() {
  epoch++
  frames.value = []
  index.value = 0
  draft.value = null
  emit('area', null)
}
function cleanup() {
  clearFrames()
  live.value = ''
  if (url.value) URL.revokeObjectURL(url.value)
  url.value = ''
  duration.value = 0
  extracting.value = false
}
onBeforeUnmount(cleanup)
async function reset() {
  cleanup()
  camera.value = ''
  start.value = 0
  if (source.value === 'camera')
    cameras.value = (await cameraApi.wall()).data.cameras.filter((c) => c.status === '0')
}
function fail(text) {
  clearFrames()
  ElMessage.warning(text)
}
async function pick(file) {
  if (!file || props.busy || source.value === 'camera') return
  cleanup()
  if (
    source.value === 'image' &&
    (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type) || file.size > 12 * 1024 * 1024)
  )
    return fail('仅支持 12 MB 内 JPG、PNG 或 WebP')
  url.value = URL.createObjectURL(file)
  nameOfFile = file.name.slice(0, 120)
  if (source.value === 'video') {
    start.value = 0
    return
  }
  const id = epoch
  const img = new Image()
  img.src = url.value
  try {
    await img.decode()
    if (id !== epoch) return
    if (img.naturalWidth * img.naturalHeight > 40000000) return fail('图片超过 4000 万像素')
    frames.value = [{ src: url.value, name: nameOfFile, file, checked: true, source: source.value }]
  } catch {
    if (id === epoch) fail('图片读取失败')
  }
}
let nameOfFile = ''
function startCamera() {
  clearFrames()
  live.value = camera.value ? cameraApi.streamUrl(camera.value, Date.now(), false, true) : ''
}
function capture(el, name, time) {
  const w = el.videoWidth || el.naturalWidth,
    h = el.videoHeight || el.naturalHeight
  if (!w || !h) throw Error('还没有可用画面')
  const ratio = Math.min(1, 1920 / Math.max(w, h))
  const c = document.createElement('canvas')
  c.width = Math.round(w * ratio)
  c.height = Math.round(h * ratio)
  c.getContext('2d').drawImage(el, 0, 0, c.width, c.height)
  return { name, time, src: c.toDataURL('image/jpeg', 0.92), checked: true, source: source.value }
}
function snap() {
  try {
    const name = cameras.value.find((c) => c.id === camera.value).name
    frames.value = [capture(stream.value, name.slice(0, 120) + ' · ' + new Date().toLocaleString())]
    live.value = ''
  } catch {
    fail('未取得画面，请稍后再试')
  }
}
function seek(el, t) {
  return new Promise((resolve, reject) => {
    const done = (err) => {
      clearTimeout(timer)
      el.removeEventListener('seeked', ready)
      err ? reject(err) : resolve()
    }
    const timer = setTimeout(() => done(Error('定位超时')), 10000)
    const ready = () => done()
    el.addEventListener('seeked', ready)
    el.currentTime = t
  })
}
async function sample() {
  clearFrames()
  if (
    ![start.value, end.value, interval.value].every(Number.isFinite) ||
    start.value < 0 ||
    end.value > duration.value ||
    end.value <= start.value ||
    interval.value < 1
  )
    return fail('请检查时间范围和抽帧间隔')
  const count = Math.ceil((end.value - start.value) / interval.value)
  if (count > props.limit) return fail('帧数超限，请缩短区间或增大间隔')
  const id = epoch,
    el = video.value,
    output = []
  el.pause()
  el.controls = false
  extracting.value = true
  try {
    for (let i = 0; i < count; i++) {
      const t = start.value + interval.value * i
      await seek(el, t)
      if (id !== epoch) return
      output.push(capture(el, nameOfFile + ' · ' + t.toFixed(2) + ' 秒', Number(t.toFixed(2))))
    }
    frames.value = output
  } catch {
    if (id === epoch) fail('视频抽帧失败，请调整区间或更换视频')
  } finally {
    extracting.value = false
    el.controls = true
  }
}
function point(e) {
  const r = e.currentTarget.getBoundingClientRect()
  return [(e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height].map((v) =>
    Math.max(0, Math.min(1000, Math.round(v * 1000))),
  )
}
function down(e) {
  if (props.wholeFrame || props.busy || e.button !== 0) return
  origin = point(e)
  e.currentTarget.setPointerCapture(e.pointerId)
}
function move(e) {
  if (!origin) return
  const [x, y] = point(e),
    [a, b] = origin
  draft.value = [Math.min(x, a), Math.min(y, b), Math.max(x, a), Math.max(y, b)]
}
function up(e) {
  if (!origin) return
  move(e)
  const [x, y, r, b] = draft.value
  if (r - x > 10 && b - y > 10) emit('area', draft.value)
  cancel()
}
function cancel() {
  origin = null
  draft.value = null
}
</script>
<style scoped>
.stage {
  flex: 1;
  background: #eef3f9;
  min-height: 290px;
  display: grid;
  place-items: center;
  border-radius: 8px;
  overflow: hidden;
}
.photo {
  position: relative;
  cursor: crosshair;
  max-width: 100%;
  touch-action: none;
  user-select: none;
}
.photo.whole { cursor: default; touch-action: auto; }
.stage img,
video {
  display: block;
  max-width: 100%;
  max-height: 460px;
}
video {
  width: 100%;
  max-height: 220px;
  background: #16283c;
}
.photo i {
  position: absolute;
  border: 2px solid #176bfd;
  box-shadow: 0 0 0 1600px #132d5060;
  pointer-events: none;
}
.empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
  border: none;
  color: #145ed8;
  background: none;
  cursor: pointer;
}
.strip {
  display: flex;
  gap: 8px;
  overflow: auto;
}
.strip button {
  border: 2px solid transparent;
  padding: 0;
  cursor: pointer;
}
.strip .chosen {
  border-color: #145ed8;
}
.strip img {
  display: block;
  object-fit: cover;
  width: 96px;
  height: 64px;
}
input[type='number'] {
  width: 80px;
  flex: none !important;
}
</style>
