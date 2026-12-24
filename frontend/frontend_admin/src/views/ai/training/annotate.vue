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
      <el-select v-model="activeClassId" placeholder="当前类别" style="width: 180px">
        <el-option v-for="(c, i) in classNames" :key="c" :label="c" :value="i" />
      </el-select>
      <el-button :icon="ArrowLeft" :disabled="!canPrev" @click="prevSample">上一张</el-button>
      <el-button :icon="ArrowRight" :disabled="!canNext" @click="nextSample">下一张</el-button>
      <el-button type="primary" :disabled="!img || !currentStem" :loading="saving" @click="saveLabels">保存标注</el-button>
      <el-button type="danger" plain :disabled="!selectedIdx && selectedIdx !== 0" @click="deleteSelected">删除框</el-button>
      <el-button plain :disabled="!currentStem" @click="clearLabels">清空本图</el-button>
    </div>

    <div v-if="allSamples.length" class="review-bar">
      <el-radio-group v-model="reviewFilter" :disabled="dirty || reviewSaving" @change="gotoSample(0)">
        <el-radio-button value="all">全部 {{ groupSamples.length }}</el-radio-button>
        <el-radio-button value="pending">只看存疑 {{ reviewCounts.pending }}</el-radio-button>
        <el-radio-button value="priority">优先确认 {{ reviewCounts.priority }}</el-radio-button>
        <el-radio-button value="done">已复核 {{ reviewCounts.done }}</el-radio-button>
      </el-radio-group>
      <el-button :disabled="dirty || !img || !currentSample" @click="editReview">
        {{ currentReview ? '处理复核' : '标记存疑' }}
      </el-button>
      <span>复核状态独立保存，不改框、不改变训练划分</span>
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
        </div>
        <div class="canvas-wrap" ref="wrapRef">
          <canvas v-show="img"
            ref="canvasRef"
            @mousedown="onMouseDown"
            @mousemove="onMouseMove"
            @mouseup="onMouseUp"
            @mouseleave="onMouseUp"
          />
          <div class="canvas-hint">拖拽绘制框 · 点击选中 · Del 删除 · ←/→ 切换 · Ctrl+S 保存</div>
        </div>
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
import { trainingApi } from '../../../api/ai'

const emit = defineEmits(['saved'])
const props = defineProps({
  locked: Boolean,
  initialDatasetId: { type: Number, default: null },
})

const CLASS_COLORS = ['#ff2d95', '#00e5ff', '#ffd400', '#7cff6b', '#ff8a00', '#b388ff']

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
const dirty = computed(() => saving.value || snapshot.value !== JSON.stringify(boxes.value))
const selectedIdx = ref(-1)
const saving = ref(false)

const canvasRef = ref(null)
const listRef = ref(null)
const wrapRef = ref(null)
const img = ref(null)
const imgUrl = ref('')
const scale = ref(1)
const drawing = ref(false)
const dragStart = ref(null)
const draftBox = ref(null)

const currentSample = computed(() => samples.value[currentIdx.value] || null)
const currentReview = computed(() => currentSample.value?.review)
const currentStem = computed(() => currentSample.value?.stem || '')
const canPrev = computed(() => currentIdx.value > 0)
const canNext = computed(() => currentIdx.value < samples.value.length - 1)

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
    const res = await trainingApi.saveAnnotationReview(datasetId.value, sample.stem, reviewForm.value)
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
  if (!datasetId.value) return
  const id = datasetId.value
  const res = await trainingApi.annotateSamples(id)
  if (id !== datasetId.value) return
  classNames.value = res.data.dataset?.classNames || []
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
async function loadCurrentImage() {
  if (!datasetId.value || !currentStem.value) return
  const request = ++imageRequest
  img.value = null
  revokeImgUrl()
  boxes.value = []
  snapshot.value = '[]'
  selectedIdx.value = -1
  draftBox.value = null
  const [blob, res] = await Promise.all([
    trainingApi.annotateImage(datasetId.value, currentStem.value),
    trainingApi.annotateLabels(datasetId.value, currentStem.value),
  ])
  if (request !== imageRequest) return
  imgUrl.value = URL.createObjectURL(blob)
  const image = new Image()
  image.onload = async () => {
    if (request !== imageRequest) return
    img.value = image
    boxes.value = res.data.boxes || []
    snapshot.value = JSON.stringify(boxes.value)
    await nextTick()
    fitCanvas()
    redraw()
  }
  image.src = imgUrl.value
}

function fitCanvas() {
  const canvas = canvasRef.value
  const wrap = wrapRef.value
  const image = img.value
  if (!canvas || !wrap || !image) return
  const maxW = wrap.clientWidth - 16
  const maxH = Math.max(360, window.innerHeight - 320)
  const s = Math.min(maxW / image.width, maxH / image.height, 1)
  scale.value = s
  canvas.width = Math.round(image.width * s)
  canvas.height = Math.round(image.height * s)
}

function normToPx(box) {
  const image = img.value
  const s = scale.value
  if (!image) return null
  const w = image.width * s
  const h = image.height * s
  const bw = box.w * w
  const bh = box.h * h
  const cx = box.cx * w
  const cy = box.cy * h
  return {
    x1: cx - bw / 2,
    y1: cy - bh / 2,
    x2: cx + bw / 2,
    y2: cy + bh / 2,
  }
}

function pxToNorm(x1, y1, x2, y2) {
  const image = img.value
  const s = scale.value
  const w = image.width * s
  const h = image.height * s
  const left = Math.min(x1, x2)
  const top = Math.min(y1, y2)
  const right = Math.max(x1, x2)
  const bottom = Math.max(y1, y2)
  const bw = right - left
  const bh = bottom - top
  return {
    cx: (left + bw / 2) / w,
    cy: (top + bh / 2) / h,
    w: bw / w,
    h: bh / h,
  }
}

function redraw() {
  const canvas = canvasRef.value
  const image = img.value
  if (!canvas || !image) return
  const ctx = canvas.getContext('2d')
  ctx.clearRect(0, 0, canvas.width, canvas.height)
  ctx.drawImage(image, 0, 0, canvas.width, canvas.height)

  boxes.value.forEach((box, i) => {
    const p = normToPx(box)
    if (!p) return
    const color = CLASS_COLORS[box.classId % CLASS_COLORS.length]
    ctx.strokeStyle = color
    ctx.lineWidth = i === selectedIdx.value ? 3 : 2
    ctx.strokeRect(p.x1, p.y1, p.x2 - p.x1, p.y2 - p.y1)
    const label = box.className || classNames.value[box.classId] || String(box.classId)
    ctx.font = '12px sans-serif'
    ctx.fillStyle = color
    ctx.fillRect(p.x1, Math.max(0, p.y1 - 18), ctx.measureText(label).width + 8, 18)
    ctx.fillStyle = '#fff'
    ctx.fillText(label, p.x1 + 4, Math.max(12, p.y1 - 5))
  })

  if (draftBox.value) {
    const p = draftBox.value
    ctx.strokeStyle = CLASS_COLORS[activeClassId.value % CLASS_COLORS.length]
    ctx.lineWidth = 2
    ctx.setLineDash([6, 4])
    ctx.strokeRect(p.x1, p.y1, p.x2 - p.x1, p.y2 - p.y1)
    ctx.setLineDash([])
  }
}

function canvasPos(evt) {
  const canvas = canvasRef.value
  const rect = canvas.getBoundingClientRect()
  return {
    x: evt.clientX - rect.left,
    y: evt.clientY - rect.top,
  }
}

function hitTest(x, y) {
  for (let i = boxes.value.length - 1; i >= 0; i--) {
    const p = normToPx(boxes.value[i])
    if (!p) continue
    if (x >= p.x1 && x <= p.x2 && y >= p.y1 && y <= p.y2) return i
  }
  return -1
}

function onMouseDown(evt) {
  const pos = canvasPos(evt)
  const hit = hitTest(pos.x, pos.y)
  if (hit >= 0) {
    selectedIdx.value = hit
    redraw()
    return
  }
  drawing.value = true
  dragStart.value = pos
  draftBox.value = { x1: pos.x, y1: pos.y, x2: pos.x, y2: pos.y }
  selectedIdx.value = -1
}

function onMouseMove(evt) {
  if (!drawing.value || !dragStart.value) return
  const pos = canvasPos(evt)
  draftBox.value = {
    x1: dragStart.value.x,
    y1: dragStart.value.y,
    x2: pos.x,
    y2: pos.y,
  }
  redraw()
}

function onMouseUp() {
  if (!drawing.value || !draftBox.value) return
  drawing.value = false
  const { x1, y1, x2, y2 } = draftBox.value
  draftBox.value = null
  if (Math.abs(x2 - x1) < 6 || Math.abs(y2 - y1) < 6) {
    redraw()
    return
  }
  const norm = pxToNorm(x1, y1, x2, y2)
  const clsId = activeClassId.value
  boxes.value.push({
    classId: clsId,
    className: classNames.value[clsId],
    ...norm,
  })
  selectedIdx.value = boxes.value.length - 1
  redraw()
}

function deleteSelected() {
  if (selectedIdx.value < 0) return
  boxes.value.splice(selectedIdx.value, 1)
  selectedIdx.value = -1
  redraw()
}

async function saveLabels() {
  if (!datasetId.value || !currentStem.value || !img.value) return
  saving.value = true
  try {
    const submitted = JSON.stringify(boxes.value)
    const request = imageRequest
    const res = await trainingApi.saveAnnotateLabels(datasetId.value, currentStem.value, { boxes: boxes.value })
    emit('saved')
    if (request !== imageRequest) return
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

async function clearLabels() {
  if (!datasetId.value || !currentStem.value) return
  await trainingApi.clearAnnotateLabels(datasetId.value, currentStem.value)
  emit('saved')
  boxes.value = []
  snapshot.value = '[]'
  selectedIdx.value = -1
  const s = samples.value[currentIdx.value]
  if (s) {
    s.annotated = false
    s.boxCount = 0
  }
  await loadSamples()
  redraw()
  ElMessage.success('已清空本图标注')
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
    imageRequest++
    img.value = null
    selectedIdx.value = -1
    revokeImgUrl()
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
  if (reviewOpen.value || !samples.value.length || !wrapRef.value?.offsetWidth || e.target?.matches?.('input,textarea')) return
  if (e.key === 'ArrowLeft') {
    e.preventDefault()
    prevSample()
  } else if (e.key === 'ArrowRight') {
    e.preventDefault()
    nextSample()
  } else if (e.key === 'Delete' || e.key === 'Backspace') {
    if (selectedIdx.value >= 0) {
      e.preventDefault()
      deleteSelected()
    }
  } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
    e.preventDefault()
    saveLabels()
  }
}

function onResize() {
  if (img.value) {
    fitCanvas()
    redraw()
  }
}

watch(datasetId, () => {
  imageRequest++
  img.value = null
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
  if (!props.locked) await loadDatasets()
  if (datasetId.value) await loadSamples()
  window.addEventListener('keydown', onKeydown)
  window.addEventListener('resize', onResize)
})

onBeforeUnmount(() => {
  revokeImgUrl()
  window.removeEventListener('keydown', onKeydown)
  window.removeEventListener('resize', onResize)
})

defineExpose({ dirty, reload: loadSamples, setDatasetId: (id) => { datasetId.value = id; loadSamples() } })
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
.canvas-wrap {
  border: 1px solid #0c1733;
  border-radius: 8px;
  background: #0c1733;
  padding: 8px;
  display: flex;
  flex-direction: column;
  align-items: center;
}
canvas {
  cursor: crosshair;
  max-width: 100%;
}
.canvas-hint {
  margin-top: 8px;
  font-size: 12px;
  color: #9aa8c2;
}
</style>
