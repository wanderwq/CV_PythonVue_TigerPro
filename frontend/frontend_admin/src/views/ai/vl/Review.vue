<template>
  <div class="stack" v-if="row">
    <div class="vl-row between">
      <h3>{{ row.status }} · {{ row.result.targets.length }} 个目标</h3>
      <el-button link type="primary" @click="annotated = !annotated">{{
        annotated ? '查看原图' : '目标标注'
      }}</el-button>
    </div>
    <small
      >{{ row.task.roi ? '选区画面 · ' : '' }}{{ row.model }} · {{ row.result.elapsedMs }} ms ·
      {{ row.result.tokens ?? '—' }} Token</small
    >
    <TargetOverlay
      :src="row.image"
      :annotated="annotated"
      :boxes="boxes"
      :selected="index"
      @select="index = $event"
    />
    <p v-if="row.result.detailReview" class="wrap">
      分区放大 · 已检查 {{ row.result.detailReview.tiles }} 个分区
      · 格式重试 {{ row.result.detailReview.retries }} 次
      · 共 {{ row.result.detailReview.requests }} 次请求（含复核）
      <span v-if="row.result.detailReview.error"> · {{ row.result.detailReview.error }}</span>
    </p>
    <p v-if="row.result.boxReview" class="wrap">
      异常框二次校验 · 发现 {{ row.result.boxReview.flagged }} 个，修正 {{ row.result.boxReview.corrected }} 个
      · 追加 {{ row.result.boxReview.requests }} 次请求
      <span v-if="row.result.boxReview.error"> · {{ row.result.boxReview.error }}</span>
      <span v-if="row.result.boxReview.flagged > row.result.boxReview.corrected"> · 未确认的位置不画框，请人工复核</span>
    </p>
    <div v-for="c in row.result.checks" :key="c.code">
      <b>{{ c.name }} · {{ c.status }}</b>
      <p class="wrap">{{ c.evidence }}</p>
    </div>
    <div class="stack" v-if="row.result.targets.length">
      <button
        v-for="(t, i) in row.result.targets"
        :key="i"
        class="vl-btn"
        :class="{ active: i === index }"
        @click="index = i"
      >
        {{ i + 1 }}　{{ t.label }}　{{ row.reviews[i]?.decision || '待复核'
        }}<small v-if="t.correctedIssue"> · 已重新定位（{{ t.correctedIssue }}）</small>
        <small v-else-if="!t.bbox"> · {{ t.boxIssue || '无有效框' }}</small>
        <p class="wrap">{{ t.evidence }}</p>
      </button>
    </div>
    <div class="vl-row rule">
      <b>{{ row.total === 1 && !row.result.targets.length ? '整图' : '目标 ' + (index + 1) }}复核</b>
      <select v-model="decision" aria-label="复核意见">
        <option value="">待复核</option>
        <option>确认判断</option>
        <option>判断有误</option>
        <option>无法判断</option>
      </select>
      <input placeholder="备注（可选）" maxlength="500" v-model="note" />
      <el-button type="primary" :disabled="!decision" @click="save">保存复核</el-button>
    </div>
    <details>
      <summary>识别配置与原始判断</summary>
      <pre>{{ JSON.stringify(row.task, null, 2) }}</pre>
      <pre>{{ JSON.stringify(row.result, null, 2) }}</pre>
    </details>
    <el-button @click="exportResult">{{ row.task.format === 'BBox' ? '导出目标框 JSON' : '导出 JSON' }}</el-button>
  </div>
</template>
<script setup>
import { ref, computed, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { downloadJSON } from './util'
import TargetOverlay from './TargetOverlay.vue'
import { api } from './api'
const props = defineProps({ row: Object })
const emit = defineEmits(['saved'])
const index = ref(0),
  annotated = ref(true),
  decision = ref(''),
  note = ref('')
const boxes = computed(() => props.row.result.targets.map((t, i) => ({ t, i })).filter(({ t }) => t.bbox))
watch(
  () => props.row.id,
  () => {
    index.value = 0
    annotated.value = true
  },
)
watch(
  [() => props.row.id, index, () => props.row.reviews[index.value]],
  ([, , r]) => {
    decision.value = r?.decision || ''
    note.value = r?.note || ''
  },
  { immediate: true },
)
function exportResult() {
  const { image, ...data } = props.row
  if (data.task.format === 'BBox') {
    downloadJSON({
      id: data.id,
      name: data.name,
      roi: data.task.roi,
      coordinates: 'xyxy 0–1000，相对于本次提交画面',
      targets: boxes.value.map(({ t }) => ({ label: t.label, bbox: t.bbox })),
    })
  } else downloadJSON(data)
}
async function save() {
  const { data } = await api.review(props.row.id, {
    index: index.value,
    decision: decision.value,
    note: note.value,
    revision: props.row.revision,
  })
  emit('saved', data)
  ElMessage.success('复核已保存')
}
</script>
<style scoped>
.vl-btn {
  text-align: left;
}
</style>
