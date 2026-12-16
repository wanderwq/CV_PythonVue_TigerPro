<template>
  <el-button :disabled="busy" plain type="primary" @click="open">
    {{ modelValue ? '修改火炬区域' : '标记火炬区域' }}
  </el-button>
  <el-button v-if="modelValue" :disabled="busy" link @click="emit('update:modelValue', null)">清除区域</el-button>
  <el-dialog v-model="visible" title="确认受控火炬区域" append-to-body destroy-on-close
             width="min(780px, 95vw)" top="5vh" :close-on-click-modal="false" @close="dispose">
    <p>拖动框选已确认的固定火炬，靠近画面边缘会自动贴边。请检查整个片段，避开设备和作业区。镜头移动时请清除区域。</p>
    <div v-if="url" class="frame" @pointerdown.prevent="begin" @pointermove="move"
         @pointerup="end" @pointercancel="cancel">
      <video :src="url" ref="player" muted playsinline preload="auto" @loadedmetadata="init"
             @seeked="ready = true" @loadeddata="ready = true" @error="failed" />
      <div v-if="draft" class="rect" :style="boxStyle" />
    </div>
    <p v-else>{{ error || '正在载入原片…' }}</p>
    <div v-if="player && last > startSec">
      <input aria-label="查看片段" type="range" :min="startSec" :max="last" step="0.1"
             :value="time" @input="seek(Number($event.target.value))" />
      {{ time.toFixed(1) }} 秒
    </div>
    <template #footer>
      <span>{{ valid ? '仅对当前片段生效' : '宽高至少 2%，面积最多占画面 35%' }}</span>
      <el-button @click="visible = false">取消</el-button>
      <el-button type="primary" :disabled="!ready || !valid || !!anchor || busy" @click="save">确认区域</el-button>
    </template>
  </el-dialog>
</template>

<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { offshoreFireApi } from '../../../api/offshoreFire'

const props = defineProps({
  modelValue: Array, videoKey: String, file: File, startSec: Number, seconds: Number, busy: Boolean,
})
const emit = defineEmits(['update:modelValue'])
const visible = ref(false)
const player = ref(null)
const url = ref('')
const error = ref('')
const ready = ref(false)
const time = ref(0)
const last = ref(0)
const draft = ref(null)
const anchor = ref(null)
let requestId = 0

const valid = computed(() => {
  if (!draft.value) return false
  const [x, y, u, v] = draft.value
  return u - x >= .02 && v - y >= .02 && (u - x) * (v - y) <= .35
})
const boxStyle = computed(() => {
  const [x, y, u, v] = draft.value
  return { inset: [y, 1-u, 1-v, x].map(n => 100*n + '%').join(' '),
    borderColor: valid.value ? '#fde047' : '#ff4747' }
})

function dispose() {
  requestId++
  ready.value = false
  anchor.value = null
  if (url.value) URL.revokeObjectURL(url.value)
  url.value = ''
}
function failed() {
  dispose()
  error.value = '无法预览原片，请检查视频格式。未保存新的区域。'
}
async function open() {
  const id = ++requestId
  draft.value = props.modelValue
  error.value = ''
  visible.value = true
  try {
    const blob = props.file || await offshoreFireApi.video(props.videoKey)
    if (id === requestId) url.value = URL.createObjectURL(blob)
  } catch {
    if (id === requestId) failed()
  }
}
function init() {
  last.value = Math.min(player.value.duration, props.startSec + props.seconds)
  seek(props.startSec)
}
function seek(t) {
  time.value = t
  player.value.currentTime = t
}
function point(e) {
  const rect = e.currentTarget.getBoundingClientRect()
  // Make the outermost pixel selectable without changing the confirmed box on the server.
  const snap = (px, size) => px <= 4 ? 0 : px >= size - 4 ? 1 : px / size
  return [snap(e.clientX - rect.left, rect.width), snap(e.clientY - rect.top, rect.height)]
}
function begin(e) {
  if (!ready.value || !e.isPrimary || e.button !== 0) return
  e.currentTarget.setPointerCapture(e.pointerId)
  anchor.value = point(e)
  draft.value = null
}
function move(e) {
  if (!anchor.value || !e.isPrimary) return
  const [x, y] = anchor.value
  const [u, v] = point(e)
  draft.value = [Math.min(x,u), Math.min(y,v), Math.max(x,u), Math.max(y,v)]
}
function end(e) {
  if (!e.isPrimary) return
  move(e)
  anchor.value = null
}
function cancel() {
  anchor.value = null
  draft.value = props.modelValue
}
function save() {
  emit('update:modelValue', draft.value)
  visible.value = false
}
watch(() => [props.file, props.videoKey, props.startSec], () => { visible.value = false })
onBeforeUnmount(dispose)
</script>

<style scoped>
.frame { position: relative; touch-action: none; cursor: crosshair; user-select: none; background: #111827; }
video { display: block; width: 100%; height: auto; pointer-events: none; }
.rect { position: absolute; border: 2px solid; background: #fde04720; pointer-events: none; }
input { width: 80%; vertical-align: middle; }
span { margin-right: 12px; font-size: 13px; }
</style>
