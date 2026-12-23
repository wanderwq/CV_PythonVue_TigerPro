<template>
  <section class="sheet">
    <div class="vl-row between">
      <div class="vl-row">
        <h2>选择算法</h2>
        <el-tag>已选 {{ selected.length }} / 4</el-tag>
        <el-button link type="primary" @click="selected = []">清空</el-button>
      </div>
      <input type="search" class="search" placeholder="搜索算法名称或编码" v-model.trim="filter" />
    </div>
    <div class="vl-row between">
      <div class="vl-row">
        <el-button
          v-for="g in ['全部', ...catalog.groups]"
          :key="g"
          link
          :type="group === g ? 'primary' : 'default'"
          @click="group = g"
          >{{ g }}</el-button
        >
      </div>
      <el-button v-if="!filter && group === '全部'" link type="primary" @click="all = !all">{{
        all ? '收起列表' : '展开全部 ' + available.length + ' 项'
      }}</el-button>
    </div>
    <div class="picker">
      <label
        class="vl-btn"
        v-for="s in filtered"
        :key="s.code"
        :class="{ active: selected.includes(s.code) }"
      >
        <input
          type="checkbox"
          v-model="selected"
          :value="s.code"
          :disabled="selected.length === 4 && !selected.includes(s.code)"
        />{{ s.name }}</label
      >
      <small v-if="!filtered.length">未找到匹配算法</small>
    </div>
  </section>
  <section class="sheet params">
    <div class="vl-row between" v-if="special">
      <b>版本测试 · {{ special }}</b
      ><el-button link type="primary" @click="exitTest">退出版本测试</el-button>
    </div>
    <div class="vl-grid">
      <div v-for="s in chosen" :key="s.code" class="stack unit">
        <div class="vl-row between">
          <h3>
            {{ s.name }} <small>{{ s.version }}</small>
          </h3>
          <el-button link type="primary" @click="showPrompt(s)">查看提示词</el-button>
        </div>
        <label v-for="(choices, key) in s.fields" :key="key"
          ><span>{{ key }}</span>
          <select v-model="values[s.code][key]">
            <option v-for="v in choices" :key="v">{{ v }}</option>
          </select></label
        >
      </div>
      <div class="stack unit shared">
        <div class="vl-row between">
          <h3>共用参数</h3>
          <el-button link type="primary" @click="advanced = true">高级设置</el-button>
        </div>
        <label
          ><span>判断逻辑</span
          ><select v-model="logic">
            <option value="OR">任一满足（OR）</option>
            <option value="AND">同时满足（AND）</option>
          </select></label
        >
        <label
          ><span>输出格式</span
          ><select v-model="format">
            <option>JSON + BBox</option>
            <option>JSON</option>
            <option>BBox</option>
          </select></label
        >
        <div class="vl-row between">
          <small>检查区域</small
          ><small>{{ roi ? '已框选 · 仅发送选区' : '整张画面 · 可在原图上拖选' }}</small>
        </div>
      </div>
    </div>
    <div class="vl-row tail">
      <b>补充提示词</b
      ><input v-model="extra" placeholder="补充判断条件，或直接描述要检查的内容" maxlength="500" />
      <el-button type="primary" link @click="preview">预览完整提示词</el-button>
    </div>
  </section>
  <el-dialog title="高级设置" v-model="advanced" width="560px"
    ><Options :options="opts" />
    <p>随机种子留空时不指定，仅在接口支持时填写。</p></el-dialog
  >
  <el-dialog :title="promptTitle" v-model="show" width="760px" top="6vh">
    <pre>{{ promptText }}</pre>
  </el-dialog>
  <div class="vl-pair">
    <Media :limit="opts.frames" :busy="busy" :roi="roi" @frames="frames = $event" @area="roi = $event">
      <div class="vl-row between">
        <small>选中 {{ frames.length }} 帧 · 基础请求 {{ frames.length * (compare ? 2 : 1) }} 次</small>
        <el-button v-if="busy" @click="cancelled = true" :disabled="cancelled">{{
          cancelled ? '当前请求完成后停止' : '停止后续请求'
        }}</el-button>
        <el-button
          v-else
          type="primary"
          icon="VideoPlay"
          :disabled="!catalog.ready || !frames.length"
          @click="run(false)"
          >开始识别</el-button
        >
      </div>
      <label v-if="canVerify">
        <input v-model="verifyBoxes" type="checkbox" :disabled="busy" />
        异常框二次校验
        <small>使用同一大模型复核位置。仅校验异常框时，每帧每版本最多追加 1 次请求。</small>
      </label>
      <label v-if="canVerify && verifyBoxes && selected.length === 1">
        <input v-model="enhance[selected[0]]" type="checkbox" :disabled="busy" />
        分区放大与格式重试
        <small>
          {{ selected[0] === 'VL_HELMET_001' ? '放大分区逐人检查安全帽，合并重复框。' : '放大分区查找远处微小烟火，低云雾场景需人工复核。' }}
          内置算法按需检查四个分区，结构化输出异常最多重试一次，每帧每版本合计最多 8 次请求。
        </small>
      </label>
      <p v-if="!catalog.ready" class="hint">
        应用接口待配置，当前可预览提示词、准备图片与抽帧。<router-link to="/ai/vl/settings"
          >查看配置</router-link
        >
      </p>
    </Media>
    <section class="sheet">
      <div class="vl-row between">
        <h2>识别结果</h2>
        <el-button link type="primary" @click="router.push('/ai/vl/history')">分析记录</el-button>
      </div>
      <el-empty v-if="!jobs.length" description="识别后在这里查看判断依据、目标标注和复核结果" />
      <template v-else>
        <div class="vl-row between">
          <small>完成 {{ jobs.filter((j) => j.row).length }} / {{ jobs.length }}</small>
          <el-button link type="primary" v-if="jobs.some((j) => j.retry)" :disabled="busy" @click="run(true)"
            >重试失败或未执行项</el-button
          >
        </div>
        <div class="stack timeline">
          <button
            class="vl-btn vl-row between"
            v-for="(j, i) in jobs"
            :key="i"
            :class="{ active: i === idx }"
            @click="idx = i"
          >
            <span class="wrap">{{ j.task.name }} · {{ j.label }}</span
            ><b>{{ j.row?.status || j.state }}</b>
          </button>
        </div>
        <Review v-if="jobs[idx]?.row" :row="jobs[idx].row" @saved="saved" />
        <p v-else>{{ jobs[idx]?.error || jobs[idx]?.state }}</p>
      </template>
    </section>
  </div>
</template>
<script setup>
import { ref, computed, onBeforeUnmount, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api, clone } from './api'
import Options from './Options.vue'
import Media from './Media.vue'
import Review from './Review.vue'
const props = defineProps({ catalog: Object })
const router = useRouter(),
  route = useRoute(),
  catalog = props.catalog
const group = ref('全部'),
  filter = ref(''),
  all = ref(false)
const selected = ref([]),
  values = ref({}),
  extra = ref(''),
  logic = ref('OR'),
  format = ref('JSON + BBox')
const advanced = ref(false),
  opts = ref(clone(catalog.defaults.options))
const roi = ref(null),
  frames = ref([]),
  promptText = ref(''),
  promptTitle = ref(''),
  show = ref(false)
const special = ref(''),
  compare = ref(null),
  version = ref(null)
const jobs = ref([]),
  idx = ref(0),
  busy = ref(false),
  cancelled = ref(false)
const available = computed(() =>
  catalog.items
    .map((i) => (version.value?.code === i.code ? version.value : i.enabled ? i.active : null))
    .filter(Boolean),
)
const filtered = computed(() =>
  available.value
    .filter(
      (s) =>
        (group.value === '全部' || s.group === group.value) &&
        (s.name + s.code).toLowerCase().includes(filter.value.toLowerCase()),
    )
    .slice(0, all.value || group.value !== '全部' || filter.value ? Infinity : 12),
)
const chosen = computed(() =>
  selected.value.map((code) => available.value.find((s) => s.code === code)).filter(Boolean),
)
const verifyBoxes = ref(true)
const enhance = ref({ VL_HELMET_001: true, VL_FIRE_001: false })
const canVerify = computed(() =>
  format.value !== 'JSON' && selected.value.some(code => ['VL_HELMET_001', 'VL_FIRE_001'].includes(code)),
)
const defaults = (s) => Object.fromEntries(Object.entries(s.fields).map(([k, v]) => [k, v[0]]))
function prepare() {
  values.value = Object.fromEntries(available.value.map((s) => [s.code, defaults(s)]))
}
function exitTest() {
  special.value = ''
  version.value = null
  compare.value = null
  selected.value = []
  prepare()
  router.replace('/ai/vl')
}
async function init() {
  prepare()
  const item = catalog.items.find((i) => i.code === route.query.code)
  if (!item) return
  if (route.query.version && catalog.canEdit) {
    const { data } = await api.versions(item.code)
    const find = (v) =>
      v === 'draft' && data.draft
        ? { ...data.draft, version: 'draft' }
        : data.versions.find((s) => s.version === v)
    const a = find(route.query.version),
      b = find(route.query.compare)
    if (!a || (route.query.compare && !b)) return ElMessage.warning('版本不可用')
    version.value = a
    compare.value = b
    special.value = a.name + ' ' + a.version + (b ? ' 对比 ' + b.version + '（第二版按其默认参数）' : '')
    prepare()
  }
  selected.value = [item.code]
  all.value = true
}
init()
watch([frames, roi], () => {
  jobs.value = []
  idx.value = 0
})
watch(selected, (ids) => {
  if (version.value && !ids.includes(version.value.code)) exitTest()
})
function task(other = false) {
  const scenes = chosen.value.map((s) => {
    const replace = other && s.code === compare.value.code
    return {
      code: s.code,
      params: replace ? defaults(compare.value) : values.value[s.code],
      version: replace ? compare.value.version : s.version,
      revision: catalog.items.find((i) => i.code === s.code).revision,
    }
  })
  return clone({
    scenes,
    extra: extra.value,
    logic: logic.value,
    format: format.value,
    verifyBoxes: canVerify.value && verifyBoxes.value,
    enhance:
      canVerify.value && verifyBoxes.value && selected.value.length === 1 && enhance.value[selected.value[0]],
    roi: roi.value,
    options: opts.value,
  })
}
function showPrompt(s) {
  promptTitle.value = s.name + ' · ' + s.version
  promptText.value = s.prompt
  show.value = true
}
async function preview() {
  const output = []
  for (const t of compare.value ? [task(), task(true)] : [task()]) {
    const { data } = await api.preview(t)
    output.push([data.system, data.prompt].join('\n\n'))
  }
  promptTitle.value = '完整提示词预览'
  promptText.value = output.join('\n\n———— 对比版本 ————\n\n')
  show.value = true
}
function saved(row) {
  const j = jobs.value.find((x) => x.row?.id === row.id)
  if (j) j.row = row
}
let disposed = false
onBeforeUnmount(() => {
  disposed = true
  cancelled.value = true
})
async function run(retry) {
  if (busy.value) return
  busy.value = true
  cancelled.value = false
  try {
    const next = retry ? jobs.value.filter((j) => j.retry) : []
    if (!retry) {
      for (const t of compare.value ? [task(), task(true)] : [task()]) {
        const { data } = await api.preview(t)
        const label = data.scenes.map((s) => s.name + ' ' + s.version).join('、')
        t.verifyBoxes = Boolean(data.verificationCodes?.length)
        t.enhance = Boolean(data.detailVersion)
        for (const f of frames.value)
          next.push({
            frame: f,
            task: { ...t, source: f.source, name: f.name },
            maxRequests: data.maxRequests ?? (t.verifyBoxes ? 2 : 1),
            state: '等待中',
            label,
          })
      }
    }
    if (disposed || cancelled.value || !next.length) return
    const maximum = next.reduce((sum, job) => sum + job.maxRequests, 0)
    const reviewHint = next.some(job => job.task.enhance) ? '按需重发画面及放大分区复核' : '按需重发画面校验异常框'
    const estimate = maximum > next.length
      ? `基础请求 ${next.length} 次，${reviewHint}，合计最多 ${maximum} 次`
      : `预计 ${next.length} 次请求`
    if (
      !(await ElMessageBox.confirm(
        '向云端 ' +
          catalog.model +
          ' 发送' +
          (next[0].task.roi ? '所选区域' : '完整画面') +
          '及提示词，' + estimate +
          '，可能产生费用。处理后的图片与结果保存在本人分析记录中。请确认有权发送。',
        '确认识别',
        { confirmButtonText: '确认发送', cancelButtonText: '取消' },
      ).catch(() => false))
    )
      return
    if (!retry) {
      jobs.value = next
      idx.value = 0
    }
    const queue = jobs.value.filter((j) => (retry ? j.retry : true))
    for (const j of queue) {
      if (disposed) break
      if (cancelled.value) {
        j.state = '已停止'
        j.retry = true
        continue
      }
      j.state = '识别中'
      j.retry = false
      j.error = ''
      try {
        const file = j.frame.file || (await (await fetch(j.frame.src)).blob())
        if (disposed) break
        j.row = (await api.analyze(file, j.task)).data
      } catch (e) {
        j.retry = true
        j.state = '分析失败'
        j.error = e.response?.data?.message || '请求未完成，重试前请先检查分析记录'
      }
    }
  } finally {
    busy.value = false
  }
}
</script>
<style scoped>
.picker {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(155px, 1fr));
  gap: 9px;
}
.params.sheet {
  padding: 0;
  overflow: hidden;
  gap: 0;
}
.params .vl-grid {
  gap: 0;
}
.unit {
  padding: 16px 19px;
  border-right: 1px solid var(--vl-line);
  border-bottom: 1px solid var(--vl-line);
}
.unit label span {
  width: 95px;
}
.shared {
  background: #f5f9ff;
}
.tail {
  padding: 13px 20px;
}
.tail input {
  min-width: 180px !important;
}
.timeline {
  max-height: 220px;
  overflow: auto;
}
.timeline button {
  text-align: left;
}
@media (max-width: 540px) {
  .picker {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .picker label {
    padding: 6px;
    font-size: 12px;
  }
}
</style>
