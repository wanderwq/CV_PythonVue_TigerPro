<template>
  <section>
    <div class="scroll">
      <table>
        <thead>
          <tr>
            <th>应用版本</th>
            <th>命中 TP</th>
            <th>误报 FP</th>
            <th>漏检 FN</th>
            <th>精确率</th>
            <th>召回率</th>
            <th>负图误报 / 负图</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(r, i) in job.results" :key="i">
            <th>V{{ job.versions[i].version }}</th>
            <td>{{ r.tp }}</td>
            <td>
              <button @click="filter = 'fp' + i">{{ r.fp }} 框 · {{ r.fpImages }} 张</button>
            </td>
            <td>
              <button @click="filter = 'fn' + i">{{ r.fn }} 个 · {{ r.fnImages }} 张</button>
            </td>
            <td>
              <b>{{ pct(r.precision) }}</b>
            </td>
            <td>
              <b>{{ pct(r.recall) }}</b>
            </td>
            <td>{{ r.falseImages }} / {{ r.negative }}</td>
          </tr>
        </tbody>
      </table>
    </div>
    <p class="hint">
      按同类框匹配，IoU ≥ 0.50。精确率 = TP / (TP + FP)，召回率 = TP / (TP + FN)。分母为零时显示 —。
    </p>
    <div v-if="pair" class="changes">
      <strong>V{{ job.versions[1].version }} 相比 V{{ job.versions[0].version }}</strong>
      <span>误报 {{ delta(job.results[1].fp - job.results[0].fp) }} 框</span>
      <button @click="filter = 'lost'">新增漏检 {{ total('lost') }} 个</button>
      <button @click="filter = 'gain'">新增命中 {{ total('gain') }} 个</button>
    </div>
    <div class="tools">
      <el-select v-model="filter" aria-label="筛选图片" style="width: 186px">
        <el-option v-for="f in filters" :key="f.id" :label="f.label" :value="f.id" />
      </el-select>
      <span>{{ filtered.length }} 张</span>
      <el-button :disabled="cursor <= 0" @click="cursor--">上一张</el-button>
      <el-button :disabled="cursor >= filtered.length - 1" @click="cursor++">下一张</el-button>
      <span>验证序号</span>
      <el-input-number
        :model-value="current?.position"
        aria-label="验证序号"
        :min="1"
        :max="job.count"
        :precision="0"
        :controls="false"
        style="width: 80px"
        @change="jump"
      />
      <span>/ {{ job.count }}</span>
      <el-checkbox v-model="truth">显示全部标注</el-checkbox>
      <el-button plain @click="download">导出逐图 CSV</el-button>
    </div>
    <el-empty v-if="!current" description="没有符合筛选条件的图片" :image-size="60" />
    <div v-else class="review" v-loading="pending">
      <div class="legend">
        <span>命中</span><span>误报</span><span>漏检</span><span v-if="truth">标注</span>
        <small>{{ details[0]?.name }}</small>
      </div>
      <el-alert v-if="failed" title="读取此图失败，请检查验证集权限与文件" type="error" :closable="false" />
      <el-button v-if="failed" @click="review">重新加载</el-button>
      <div class="pair">
        <article v-for="(r, i) in details" :key="i">
          <header>
            <strong>V{{ job.versions[i].version }}</strong>
            <span>命中 {{ r.tp }} · 误报 {{ r.fp }} · 漏检 {{ r.fn }}</span>
            <small>{{ r.ms }} ms</small>
          </header>
          <svg
            :viewBox="[0, 0, r.width, r.height].join(' ')"
            role="img"
            :aria-label="'V' + job.versions[i].version + ' 检测结果'"
          >
            <image :href="url" :width="r.width" :height="r.height" />
            <rect
              v-for="(b, k) in overlays(r)"
              :key="k"
              :x="b.bbox[0]"
              :y="b.bbox[1]"
              :width="b.bbox[2] - b.bbox[0]"
              :height="b.bbox[3] - b.bbox[1]"
              fill="none"
              :stroke="colors[b.kind]"
              :stroke-width="b.kind === '标注' ? 1.5 : 2.4"
              :stroke-dasharray="b.kind === '漏检' ? '7 3' : b.kind === '标注' ? '3 3' : null"
              vector-effect="non-scaling-stroke"
            >
              <title>{{ label(b) }}</title>
            </rect>
          </svg>
          <div class="list">
            <span v-for="(b, k) in overlays(r)" :key="k">{{ label(b) }}</span>
            <span v-if="!r.targets.length && !r.boxes.length">负样本，无检测框</span>
          </div>
        </article>
      </div>
    </div>
  </section>
</template>

<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import request from '../../../api/request'
const props = defineProps({ job: { type: Object, required: true }, base: String })
const { job } = props
const pct = (n) => (n == null ? '—' : (n * 100).toFixed(2) + '%')
const delta = (n) => (n > 0 ? '+' + n : n)
const pair = job.versions.length === 2
const filter = ref('all'),
  cursor = ref(0),
  truth = ref(false)
const colors = { 命中: '#00dc92', 误报: '#ff414b', 漏检: '#ffcf34', 标注: '#39bcff' }
const rows = job.rows.map((row) => {
  const values = job.versions.map((s) => row[s.versionId])
  const [a, b] = values
  return {
    position: row.position,
    values,
    lost: pair ? b.missed.filter((i) => !a.missed.includes(i)).length : 0,
    gain: pair ? a.missed.filter((i) => !b.missed.includes(i)).length : 0,
  }
})
const total = (key) => rows.reduce((sum, r) => sum + r[key], 0)
const filters = [
  { id: 'all', label: '全部图片', test: () => true },
  ...job.versions.flatMap((s, i) => [
    { id: 'fp' + i, label: 'V' + s.version + ' 有误报', test: (r) => r.values[i].fp },
    { id: 'fn' + i, label: 'V' + s.version + ' 有漏检', test: (r) => r.values[i].fn },
    {
      id: 'clean' + i,
      label: 'V' + s.version + ' 无误报漏检',
      test: (r) => !r.values[i].fp && !r.values[i].fn,
    },
  ]),
  ...(pair
    ? [
        { id: 'lost', label: '新增漏检', test: (r) => r.lost },
        { id: 'gain', label: '新增命中', test: (r) => r.gain },
        { id: 'more', label: '误报增加', test: (r) => r.values[1].fp > r.values[0].fp },
        { id: 'less', label: '误报减少', test: (r) => r.values[1].fp < r.values[0].fp },
      ]
    : []),
]
const filtered = computed(() => rows.filter(filters.find((f) => f.id === filter.value).test))
const current = computed(() => filtered.value[cursor.value])
watch(
  filter,
  () => {
    cursor.value = 0
  },
  { flush: 'sync' },
)
function jump(pos) {
  if (!pos) return
  filter.value = 'all'
  cursor.value = pos - 1
}
function overlays(r) {
  return [
    ...r.boxes.map((b) => ({ ...b, kind: b.match == null ? '误报' : '命中' })),
    ...r.missed.map((i) => ({ ...r.targets[i], kind: '漏检', match: i })),
    ...(truth.value ? r.targets.map((b, i) => ({ ...b, kind: '标注', match: i })) : []),
  ]
}
function label(b) {
  return [
    b.kind,
    job.classes[b.classId],
    b.confidence != null ? pct(b.confidence) : '',
    b.match != null ? '标注 #' + (b.match + 1) : '',
    b.iou != null ? 'IoU ' + b.iou.toFixed(2) : '',
  ]
    .filter(Boolean)
    .join(' ')
}
const details = ref([]),
  url = ref(''),
  pending = ref(false),
  failed = ref(false)
let controller
function clear() {
  controller?.abort()
  if (url.value) URL.revokeObjectURL(url.value)
  url.value = ''
  details.value = []
}
async function review() {
  clear()
  const pos = current.value?.position
  if (!pos) return
  controller = new AbortController()
  const { signal } = controller
  pending.value = true
  failed.value = false
  try {
    const [blob, { data }] = await Promise.all([
      request.get('/ai/projects/' + job.project + '/data/' + job.dataId + '/validation/' + pos, {
        signal,
        responseType: 'blob',
      }),
      request.get(props.base + '/' + job.id + '/images/' + pos, { signal }),
    ])
    if (signal.aborted) return
    if (
      !blob.type.startsWith('image/') ||
      data.length !== job.versions.length ||
      data.some((r) => r.position !== pos)
    )
      throw Error()
    url.value = URL.createObjectURL(blob)
    details.value = data
  } catch {
    if (!signal.aborted) failed.value = true
  } finally {
    if (!signal.aborted) pending.value = false
  }
}
watch(current, review, { immediate: true })
onBeforeUnmount(clear)
function download() {
  const head = [
    '验证序号',
    ...job.versions.flatMap((s) => ['命中', '误报', '漏检'].map((k) => 'V' + s.version + k)),
    ...(pair ? ['新增漏检', '新增命中'] : []),
  ]
  const lines = rows.map((r) => [
    r.position,
    ...r.values.flatMap((v) => [v.tp, v.fp, v.fn]),
    ...(pair ? [r.lost, r.gain] : []),
  ])
  const blob = new Blob(['\uFEFF', [head, ...lines].map((r) => r.join(',')).join('\r\n')], {
    type: 'text/csv;charset=utf-8',
  })
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = '应用批测-' + job.id + '.csv'
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 1000)
}
</script>

<style scoped>
.scroll {
  overflow-x: auto;
}
table {
  width: 100%;
  border-collapse: collapse;
  text-align: left;
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}
td,
th {
  padding: 10px 12px;
  border-bottom: 1px solid #e0e7f1;
}
thead {
  background: #f5f8fc;
  color: #526780;
}
b {
  font-size: 16px;
}
button:not(.el-button) {
  padding: 0;
  border: 0;
  color: #175cbe;
  cursor: pointer;
  background: transparent;
  font: inherit;
}
button:not(.el-button):hover {
  text-decoration: underline;
}
.hint,
small {
  font-size: 12px;
  color: #5e718a;
}
.tools,
.changes,
header,
.legend {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.changes {
  padding: 10px 14px;
  background: #edf5ff;
  border-radius: 6px;
}
.tools {
  margin: 12px 0;
}
.tools .el-button {
  margin: 0;
}
.review {
  min-height: 215px;
}
.legend {
  margin-bottom: 8px;
}
.legend span:before {
  content: '';
  display: inline-block;
  width: 10px;
  height: 10px;
  margin-right: 5px;
  border-radius: 2px;
  background: #00ac76;
}
.legend span:nth-child(2):before {
  background: #ff414b;
}
.legend span:nth-child(3):before {
  background: #ffcf34;
}
.legend span:nth-child(4):before {
  background: #39bcff;
}
.legend small {
  max-width: 60%;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.pair {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 410px), 1fr));
  gap: 12px;
}
article {
  min-width: 0;
  border-radius: 8px;
  border: 1px solid #d7e1ed;
  overflow: hidden;
}
header,
.list {
  padding: 10px 14px;
}
header small {
  margin-left: auto;
}
svg {
  display: block;
  width: 100%;
  height: clamp(280px, 41vh, 620px);
  background: #16202d;
}
.list {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 16px;
  max-height: 108px;
  overflow: auto;
  font-size: 12px;
}
</style>
