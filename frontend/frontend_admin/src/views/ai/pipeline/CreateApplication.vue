<template>
  <Teleport to="body">
    <dialog
      ref="dialog"
      class="creator"
      :class="{ gallery }"
      aria-labelledby="creation-title"
      @cancel.prevent="close"
      @click.self="backdrop"
      @close="clearImages"
    >
      <form @submit.prevent="gallery ? submit() : next()">
        <header>
          <button
            v-if="gallery"
            type="button"
            class="icon back"
            aria-label="返回应用信息"
            :disabled="saving"
            @click="back"
          >
            <ArrowLeft />
          </button>
          <h2 id="creation-title">{{ gallery ? '选择模板' : '应用信息' }}</h2>
          <select
            v-if="!gallery && projects?.length"
            aria-label="所属项目"
            v-model="project"
            class="ownership"
          >
            <option :value="null">独立应用</option>
            <option v-for="item in projects" :key="item.id" :value="item.id">{{ item.name }}</option>
          </select>
          <button type="button" class="icon close" aria-label="关闭" :disabled="saving" @click="close">
            <Close />
          </button>
        </header>
        <section v-if="!gallery" class="info">
          <label class="field"
            ><span>应用名称<em>*</em></span>
            <input
              ref="nameField"
              autofocus
              required
              v-model="name"
              maxlength="128"
              placeholder="请输入应用名称"
              @input="error = ''"
            />
          </label>
          <div class="field" @click="chipField?.focus()">
            <span>芯片类型<em>*</em></span>
            <el-select
              ref="chipField"
              v-model="chip"
              filterable
              :teleported="false"
              placeholder="请选择芯片类型"
              aria-label="芯片类型"
              @change="error = ''"
              popper-class="chip-menu"
              :loading="loading"
            >
              <el-option v-for="value in catalog.chips" :key="value" :label="value" :value="value" />
            </el-select>
          </div>
          <span class="warning" v-if="chip && chip !== 'NVIDIA GPU'">设备尚未接入，仅可保存配置</span>
          <div>封面</div>
          <input ref="file" type="file" hidden accept="image/jpeg,image/png,image/webp" @change="fromFile" />
          <div
            class="upload"
            :class="{ drag }"
            @dragover.prevent="drag = true"
            @dragleave="drag = false"
            @drop.prevent="fromDrop"
          >
            <button type="button" aria-label="上传封面" @click="file.click()">
              <img v-if="cover" :src="cover" alt="应用封面" />
              <template v-else><UploadFilled />{{ reading ? '正在处理…' : '点击或拖放图片上传' }}</template>
            </button>
            <button class="icon remove" v-if="cover" type="button" aria-label="移除封面" @click="cover = ''">
              <Delete />
            </button>
          </div>
        </section>
        <template v-else>
          <div class="search">
            <label
              ><Search /><input
                ref="searchField"
                v-model="query"
                type="search"
                placeholder="搜索模板名称"
                aria-label="搜索模板名称"
                @keydown.enter.prevent
            /></label>
            <select v-model="category" aria-label="应用类型">
              <option value="">应用类型</option>
              <option v-for="c in catalog.categories" :key="c">{{ c }}</option>
            </select>
            <select v-model="service" aria-label="推理类型">
              <option value="">推理类型</option>
              <option>图片服务</option>
              <option>视频流服务</option>
            </select>
          </div>
          <section ref="grid" class="cards" aria-label="应用模板">
            <button
              v-for="t in filtered"
              :key="t.id"
              type="button"
              class="card"
              :aria-pressed="selected === t.id"
              :disabled="saving"
              @click="choose(t)"
            >
              <span class="art">
                <img v-if="images[t.previewId]" :src="images[t.previewId]" alt="算法工坊示例" />
                <svg v-else viewBox="0 0 320 180" aria-hidden="true">
                  <path d="M0 135L100 88 172 115 270 64 320 88V180H0Z" fill="#c3deef" />
                  <path d="M0 167L125 110 184 138 277 93 320 111V180H0Z" fill="#a9d4df" />
                  <g fill="none" stroke="#25869b" stroke-width="2">
                    <path d="M106 55H93V125H116M200 55H223V125H204M90 90H228" />
                    <circle v-if="t.id === 'image-dial'" cx="158" cy="90" r="30" />
                  </g>
                  <text x="158" y="82" fill="#173452" text-anchor="middle" font-size="13">{{ t.category }}</text>
                </svg>
                <span v-if="selected === t.id" class="checked"><Check /></span>
              </span>
              <span class="caption"
                ><strong>{{ t.name }}</strong
                ><span
                  ><component :is="t.service === '图片服务' ? Picture : VideoCamera" />{{ t.service }}</span
                ></span
              >
              <span class="tags"
                ><span v-for="tag in t.tags" :key="tag">{{ tag }}</span></span
              >
              <span class="format"
                ><b>支持格式：</b>{{ t.service === '图片服务' ? 'jpeg, png' : 'rtsp, 视频文件' }}</span
              >
              <span class="description">{{ t.description }}</span>
            </button>
            <div class="no-results" v-if="!filtered.length">
              暂无匹配模板 <button type="button" @click="resetFilters">清空筛选</button>
            </div>
          </section>
        </template>
        <footer>
          <span role="alert" v-if="error">{{ error }}</span>
          <button type="button" :disabled="saving" @click="close">取消</button>
          <button v-if="gallery" type="submit" class="primary green" :disabled="!selected || saving">
            {{ saving ? '创建中…' : '创建' }}
          </button>
          <button v-else type="submit" class="primary" :disabled="loading || reading">
            {{ !catalog.chips.length && !loading ? '重试' : '下一步' }}
          </button>
        </footer>
      </form>
    </dialog>
  </Teleport>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import {
  ArrowLeft,
  Check,
  Close,
  Delete,
  Picture,
  Search,
  UploadFilled,
  VideoCamera,
} from '@element-plus/icons-vue'
import { pipelineApi } from '../../../api/pipeline'
import { modelApi } from '../../../api/ai'

const props = defineProps({ projectId: Number, projects: Array })
const router = useRouter()
const dialog = ref(),
  grid = ref(),
  nameField = ref(),
  searchField = ref(),
  chipField = ref(),
  file = ref()
const name = ref(''),
  chip = ref(''),
  project = ref(null),
  cover = ref(''),
  error = ref('')
const gallery = ref(false),
  saving = ref(false),
  drag = ref(false),
  reading = ref(false),
  loading = ref(false)
const query = ref(''),
  category = ref(''),
  service = ref(''),
  selected = ref('')
const catalog = ref({ chips: [], rows: [], categories: [] }),
  images = ref({})
const filtered = computed(() =>
  catalog.value.rows.filter(
    (t) =>
      (!category.value || t.category === category.value) &&
      (!service.value || t.service === service.value) &&
      t.name.toLowerCase().includes(query.value.trim().toLowerCase()),
  ),
)
watch(filtered, (rows) => {
  if (!rows.some((t) => t.id === selected.value)) selected.value = ''
  grid.value?.scrollTo(0, 0)
})
function resetFilters() {
  query.value = category.value = service.value = ''
}
let session = 0
onBeforeUnmount(clearImages)
function clearImages() {
  session++
  for (const url of Object.values(images.value)) URL.revokeObjectURL(url)
  images.value = {}
}
async function load() {
  const run = session
  loading.value = true
  error.value = ''
  try {
    const { data } = await pipelineApi.applicationTemplates()
    if (run === session) catalog.value = data
  } catch {
    if (run === session) error.value = '模板加载失败，请重试'
  } finally {
    if (run === session) loading.value = false
  }
}
function open() {
  clearImages()
  gallery.value = saving.value = drag.value = reading.value = false
  name.value = chip.value = selected.value = cover.value = ''
  project.value = props.projectId > 0 ? props.projectId : null
  catalog.value = { chips: [], rows: [], categories: [] }
  resetFilters()
  dialog.value.showModal()
  nextTick(() => nameField.value?.focus())
  load()
}
defineExpose({ open })
function close() {
  if (!saving.value) dialog.value.close()
}
function backdrop(e) {
  const rect = dialog.value.getBoundingClientRect()
  if (e.clientX < rect.left || e.clientX > rect.right || e.clientY < rect.top || e.clientY > rect.bottom)
    close()
}
function choose(item) {
  selected.value = item.id
  error.value = ''
}
function fromFile(event) {
  readFile(event.target.files[0])
  event.target.value = ''
}
function fromDrop(event) {
  drag.value = false
  readFile(event.dataTransfer.files[0])
}
async function readFile(input) {
  if (!input || reading.value) return
  error.value = ''
  if (!['image/jpeg', 'image/png', 'image/webp'].includes(input.type) || input.size > 12 * 1024 * 1024) {
    error.value = '请选择 12 MB 以内的 JPG、PNG 或 WebP 图片'
    return
  }
  const run = session
  reading.value = true
  try {
    const bitmap = await createImageBitmap(input)
    const canvas = document.createElement('canvas')
    canvas.width = 640
    canvas.height = 360
    const ratio = Math.max(640 / bitmap.width, 360 / bitmap.height)
    const w = bitmap.width * ratio,
      h = bitmap.height * ratio
    canvas.getContext('2d').drawImage(bitmap, (640 - w) / 2, (360 - h) / 2, w, h)
    bitmap.close()
    if (session === run) cover.value = canvas.toDataURL('image/jpeg', 0.87)
  } catch {
    if (session === run) error.value = '图片无法读取，请重新上传'
  } finally {
    if (session === run) reading.value = false
  }
}
async function previews() {
  const run = session
  for (const id of new Set(catalog.value.rows.map((t) => t.previewId).filter(Boolean))) {
    if (run !== session) return
    if (images.value[id]) continue
    try {
      const blob = await modelApi.exampleImage(id, 'thumb')
      if (run === session) images.value[id] = URL.createObjectURL(blob)
    } catch {
      /* Keep the illustration when a published example has expired. */
    }
  }
}
function next() {
  if (!catalog.value.chips.length) return load()
  if (!name.value.trim()) {
    error.value = '请输入应用名称'
    return nameField.value.focus()
  }
  if (!chip.value) {
    error.value = '请选择芯片类型'
    return chipField.value.focus()
  }
  error.value = ''
  gallery.value = true
  nextTick(() => searchField.value?.focus())
  previews()
}
function back() {
  gallery.value = false
  error.value = ''
  nextTick(() => nameField.value?.focus())
}
async function submit() {
  if (saving.value || !selected.value) return
  saving.value = true
  try {
    const { data } = await pipelineApi.createApplication({
      name: name.value.trim(),
      projectId: project.value,
      chip: chip.value,
      cover: cover.value,
      templateId: selected.value,
    })
    dialog.value.close()
    await router.push({
      path: '/ai/pipeline',
      query: { app: data.id, project: project.value || undefined, from: props.projects ? 'apps' : undefined },
    })
  } catch (e) {
    error.value = e.response?.data?.message || e.message || '创建失败，请重试'
  } finally {
    saving.value = false
  }
}
</script>
<style scoped>
.creator {
  color-scheme: light;
  --accent: #145ed8;
  --field: #f1f5fa;
  --sub: #536b84;
  width: min(448px, 96vw);
  max-width: 96vw;
  max-height: 94dvh;
  margin: auto;
  padding: 0;
  border: none;
  border-radius: 14px;
  color: #172e48;
  background: #fff;
  font-size: 14px;
  line-height: 1.5;
  box-shadow: 0 20px 60px #18395630;
}
.creator::backdrop {
  background: rgba(18, 41, 72, 0.38);
}
.creator * {
  box-sizing: border-box;
}
.creator button,
.creator input,
.creator select {
  font: inherit;
  color: inherit;
  outline: none;
  min-width: 0;
  border: 0;
  background: none;
  padding: 0;
}
.creator button,
.creator select {
  cursor: pointer;
}
.creator button:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
.creator button:focus-visible,
.creator select:focus-visible,
.field:focus-within,
.search label:focus-within {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
.creator input::placeholder {
  color: var(--sub);
}
.creator svg {
  height: 18px;
  width: 18px;
  display: block;
}
header,
footer,
.search,
.caption,
.caption > span,
.tags,
.search label,
.icon {
  display: flex;
  align-items: center;
}
header {
  gap: 10px;
  min-height: 64px;
  padding: 14px 24px;
}
h2 {
  font-size: 18px;
  font-weight: 600;
  line-height: 28px;
  margin: 0;
  color: inherit;
}
.creator .icon {
  width: 32px;
  height: 32px;
  border-radius: 9px;
  justify-content: center;
  color: #38536d;
}
.creator .close {
  margin-left: auto;
  margin-right: -12px;
  align-self: flex-start;
  color: #526980;
}
.creator .back,
.creator button:hover:not(:disabled, :is(.card, .primary, .upload button)) {
  background: #eaf2fd;
}
.creator .ownership {
  color: #405973;
  font-size: 12px;
  max-width: 46%;
  margin-left: auto;
}
.creator option {
  background: #fff;
  color: #172e48;
}
.info {
  padding: 4px 24px 0;
  position: relative;
}
.field {
  display: flex;
  flex-direction: column;
  justify-content: center;
  background: var(--field);
  border-radius: 12px;
  height: 56px;
  margin-bottom: 24px;
  padding: 6px 12px;
  cursor: text;
}
.field > span {
  font-size: 12px;
}
.field em {
  color: #b52d45;
  font-style: normal;
  margin-left: 3px;
}
.creator .field input {
  height: 24px;
  width: 100%;
}
.field :deep(.el-select__wrapper) {
  box-shadow: none !important;
  background: none !important;
  padding: 0 !important;
  min-height: 24px !important;
  color: #172e48;
}
.field :deep(.el-select__placeholder),
.field :deep(.el-select__input) {
  color: #172e48 !important;
}
.field :deep(.is-transparent) {
  color: var(--sub) !important;
}
.field :deep(.chip-menu) {
  --el-bg-color-overlay: #f1f5fa;
  --el-text-color-regular: #304b65;
  --el-fill-color-light: #eaf2fd;
  --el-border-color-light: #cedbea;
  --el-color-primary: #145ed8;
  --el-select-option-hover-bg-color: #edf5ff;
}
.warning {
  position: absolute;
  top: 144px;
  right: 24px;
  color: #795015;
  font-size: 12px;
}
.upload {
  position: relative;
  margin-top: 9px;
  aspect-ratio: 16/9;
}
.creator .upload > button:first-child {
  display: flex;
  align-items: center;
  justify-content: center;
  flex-direction: column;
  gap: 8px;
  color: var(--sub);
  width: 100%;
  height: 100%;
  position: absolute;
  border: 2px dashed #aebfd3;
  border-radius: 12px;
  overflow: hidden;
}
.creator .upload > button:first-child:hover,
.creator .drag > button:first-child {
  border-color: var(--accent);
  color: #104da7;
  background: #edf5ff;
}
.upload button > * {
  pointer-events: none;
}
.upload img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.upload button:first-child svg {
  width: 48px;
  height: 48px;
}
.creator .remove {
  position: absolute;
  top: 8px;
  right: 8px;
  background: #183956d9;
  color: #fff;
}
footer {
  padding: 22px 24px;
  gap: 8px;
  justify-content: flex-end;
}
.creator footer button {
  min-width: 76px;
  border-radius: 12px;
  height: 40px;
}
.creator .primary {
  background: #1267ef;
  color: white;
  min-width: 80px;
}
.creator .primary:hover:not(:disabled) {
  filter: brightness(1.14);
}
footer span {
  color: #b03046;
  margin-right: auto;
  font-size: 12px;
}
.creator.gallery {
  width: min(1024px, 96vw);
  overflow: hidden;
}
.gallery form {
  display: flex;
  flex-direction: column;
  height: min(1024px, 92dvh);
}
.search {
  padding: 1px 24px 24px;
  gap: 8px;
  flex-wrap: wrap;
}
.search label,
.creator .search select {
  border-radius: 10px;
  background: var(--field);
  height: 32px;
  padding: 0 10px;
  font-size: 13px;
  color: #38536d;
  gap: 8px;
}
.search label {
  width: 240px;
}
.search input {
  flex: 1;
}
.creator .search select {
  width: 128px;
}
.cards {
  min-height: 0;
  flex: 1;
  overflow: auto;
  overscroll-behavior: contain;
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  align-content: start;
  gap: 16px;
  padding: 3px 24px;
  scrollbar-color: #4a4a52 transparent;
  scrollbar-width: thin;
}
.creator .card {
  display: flex;
  flex-direction: column;
  text-align: left;
  border: 1px solid #dbe4ee;
  border-radius: 13px;
  overflow: hidden;
  min-height: 332px;
  padding-bottom: 13px;
}
.creator .card:hover {
  border-color: #8aafdb;
}
.creator .card[aria-pressed='true'] {
  border-color: var(--accent);
  box-shadow: 0 0 0 1px var(--accent);
  background: #edf5ff;
}
.art {
  display: block;
  position: relative;
  width: 100%;
  aspect-ratio: 16/9;
  background: linear-gradient(135deg, #eff6ff, #d8edf2);
  overflow: hidden;
  border-radius: 12px;
}
.art img,
.art > svg {
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.checked {
  position: absolute;
  right: 10px;
  top: 10px;
  border-radius: 50%;
  padding: 4px;
  background: var(--accent);
  color: #fff;
}
.caption {
  gap: 4px;
  justify-content: space-between;
  width: 100%;
  padding: 12px 12px 0;
}
.caption strong {
  font-size: 17px;
  letter-spacing: -0.35px;
  font-weight: 600;
}
.caption > span {
  gap: 4px;
  color: #1359bc;
  font-size: 12px;
  flex-shrink: 0;
}
.caption svg {
  width: 15px;
}
.tags {
  flex-wrap: wrap;
  gap: 5px;
  margin: 7px 12px;
  min-height: 21px;
}
.tags span {
  font-size: 12px;
  padding: 2px 6px;
  border-radius: 6px;
  color: #145197;
  background: #e7f0ff;
}
.format,
.description {
  margin: 0 12px;
  font-size: 13px;
  line-height: 1.6;
  color: #536b84;
}
.format b {
  font-weight: 500;
  color: #172e48;
}
.description {
  margin-top: 4px;
}
.gallery footer {
  padding-block: 16px;
}
.creator .green {
  background: #087e69;
  color: #fff;
  font-weight: 600;
}
.no-results {
  grid-column: 1/-1;
  text-align: center;
  margin: 64px 0;
  color: var(--sub);
}
.creator .no-results button {
  color: #145ed8;
  margin-left: 8px;
}
@media (max-width: 960px) {
  .cards {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 650px) {
  .cards {
    grid-template-columns: 1fr;
    padding-inline: 14px;
  }
  .search label {
    width: 100%;
  }
  .creator .search select {
    flex: 1;
  }
  .search {
    padding: 2px 14px 14px;
  }
  header,
  footer {
    padding-inline: 16px;
  }
  .creator .card {
    min-height: 0;
  }
  .info {
    padding-inline: 16px;
  }
}
</style>
