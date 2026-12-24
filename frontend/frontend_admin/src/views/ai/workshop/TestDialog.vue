<template>
  <el-dialog :model-value="true" :title="model.modelName" width="min(1150px,96vw)" top="5vh" append-to-body
    :close-on-click-modal="false" @closed="emit('close')">
    <div class="test-layout">
      <div class="stage">
        <img v-if="result?.imageBase64 && !original" :src="'data:image/jpeg;base64,' + result.imageBase64" alt="本次检测结果" />
        <img v-else-if="input" :src="input" alt="待检测图片" />
        <div class="pair" v-else-if="parts.includes('pair')">
          <PreviewImage :model="model" part="sample" zoom />
          <PreviewImage :model="model" part="pair" zoom />
        </div>
        <PreviewImage v-else-if="model.example?.inputOnly && model.example.hasSample" :model="model" part="sample" zoom />
        <PreviewImage v-else-if="model.example && !model.example.inputOnly" :model="model" part="result" zoom />
        <p v-else>{{ direct ? '选择图片开始测试' : '暂无实测效果图' }}</p>
      </div>
      <section>
        <h3>{{ taskLabel(model.task) }} · {{ model.category || '未分类' }}</h3>
        <p>{{ model.modelKey }}　{{ model.version }}</p>
        <template v-if="model.example && !model.example.inputOnly && !file">
          <p>实测样例 · {{ exampleLabel(model.example) }}<template v-if="model.example.confidence != null"> · 阈值 {{ model.example.confidence }}</template></p>
          <p>{{ parts.includes('pair') ? '点击图片可放大查看两张测试原图' : '点击效果图可放大查看' }}</p>
          <p v-if="model.example.note">{{ model.example.note }}</p>
          <audio v-if="audioUrl" :src="audioUrl" aria-label="样例音频" controls preload="metadata" />
          <p v-else-if="audioFailed">样例音频加载失败</p>
        </template>
        <template v-if="model.state!=='可测试'">
          <p>当前状态　{{ model.state }}</p>
          <el-button @click="router.push('/ai/model')">打开模型管理</el-button>
        </template>
        <template v-else-if="direct">
          <input type="file" ref="picker" hidden accept="image/png,image/jpeg,image/webp,image/bmp" @change="choose" />
          <div class="actions">
            <el-button icon="Upload" :disabled="busy" @click="picker.click()">选择图片</el-button>
            <el-button v-if="model.example?.hasSample" type="primary" plain :disabled="busy || !settings?.ready" @click="sample">用样图测试</el-button>
          </div>
          <p v-if="file">{{ file.name }}
            <el-button v-if="result?.imageBase64" link type="primary" @click="original = !original">{{ original ? '查看检测结果' : '查看原图' }}</el-button>
          </p>
          <DetectionSettings :id="model.id" ref="settings" />
          <label v-if="industrial">
            <el-switch v-model="review" :disabled="busy" aria-label="工业辅助定位" />
            辅助定位（仅供复核，不告警）
          </label>
          <label v-if="!settings?.supported">置信度阈值
            <el-input-number v-model="confidence" :min=".01" :max="1" :step=".05" :precision="2" size="small" />
          </label>
          <el-input v-if="model.library==='vlm-fo1'" v-model="prompt" placeholder="描述要定位的目标" />
          <el-input v-if="model.modelKey?.includes('omdet')" v-model="classes" placeholder="目标类别，用英文逗号分隔" />
          <el-button class="run" type="primary" :loading="busy" :disabled="!file || !settings?.ready || !store.hasPerm('ai:model:query')" @click="run(false)">开始检测</el-button>
          <div v-if="result" aria-live="polite">
            <h3>本次检出 {{ result.count }} 个目标</h3>
            <p v-if="result.se5?.review">{{ result.se5.review }}</p>
            <DetectionSummary :result="result" />
            <div class="hits">
              <p v-for="(hit,i) in result.detections" :key="i">{{ hit.className }}　{{ (hit.confidence*100).toFixed(1) }}%<template v-if="hit.reviewOnly"> · {{ hit.stage }}</template></p>
            </div>
            <el-button v-if="result.count && !demo && !result.se5?.localizer && !result.se5?.scaledReview && store.hasPerm('ai:model:edit')" :disabled="busy" @click="publish">重新检测并发布样例</el-button>
          </div>
        </template>
        <template v-else>
          <div class="actions">
            <el-button v-if="parts.length" type="primary" :loading="busy" @click="tryExample">{{ sampleLabel }}</el-button>
            <el-button :disabled="busy" @click="enter()">进入专用测试页</el-button>
          </div>
          <p v-if="comparison" aria-live="polite">本次余弦相似度 {{ comparison.similarity }} · {{ comparison.dimension }} 维特征</p>
        </template>
      </section>
    </div>
  </el-dialog>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { stageSample } from '../../../utils/workshopSelection'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useUserStore } from '../../../store/user'
import { modelApi } from '../../../api/ai'
import { taskLabel } from '../../dashboardCatalog'
import DetectionSettings from '../DetectionSettings.vue'
import DetectionSummary from '../DetectionSummary.vue'
import PreviewImage from './PreviewImage.vue'
import { target, exampleLabel } from './catalog'

const props = defineProps({ model:Object })
const emit = defineEmits(['close','published'])
const router = useRouter()
const store = useUserStore()
const direct = computed(()=>target(props.model)==='image' && props.model.state==='可测试')
const industrial = computed(() => ['bm-sludge-machine','bm-oil-level','bm-electric-spacer'].includes(props.model.modelKey))
const review = ref(true)
const file = ref(null)
const picker = ref()
const input = ref('')
const settings = ref()
const busy = ref(false)
const result = ref(null)
const demo = ref(false)
const original = ref(false)
const comparison = ref(null)
const parts = computed(() => props.model.example?.inputs || [])
const sampleLabel = computed(() => {
  if (parts.value.includes('pair')) return '比对两张样图'
  if (parts.value.includes('volume')) return '使用 CT 样本'
  if (parts.value.includes('text')) return '使用示例文本'
  if (parts.value.includes('speech')) return parts.value.includes('sample') ? '使用人像和音频' : '使用示例音频'
  return '用样图测试'
})

function enter(sample) {
  const model = props.model
  return router.push({ path:'/ai/'+target(model), query:{modelId:model.id, task:model.task, sample} })
}
async function tryExample() {
  if (busy.value) return
  busy.value = true
  try {
    const id = props.model.id
    if (parts.value.includes('pair')) {
      comparison.value = (await modelApi.compareExample(id)).data
      return
    }
    const data = {}
    for (const [part, key, name] of [
      ['sample','image','示例原图.jpg'], ['speech','audio','示例音频.wav'], ['volume','volume','示例CT.nii.gz']
    ]) {
      if (!parts.value.includes(part)) continue
      const blob = await modelApi.exampleImage(id, part)
      data[key] = new File([blob], name, { type:blob.type })
    }
    if (parts.value.includes('text')) {
      const blob = await modelApi.exampleImage(id, 'text')
      Object.assign(data, JSON.parse(await blob.text()))
    }
    if (active) await enter(stageSample(id, data))
  } finally { busy.value = false }
}
const confidence = ref(props.model.example?.confidence ?? .25)
const prompt = ref('')
const classes = ref('')
let active = true
const audioUrl = ref('')
const audioFailed = ref(false)
onMounted(async () => {
  if (!props.model.example?.hasAudio) return
  try {
    const blob = await modelApi.exampleImage(props.model.id,'audio')
    if (active) audioUrl.value = URL.createObjectURL(blob)
  } catch { audioFailed.value = true }
})
onBeforeUnmount(() => {
  active = false
  if (input.value) URL.revokeObjectURL(input.value)
  if (audioUrl.value) URL.revokeObjectURL(audioUrl.value)
})
function setFile(raw, sample=false){
  if(!active || !raw) return
  if(!raw.type.startsWith('image/') || raw.size>12*1024*1024) return ElMessage.warning('请选择不超过 12 MB 的图片')
  if(input.value) URL.revokeObjectURL(input.value)
  input.value=URL.createObjectURL(raw)
  original.value=false
  result.value=null
  file.value=raw
  demo.value=sample
}
function choose(event){setFile(event.target.files[0]);event.target.value=''}
async function sample(){
  busy.value=true
  try {
    const blob=await modelApi.exampleImage(props.model.id,'sample')
    if (!active) return
    setFile(new File([blob],'示例原图.jpg',{type:blob.type}),true)
    if (props.model.library === 'vlm-fo1' && !prompt.value) prompt.value = 'dog'
    if (props.model.modelKey?.includes('omdet') && !classes.value) classes.value = 'person,bicycle,dog'
  } finally {busy.value=false}
  if (demo.value && active) await run(false)
}
async function run(publish){
  if(!file.value || busy.value) return
  const data=new FormData()
  if(!settings.value?.append(data)) return
  if (industrial.value && review.value && !publish) data.append('industrialReview','1')
  if(!settings.value.supported) data.append('conf',confidence.value)
  data.append('file',file.value)
  if(classes.value) data.append('classes',classes.value)
  if(prompt.value) data.append('prompt',prompt.value)
  if(publish) data.append('publishExample','1')
  busy.value=true
  try {
    original.value=false
    result.value=(await modelApi.detect(props.model.id,data)).data
    if(publish){
      ElMessage.success('工坊样例已更新')
      emit('published')
      emit('close')
    }
  } finally {busy.value=false}
}
async function publish(){
  try {
    await ElMessageBox.confirm('将按当前参数重新检测，结果图会替换原有样例，并对全平台有模型列表权限的用户可见。请确认图片已获授权且不含敏感信息。','发布实测图',{confirmButtonText:'确认发布',type:'warning'})
  } catch {return}
  await run(true)
}
</script>

<style scoped>
.pair { display:grid; width:100%;height:100%;grid-template-rows:repeat(2,minmax(0,1fr));gap:4px; }
.test-layout { display:grid; grid-template-columns:minmax(0,1.55fr) minmax(310px,1fr); gap:20px; }
.stage { height:55vh; display:grid; place-items:center; border-radius:9px; overflow:hidden; background:#071c31; color:#c7dbf5; grid-template-rows:minmax(0,1fr); grid-template-columns:minmax(0,1fr); }
audio { width:100%; margin:4px 0 20px; }
.stage img { height:100%; width:100%; object-fit:contain; }
section { overflow:auto; max-height:70vh; overflow-wrap:anywhere; }
h3 { color:#172e48; margin:7px 0; }
p { line-height:1.5; }
.actions,label { display:flex; flex-wrap:wrap; gap:8px; align-items:center; margin:14px 0; }
.actions .el-button { margin:0; }
.run { margin:16px 0; width:100%; }
.hits { max-height:120px; overflow:auto; }
.hits p { margin:5px 0; }
@media(max-width:740px){ .test-layout { grid-template-columns:100%; } .stage { height:34vh; } section { max-height:none; } }
</style>
