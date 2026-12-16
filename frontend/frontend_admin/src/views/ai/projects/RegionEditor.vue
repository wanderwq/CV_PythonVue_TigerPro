<template>
  <el-button @click="open">{{
    modelValue?.length ? '调整区域 · ' + modelValue.length + ' 点' : line ? '画越界线' : '绘制监测区'
  }}</el-button>
  <el-dialog
    v-model="visible"
    append-to-body
    destroy-on-close
    width="min(850px,95vw)"
    :title="line ? '选择线段起点与终点' : '沿监测区域边缘依次选点'"
  >
    <div class="stage" @click="pick">
      <img :src="image || cameraApi.streamUrl(cameraId)" @error="fail = true" alt="相机实时预览" />
      <svg viewBox="0 0 1000 1000" preserveAspectRatio="none">
        <polygon v-if="!line" :points="coords" fill="#04c1b633" stroke="#00e9da" stroke-width="4" />
        <polyline v-else :points="coords" fill="none" stroke="#00e9da" stroke-width="5" />
        <circle
          v-for="([x, y], i) in points"
          :key="i"
          :cx="x * 1000"
          :cy="y * 1000"
          r="8"
          fill="white"
          stroke="#0368cc"
          stroke-width="3"
        />
      </svg>
    </div>
    <p v-if="fail">画面不可用，请检查相机权限与连接。</p>
    <template #footer>
      <el-button @click="points.pop()">撤销一点</el-button><el-button @click="points = []">重画</el-button>
      <el-button
        type="primary"
        :disabled="fail || (line ? points.length !== 2 : points.length < 3)"
        @click="apply"
        >使用当前{{ line ? '线段' : '区域' }}</el-button
      >
    </template>
  </el-dialog>
</template>
<script setup>
import { computed, ref } from 'vue'
import { cameraApi } from '../../../api/camera'
const props = defineProps({ modelValue: Array, cameraId: Number, line: Boolean, image: String })
const emit = defineEmits(['update:modelValue', 'change'])
const visible = ref(false),
  points = ref([]),
  fail = ref(false)
const coords = computed(() => points.value.map(([x, y]) => [x * 1000, y * 1000].join(',')).join(' '))
function open() {
  points.value = [...(props.modelValue || [])]
  fail.value = false
  visible.value = true
}
function pick(e) {
  if (props.line && points.value.length >= 2) return
  const r = e.currentTarget.getBoundingClientRect()
  points.value.push([
    +((e.clientX - r.left) / r.width).toFixed(5),
    +((e.clientY - r.top) / r.height).toFixed(5),
  ])
}
function apply() {
  emit('update:modelValue', points.value)
  emit('change')
  visible.value = false
}
</script>
<style scoped>
.stage {
  position: relative;
  cursor: crosshair;
  background: #f0f5fc;
  color: #172e48;
}
.stage img {
  display: block;
  width: 100%;
}
.stage svg {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
}
</style>
