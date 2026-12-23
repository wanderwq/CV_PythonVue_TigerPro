<template>
  <el-drawer v-model="visible" size="min(100vw, 1000px)" title="模型版本管理" append-to-body destroy-on-close>
    <div v-loading="loading" class="version-body">
      <template v-if="history && !rows.length">
        <h2>{{ history.name }}</h2>
        <p v-if="history.headProfile">支持微调检测头。建立 V1 后可基于原权重训练新版本。只想独立训练时，可在训练中心直接选择该基座。</p>
        <p v-else>尚未建立调优历史。以当前权重作为 V1，后续可以从任一已登记的 PT 版微调，也可以更换训练基座。</p>
        <p>纳入管理后，原权重和关联任务将受到保护，不能直接覆盖或删除。项目内的训练请在项目中心管理。</p>
        <el-form label-position="top" @submit.prevent>
          <el-form-item label="模型系列名称"><el-input v-model="name" maxlength="100" placeholder="如 安全帽检测" /></el-form-item>
          <el-button v-permission="'ai:model:edit'" type="primary" :disabled="!name.trim()" @click="init">建立 V1 版本记录</el-button>
        </el-form>
      </template>
      <template v-if="current">
        <header>
          <div>
            <h2>{{ history.name }}</h2>
            <p>共 {{ rows.length }} 版 · 已登记 {{ registered }} 版 · 候选 {{ rows.filter(v => v.candidate).length }} 版 · {{ decisions.length ? '推荐 V' + decisions[0].number : '暂未指定推荐版' }}</p>
          </div>
          <el-button @click="refresh()">刷新</el-button>
          <el-button v-permission="'ai:training:add'" type="primary" plain @click="train(false)">更换基座训练</el-button>
        </header>
        <div class="grid">
          <table>
            <thead><tr><th>调优版次</th><th>训练来源</th><th>训练 / 验证图</th><th>训练轮次</th><th>测试 F1</th><th>测试 mAP50</th><th>模型库</th></tr></thead>
            <tbody>
              <tr v-for="v in rows" :key="v.number" :class="{ selected: current.number === v.number }" @click="select(v)">
                <td><button class="version-link" :aria-pressed="current.number === v.number">V{{ v.number }}</button>
                  <el-tag v-if="decisions[0]?.number === v.number" type="success" size="small">推荐</el-tag>
                </td>
                <td>{{ source(v) }}</td>
                <td>{{ v.dataset ? v.dataset.train + ' / ' + v.dataset.val : '—' }}</td>
                <td>{{ v.jobId ? v.epoch + ' / ' + v.epochs : '—' }}</td>
                <td>{{ pct(v.test?.f1) }}</td>
                <td>{{ pct(v.test?.mAP50) }}</td>
                <td><el-tag size="small" :type="v.modelId && v.enabled ? 'success' : 'info'">{{ state(v) }}</el-tag></td>
              </tr>
            </tbody>
          </table>
        </div>
        <el-tabs v-model="tab">
          <el-tab-pane :label="'V' + current.number + ' 版本详情'" name="detail">
            <div class="actions">
              <strong>{{ current.jobName || current.modelName }}</strong>
              <el-button v-if="current.jobId" type="primary" link @click="monitor(current.jobId)">训练监控 #{{ current.jobId }}</el-button>
              <el-button v-if="current.enabled" type="primary" link @click="test">测试模型</el-button>
              <el-button v-if="current.testable" type="primary" plain @click="tab='test'">测试候选版本</el-button>
              <el-button v-if="current.enabled && current.number !== decisions[0]?.number" v-permission="'ai:model:edit'" type="primary" link @click="recommend">设为推荐</el-button>
              <el-button v-if="current.trainable" v-permission="'ai:training:add'" type="primary" @click="train(true)">基于 V{{ current.number }} 微调</el-button>
            </div>
            <p v-if="current.note">{{ current.note }}</p>
            <p v-if="current.candidate">{{ current.weightParameters?.warning || "候选权重独立保留。测试或继续微调不会修改已登记模型和应用。" }}</p>
            <p v-if="current.headProfile">kyeeai 检测头微调 · {{ current.headProfile.width }} × {{ current.headProfile.height }} · 最多 {{ current.headProfile.count }} 类 · 输出 ONNX</p>
            <p v-else-if="current.format === 'ONNX'">ONNX 为推理权重。常规微调请选择已登记的 Ultralytics PT 版，或更换训练基座。</p>
            <dl>
              <dt>训练来源</dt><dd>{{ source(current) }} · {{ current.framework || '外部导入' }} · {{ current.format || '尚未产出' }}</dd>
              <template v-if="current.dataset">
                <dt>数据集</dt><dd>#{{ current.dataset.id }} {{ current.dataset.name }} · 训练 {{ current.dataset.train }} 张 / 验证 {{ current.dataset.val }} 张
                  <el-button v-if="current.datasetAvailable" type="primary" link
                    @click="router.push({ path:'/ai/training', query:{ tab:'annotate', datasetId:current.dataset.id } })">
                    查看标注
                  </el-button>
                  <p v-if="current.datasetChanged">数据集信息已更新。上方为训练时记录，查看标注将打开当前数据集。</p>
                </dd>
                <dt>类别</dt><dd>{{ current.dataset.classes.join('、') || '未记录' }}</dd>
                <template v-if="current.channelMap">
                  <dt>分类通道</dt><dd>{{ current.channelMap.map((c,i) => current.dataset.classes[i] + ' ← ' + (c === -1 ? '新建' : '通道 ' + c)).join('、') }}</dd>
                </template>
                <dt>训练参数</dt><dd><el-button type="primary" link @click="tab='parameters'">查看训练与测评参数</el-button></dd>
                <dt>训练结果</dt><dd>{{ status[current.status] || current.status }} · {{ current.epoch }} / {{ current.epochs }} 轮
                  <span v-if="current.bestEpoch"> · 最佳第 {{ current.bestEpoch }} 轮</span> · 末轮验证 mAP50 {{ pct(current.validation) }}</dd>
              </template>
              <dt>模型登记</dt><dd>{{ state(current) }} <span v-if="current.modelId"> · {{ current.modelName }} · 原版本 {{ current.original || '—' }}</span></dd>
              <dt v-if="current.sha256">权重 SHA-256</dt><dd v-if="current.sha256" class="hash">{{ current.sha256 }}</dd>
            </dl>
            <template v-if="current.test">
              <h3>独立测试 · {{ current.test.count }} 张</h3>
              <p>{{ current.test.protocol }}</p>
              <div class="grid">
                <table>
                  <thead><tr><th>类别</th><th>精确率</th><th>召回率</th><th>F1</th><th>AP50</th><th>AP50–95</th><th>命中 / 误检 / 漏检</th></tr></thead>
                  <tbody><tr v-for="part in [current.test, ...(current.test.classes || [])]" :key="part.category || 'all'">
                    <td>{{ part.category || '总体' }}</td><td>{{ pct(part.precision) }}</td><td>{{ pct(part.recall) }}</td>
                    <td>{{ pct(part.f1) }}</td><td>{{ pct(part.AP50 ?? part.mAP50) }}</td><td>{{ pct(part.AP5095 ?? part.mAP5095) }}</td>
                    <td>{{ part.TP }} / {{ part.FP }} / {{ part.FN }}</td>
                  </tr></tbody>
                </table>
              </div>
            </template>
            <p v-else>暂无独立测试报告。训练验证指标仅用于观察本次训练。</p>
          </el-tab-pane>
          <el-tab-pane v-if="current.testable" label="候选测试" name="test">
            <CandidateTest v-if="visible && tab === 'test'" :key="current.jobId" :version="current" />
          </el-tab-pane>
          <el-tab-pane label="模型参数" name="parameters">
            <h3>V{{ current.number }} · {{ source(current) }}</h3>
            <WeightFacts v-if="current.candidate" :row="{ ...current.weightParameters, format:current.format }" />
            <dl>
              <template v-if="!current.candidate">
              <dt>权重格式</dt><dd>{{ current.format || '未产出' }} · {{ current.framework || '外部导入' }}</dd>
              <dt>输入尺寸</dt><dd>{{ current.evaluation?.input || current.weightParameters?.input || (current.headProfile
                ? current.headProfile.width + ' × ' + current.headProfile.height : current.parameters?.imgsz ?? '未记录') }}</dd>
              <dt>模型参数量</dt><dd>{{ (current.weightParameters?.paramCount ?? current.evaluation?.paramCount)?.toLocaleString('zh-CN') ?? '未记录' }}</dd>
              </template>
              <template v-if="current.dataset">
                <dt>训练数据</dt><dd>#{{ current.dataset.id }} {{ current.dataset.name }} · {{ current.dataset.classes.join('、') }}</dd>
                <dt>轮次</dt><dd>实际 {{ current.epoch }} / 计划 {{ current.epochs }}<span v-if="current.bestEpoch"> · 最佳第 {{ current.bestEpoch }} 轮</span></dd>
              </template>
              <template v-if="current.evaluation">
                <dt>独立测试设置</dt><dd>置信度 {{ current.test?.threshold ?? '—' }} · NMS IoU {{ current.evaluation.iou }} · {{ current.test?.count }} 张</dd>
                <dt v-if="current.evaluation.tuned">验证集选阈值</dt><dd v-if="current.evaluation.tuned">
                  置信度 {{ current.evaluation.tuned.threshold }} · 独立测试 F1 {{ pct(current.evaluation.tuned.f1) }} · 仅供参考
                </dd>
              </template>
            </dl>
            <TrainingParameters v-if="current.jobId" :values="current.parameters" />
            <p v-else>来自外部权重，原始训练参数未知。</p>
            <p v-if="current.evaluation">测评设置仅描述本次实验。应用运行时仍使用各自的配置。</p>
          </el-tab-pane>
          <el-tab-pane label="版本对比" name="compare">
            <div class="actions">
              <strong>对比 V{{ current.number }} 与</strong>
              <el-select v-model="against" placeholder="选择对照版" style="width:160px">
                <el-option v-for="v in rows.filter(x => x !== current)" :key="v.number" :value="v.number" :label="'V' + v.number" />
              </el-select>
              <span>点击上方表格切换主版本</span>
            </div>
            <template v-if="other">
              <p>{{ matched ? '同一独立测试集 · ' + current.test.count + ' 张 · 差值为主版本减对照版' : '缺少同一评测口径的独立测试报告，仅对照参数和训练信息。' }}</p>
              <div class="grid">
                <table>
                  <thead><tr><th>对比项</th><th>V{{ current.number }}</th><th>V{{ other.number }}</th><th>差值</th></tr></thead>
                  <tbody>
                    <tr v-for="line in comparisons" :key="line[0]"><td v-for="(value,i) in line" :key="i">{{ value }}</td></tr>
                  </tbody>
                </table>
              </div>
            </template>
            <p v-else>建立下一版后即可对比。</p>
          </el-tab-pane>
          <el-tab-pane label="历史流程" name="events">
            <p>按实际记录时间倒序排列。版本号表示系列内的编号，权重继承关系以训练来源为准。</p>
            <el-timeline class="events">
              <el-timeline-item v-for="(e,i) in events" :key="i" :timestamp="formatTime(e.time)" placement="top" type="primary" hollow>
                <button class="version-link" @click="select(e.row); tab='detail'">V{{ e.row.number }}</button>
                {{ e.text }}
                <el-button v-if="e.job" link type="primary" @click="monitor(e.job)">查看训练 #{{ e.job }}</el-button>
              </el-timeline-item>
            </el-timeline>
          </el-tab-pane>
        </el-tabs>
      </template>
    </div>
  </el-drawer>
</template>

<script setup>
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import CandidateTest from './CandidateTest.vue'
import WeightFacts from './WeightFacts.vue'
import TrainingParameters from '../TrainingParameters.vue'
import { modelApi } from '../../../api/ai'

const emit = defineEmits(['change', 'test'])
const router = useRouter()
const visible = ref(false), loading = ref(false), history = ref(null), name = ref('')
const tab = ref('detail'), selected = ref(), against = ref(), modelId = ref()
const rows = computed(() => history.value?.versions || [])
const decisions = computed(() => history.value?.decisions || [])
const registered = computed(() => rows.value.filter(v => v.modelId).length)
const current = computed(() => rows.value.find(v => v.number === selected.value))
const other = computed(() => rows.value.find(v => v.number === against.value))
const status = { pending:'待启动', running:'训练中', failed:'失败', done:'已完成', cancelling:'取消中', cancelled:'已取消' }
const source = v => v.parent ? '基于 V' + v.parent + ' 微调' : v.jobId ? v.base : '导入基准'
const state = v => v.modelId ? (v.enabled ? '已登记 #' : '已停用 #') + v.modelId : v.status === 'done' ? '候选 · 未登记' : status[v.status]
const pct = n => Number.isFinite(n) ? (n * 100).toFixed(2) + '%' : '—'
const formatTime = time => new Date(/(Z|[+-]\d\d:\d\d)$/.test(time) ? time : time + 'Z').toLocaleString('zh-CN', {hour12:false})

function select(v) {
  if (tab.value === 'test' && !v.testable) tab.value = 'detail'
  selected.value = v.number
  if (!other.value || against.value === v.number) {
    against.value = v.parent || rows.value.find(r => r.number < v.number)?.number || rows.value.find(r => r.number !== v.number)?.number
  }
}

async function refresh() {
  const id = modelId.value
  loading.value = true
  try {
    const { data } = await modelApi.versions(id)
    if (modelId.value !== id) return
    history.value = data
    name.value = data.name
    if (rows.value.length) select(current.value || rows.value.find(v => v.modelId === id) || rows.value[0])
  } catch {
    if (!history.value) visible.value = false
  } finally { loading.value = false }
}

function open(id, number) {
  modelId.value = Number(id)
  tab.value = 'detail'
  history.value = null
  selected.value = Number(number)
  against.value = undefined
  visible.value = true
  refresh()
}
defineExpose({ open })

async function init() {
  await modelApi.startVersions(modelId.value, name.value.trim())
  await refresh()
  emit('change')
}

async function recommend() {
  const n = current.value.number
  const result = await ElMessageBox.prompt('记录选型理由，可随时改选其他版本。现有应用和推理服务保持不变。', '推荐 V' + n, {
    inputPlaceholder:'推荐理由（必填，最多 300 字）', inputValidator:s => !!s?.trim() && s.length <= 300,
    inputErrorMessage:'请填写 1 至 300 字的理由', confirmButtonText:'确定推荐'
  }).catch(() => null)
  if (!result) return
  await modelApi.recommend(modelId.value, n, result.value.trim())
  ElMessage.success('推荐记录已保存')
  await refresh()
}

function monitor(jobId) {
  router.push({path:'/ai/training', query:{tab:'job',jobId}})
}
function train(inherit) {
  router.push({path:'/ai/training', query:{tab:'job', series:history.value.family, parent:inherit ? current.value.number : undefined, datasetId:inherit && current.value.candidate ? current.value.dataset?.id : undefined}})
}
async function test() {
  const {data} = await modelApi.get(current.value.modelId)
  visible.value = false
  emit('test', data)
}

const matched = computed(() => current.value?.test?.group && current.value.test.group === other.value?.test?.group)
const comparisons = computed(() => {
  const a = current.value, b = other.value
  if (!a || !b) return []
  const result = [
    ['权重格式', a.format || '—', b.format || '—', '—'],
    ['模型参数量', a.weightParameters?.paramCount?.toLocaleString('zh-CN') ?? '—', b.weightParameters?.paramCount?.toLocaleString('zh-CN') ?? '—', '—'],
    ['权重输入尺寸', a.weightParameters?.input || '—', b.weightParameters?.input || '—', '—'],
    ['训练来源', source(a), source(b),'—'],
    ['数据集', a.dataset?.name || '—', b.dataset?.name || '—','—'],
    ['实际训练轮次', a.epoch ?? '—', b.epoch ?? '—','—'],
    ...Object.entries({imgsz:'训练输入尺寸', batch:'Batch', optimizer:'优化器', lr0:'初始学习率', freeze:'冻结层数', mosaic:'Mosaic', scale:'缩放幅度'})
      .filter(([key]) => a.parameters?.[key] != null || b.parameters?.[key] != null)
      .map(([key, label]) => [label, a.parameters?.[key] ?? '—', b.parameters?.[key] ?? '—', '—'])
  ]
  if (matched.value) {
    for (const [k,label] of Object.entries({mAP50:'mAP50',mAP5095:'mAP50–95',precision:'精确率',recall:'召回率',f1:'F1',FP:'误检数',FN:'漏检数'})) {
      const x = a.test[k], y = b.test[k], count = ['FP','FN'].includes(k)
      if (!Number.isFinite(x) || !Number.isFinite(y)) continue
      const change = (x > y ? '+' : '') + (count ? x-y : ((x-y)*100).toFixed(2) + ' 个百分点')
      result.push([label, count ? x : pct(x), count ? y : pct(y),change])
    }
  }
  return result
})

const events = computed(() => {
  const list = []
  for (const row of rows.value) {
    if (row.started) list.push({row, time:row.started, job:row.jobId, text:'创建任务 · ' + source(row) + ' · ' + row.dataset.name})
    if (row.produced) list.push({row, time:row.produced, job:row.jobId, text:'最佳权重文件写入 · ' + row.format + (row.bestEpoch ? ' · 第 ' + row.bestEpoch + ' 轮' : '')})
    if (row.test?.time) list.push({row, time:row.test.time, text:'独立测试报告 · ' + row.test.count + ' 张 · mAP50 ' + pct(row.test.mAP50)})
    if (row.registered) list.push({row, time:row.registered, text:'登记模型 #' + row.modelId + ' · ' + row.modelName})
  }
  for (const d of decisions.value) {
    list.push({row:rows.value.find(r => r.number === d.number), time:d.time, text:'用户 #' + d.actor + ' 设为推荐 · ' + d.reason})
  }
  return list.sort((a,b) => b.time.localeCompare(a.time))
})
</script>

<style scoped>
.version-body {min-height:180px;color:#1b3351;font-size:14px;line-height:1.6}
header,.actions {display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:14px}
header div,.actions strong {margin-right:auto}
h2,h3 {margin:0;font-size:18px}
h3 {font-size:15px}
p,.actions span {color:#516782;font-size:13px;margin:5px 0 12px}
.grid {overflow:auto;margin-bottom:16px;border:1px solid #dae3ef;border-radius:8px}
table {width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums;font-size:13px}
th,td {padding:10px 12px;text-align:left;white-space:nowrap}
th,dt {background:#f5f8fc;color:#45607d;font-weight:500}
td {border-top:1px solid #e4ebf4}
tr:has(.version-link) {cursor:pointer}
tr:has(.version-link):hover,tr.selected {background:#edf6ff}
tr.selected td:first-child {box-shadow:inset 3px 0 #2876e8}
.version-link {border:0;background:transparent;color:#145dbe;font:inherit;font-weight:650;cursor:pointer;padding:2px 10px 2px 0}
dl {display:grid;grid-template-columns:125px minmax(0,1fr);margin:14px 0 20px}
dt,dd {padding:7px 12px;margin:0;border-bottom:1px solid #e7edf5;overflow-wrap:anywhere;font-size:13px}
.hash {font-family:monospace;user-select:all}
.events {padding:8px 0 0 8px}
.actions .el-button,header .el-button {margin:0}
</style>
