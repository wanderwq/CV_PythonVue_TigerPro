<template>
  <div class="candidate-test">
    <Media whole-frame :limit="8" :busy="busy" @frames="selectFrames" />
    <section>
      <h3>候选 V{{ version.number }} · 任务 #{{ version.jobId }}</h3>
      <p>仅使用候选权重逐帧检测，不触发告警或发布。</p>
      <div class="controls">
        <label>置信度 <el-input-number v-model="confidence" :min="0.01" :max="1" :step="0.05" :precision="2" :disabled="busy" /></label>
        <el-button type="primary" :loading="busy" :disabled="!frames.length || !confidence" @click="run">
          {{ busy ? results.length + ' / ' + frames.length : '开始测试' }}
        </el-button>
      </div>
      <article v-for="(result,i) in results" :key="i">
        <strong>{{ result.name }} · {{ result.count }} 个目标</strong>
        <img :src="'data:image/jpeg;base64,' + result.imageBase64" alt="候选版本检测结果" />
        <p v-for="(box,j) in result.detections" :key="j">{{ box.className }} · {{ (box.confidence * 100).toFixed(1) }}% · [{{ box.bbox.join(', ') }}]</p>
      </article>
    </section>
  </div>
</template>
<script setup>
import { ref, onBeforeUnmount } from 'vue'
import { trainingApi } from '../../../api/ai'
import Media from '../vl/Media.vue'

const props = defineProps({ version: { type:Object, required:true } })
const frames = ref([]), results = ref([]), busy = ref(false), confidence = ref(0.25)
let generation = 0
onBeforeUnmount(() => { generation++ })
function selectFrames(items) {
  generation++
  frames.value = items
  results.value = []
}
async function run() {
  const token = ++generation
  busy.value = true
  results.value = []
  try {
    for (const frame of frames.value) {
      const file = frame.file || await (await fetch(frame.src)).blob()
      if (generation !== token) break
      const form = new FormData()
      form.append('image', file, frame.file?.name || 'frame.jpg')
      form.append('conf', String(confidence.value))
      const {data} = await trainingApi.testJob(props.version.jobId, form)
      if (generation !== token) break
      results.value.push({ ...data, name:frame.name })
    }
  } finally { busy.value = false }
}
</script>
<style scoped>
.candidate-test {display:grid;grid-template-columns:repeat(auto-fit,minmax(min(350px,100%),1fr));gap:20px;padding:8px 0;color:#234263}
section,article {min-width:0;overflow-wrap:anywhere}
:deep(.vl-row),.controls {display:flex;align-items:center;flex-wrap:wrap;gap:10px;margin:10px 0}
:deep(.between) {justify-content:space-between}
:deep(select),:deep(input[type=number]) {max-width:100%;border:1px solid #cddbe8;padding:6px;border-radius:5px}
:deep(input[type=number]) {width:72px}
article {margin-top:14px}
article img {display:block;width:100%;margin:8px 0;border-radius:6px}
h3,p {margin:5px 0}
p {font-size:13px;color:#506d89}
</style>
