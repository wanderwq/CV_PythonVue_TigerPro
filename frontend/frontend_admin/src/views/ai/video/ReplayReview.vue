<template>
  <section class="review">
    <div class="title">
      <strong>回放测评</strong>
      <el-tag type="info">离线预览</el-tag>
      <el-button link type="primary" @click="save">导出 JSON</el-button>
    </div>
    <p>{{ data.workflow }} · 整图候选 {{ data.rawBoxes }} 框<span v-if="data.previewOnly"> · 局部候选 {{ data.localBoxes }} 框</span> · 最终 {{ data.finalBoxes }} 框</p>
    <el-alert v-if="data.previewOnly" :closable="false" type="warning"
      title="仅回放候选，不能据此认定违规、事故或设备故障。"
      :description="`跨视野复现且置信度达到 ${data.reviewThreshold} 的候选共 ${data.eligibleBoxes} 框。同一目标须连续出现至少 3 帧并满足持续时间，漏检后重新计时。`" />
    <template v-if="data.targets.length">
      <p>按模型默认条件模拟，持续 {{ data.duration }} 秒，间隔 {{ data.interval }} 秒，共 {{ data.eventCount }} 次。结果独立于告警中心，不发送通知。</p>
      <el-table :data="data.events" size="small" max-height="245" empty-text="没有达到持续条件的事件">
        <el-table-column label="播放位置" width="120">
          <template #default="{ row }">
            <el-button type="primary" link @click="$emit('seek', row.frame)">{{ row.sec }} 秒 ↗</el-button>
          </template>
        </el-table-column>
        <el-table-column label="目标" prop="label" />
        <el-table-column label="轨迹编号" prop="track" />
        <el-table-column label="首次出现（秒）" prop="start" />
        <el-table-column label="置信度" prop="confidence" />
      </el-table>
      <el-alert v-if="data.truncated" title="仅保留前 300 次事件，请分段测评" :closable="false" type="warning" />
      <template v-else>
        <p>按类别与触发时间一对一比对。每个实际事件标一行时间范围，重复触发计为多报。确认全片无目标时可留空计算。</p>
        <div v-for="(row, index) in labels" :key="index" class="line">
          <el-select v-model="row.label" aria-label="事件类别" style="width: 155px">
            <el-option v-for="name in data.targets" :key="name" :value="name" :label="name" />
          </el-select>
          <el-input-number v-model="row.start" :min="0" :precision="3" :step="1" aria-label="开始秒" />
          至
          <el-input-number v-model="row.end" :min="0" :precision="3" :step="1" aria-label="结束秒" /> 秒
          <el-button link type="danger" @click="labels.splice(index, 1)">移除</el-button>
        </div>
        <el-button @click="labels.push({label: data.targets[0], start: 0, end: 0})">添加实际事件</el-button>
        <el-button type="primary" plain @click="grade">{{ labels.length ? '计算结果' : '按全片无目标计算' }}</el-button>
        <p v-if="score" aria-live="polite">命中 {{ score.hits }} · 多报 {{ score.extra }} · 漏报 {{ score.missing }} · 精确率 {{ pct(score.precision) }} · 召回率 {{ pct(score.recall) }}</p>
      </template>
    </template>
    <p v-else>仅定位目标，未启用异常判定。</p>
  </section>
</template>
<script setup>
import { ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { gradeReplay } from './replay.mjs'

const props = defineProps({ data: { type: Object, required: true } })
defineEmits(['seek'])
const labels = ref([])
const score = ref(null)
const pct = n => n == null ? '—' : (100 * n).toFixed(1) + '%'
watch(labels, () => { score.value = null }, { deep: true })
watch(() => props.data, () => { labels.value = [] })
function grade() {
  try { score.value = gradeReplay(props.data, labels.value, props.data.seconds) }
  catch (e) { ElMessage.warning(e.message) }
}
function save() {
  const link = document.createElement('a')
  const text = JSON.stringify({ replay: props.data, truth: labels.value, score: score.value }, null, 2)
  link.href = URL.createObjectURL(new Blob([text], { type: 'application/json' }))
  link.download = props.data.model + '-replay.json'
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 1000)
}
</script>
<style scoped>
.review { padding: 16px; margin-top: 18px; border: 1px solid var(--el-border-color); border-radius: 10px; }
.line, .title { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; margin-bottom: 12px; }
.title .el-button { margin-left: auto; }
p { font-size: 14px; color: var(--el-text-color-regular); line-height: 1.6; }
</style>
