<template>
  <div class="box-editor" ref="root">
    <div class="tools">
      <label>新框类别</label>
      <el-select aria-label="新框类别" :model-value="activeClassId" style="width: 150px"
        @change="emit('update:activeClassId', $event)">
        <el-option v-for="(name, i) in classes" :key="i" :label="name" :value="i" />
      </el-select>
      <el-button-group>
        <el-button :disabled="!undoList.length || busy" title="Ctrl / ⌘ + Z" @click="undo">撤销</el-button>
        <el-button :disabled="!redoList.length || busy" title="Ctrl / ⌘ + Shift + Z" @click="redo">重做</el-button>
      </el-button-group>
      <el-button type="danger" plain :disabled="selected < 0 || busy" @click="remove">删除框</el-button>
      <el-button :disabled="!boxes.length || busy" @click="clearAll">清空本图</el-button>
      <el-button-group class="zoom">
        <el-button aria-label="缩小" :disabled="zoom <= 1" @click="zoomAt(zoom / 1.3)">−</el-button>
        <el-button title="恢复适应窗口" @click="resetZoom">{{ Math.round(zoom * 100) }}% · 适应</el-button>
        <el-button aria-label="放大" :disabled="zoom >= 12" @click="zoomAt(zoom * 1.3)">＋</el-button>
      </el-button-group>
    </div>
    <div class="workspace">
      <div class="viewport" ref="viewport" tabindex="-1" :class="{ panning: space || drag?.mode === 'pan' }"
        @pointerdown="begin" @pointermove="move" @pointerup="finish" @pointercancel="cancel"
        @lostpointercapture="cancel" @contextmenu.prevent="context" @wheel.prevent="wheel">
        <div class="sheet" :style="{ left: rect.x+'px', top: rect.y+'px', width: rect.width+'px', height: rect.height+'px' }">
          <img :src="image.src" draggable="false" alt="标注原图" />
          <slot name="overlay" />
          <div v-for="(box, i) in boxes" :key="i" :data-index="i"
            class="bbox" :class="{ selected: i === selected }" :style="boxStyle(i === selected && draft ? draft : box)">
            <span class="caption" :class="{ below: (box.cy-box.h/2)*rect.height + rect.y < 20 }">
              {{ i + 1 }} · {{ classes[box.classId] ?? box.className }}
            </span>
            <template v-if="i === selected">
              <i v-for="side in handles" :key="side" :data-handle="side" :style="handleStyle(side)" />
            </template>
          </div>
          <div v-if="drag?.mode === 'draw' && draft" class="bbox preview" :style="boxStyle(draft)" />
        </div>
        <div v-if="menu" ref="popup" class="popup" :style="{ left: menu.x+'px', top: menu.y+'px' }"
          @pointerdown.stop @wheel.stop @contextmenu.stop.prevent>
          <strong>修改第 {{ selected + 1 }} 个框的类别</strong>
          <button v-for="(name,i) in classes" :key="i" :class="{ current: boxes[selected]?.classId === i }"
            @click="reclassify(i)">{{ name }}</button>
          <button class="danger" @click="remove">删除框</button>
        </div>
      </div>
      <aside>
        <h4>标注对象 <span>{{ boxes.length }}</span></h4>
        <div v-if="selected >= 0" class="change">
          <label>第 {{ selected + 1 }} 个框的类别</label>
          <el-select aria-label="选中框的类别" :model-value="boxes[selected].classId" :disabled="busy" @change="reclassify">
            <el-option v-for="(name, i) in classes" :key="i" :label="name" :value="i" />
          </el-select>
        </div>
        <p v-if="!boxes.length">从图片空白处拖动，添加第一个框。</p>
        <div class="objects" ref="objects">
          <button v-for="(box,i) in boxes" :key="i" :class="{ current: i === selected }"
            :aria-pressed="i === selected" @click="selectObject(i)" @contextmenu.prevent="showMenu(i,$event)">
            <b :style="{ background: color(box.classId) }">{{ i+1 }}</b>
            <span>{{ classes[box.classId] ?? box.className }}</span>
            <small>{{ Math.round(box.w*image.width) }}×{{ Math.round(box.h*image.height) }}</small>
          </button>
        </div>
      </aside>
    </div>
    <div class="hint">空白处拖动画框 · 拖动框内移动 · 拖动控制点缩放 · 右键改类或删除 · 滚轮缩放 · 空格拖动画面 · 按住 Shift 可在框内新画</div>
  </div>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, shallowRef } from 'vue'
import { ElMessageBox } from 'element-plus'
import { clamp, fromCorners, handles, imageRect, transformBox } from './boxEditing'

const props = defineProps({
  image: { type: Object, required: true },
  boxes: { type: Array, required: true },
  classes: { type: Array, required: true },
  activeClassId: { type: Number, required: true },
  disabled: Boolean,
})
const emit = defineEmits(['update:boxes', 'update:activeClassId'])
const root = ref(null)
const objects = ref(null)
const viewport = ref(null)
const popup = ref(null)
const selected = ref(-1)
const menu = ref(null)
const space = ref(false)
const confirming = ref(false)
const undoList = shallowRef([])
const redoList = shallowRef([])
const drag = shallowRef(null)
const draft = shallowRef(null)
const busy = computed(() => props.disabled || confirming.value || !!drag.value)
const colors = ['#c21864', '#00758c', '#ad5500', '#187747', '#6050cc', '#a32229']
const color = id => colors[id % colors.length]
const view = reactive({ width: 0, height: 0 })
const zoom = ref(1)
const pan = ref({ x: 0, y: 0 })
const rect = computed(() => imageRect(view, props.image, zoom.value, pan.value))
const pct = n => (n * 100) + '%'
const boxStyle = box => ({
  left: pct(box.cx - box.w/2), top: pct(box.cy - box.h/2),
  width: pct(box.w), height: pct(box.h), '--box': color(box.classId),
})
const handleStyle = side => ({
  left: side.includes('w') ? '0' : side.includes('e') ? '100%' : '50%',
  top: side.includes('n') ? '0' : side.includes('s') ? '100%' : '50%',
  cursor: side + '-resize',
})

// Box arrays are immutable. One drag, regardless of pointer event count, adds one entry.
const snapshot = () => ({ boxes: props.boxes, selected: selected.value })
function commit(boxes, index) {
  undoList.value = [...undoList.value.slice(-99), snapshot()]
  redoList.value = []
  selected.value = index
  menu.value = null
  emit('update:boxes', boxes)
}
const undo = () => restore(undoList, redoList)
const redo = () => restore(redoList, undoList)
function restore(from, to) {
  if (busy.value || !from.value.length) return
  const state = from.value.at(-1)
  to.value = [...to.value, snapshot()]
  from.value = from.value.slice(0, -1)
  menu.value = null
  selected.value = state.selected
  emit('update:boxes', state.boxes)
}
function replace(box) {
  commit(props.boxes.map((b, i) => i === selected.value ? box : b), selected.value)
}
function reclassify(id) {
  menu.value = null
  const box = props.boxes[selected.value]
  if (!busy.value && box && box.classId !== id) replace({ ...box, classId: id, className: props.classes[id] })
}
function remove() {
  if (busy.value || selected.value < 0) return
  commit(props.boxes.filter((_,i) => i !== selected.value), -1)
}
async function clearAll() {
  if (busy.value || !props.boxes.length) return
  confirming.value = true
  try {
    await ElMessageBox.confirm('将清空本图的 ' + props.boxes.length + ' 个框。清空后可以撤销，点击「保存标注」才会写入平台。', '确认清空本图标注？',
      { type: 'warning', confirmButtonText: '确认清空', cancelButtonText: '取消' })
    if (root.value) commit([], -1)
  } catch (e) {
    if (e !== 'cancel' && e !== 'close') throw e
  } finally {
    confirming.value = false
  }
}

function resetZoom() {
  pan.value = { x: 0, y: 0 }
  zoom.value = 1
}
function position(e) {
  const r = viewport.value.getBoundingClientRect()
  return { x: e.clientX - r.left, y: e.clientY - r.top }
}
function zoomAt(level, point = { x: view.width / 2, y: view.height / 2 }) {
  if (drag.value) return
  menu.value = null
  const old = rect.value
  const next = clamp(level, 1, 12)
  const ratio = next / zoom.value
  pan.value = {
    x: point.x - (point.x - old.x) * ratio - (view.width - old.width * ratio) / 2,
    y: point.y - (point.y - old.y) * ratio - (view.height - old.height * ratio) / 2,
  }
  zoom.value = next
}
function wheel(e) {
  zoomAt(zoom.value * Math.exp(-clamp(e.deltaY * (e.deltaMode ? 16 : 1), -160, 160) * 0.002), position(e))
}
function selectObject(i) {
  if (busy.value) return
  selected.value = i
  const b = props.boxes[i]
  if (zoom.value > 1) pan.value = { x: (0.5 - b.cx) * rect.value.width, y: (0.5 - b.cy) * rect.value.height }
}
function revealSelection() {
  nextTick(() => {
    const list = objects.value
    const row = list?.children[selected.value]
    if (!row) return
    if (row.offsetTop < list.scrollTop) list.scrollTop = row.offsetTop
    if (row.offsetTop + row.offsetHeight > list.scrollTop + list.clientHeight) {
      list.scrollTop = row.offsetTop + row.offsetHeight - list.clientHeight
    }
  })
}
function context(e) {
  const target = e.target.closest('[data-index]')
  if (target) showMenu(Number(target.dataset.index), e)
  else menu.value = null
}
async function showMenu(i, e) {
  if (busy.value) return
  selected.value = i
  revealSelection()
  const p = position(e)
  menu.value = p
  await nextTick()
  if (popup.value) menu.value = {
    x: clamp(p.x, 0, view.width - popup.value.offsetWidth),
    y: clamp(p.y, 0, view.height - popup.value.offsetHeight),
  }
}
function closeMenu(e) {
  if (!popup.value?.contains(e.target)) menu.value = null
}

function begin(e) {
  if (busy.value || e.button > 1 || !e.isPrimary || (e.ctrlKey && e.button === 0)) return
  const p = position(e)
  const r = rect.value
  const hit = e.target.closest('[data-index]')
  const action = { pointerId: e.pointerId, p, r }
  if (space.value || e.button === 1) {
    action.mode = 'pan'
  } else if (hit && !e.shiftKey) {
    selected.value = Number(hit.dataset.index)
    revealSelection()
    action.mode = e.target.dataset.handle || 'move'
    action.box = props.boxes[selected.value]
  } else {
    selected.value = -1
    if (!props.classes.length || p.x < r.x || p.x > r.x+r.width || p.y < r.y || p.y > r.y+r.height) return
    action.mode = 'draw'
  }
  e.preventDefault()
  viewport.value.focus({ preventScroll: true })
  viewport.value.setPointerCapture(e.pointerId)
  drag.value = action
}
function move(e) {
  const d = drag.value
  if (!d || e.pointerId !== d.pointerId) return
  const { p, r, mode } = d
  const q = position(e)
  const dx = q.x - p.x, dy = q.y - p.y
  if (mode === 'pan') {
    pan.value = { x: r.x - (view.width-r.width)/2 + dx, y: r.y - (view.height-r.height)/2 + dy }
  } else if (mode === 'draw') {
    const box = fromCorners((p.x-r.x)/r.width, (p.y-r.y)/r.height,
      clamp((q.x-r.x)/r.width, 0, 1), clamp((q.y-r.y)/r.height, 0, 1))
    draft.value = { ...box, classId: props.activeClassId, className: props.classes[props.activeClassId] }
  } else {
    draft.value = Math.hypot(dx,dy) < 2 ? null : transformBox(d.box, mode, dx/r.width, dy/r.height, props.image)
  }
}
function finish(e) {
  const d = drag.value
  if (!d || d.pointerId !== e.pointerId) return
  move(e)
  const box = draft.value
  cancel()
  if (!box || props.disabled) return
  if (d.mode === 'draw') {
    if (box.w*d.r.width < 4 || box.h*d.r.height < 4 || box.w*props.image.width < 1 || box.h*props.image.height < 1) return
    commit([...props.boxes, box], props.boxes.length)
    revealSelection()
  } else if (JSON.stringify(d.box) !== JSON.stringify(box)) replace(box)
}
function cancel() {
  drag.value = null
  draft.value = null
}
function blur() {
  cancel()
  space.value = false
  menu.value = null
}
function keyUp(e) {
  if (e.code === 'Space') space.value = false
}
function keyDown(e) {
  if (props.disabled || confirming.value || !root.value?.offsetWidth || e.target?.closest?.('input,textarea,[contenteditable=true]')) return
  const ctrl = e.ctrlKey || e.metaKey
  const key = e.key.toLowerCase()
  if (key === 'escape') blur()
  else if (e.code === 'Space' && !ctrl && (viewport.value.matches(':hover') || !e.target?.closest?.('button'))) {
    space.value = true
    e.preventDefault()
  } else if (ctrl && (key === 'z' || key === 'y')) {
    e.preventDefault()
    if (key === 'y' || e.shiftKey) redo()
    else undo()
  } else if (selected.value >= 0 && (key === 'delete' || key === 'backspace')) {
    e.preventDefault()
    remove()
  }
}
let observer
onMounted(() => {
  observer = new ResizeObserver(([entry]) => {
    cancel()
    view.width = entry.contentRect.width
    view.height = entry.contentRect.height
    menu.value = null
  })
  observer.observe(viewport.value)
  window.addEventListener('keydown', keyDown)
  window.addEventListener('keyup', keyUp)
  window.addEventListener('blur', blur)
  document.addEventListener('pointerdown', closeMenu, true)
})
onBeforeUnmount(() => {
  observer.disconnect()
  window.removeEventListener('keydown', keyDown)
  window.removeEventListener('keyup', keyUp)
  window.removeEventListener('blur', blur)
  document.removeEventListener('pointerdown', closeMenu, true)
})
defineExpose({ busy: computed(() => confirming.value || !!drag.value) })
</script>

<style scoped>
.box-editor { container-type: inline-size; }
.tools, .hint { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; color: #53637a; font-size: 13px; }
.tools { margin-bottom: 10px; }
.tools > .el-button + .el-button { margin-left: 0; }
.zoom { margin-left: auto; }
.workspace { display: grid; grid-template-columns: minmax(0, 1fr) 212px; gap: 12px; --height: clamp(380px, 60vh, 860px); }
.viewport {
  height: var(--height); background: #172233; border-radius: 10px;
  position: relative; isolation: isolate; overflow: hidden; touch-action: none;
  user-select: none; cursor: crosshair;
}
.sheet, .sheet img, .bbox, .caption, .bbox i { position: absolute; }
.sheet img { inset: 0; width: 100%; height: 100%; pointer-events: none; }
.bbox { cursor: move; box-shadow: inset 0 0 0 2px var(--box), 0 0 0 1px #ffffff90; }
.bbox.selected { z-index: 2; background: #eff6ff26; outline: 1px solid white; }
.bbox.preview { outline: 1px dashed white; pointer-events: none; }
.caption {
  pointer-events: none; left: 0; bottom: 100%; padding: 2px 5px; border-radius: 3px 3px 0 0;
  white-space: nowrap; background: var(--box); color: white; font: 600 12px/16px system-ui;
}
.caption.below { bottom: auto; top: 100%; }
.bbox i {
  box-sizing: border-box; width: 9px; height: 9px; border: 2px solid var(--box);
  border-radius: 2px; background: white; transform: translate(-50%, -50%);
}
.panning, .panning .sheet * { cursor: grab !important; }
aside, .popup {
  background: white; border: 1px solid #dce4ee; color: #1e3351; border-radius: 10px; overflow: hidden;
}
aside { display: flex; flex-direction: column; height: var(--height); box-sizing: border-box; }
h4 { display: flex; justify-content: space-between; margin: 0; padding: 12px; font-size: 14px; background: #f5f8fc; }
h4 span { color: #1766c6; }
.change { padding: 10px; border-bottom: 1px solid #e7edf5; }
.change label { display: block; margin-bottom: 6px; font-size: 12px; }
aside p { padding: 0 12px; color: #526580; font-size: 13px; }
.objects { position: relative; overflow: auto; }
.objects button, .popup button {
  display: flex; gap: 7px; align-items: center; width: 100%; cursor: pointer; text-align: left;
  padding: 10px; border: none; background: transparent; color: inherit; font-size: 13px; overflow-wrap: anywhere;
}
.objects button:hover, .popup button:hover { background: #f1f6fc; }
.objects button.current, .popup button.current { background: #e4f0ff; color: #135aa7; box-shadow: inset 3px 0 #2875d8; }
.objects button b { min-width: 21px; text-align: center; line-height: 21px; color: white; border-radius: 5px; font-size: 12px; }
.objects button small { margin-left: auto; color: #516681; font-variant-numeric: tabular-nums; }
.popup { position: absolute; z-index: 3; width: min(200px, 95%); max-height: 82%; overflow: auto; box-shadow: 0 6px 26px #0b203d38; cursor: default; }
.popup strong { display: block; font-size: 12px; padding: 10px; color: #53637a; }
.popup .danger { color: #bf2338; border-top: 1px solid #e7edf5; }
.hint { padding: 9px 0; font-size: 12px; line-height: 1.8; }
@container (max-width: 680px) {
  .workspace { grid-template-columns: minmax(0,1fr); }
  aside { height: auto; max-height: 245px; }
  .zoom { margin-left: 0; }
}
</style>
