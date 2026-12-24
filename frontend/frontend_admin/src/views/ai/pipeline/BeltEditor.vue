<script setup>
import { computed, ref } from 'vue'
const props = defineProps({ sections: { type: Array, default: () => [] }, image: String })
const emit = defineEmits(['change', 'file'])
const stage = ref()
const dragging = ref(null)
const pending = ref(null)
const pairs = computed(() => props.sections)
const coords = (ps) => ps.map(([x,y]) => x * 1000 + ',' + y * 1000).join(' ')
const center = ([a,b]) => [(a[0]+b[0])/2, (a[1]+b[1])/2]
const axis = computed(() => coords(pairs.value.map(center)))
function point(e) {
  const rect = stage.value.getBoundingClientRect()
  const clamp = n => Math.round(Math.min(1, Math.max(0, n)) * 10000) / 10000
  return [clamp((e.clientX - rect.left) / rect.width), clamp((e.clientY - rect.top) / rect.height)]
}
function mark(e) {
  if (e.button !== 0 || pairs.value.length >= 16) return
  if (!pending.value) pending.value = point(e)
  else {
    emit('change', [...pairs.value, [pending.value, point(e)]])
    pending.value = null
  }
}
function grab(e, i, j) {
  stage.value.setPointerCapture(e.pointerId)
  dragging.value = [i, j]
}
function move(e) {
  if (!dragging.value) return
  const [i, j] = dragging.value
  const next = pairs.value.map(row => row.slice())
  next[i][j] = point(e)
  emit('change', next)
}
function preset(horizontal) {
  pending.value = null
  emit('change', horizontal ? [[[0,.2],[0,.8]], [[1,.2],[1,.8]]] : [[[.2,1],[.8,1]], [[.2,0],[.8,0]]])
}
function remove(i) {
  pending.value = null
  emit('change', pairs.value.filter((_, index) => index !== i))
}
</script>

<template>
  <section class="belt-editor">
    <strong>标定带边 · {{ pairs.length }} / 16 对</strong>
    <p>从入口到出口依次点选两侧边缘。每对点顺序保持一致，至少两对。拖动圆点可微调。</p>
    <label class="file">选择本地参考图
      <input type="file" accept="image/*" aria-label="选择带边参考图" @change="emit('file', $event)" />
    </label>
    <div ref="stage" class="surface" :class="{ blank: !image }" @pointerdown="mark"
      @pointermove="move" @lostpointercapture="dragging = null">
      <img v-if="image" :src="image" draggable="false" alt="输送带标定底图" />
      <svg viewBox="0 0 1000 1000" preserveAspectRatio="none">
        <polygon v-if="pairs.length >= 2" :points="coords([...pairs.map(p=>p[0]), ...pairs.map(p=>p[1]).reverse()])"
          fill="#14b8a633" stroke="#32e9f3" stroke-width="5"/>
        <polyline :points="axis" fill="none" stroke="#ffe082" stroke-width="5" stroke-dasharray="18 10"/>
        <polyline v-for="(pair,i) in pairs" :key="i" :points="coords(pair)" stroke="#f8fafc" stroke-width="4"/>
      </svg>
      <template v-for="(pair,i) in pairs" :key="i">
        <span v-for="([x,y],j) in pair" :key="j" class="pin" :class="{ other: j }"
          :style="{ left:x*100+'%',top:y*100+'%' }" @pointerdown.stop="grab($event,i,j)">{{ i+1 }}</span>
      </template>
      <span v-if="pending" class="pin" :style="{left:pending[0]*100+'%',top:pending[1]*100+'%'}">+</span>
    </div>
    <div class="tools">
      <button type="button" @click="preset(true)">横向示例 →</button>
      <button type="button" @click="preset(false)">纵向示例 ↑</button>
      <button type="button" :disabled="!pairs.length && !pending"
        @click="pending ? pending = null : remove(pairs.length-1)">撤回</button>
    </div>
    <p v-if="pending">请点选同一截面的另一侧边缘</p>
    <p v-else-if="pairs.length < 2">还需 {{ 2 - pairs.length }} 对边界点</p>
    <div v-for="(pair,i) in pairs" :key="i" class="row">
      <b>{{ i+1 }}</b>
      <span v-for="(pt,j) in pair" :key="j">{{ pt.map(v=>(100*v).toFixed(1)+'%').join(' / ') }}</span>
      <button type="button" :aria-label="'移除第'+(i+1)+'对'" @click="remove(i)">×</button>
    </div>
  </section>
</template>

<style scoped>
.belt-editor { color: #243e55; font-size: 13px; margin: 0 0 18px; line-height: 1.55 }
p { margin: 6px 0; color: #586e82 }
.file input { display:block; max-width:100%; margin-top:5px }
.surface { position:relative; background:#193449; touch-action:none; margin:16px 10px; cursor:crosshair; user-select:none }
.blank { aspect-ratio: 16/10; background:repeating-linear-gradient(0deg,#173549 0 19px,#244456 19px 20px) }
img { width:100%; display:block; pointer-events:none }
svg { position:absolute; inset:0; width:100%; height:100%; pointer-events:none }
.pin { position:absolute; transform:translate(-50%,-50%); border-radius:50%; width:17px; line-height:17px; font-weight:700;
  text-align:center; color:white; background:#0668bb; border:2px solid white; cursor:grab; box-shadow:0 1px 3px #10283a55 }
.other { background:#007b6c }
.tools,.row { display:flex; justify-content:space-between; align-items:center; gap:4px; flex-wrap:wrap }
.row { border-bottom:1px solid #dde6ed; font-size:12px; padding:5px 0; font-variant-numeric:tabular-nums }
button { color:#1466af; padding:3px 6px; border:1px solid #c9daea; background:white; cursor:pointer; border-radius:5px }
button:disabled { opacity:.45 }
</style>
