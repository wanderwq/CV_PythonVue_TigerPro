<template>
  <div class="canvas">
    <div class="photo">
      <img ref="image" :src="src" alt="本次提交的画面" @load="layout" />
      <template v-if="annotated">
        <button
          v-for="group in groups"
          :key="group.key"
          type="button"
          class="bbox"
          :class="{ focus: group.indices.includes(selected) }"
          :style="boxStyle(group.bbox)"
          :aria-label="'定位目标 ' + group.indices.map(i => i + 1).join('、')"
          :title="group.indices.length > 1 ? '同框目标，点击切换' : '点击选择目标'"
          @click="pick($event, group)"
        />
      </template>
    </div>
    <div v-if="annotated && boxes.length" class="labels">
      <button
        v-for="{ t, i } in boxes"
        :key="i"
        ref="tags"
        type="button"
        class="target-tag"
        :data-index="i"
        :aria-pressed="i === selected"
        :style="positions[i]"
        :title="t.label + ' · ' + t.evidence"
        @click="emit('select', i)"
      >
        <b>{{ i + 1 }}</b><span>{{ t.label }}</span>
      </button>
    </div>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { boxStyle } from './util'
import { groupBoxes, placeLabels } from './annotationLayout'

const props = defineProps({ src: String, annotated: Boolean, boxes: Array, selected: Number })
const emit = defineEmits(['select'])
const image = ref(null)
const tags = ref([])
const positions = ref({})
const groups = computed(() => groupBoxes(props.boxes))
let observer

function layout() {
  if (!image.value || !props.annotated) return
  const sizes = new Map(tags.value.map(el => [
    Number(el.dataset.index), { width: el.offsetWidth, height: el.offsetHeight },
  ]))
  positions.value = placeLabels(groups.value, sizes, image.value.clientWidth, image.value.clientHeight)
}

function observe() {
  observer.disconnect()
  observer.observe(image.value)
  for (const el of tags.value) observer.observe(el)
  layout()
}

onMounted(() => {
  observer = new ResizeObserver(layout)
  observe()
})
watch([groups, () => props.annotated], observe, { flush: 'post' })
onBeforeUnmount(() => observer.disconnect())

function pick(event, group) {
  let choices = group.indices
  // Include partially overlapping and nested boxes, even behind the active outline.
  if (event.detail) {
    const rect = image.value.getBoundingClientRect()
    const x = (event.clientX - rect.left) * 1000 / rect.width
    const y = (event.clientY - rect.top) * 1000 / rect.height
    const hits = props.boxes.filter(({ t: { bbox: [l, top, r, b] } }) =>
      x >= l && x <= r && y >= top && y <= b,
    )
    if (hits.length) choices = hits.map(({ i }) => i)
  }
  emit('select', choices[(choices.indexOf(props.selected) + 1) % choices.length])
}
</script>

<style scoped>
.canvas {
  position: relative;
  align-self: center;
  max-width: 100%;
}
.photo {
  position: relative;
}
.photo img {
  display: block;
  max-width: 100%;
  max-height: 470px;
}
.bbox {
  position: absolute;
  border: 0;
  box-shadow: inset 0 0 0 2px #1099a9, inset 0 0 0 3px #00293966;
  background: transparent;
  padding: 0;
  cursor: pointer;
}
.bbox.focus,
.bbox:hover {
  box-shadow: inset 0 0 0 2px #ff8c2b, inset 0 0 0 3px #63200066;
  z-index: 1;
}
.labels {
  width: 0;
  min-width: 100%;
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}
.target-tag {
  display: flex;
  align-items: center;
  gap: 5px;
  width: max-content;
  max-width: min(200px, 100%);
  padding: 3px 7px;
  border: 0;
  border-radius: 4px;
  font-family: inherit;
  font-size: 12px;
  font-weight: 600;
  line-height: 18px;
  white-space: nowrap;
  color: white;
  background: #056371;
  box-shadow: 0 0 0 1px #ffffffaa, 0 1px 3px #0003;
  cursor: pointer;
  z-index: 2;
}
.target-tag[aria-pressed="true"] {
  background: #a43a05;
}
.target-tag span {
  overflow: hidden;
  text-overflow: ellipsis;
}
.target-tag:hover,
.target-tag:focus-visible {
  outline: 2px solid white;
  outline-offset: 1px;
}
</style>
