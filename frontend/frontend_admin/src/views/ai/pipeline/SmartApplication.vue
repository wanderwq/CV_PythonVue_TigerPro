<template>
  <el-dialog
    v-model="visible"
    title="智能创建应用"
    width="min(780px, 96vw)"
    destroy-on-close
    :close-on-click-modal="false"
    :show-close="!busy"
    :close-on-press-escape="!busy"
  >
    <div class="composer">
      <strong>希望摄像头在什么情况下提醒你？</strong>
      <el-input
        v-model="text"
        type="textarea"
        :rows="2"
        maxlength="500"
        :disabled="busy"
        placeholder="例如，同一艘散货船在区域里连续出现 30 秒就提醒我"
      />
      <div class="examples">
        <button v-for="s in examples" :key="s" :disabled="busy" @click="text = s">{{ s }}</button>
      </div>
      <div class="tools">
        <el-checkbox v-model="cloud" :disabled="busy">大模型解析，仅发送上方文字</el-checkbox>
        <el-button type="primary" plain :disabled="!text.trim() || busy" @click="parse">解析需求</el-button>
      </div>
      <div v-if="source">{{ source }} · {{ questions.join(' ') || '请核对下方条件与目标类别。' }}</div>
    </div>
    <el-form class="fields" label-position="top" :disabled="busy">
      <el-form-item label="应用名称"><el-input v-model="name" maxlength="128" /></el-form-item>
      <el-form-item label="所属项目">
        <el-select v-model="pid" @change="loadModels">
          <el-option label="独立应用" :value="0" />
          <el-option v-for="p in projects" :key="p.id" :label="p.name" :value="p.id" />
        </el-select>
      </el-form-item>
      <el-form-item label="平台摄像头">
        <el-select v-model="form.cameraId" filterable @change="form.region = []" placeholder="选择机位">
          <el-option v-for="c in cameras" :key="c.id" :value="c.id" :label="c.name" />
        </el-select>
      </el-form-item>
      <el-form-item :label="pid ? '项目模型版本' : '目标检测模型'">
        <el-select v-model="form.modelId" filterable placeholder="选择有使用权的模型">
          <el-option v-for="m in models" :key="m.id" :value="m.id" :label="m.label" />
        </el-select>
      </el-form-item>
      <el-form-item label="判断条件">
        <el-select v-model="form.rule">
          <el-option v-for="(label, k) in rules" :key="k" :label="label" :value="k" />
        </el-select>
      </el-form-item>
      <el-form-item label="目标类别 · 对应模型原始标签或编号">
        <el-select
          filterable
          allow-create
          default-first-option
          v-model="form.label"
          placeholder="输入类别并回车"
        >
          <el-option v-for="l in labels" :key="l" :value="l" :label="l" />
        </el-select>
      </el-form-item>
      <el-form-item label="置信度"
        ><el-input-number v-model="form.conf" :min="0.01" :max="1" :step="0.05"
      /></el-form-item>
      <el-form-item v-if="form.rule === 'dwell'" label="连续时间（秒）">
        <el-input-number v-model="form.seconds" :min="0.1" :max="86400" :precision="1" placeholder="请填写" />
      </el-form-item>
      <el-form-item v-if="zone" label="按目标框中心判断">
        <RegionEditor
          v-if="form.cameraId"
          :key="form.cameraId"
          v-model="form.region"
          :camera-id="form.cameraId"
        />
        <span v-else>请先选择机位</span>
      </el-form-item>
    </el-form>
    <p v-if="zone">
      {{
        form.rule === 'enter'
          ? '首次在区内出现不触发，须观察到同一目标从区外进入。'
          : '连续在区内即计时，移动也计入。离区、换目标或连续丢失 3 秒后重新计时。'
      }}
    </p>
    <div v-if="preview" class="preview">
      <b>编排预览 · NVIDIA GPU</b>
      <p>{{ preview.nodes.map((n) => nodeNames[n.type]).join(' → ') }}</p>
      仅创建可编辑草稿，试测时模拟判断，不发送通知。
    </div>
    <el-alert v-if="error" type="warning" :title="error" :closable="false" />
    <template #footer>
      <el-button :disabled="busy" @click="visible = false">取消</el-button>
      <el-button type="primary" :loading="busy" :disabled="!ready" @click="submit">
        {{ preview ? '确认创建草稿' : '校验并预览编排' }}
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup>
import { ref, computed, watch } from 'vue'
import { useRouter } from 'vue-router'
import request from '../../../api/request'
import { pipelineApi } from '../../../api/pipeline'
import { cameraApi } from '../../../api/camera'
import { modelApi } from '../../../api/ai'
import { useUserStore } from '../../../store/user'
import RegionEditor from '../projects/RegionEditor.vue'

const props = defineProps({ projects: Array, projectId: Number })
const user = useUserStore(),
  router = useRouter()
const examples = ['出现人员', '渔船驶入区域', '散货船在区内连续出现30秒']
const labels = ['散货船', '集装箱船', '渔船', '普通货船', '矿石船', '客船', 'person', 'car', 'truck', 'boat']
const rules = { appear: '全画面出现', enter: '从区外进入', dwell: '连续在区内' }
const nodeNames = {
  'source.rtsp': '视频输入',
  'detect.yolo': '目标检测',
  'logic.classes': '类别筛选',
  'track.bytetrack': '目标跟踪',
  'logic.zone_dwell': '区域停留',
  'logic.zone_enter': '进区判断',
  'logic.result': '模拟结果',
  'output.image': '带框画面',
}
const visible = ref(false),
  busy = ref(false),
  cloud = ref(false),
  text = ref(''),
  source = ref(''),
  questions = ref([])
const name = ref(''),
  pid = ref(0),
  cameras = ref([]),
  models = ref([]),
  form = ref({}),
  preview = ref(),
  error = ref('')
const zone = computed(() => ['enter', 'dwell'].includes(form.value.rule))
const ready = computed(
  () =>
    name.value.trim() &&
    form.value.modelId &&
    form.value.cameraId &&
    form.value.label &&
    form.value.rule &&
    (!zone.value || form.value.region.length >= 3) &&
    (form.value.rule !== 'dwell' || form.value.seconds),
)
watch(
  [name, pid, form, text],
  () => {
    preview.value = null
  },
  { deep: true },
)
watch(text, () => {
  source.value = ''
})
function message(e) {
  error.value = e.response?.data?.message || e.message || '请检查参数'
}
let sequence = 0
async function loadModels() {
  const epoch = ++sequence
  form.value.modelId = null
  models.value = []
  error.value = ''
  try {
    const rows = pid.value
      ? (await request.get('/ai/projects/' + pid.value)).data.assets
          .filter((a) => a.kind === 'model' && a.rights.includes('use'))
          .map((a) => ({ id: a.id, label: a.family + ' · v' + a.version + ' #' + a.id }))
      : user.hasPerm('ai:model:list')
        ? (await modelApi.options()).data
            .filter((m) => m.filePath && m.task === 'object-detection')
            .map((m) => ({ id: m.id, label: m.modelName + ' · ' + m.modelKey }))
        : []
    if (epoch !== sequence) return
    models.value = rows
    if (!rows.length) error.value = '没有可用的检测模型，请检查模型授权或切换项目。'
  } catch (e) {
    if (epoch === sequence) message(e)
  }
}
async function open() {
  text.value = name.value = source.value = error.value = ''
  cloud.value = false
  form.value = { conf: 0.4, region: [] }
  pid.value = props.projectId > 0 ? props.projectId : 0
  cameras.value = []
  visible.value = true
  busy.value = true
  try {
    await loadModels()
    if (!user.hasPerm('camera:list') || !user.hasPerm('camera:query')) throw Error('需要摄像头列表与预览权限')
    cameras.value = (await cameraApi.list({ pageSize: 1000, status: '0' })).data.rows
    if (!cameras.value.length) error.value = '请先配置并启用摄像头。'
  } catch (e) {
    message(e)
  } finally {
    busy.value = false
  }
}
async function parse() {
  busy.value = true
  error.value = ''
  try {
    const { data } = await request.post(
      '/ai/pipeline/applications/intent',
      { text: text.value, cloud: cloud.value },
      { timeout: 22000 },
    )
    source.value = data.source
    questions.value = data.questions
    Object.assign(form.value, { rule: data.rule, label: data.label, seconds: data.seconds ?? undefined })
    if (!name.value && data.label && data.rule) name.value = data.label + ' · ' + rules[data.rule]
  } catch (e) {
    message(e)
  } finally {
    busy.value = false
  }
}
async function submit() {
  if (busy.value || !ready.value) return
  busy.value = true
  error.value = ''
  try {
    const check = !preview.value
    const { data } = await pipelineApi.createApplication({
      name: name.value.trim(),
      chip: 'NVIDIA GPU',
      projectId: pid.value || null,
      templateId: 'smart',
      condition: form.value,
      previewOnly: check,
    })
    if (check) {
      preview.value = data
      return
    }
    visible.value = false
    await router.push({
      path: '/ai/pipeline',
      query: { app: data.id, project: pid.value || undefined, from: 'apps' },
    })
  } catch (e) {
    message(e)
  } finally {
    busy.value = false
  }
}
defineExpose({ open })
</script>

<style scoped>
.composer,
.preview {
  background: #f1f7ff;
  padding: 16px;
  border-radius: 12px;
  line-height: 1.7;
  color: #344c70;
}
.composer strong {
  display: block;
  margin-bottom: 8px;
  font-size: 16px;
  color: #183c66;
}
.tools,
.examples {
  display: flex;
  gap: 8px;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  margin: 8px 0;
}
.examples {
  justify-content: flex-start;
}
.examples button {
  border: 1px solid #c9dcf8;
  border-radius: 16px;
  background: white;
  color: #215cb3;
  padding: 5px 10px;
  cursor: pointer;
}
.fields {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0 18px;
  margin-top: 18px;
}
.fields :deep(.el-form-item) {
  margin-bottom: 14px;
}
@media (max-width: 600px) {
  .fields {
    grid-template-columns: 1fr;
  }
}
</style>
