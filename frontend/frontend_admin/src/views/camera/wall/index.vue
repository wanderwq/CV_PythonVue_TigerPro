<template>
  <main class="wall" ref="wall">
    <header class="tools">
      <h2>实时监控</h2>
      <el-select :model-value="planId" placeholder="选择监控方案" style="width: 192px" @change="loadPlan">
        <el-option label="临时布局" :value="0" />
        <el-option
          v-for="p in plans"
          :key="p.id"
          :value="p.id"
          :label="(p.project ? projectName(p.project) : '个人') + ' · ' + p.name"
        />
      </el-select>
      <el-button v-if="plan?.mine" @click="editPlan(false)">保存</el-button>
      <el-button type="primary" plain @click="editPlan(true)">{{ planId ? '另存为' : '保存方案' }}</el-button>
      <el-button v-if="plan?.mine" text type="danger" @click="remove">删除</el-button>
      <el-button v-if="legacy" text @click="restoreLegacy">导入旧布局</el-button>
      <span class="spacer"></span>
      <el-radio-group :model-value="config.layout" size="small" @change="resize">
        <el-radio-button v-for="n in [1, 4, 6, 9, 16]" :key="n" :value="n">{{ n }} 屏</el-radio-button>
      </el-radio-group>
      <el-button @click="openDiagnostics([])">流媒体诊断</el-button>
      <el-button @click="fullscreen">{{ full ? '退出全屏' : '全屏' }}</el-button>
    </header>
    <div class="tools sub">
      <el-button text @click="fold = !fold">{{ fold ? '展开机位' : '收起机位' }}</el-button>
      <el-button size="small" :disabled="page === 0" @click="jump(page - 1)">上一页</el-button>
      <span>{{ page + 1 }} / {{ config.pages.length }}</span>
      <el-button size="small" :disabled="page + 1 === config.pages.length" @click="jump(page + 1)"
        >下一页</el-button
      >
      <el-button link type="primary" :disabled="config.pages.length >= 16" @click="addPage"
        >＋ 添加一页</el-button
      >
      <el-button link :disabled="config.pages.length === 1" @click="removePage">移除本页</el-button>
      <el-switch v-model="rotate" active-text="轮巡" :disabled="config.pages.length < 2" />
      <el-input-number
        v-model="config.interval"
        :min="5"
        :max="3600"
        :precision="0"
        size="small"
        controls-position="right"
        style="width: 92px"
      />
      <span>秒</span><span v-if="rotate && paused">已暂停</span>
      <span class="spacer"></span>
      <el-switch v-model="config.reconnect" active-text="断线重连" />
      <el-button link type="primary" @click="refresh()">刷新状态</el-button>
    </div>
    <el-alert v-if="notice" :title="notice" type="warning" @close="notice = ''" />
    <div class="workspace">
      <aside v-show="!fold">
        <el-input v-model="search" clearable placeholder="搜索机位或分组" />
        <el-tree
          :data="tree"
          node-key="key"
          default-expand-all
          :expand-on-click-node="true"
          empty-text="没有匹配机位"
        >
          <template #default="{ data: d }">
            <b v-if="!d.camera">{{ d.label }} · {{ d.count }}</b>
            <div
              v-else
              class="camera"
              draggable="true"
              @dragstart="$event.dataTransfer.setData('text/plain', String(d.camera.id))"
              @click="assign(selected, d.camera.id)"
              :title="d.label + ' · ' + d.camera.state"
            >
              <span
                class="light"
                :class="{
                  on: d.camera.state === '有画面',
                  off: ['停用', '中断', '源不可用', '停滞'].includes(d.camera.state),
                }"
              ></span>
              <span class="name">{{ d.label }}</span>
              <button v-if="canEdit" title="移动到分组" @click.stop="group(d.camera)">分组</button>
            </div>
          </template>
        </el-tree>
        <small>选中格位后点击机位，或拖入画面。灰点表示尚未确认有画面。</small>
      </aside>
      <div class="view">
        <div class="tiles" :style="style">
          <template v-for="(cell, i) in cells" :key="i">
            <WallTile
              ref="tiles"
              v-if="zoom === null || zoom === i"
              :cell="cell"
              :index="i"
              :selected="selected === i"
              :camera="camera(cell)"
              :task="task(cell)"
              :reconnect="config.reconnect"
              :grid="!!signature && solo !== i"
              :frame="frames[i]"
              :failure="failure"
              :now="now"
              @pick="selected = i"
              @assign="(id) => assign(i, id)"
              @zoom="enlarge(i)"
              @retry="retry(i)"
            />
          </template>
        </div>
        <div class="tools bottom">
          <b>格位 {{ selected + 1 }}</b>
          <template v-if="current?.id && camera(current)">
            <span>{{ camera(current).name }}</span>
            <el-select
              style="width: 214px"
              :model-value="current.overlay || 'raw'"
              @change="(v) => setOverlay(v)"
            >
              <el-option label="原画面" value="raw" />
              <el-option
                v-if="current.overlay && !task(current)"
                :value="current.overlay"
                label="叠加不可用"
                disabled
              />
              <el-option
                v-for="t in tasks.filter((t) => t.cameraId === current.id)"
                :key="t.key"
                :value="t.key"
                :label="t.name + ' ' + (t.models || '')"
              />
            </el-select>
            <span
              >{{ camera(current).state }} · {{ camera(current).fps ?? '—' }} fps · 帧龄
              {{ camera(current).ageMs ?? '—' }} ms</span
            >
            <el-button link type="primary" @click="openDiagnostics([current.id])">诊断此路</el-button>
          </template>
          <span v-else>从左侧选择机位</span>
          <span class="spacer"></span>
          <span v-if="signature">多路预览 · 最高 5 fps</span>
          <el-button v-if="zoom !== null || focus" type="primary" plain @click="unfocus"
            >返回轮巡视图</el-button
          >
          <span v-else>双击放大</span>
        </div>
      </div>
    </div>
    <StreamDiagnostics ref="diagnostics" :playback="playback" @closed="diagnosing = false" />
    <el-dialog v-model="saving" title="保存监控方案" width="min(450px,94vw)" append-to-body>
      <el-form label-position="top">
        <el-form-item label="方案名称"><el-input v-model="draft.name" maxlength="64" /></el-form-item>
        <el-form-item label="可见范围">
          <el-select v-model="draft.project">
            <el-option label="仅自己" :value="0" />
            <el-option
              v-for="p in canEdit ? projects : []"
              :key="p.id"
              :value="p.id"
              :label="'共享给项目 · ' + p.name"
            />
          </el-select>
        </el-form-item>
      </el-form>
      <p>
        {{ config.pages.length }} 页 · 每页 {{ config.layout }} 屏 · 每
        {{ config.interval }} 秒切换。打开方案时轮巡默认关闭。
      </p>
      <template #footer>
        <el-button @click="saving = false">取消</el-button>
        <el-button type="primary" :loading="pending" :disabled="!draft.name.trim()" @click="save"
          >确认保存</el-button
        >
      </template>
    </el-dialog>
  </main>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useUserStore } from '../../../store/user'
import { cameraApi } from '../../../api/camera'
import { moveGroup, treeOf } from './groups'
import { useGrid } from './useGrid'
import WallTile from './WallTile.vue'
import StreamDiagnostics from './StreamDiagnostics.vue'

const route = useRoute(),
  user = useUserStore()
const canEdit = computed(() => user.hasPerm('camera:edit'))
const blank = (n = 4) => Array(n).fill(null)
const fresh = () => ({ layout: 4, interval: 30, reconnect: true, pages: [blank()] })
const config = ref(fresh()),
  page = ref(0),
  selected = ref(0),
  zoom = ref(null),
  focus = ref(false)
const tiles = ref([])
const playback = () => tiles.value.map((tile) => tile.playback()).filter(Boolean)
const solo = ref(-1)
const wall = ref(),
  diagnostics = ref(),
  full = ref(false),
  fold = ref(false),
  search = ref('')
const cameras = ref([]),
  tasks = ref([]),
  plans = ref([]),
  projects = ref([]),
  planId = ref(0),
  revision = ref()
const legacy = ref(),
  notice = ref(''),
  saving = ref(false),
  pending = ref(false),
  draft = ref({})
const rotate = ref(false),
  hidden = ref(document.hidden),
  now = ref(Date.now()),
  diagnosing = ref(false)
const tree = computed(() => treeOf(cameras.value, search.value))
const cells = computed(() => config.value.pages[page.value] || [])
const current = computed(() => cells.value[selected.value])
const plan = computed(() => plans.value.find((p) => p.id === planId.value))
const camera = (cell) => cameras.value.find((c) => c.id === cell?.id)
const task = (cell) => tasks.value.find((t) => t.cameraId === cell?.id && t.key === cell?.overlay)
const projectName = (id) => projects.value.find((p) => p.id === id)?.name || '项目'
const style = computed(() => {
  const n = zoom.value === null ? config.value.layout : 1
  const cols = { 1: 1, 4: 2, 6: 3, 9: 3, 16: 4 }[n]
  return {
    gridTemplateColumns: 'repeat(' + cols + ',minmax(0,1fr))',
    gridTemplateRows: 'repeat(' + n / cols + ',minmax(0,1fr))',
  }
})
const paused = computed(
  () => zoom.value !== null || focus.value || saving.value || hidden.value || diagnosing.value,
)
const signature = computed(() => {
  if (zoom.value !== null) return ''
  const valid = cells.value.map((c) => (camera(c)?.status === '0' && (!c.overlay || task(c)) ? c : null))
  if (
    valid.filter(Boolean).length <= 4 &&
    !(user.contextOrgId && valid.some((c) => c?.overlay?.startsWith('eva:')))
  )
    return ''
  if (solo.value >= 0 && !valid[solo.value]?.overlay) valid[solo.value] = null
  return JSON.stringify({ cells: valid, reconnect: config.value.reconnect })
})
const { frames, failure } = useGrid(signature)
let polling,
  clock,
  epoch = 0
const storage = () => 'camera-wall-v2:' + user.userInfo?.id + ':' + (user.contextOrgId || 0)
function jump(i) {
  solo.value = -1
  page.value = i
  selected.value = 0
  unfocus()
}
function unfocus() {
  zoom.value = null
  focus.value = false
}
function enlarge(i) {
  if (cells.value[i]) {
    selected.value = i
    zoom.value = zoom.value === null ? i : null
  }
}
function assign(i, id) {
  if (id && !camera({ id })) return
  solo.value = -1
  selected.value = i
  cells.value[i] = id ? { id, overlay: '' } : null
  if (!id) unfocus()
}
function setOverlay(v) {
  solo.value = -1
  current.value.overlay = v === 'raw' ? '' : v
}
function addPage() {
  config.value.pages.push(blank(config.value.layout))
  jump(config.value.pages.length - 1)
}
function removePage() {
  config.value.pages.splice(page.value, 1)
  if (config.value.pages.length === 1) rotate.value = false
  jump(Math.min(page.value, config.value.pages.length - 1))
}
function resize(n) {
  const next = []
  for (const group of config.value.pages) {
    for (let i = 0; i < group.length; i += n) {
      const part = group.slice(i, i + n)
      if (!i || part.some(Boolean)) next.push([...part, ...blank(n - part.length)])
    }
  }
  if (next.length > 16) return ElMessage.warning('调整后超过 16 页，请先减少机位')
  config.value = { ...config.value, layout: n, pages: next }
  jump(0)
}
watch(
  [rotate, paused, page, () => config.value.interval, () => config.value.pages.length],
  (_, __, clean) => {
    if (!rotate.value || paused.value || !config.value.interval || config.value.pages.length < 2) return
    const timer = setTimeout(
      () => jump((page.value + 1) % config.value.pages.length),
      config.value.interval * 1000,
    )
    clean(() => clearTimeout(timer))
  },
)
function loadPlan(id) {
  const p = plans.value.find((v) => v.id === id)
  rotate.value = false
  planId.value = p?.id || 0
  revision.value = p?.revision
  config.value = p ? JSON.parse(JSON.stringify(p.config)) : fresh()
  jump(0)
  try {
    localStorage.setItem(storage(), String(planId.value))
  } catch {}
}
function editPlan(copy) {
  if (document.fullscreenElement) document.exitFullscreen()
  draft.value = copy
    ? { name: plan.value ? plan.value.name + ' 副本' : '', project: 0 }
    : { name: plan.value.name, id: planId.value, revision: revision.value, project: plan.value.project || 0 }
  saving.value = true
}
async function save() {
  if (pending.value) return
  pending.value = true
  try {
    const { data } = await cameraApi.savePlan({
      ...draft.value,
      project: draft.value.project || null,
      config: config.value,
    })
    saving.value = false
    await refresh()
    loadPlan(data.id)
    ElMessage.success('方案已保存')
  } finally {
    pending.value = false
  }
}
async function remove() {
  if (document.fullscreenElement) await document.exitFullscreen()
  const id = planId.value,
    version = revision.value
  if (!(await ElMessageBox.confirm('删除此方案？机位与运行任务会保留。', '删除方案').catch(() => false)))
    return
  await cameraApi.removePlan(id, version)
  loadPlan(0)
  await refresh()
}
async function group(c) {
  if (document.fullscreenElement) await document.exitFullscreen()
  if (await moveGroup([c.id], c.group)) await refresh()
}
async function retry(i) {
  const cell = cells.value[i]
  if (!cell?.id) return
  if (!cell.overlay) solo.value = i
  await refresh()
}
async function openDiagnostics(ids) {
  if (document.fullscreenElement) await document.exitFullscreen()
  diagnosing.value = true
  diagnostics.value.open(ids)
}
function restoreLegacy() {
  const old = legacy.value
  if (!old || !Array.isArray(old.binds)) return
  loadPlan(0)
  const n = [1, 4, 6, 9, 16].includes(old.layout) ? old.layout : 4
  const page = blank(n).map((_, i) => {
    const id = Number(old.binds[i])
    if (!id) return null
    const key = old.aiMode === 'pipeline' ? 'eva:' + old.pipelineRunKey : 'mtmc:' + old.mtmcSessionId
    return {
      id,
      overlay: old.aiOverlay
        ? tasks.value.find((t) => t.cameraId === id && t.key === key)?.key || 'unavailable'
        : '',
    }
  })
  config.value = { layout: n, pages: [page], interval: 30, reconnect: old.autoReconnect !== false }
  editPlan(true)
  draft.value.name = '我的旧布局'
}
function openLink() {
  const q = route.query
  if (!(q.ai || q.cameraId || q.mtmc || q.alertId || q.runKey)) return
  const prefix = q.mtmc
    ? 'mtmc:' + q.mtmc
    : q.runKey
      ? 'eva:' + q.runKey
      : q.ai === 'pipeline'
        ? 'eva:'
        : q.ai
          ? 'mtmc:'
          : ''
  const matches = tasks.value.filter(
    (t) => prefix && (q.runKey || q.mtmc ? t.key === prefix : t.key.startsWith(prefix)),
  )
  const ids = q.cameraId ? [Number(q.cameraId)] : [...new Set(matches.map((t) => t.cameraId))]
  if (!ids.length) {
    notice.value = '没有可见的运行任务'
    return
  }
  planId.value = 0
  rotate.value = false
  jump(0)
  focus.value = true
  const n = [1, 4, 6, 9, 16].find((x) => x >= ids.length) || 16
  config.value = {
    ...fresh(),
    layout: n,
    pages: [
      blank(n).map((_, i) =>
        ids[i]
          ? {
              id: ids[i],
              overlay: prefix ? matches.find((t) => t.cameraId === ids[i])?.key || 'unavailable' : '',
            }
          : null,
      ),
    ],
  }
}
async function refresh(initial = false) {
  const requestId = ++epoch
  try {
    const { data } = await cameraApi.wall()
    if (requestId !== epoch) return
    cameras.value = data.cameras
    tasks.value = data.tasks
    projects.value = data.projects
    plans.value = data.plans
    if (initial) {
      let id = 0
      try {
        id = Number(localStorage.getItem(storage()))
        legacy.value = JSON.parse(localStorage.getItem('camera-wall'))
      } catch {}
      loadPlan(id)
      openLink()
    } else if (planId.value && (!plan.value || plan.value.revision !== revision.value)) {
      loadPlan(0)
      notice.value = '方案已变更或访问权限已收回，请重新选择。'
    }
  } catch (e) {
    if (requestId !== epoch) return
    notice.value = '状态获取失败，请检查网络和访问权限。'
    if ([401, 403].includes(e.response?.status)) {
      cameras.value = []
      tasks.value = []
      plans.value = []
      projects.value = []
      loadPlan(0)
    }
  }
}
function fullscreen() {
  if (document.fullscreenElement) document.exitFullscreen()
  else wall.value.requestFullscreen()
}
function changed() {
  full.value = !!document.fullscreenElement
  hidden.value = document.hidden
}
watch(() => route.fullPath, openLink)
watch(
  () => user.contextRevision,
  () => {
    loadPlan(0)
    cameras.value = []
    tasks.value = []
    plans.value = []
    refresh(true)
  },
)
onMounted(async () => {
  const schedule = async () => {
    if (!document.hidden) await refresh()
    if (wall.value) polling = setTimeout(schedule, 5000)
  }
  document.addEventListener('visibilitychange', changed)
  document.addEventListener('fullscreenchange', changed)
  clock = setInterval(() => (now.value = Date.now()), 1000)
  await refresh(true)
  if (wall.value) polling = setTimeout(schedule, 5000)
})
onBeforeUnmount(() => {
  epoch++
  clearTimeout(polling)
  clearInterval(clock)
  document.removeEventListener('visibilitychange', changed)
  document.removeEventListener('fullscreenchange', changed)
})
</script>

<style scoped>
.wall {
  height: calc(100dvh - 110px);
  min-height: 600px;
  display: flex;
  flex-direction: column;
  gap: 12px;
  background: #fff;
  border: 1px solid #dce6f2;
  padding: 18px;
  border-radius: 14px;
  color: #203751;
  box-sizing: border-box;
}
.wall:fullscreen {
  height: 100dvh;
  border-radius: 0;
}
.tools {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  font-size: 13px;
}
.tools h2 {
  font-size: 19px;
  margin: 0 10px 0 0;
}
.tools :deep(.el-button + .el-button) {
  margin-left: 0;
}
.spacer {
  flex: 1;
}
.sub,
.bottom {
  color: #526881;
}
.sub {
  padding: 8px 0;
  border-block: 1px solid #e7edf5;
}
.workspace,
.view,
.tiles {
  min-width: 0;
  min-height: 0;
  flex: 1;
}
.workspace,
.view {
  display: flex;
  gap: 14px;
}
.view {
  flex-direction: column;
}
.tiles {
  display: grid;
  gap: 9px;
}
aside {
  flex: 0 0 210px;
  overflow: auto;
  border-right: 1px solid #e4ecf5;
  padding-right: 12px;
}
aside :deep(.el-tree) {
  margin: 12px 0;
  color: #294769;
}
aside :deep(.el-tree-node__content) {
  height: 35px;
  border-radius: 6px;
}
.camera {
  display: flex;
  align-items: center;
  gap: 6px;
  flex: 1;
  min-width: 0;
}
.camera .name {
  flex: 1;
  text-overflow: ellipsis;
  overflow: hidden;
  white-space: nowrap;
}
.camera button {
  background: none;
  border: 0;
  color: #2e65b1;
  cursor: pointer;
  font-size: 12px;
}
.light {
  height: 8px;
  width: 8px;
  border-radius: 50%;
  background: #a0adc0;
  flex-shrink: 0;
}
.light.on {
  background: #10a581;
}
.light.off {
  background: #d85555;
}
aside small {
  line-height: 1.8;
  color: #627894;
  display: block;
  padding: 6px;
}
@media (max-width: 900px) {
  .wall {
    min-height: 860px;
    height: auto;
    padding: 12px;
  }
  .workspace {
    flex-direction: column;
  }
  .tiles {
    min-height: 460px;
  }
  aside {
    flex-basis: 150px;
    border-right: 0;
  }
  .tools {
    gap: 6px;
  }
}
</style>
