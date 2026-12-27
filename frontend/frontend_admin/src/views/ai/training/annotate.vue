<template>
  <div class="annotate-root">
    <div class="annotate-toolbar">
      <el-select v-if="!locked" v-model="datasetId" :disabled="dirty" placeholder="选择数据集" style="width: 240px" @change="onDatasetChange">
        <el-option
          v-for="d in datasetOptions"
          :key="d.id"
          :label="`${d.name}（${d.classNames?.join(', ') || '未设类别'}）`"
          :value="d.id"
        />
      </el-select>
      <el-tag v-if="stats.total" type="info">共 {{ stats.total }} 张</el-tag>
      <el-tag v-if="stats.annotated" type="success">已标 {{ stats.annotated }}</el-tag>
      <el-tag v-if="stats.unannotated" type="warning">未标 {{ stats.unannotated }}</el-tag>
      <el-button :icon="ArrowLeft" :disabled="!canPrev" @click="prevSample">上一张</el-button>
      <el-button :icon="ArrowRight" :disabled="!canNext" @click="nextSample">下一张</el-button>
      <el-button :disabled="!pendingTarget || dirty" @click="nextDoubt">下一张存疑</el-button>
      <el-button type="primary" :disabled="!img || !currentStem || editor?.busy" :loading="saving" @click="saveLabels">保存标注</el-button>
      <el-tag v-if="changed" type="warning">有未保存的修改</el-tag>
    </div>

    <div v-if="allSamples.length" class="review-bar">
      <el-radio-group v-model="reviewFilter" :disabled="dirty || reviewSaving" @change="gotoSample(0)">
        <el-radio-button value="all">全部 {{ groupSamples.length }}</el-radio-button>
        <el-radio-button value="pending">只看存疑 {{ reviewCounts.pending }}</el-radio-button>
        <el-radio-button value="priority">优先确认 {{ reviewCounts.priority }}</el-radio-button>
        <el-radio-button value="done">已复核 {{ reviewCounts.done }}</el-radio-button>
      </el-radio-group>
      <el-button :disabled="dirty || !img || !currentSample || ruleChanged || ruleSaving" @click="editReview">
        {{ currentReview ? '处理复核' : '标记存疑' }}
      </el-button>
      <span>{{ reviewOnly ? '仅供复核，禁止自动划分和训练。正常煤流可留空框并标为已复核。' : '复核状态独立保存，不改框、不改变训练划分' }}</span>
    </div>
    <el-empty v-if="!datasetId" description="请先选择数据集（建议格式 yolo_flat，并配置类别）" />
    <el-empty v-else-if="allSamples.length && !samples.length" description="当前分组没有符合筛选条件的图片">
      <el-button @click="resetFilters">查看全部图片</el-button>
    </el-empty>
    <el-empty v-else-if="!samples.length" description="暂无图片，请先在「数据集管理」中视频抽帧或上传图片" />

    <div v-else class="annotate-main">
      <div class="sample-list" ref="listRef">
        <div class="list-title">
          <el-select v-if="splits.length" v-model="split" :disabled="dirty" placeholder="全部分组" size="small" @change="gotoSample(0)">
            <el-option label="全部分组" value="" />
            <el-option v-for="item in splits" :key="item.id" :label="item.label" :value="item.id" />
          </el-select>
          <el-input v-if="samples.length > pageSize" v-model="search" placeholder="输入图片编号，回车定位"
            clearable size="small" @keyup.enter="findSample" />
          <div class="page-buttons">
            <el-button size="small" :disabled="!offset" @click="gotoSample(offset - pageSize)">上页</el-button>
            <span>{{ currentIdx + 1 }} / {{ samples.length }}</span>
            <el-button size="small" :disabled="offset + pageSize >= samples.length" @click="gotoSample(offset + pageSize)">下页</el-button>
          </div>
        </div>
        <div
          v-for="(s, idx) in samples.slice(offset, offset + pageSize)"
          :key="s.stem"
          class="sample-item"
          :class="{ active: offset + idx === currentIdx, done: s.annotated }"
          @click="gotoSample(offset + idx)"
        >
          <el-tag v-if="s.review" size="small" :type="reviewColor(s.review)">{{ reviewLabel(s.review) }}</el-tag>
          <span class="si-name" :title="s.name">{{ s.name }}</span>
          <el-tag size="small" :type="s.annotated ? 'success' : 'info'">{{ s.boxCount || 0 }}</el-tag>
        </div>
      </div>

      <div class="image-panel">
        <div v-if="currentReview" class="review-detail" :class="{ resolved: currentReview.resolved }">
          <el-tag :type="reviewColor(currentReview)">{{ reviewLabel(currentReview) }}</el-tag>
          <strong>{{ currentSample.name }}</strong>
          <div>{{ currentReview.reason }}</div>
          <div v-if="currentReview.suggestion">建议 · {{ currentReview.suggestion }}</div>
          <div v-if="currentReview.note">复核意见 · {{ currentReview.note }}</div>
          <div v-if="currentReview.resolved && beltRule && currentReview.beltPercent !== beltRule.percent">
            复核时使用 {{ currentReview.beltPercent }}%，请按当前比例重新核对。
          </div>
        </div>
        <div v-if="beltRule" class="belt-review">
          <strong>超大煤块参考占比</strong>
          <el-input-number v-model="percent" aria-label="超大煤块参考占比" :min="1" :max="100" :precision="0"
            size="small" :disabled="ruleSaving || reviewOpen" /> %
          <el-button size="small" type="primary" :loading="ruleSaving" :disabled="!ruleChanged || !percent || reviewOpen" @click="saveRule">保存比例</el-button>
          <el-button v-if="ruleChanged" size="small" :disabled="ruleSaving" @click="percent = beltRule.percent">还原</el-button>
          <el-checkbox v-model="showBelt">显示带宽参考线</el-checkbox>
          <span>框宽 ÷ 框中心行估计带宽 · 仅本草稿，不改标注或告警</span>
          <div class="measurements">
            <span v-if="ruleChanged">预览未保存 · 当前 {{ beltRule.percent }}%</span>
            <span v-for="(m,i) in measures" :key="i">
              #{{ i+1 }} {{ m.label }}
            </span>
            <span v-if="!boxes.length && img">无框 · 请排查漏标</span>
          </div>
        </div>
        <BoxEditor v-if="img" ref="editor" :image="img" :classes="classNames"
          v-model:boxes="boxes" v-model:active-class-id="activeClassId" :disabled="saving || reviewOpen">
          <template #overlay>
            <svg v-if="beltRule && belt && showBelt" class="belt-overlay" viewBox="0 0 1 1" preserveAspectRatio="none">
              <line v-for="i in [1,2]" :key="i" :x1="belt[i]" :x2="belt[i+3]" :y1="belt[0]" :y2="belt[3]" />
              <line v-for="m in crossSections" :key="m.index" :x1="m.left" :x2="m.right" :y1="m.y" :y2="m.y" stroke-dasharray="5 4" />
            </svg>
          </template>
        </BoxEditor>
        <div v-else class="image-loading">{{ loadError || '正在载入图片…' }}</div>
      </div>
    </div>
    <el-dialog v-model="reviewOpen" title="图片复核" width="520px" append-to-body
      :close-on-click-modal="false" :show-close="!reviewSaving" :close-on-press-escape="!reviewSaving">
      <strong>{{ currentSample?.name }}</strong>
      <el-form label-position="top">
        <el-form-item label="存疑原因" required>
          <el-input v-model="reviewForm.reason" type="textarea" :rows="3" maxlength="500" show-word-limit />
        </el-form-item>
        <el-form-item v-if="reviewForm.suggestion" label="原处理建议">{{ reviewForm.suggestion }}</el-form-item>
        <el-form-item label="复核意见">
          <el-input v-model="reviewForm.note" type="textarea" maxlength="500" show-word-limit />
        </el-form-item>
        <el-checkbox v-model="reviewForm.priority">优先确认</el-checkbox>
        <el-checkbox v-if="currentReview" v-model="reviewForm.resolved">已复核</el-checkbox>
      </el-form>
      <template #footer>
        <el-button :disabled="reviewSaving" @click="reviewOpen = false">取消</el-button>
        <el-button type="primary" :loading="reviewSaving" :disabled="!reviewForm.reason.trim()" @click="submitReview">保存复核</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onBeforeUnmount, watch, nextTick } from 'vue'
import { ElMessage } from 'element-plus'
import { ArrowLeft, ArrowRight } from '@element-plus/icons-vue'
import BoxEditor from './BoxEditor.vue'
import { beltMeasurement, nextPending } from './boxEditing'
import { trainingApi } from '../../../api/ai'

const emit = defineEmits(['saved'])
const props = defineProps({
  locked: Boolean,
  initialDatasetId: { type: Number, default: null },
})

const datasetOptions = ref([])
const datasetId = ref(props.initialDatasetId)
const classNames = ref([])
const allSamples = ref([])
const split = ref('')
const search = ref('')
const pageSize = 50
const splits = computed(() => Object.entries({ train: '训练集', val: '验证集', test: '测试集' })
  .map(([id, label]) => ({ id, label, count: allSamples.value.filter(s => s.split === id).length }))
  .filter(item => item.count)
  .map(item => ({ ...item, label: item.label + '（' + item.count + '）' })))
const groupSamples = computed(() => split.value ? allSamples.value.filter(s => s.split === split.value) : allSamples.value)
const reviewFilter = ref('all')
const reviewOpen = ref(false)
const reviewSaving = ref(false)
const reviewForm = ref({ reason: '' })
const reviewLabel = r => r.resolved ? '已复核' : r.priority ? '优先' : '存疑'
const reviewColor = r => r.resolved ? 'success' : r.priority ? 'danger' : 'warning'
const reviewGroups = computed(() => {
  const pending = groupSamples.value.filter(s => s.review && !s.review.resolved)
  return {
    all: groupSamples.value, pending,
    priority: pending.filter(s => s.review.priority),
    done: groupSamples.value.filter(s => s.review?.resolved),
  }
})
const reviewCounts = computed(() => Object.fromEntries(Object.entries(reviewGroups.value).map(([k, v]) => [k, v.length])))
const samples = computed(() => reviewGroups.value[reviewFilter.value])
const stats = ref({ total: 0, annotated: 0, unannotated: 0 })
const currentIdx = ref(0)
const offset = computed(() => Math.floor(currentIdx.value / pageSize) * pageSize)
const activeClassId = ref(0)
const boxes = ref([])
const snapshot = ref('[]')
const saving = ref(false)
const editor = ref(null)
const loadError = ref('')
const changed = computed(() => snapshot.value !== JSON.stringify(boxes.value))
const dirty = computed(() => saving.value || changed.value || !!editor.value?.busy)
const listRef = ref(null)
const img = ref(null)
const imgUrl = ref('')

const currentSample = computed(() => samples.value[currentIdx.value] || null)
const currentReview = computed(() => currentSample.value?.review)
const currentStem = computed(() => currentSample.value?.stem || '')
const reviewOnly = ref(false)
const beltRule = ref(null)
const ruleSaving = ref(false)
const percent = ref(null)
const showBelt = ref(true)
const ruleChanged = computed(() => !!beltRule.value && percent.value !== beltRule.value.percent)
const belt = computed(() => currentSample.value?.belt)
const measures = computed(() => boxes.value.map((box, index) => {
  const name = classNames.value[box.classId]
  if (name === '外来物') return { label: '外来物 · 不限占比' }
  const m = name === '煤块候选' && percent.value && beltMeasurement(box, belt.value, percent.value)
  if (!m) return { label: '无法测量 · 请人工核对' }
  const status = m.large ? '达到参考值' : '低于参考值'
  return { ...m, index, y: box.cy, label: m.ratio.toFixed(2) + '% · ' + status + (m.clipped ? ' · 跨边界需复核' : '') }
}))
const crossSections = computed(() => measures.value.filter(m => m.y != null))

async function saveRule() {
  if (!ruleChanged.value || !percent.value || ruleSaving.value) return
  const id = datasetId.value
  ruleSaving.value = true
  try {
    const res = await trainingApi.saveBeltRule(id, { version: beltRule.value.version, percent: percent.value })
    if (id !== datasetId.value) return
    beltRule.value = res.data
    percent.value = res.data.percent
    ElMessage.success('本草稿的参考占比已保存')
  } finally {
    ruleSaving.value = false
  }
}
const canPrev = computed(() => currentIdx.value > 0)
const canNext = computed(() => currentIdx.value < samples.value.length - 1)

const pendingTarget = computed(() => nextPending(groupSamples.value, currentSample.value))

function nextDoubt() {
  const target = pendingTarget.value
  if (!target || dirty.value) return
  reviewFilter.value = 'pending'
  gotoSample(samples.value.indexOf(target))
}

function resetFilters() {
  split.value = ''
  reviewFilter.value = 'all'
  gotoSample(0)
}

function editReview() {
  reviewForm.value = {
    reason: '', suggestion: '', note: '', resolved: false, priority: false, version: 0,
    ...currentReview.value,
  }
  reviewOpen.value = true
}

async function submitReview() {
  const sample = currentSample.value
  if (!sample || dirty.value || reviewSaving.value) return
  reviewSaving.value = true
  try {
    const res = await trainingApi.saveAnnotationReview(datasetId.value, sample.stem,
      { ...reviewForm.value, beltVersion: beltRule.value?.version })
    if (sample !== currentSample.value) return
    sample.review = res.data
    reviewOpen.value = false
    ElMessage.success('复核记录已保存')
    if (currentSample.value !== sample) {
      await gotoSample(Math.min(currentIdx.value, samples.value.length - 1))
    }
  } finally {
    reviewSaving.value = false
  }
}

async function loadDatasets() {
  const res = await trainingApi.listDatasets({ pageNum: 1, pageSize: 100 })
  datasetOptions.value = (res.data.rows || []).filter((d) => d.format !== 'import')
}

async function loadSamples() {
  if (!datasetId.value || dirty.value) return
  const id = datasetId.value
  const res = await trainingApi.annotateSamples(id)
  if (id !== datasetId.value || dirty.value) return
  classNames.value = res.data.dataset?.classNames || []
  reviewOnly.value = !!res.data.reviewOnly
  beltRule.value = res.data.beltRule || null
  percent.value = beltRule.value?.percent
  allSamples.value = res.data.samples || []
  if (!groupSamples.value.length) split.value = ''
  if (!samples.value.length) reviewFilter.value = 'all'
  stats.value = res.data.stats || { total: 0, annotated: 0, unannotated: 0 }
  if (!classNames.value.length) {
    ElMessage.warning('请先在数据集中配置类别名称（如 Rocket Body、Engine Flames）')
  }
  if (samples.value.length && currentIdx.value >= samples.value.length) {
    currentIdx.value = 0
  }
  if (samples.value.length) {
    await loadCurrentImage()
  }
}

function revokeImgUrl() {
  if (imgUrl.value) {
    URL.revokeObjectURL(imgUrl.value)
    imgUrl.value = ''
  }
}

let imageRequest = 0
function resetImage() {
  imageRequest++
  img.value = null
  loadError.value = ''
  revokeImgUrl()
  boxes.value = []
  snapshot.value = '[]'
}

let labelRevision
async function loadCurrentImage() {
  resetImage()
  if (!datasetId.value || !currentStem.value) return
  const request = imageRequest
  try {
    const [blob, res] = await Promise.all([
      trainingApi.annotateImage(datasetId.value, currentStem.value),
      trainingApi.annotateLabels(datasetId.value, currentStem.value),
    ])
    if (request !== imageRequest) return
    const image = new Image()
    imgUrl.value = URL.createObjectURL(blob)
    image.src = imgUrl.value
    await image.decode()
    if (request !== imageRequest) return
    labelRevision = res.data.revision
    boxes.value = res.data.boxes || []
    snapshot.value = JSON.stringify(boxes.value)
    img.value = image
  } catch {
    if (request === imageRequest) loadError.value = '图片或标注加载失败，请重新选择本图'
  }
}

async function saveLabels() {
  if (!datasetId.value || !currentStem.value || !img.value || saving.value || editor.value?.busy) return
  saving.value = true
  try {
    const submitted = JSON.stringify(boxes.value)
    const request = imageRequest
    const res = await trainingApi.saveAnnotateLabels(datasetId.value, currentStem.value, { boxes: boxes.value, revision: labelRevision })
    emit('saved')
    if (request !== imageRequest) return
    labelRevision = res.data.revision
    snapshot.value = submitted
    stats.value = res.data.stats || stats.value
    const s = samples.value[currentIdx.value]
    if (s) {
      s.annotated = res.data.boxCount > 0
      s.boxCount = res.data.boxCount
    }
    ElMessage.success(res.message || '保存成功')
  } finally {
    saving.value = false
  }
}

function findSample() {
  const query = search.value.trim().toLowerCase()
  if (!query) return
  const idx = samples.value.findIndex(s => s.name.toLowerCase().includes(query))
  if (idx < 0) return ElMessage.info('当前分组没有匹配图片')
  gotoSample(idx)
}

async function gotoSample(idx) {
  if (dirty.value) return ElMessage.warning('请保存当前标注后再切换图片')
  if (!samples.value[idx]) {
    resetImage()
    currentIdx.value = 0
    return
  }
  currentIdx.value = idx
  await nextTick()
  listRef.value?.querySelector('.sample-item.active')?.scrollIntoView({ block: 'nearest' })
  await loadCurrentImage()
}

async function prevSample() {
  if (!canPrev.value) return
  await gotoSample(currentIdx.value - 1)
}

async function nextSample() {
  if (!canNext.value) return
  await gotoSample(currentIdx.value + 1)
}

function onDatasetChange() {
  currentIdx.value = 0
  loadSamples()
}

function onKeydown(e) {
  if (reviewOpen.value || !samples.value.length || !listRef.value?.offsetWidth || editor.value?.busy || e.target?.matches?.('input,textarea')) return
  if (e.key === 'ArrowLeft') {
    e.preventDefault()
    prevSample()
  } else if (e.key === 'ArrowRight') {
    e.preventDefault()
    nextSample()
  } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
    e.preventDefault()
    saveLabels()
  }
}

watch(datasetId, () => {
  resetImage()
  beltRule.value = null
  reviewOnly.value = false
  split.value = ''
  reviewFilter.value = 'all'
  reviewOpen.value = false
  search.value = ''
  currentIdx.value = 0
  activeClassId.value = 0
  allSamples.value = []
}, { flush: 'sync' })

watch(() => props.initialDatasetId, (v) => {
  if (v) {
    datasetId.value = v
    loadSamples()
  }
})

onMounted(async () => {
  window.addEventListener('keydown', onKeydown)
  window.addEventListener('beforeunload', warnOnLeave)
  if (!props.locked) await loadDatasets()
  if (datasetId.value) await loadSamples()
})

const pendingChanges = computed(() => dirty.value || ruleChanged.value || ruleSaving.value || reviewSaving.value)
function warnOnLeave(e) {
  if (pendingChanges.value) {
    e.preventDefault()
    e.returnValue = ''
  }
}

onBeforeUnmount(() => {
  resetImage()
  window.removeEventListener('keydown', onKeydown)
  window.removeEventListener('beforeunload', warnOnLeave)
})

async function repair(id,stem) {
  if(pendingChanges.value)return ElMessage.warning('请先保存当前标注')
  datasetId.value=id
  split.value=''
  reviewFilter.value='all'
  await loadSamples()
  if(id!==datasetId.value)return
  const idx=samples.value.findIndex(item=>item.stem===stem)
  if(idx<0){resetImage();return ElMessage.warning('未找到该原图，请重新运行质量检测')}
  await gotoSample(idx)
}
defineExpose({ repair, dirty: pendingChanges, reload: loadSamples, setDatasetId: (id) => { datasetId.value = id; loadSamples() } })
</script>

<style scoped>
.annotate-root {
  min-height: 520px;
}
.annotate-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  margin-bottom: 12px;
}
.annotate-main {
  display: grid;
  grid-template-columns: minmax(220px, 25%) minmax(0, 1fr);
  gap: 12px;
  min-height: 480px;
}
.review-bar { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; margin-bottom: 12px; }
.review-bar > span { font-size: 12px; color: #64748b; }
.image-panel { min-width: 0; }
.belt-review, .measurements { display: flex; align-items: center; flex-wrap: wrap; gap: 6px 12px; }
.belt-review { padding: 8px 12px; background: #eff7ff; border-radius: 8px; color: #245284; font-size: 13px; margin-bottom: 10px; }
.measurements { flex-basis: 100%; font-weight: 600; }
.belt-overlay { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; }
.belt-overlay line { stroke: #33e9e1; stroke-width: 2; vector-effect: non-scaling-stroke; }
.review-detail {
  background: #fff8eb;
  border: 1px solid #f3d694;
  color: #75450d;
  border-radius: 8px;
  padding: 10px 14px;
  line-height: 1.65;
  margin-bottom: 10px;
  overflow-wrap: anywhere;
}
.review-detail strong { margin-left: 8px; }
.review-detail.resolved { background: #f0fdf4; border-color: #bbf7d0; color: #166534; }
@media (max-width: 760px) {
  .annotate-main { grid-template-columns: minmax(0, 1fr); }
  .annotate-main .sample-list { max-height: 220px; }
}
.sample-list {
  border: 1px solid #e4e9f2;
  border-radius: 8px;
  overflow: auto;
  max-height: calc(100vh - 280px);
  background: #fafbfd;
}
.list-title {
  display: grid;
  gap: 6px;
  z-index: 1;
  padding: 10px 12px;
  font-weight: 600;
  color: #3a4a63;
  border-bottom: 1px solid #e8edf5;
  position: sticky;
  top: 0;
  background: #f5f8fc;
}
.page-buttons { display: flex; align-items: center; justify-content: space-between; font-size: 12px; }
.page-buttons .el-button { padding: 5px 7px; }
.sample-item { scroll-margin-top: 110px; }
.sample-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 8px 12px;
  cursor: pointer;
  border-bottom: 1px solid #f0f3f8;
  font-size: 12px;
}
.sample-item:hover {
  background: #eef5ff;
}
.sample-item.active {
  background: #dbeafe;
}
.sample-item.done .si-name {
  color: #15803d;
}
.si-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  flex: 1;
}
.image-loading { padding: 60px 10px; text-align: center; color: #526580; }
</style>
