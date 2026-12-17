<template>
  <article
    :class="{ selected }"
    @click="$emit('pick')"
    @dblclick="$emit('zoom')"
    @dragover.prevent
    @drop.prevent="$emit('assign', Number($event.dataTransfer.getData('text/plain')))"
  >
    <template v-if="cell">
      <img
        ref="media"
        v-if="image && !blocked"
        :key="grid ? 'grid' : image"
        :src="image"
        :alt="camera?.name"
        @load="loaded"
        @error="failed"
      />
      <span v-if="hint" class="message">{{ hint }}</span>
      <header>
        <b>{{ index + 1 }} · {{ camera?.name || '受限机位' }}</b>
        <button title="单格重试" aria-label="单格重试" @click.stop="retry" @dblclick.stop>↻</button>
        <button title="清空" aria-label="清空" @click.stop="$emit('assign', 0)" @dblclick.stop>×</button>
      </header>
      <footer v-if="task">{{ task.name }} {{ task.models }} · {{ clock(task.updated) }}</footer>
    </template>
    <span v-else class="message empty">＋　{{ index + 1 }} · 选择或拖入机位</span>
  </article>
</template>
<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { cameraApi } from '../../../api/camera'
import { pipelineApi } from '../../../api/pipeline'
import { mtmcApi } from '../../../api/mtmc'
const props = defineProps({
  cell: Object,
  camera: Object,
  index: Number,
  selected: Boolean,
  task: Object,
  reconnect: Boolean,
  grid: Boolean,
  frame: Object,
  failure: Boolean,
  now: Number,
})
const emit = defineEmits(['assign', 'pick', 'zoom', 'retry'])
const media = ref(),
  url = ref(''),
  state = ref(''),
  started = ref(0)
const firstMs = ref(null)
let timeout,
  retries = 0
const clock = (t) => (t ? new Date(t * 1000).toLocaleTimeString() : '等待更新')
const blocked = computed(() => {
  if (!props.cell) return ''
  if (!props.camera) return '机位已删除或无访问权限'
  if (props.camera.status !== '0') return '机位已停用'
  if (props.cell.overlay && !props.task) return '叠加已停止或无访问权限'
  if (!props.cell.overlay && props.camera.state === '源不可用') return '视频源不可用'
  return ''
})
const image = computed(() => (props.grid ? props.frame?.url : url.value))
const hint = computed(() => {
  if (blocked.value) return blocked.value
  if (props.task?.updated && props.now - props.task.updated * 1000 > 10000) return '识别画面未更新'
  if (props.task?.stalled) return '应用叠加异常'
  if (props.grid) {
    if (props.failure) return '分屏连接中断'
    if (!props.frame) return props.now - started.value > 10000 ? '等待超时，请诊断' : '连接中…'
    if (props.now - props.frame.at > 5000) return '画面停滞'
  }
  if (!props.cell?.overlay && ['停滞', '中断'].includes(props.camera?.state))
    return props.camera.fault || '视频停滞'
  return state.value
})
function playback() {
  if (!props.cell || !props.camera) return null
  return {
    id: props.camera.id,
    index: props.index + 1,
    state: hint.value || (firstMs.value == null ? '等待首帧' : '已解码'),
    firstMs: firstMs.value,
    overlay: !!props.cell.overlay,
  }
}
defineExpose({ playback })

function disconnect() {
  clearTimeout(timeout)
  // Removing an MJPEG image from the DOM alone can leave its HTTP request open in Chromium.
  if (media.value) media.value.removeAttribute('src')
}
function connect() {
  disconnect()
  url.value = ''
  started.value = Date.now()
  firstMs.value = null
  state.value = ''
  if (blocked.value || !props.cell || props.grid) return
  const { id, overlay } = props.cell
  state.value = '连接中…'
  const stamp = Date.now() + '-' + props.index
  url.value = !overlay
    ? cameraApi.streamUrl(id, stamp)
    : overlay.startsWith('eva:')
      ? pipelineApi.overlayUrl(overlay.slice(4), stamp)
      : mtmcApi.overlayUrl(overlay.slice(5), id, stamp)
  timeout = setTimeout(failed, 14000)
}
function loaded() {
  if (firstMs.value == null) firstMs.value = Date.now() - started.value
  clearTimeout(timeout)
  retries = 0
  state.value = ''
}
function failed() {
  disconnect()
  if (props.grid) return
  url.value = ''
  state.value = props.reconnect ? '连接中断 · 正在重连' : '连接失败，请重试'
  if (props.reconnect) timeout = setTimeout(connect, Math.min(30000, 1000 * 2 ** Math.min(retries++, 5)))
}
function retry() {
  retries = 0
  if (props.grid) emit('retry')
  else connect()
}
watch(
  () => [props.cell?.id, props.cell?.overlay, blocked.value, props.grid].join('|'),
  () => {
    retries = 0
    connect()
  },
  { immediate: true },
)
watch(
  () => props.reconnect,
  () => {
    if (!url.value) connect()
  },
)
onBeforeUnmount(disconnect)
</script>
<style scoped>
article {
  position: relative;
  background: #eaf0f8;
  border: 2px solid transparent;
  min-width: 0;
  min-height: 0;
  overflow: hidden;
  border-radius: 9px;
  cursor: pointer;
}
article.selected {
  border-color: #2473ee;
  box-shadow: 0 0 0 1px #2473ee;
}
img {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: contain;
  background: #142338;
}
.message {
  position: absolute;
  top: 50%;
  left: 50%;
  transform: translate(-50%, -50%);
  font-size: 13px;
  padding: 7px 10px;
  background: #fffefaeb;
  color: #8a4d0e;
  border-radius: 6px;
  text-align: center;
  width: max-content;
  max-width: 90%;
}
.empty {
  background: none;
  color: #536985;
}
header,
footer {
  position: absolute;
  left: 0;
  right: 0;
  display: flex;
  align-items: center;
  background: #142c46d9;
  padding: 3px 8px;
  color: white;
  font-size: 12px;
}
header {
  top: 0;
}
footer {
  bottom: 0;
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
header b {
  margin-right: auto;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
button {
  border: 0;
  background: transparent;
  color: inherit;
  font-size: 18px;
  cursor: pointer;
}
button:hover {
  background: #ffffff38;
}
</style>
