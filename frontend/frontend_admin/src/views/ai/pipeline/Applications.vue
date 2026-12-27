<template>
  <main class="app-hub">
    <header class="title-row">
      <div>
        <h1>应用管理</h1>
        <div class="overview">
          <span
            >共 <b>{{ rows.length }}</b> 个应用</span
          >
          <span
            ><i class="dot live"></i>正式实例 <b>{{ formal }}</b></span
          >
          <span
            ><i class="dot trial"></i>试运行 <b>{{ trials }}</b></span
          >
        </div>
      </div>
      <div class="actions">
        <el-button @click="releasePage()">制作与发布</el-button>
        <el-button :icon="DataLine"  @click="router.push('/ai/pipeline/metrics')">运行指标</el-button>
        <el-button v-if="edit" @click="smart.open()">智能创建</el-button>
        <el-button v-if="edit" @click="creator.open()">高级创建</el-button>
        <el-button v-if="edit" type="primary" :icon="Plus" @click="releasePage(true)">用模板制作</el-button>
      </div>
    </header>
    <section class="catalog">
      <div class="filters">
        <div class="phases">
          <button v-for="t in tabs" :key="t.key" :aria-pressed="phase === t.key" @click="phase = t.key">
            {{ t.name }} <span>{{ t.count }}</span>
          </button>
        </div>
        <div class="actions">
          <el-select style="width: 158px" v-model="scope" filterable aria-label="项目筛选">
            <el-option label="全部项目" :value="-1" />
            <el-option label="独立应用" :value="0" />
            <el-option v-for="p in projects" :key="p.id" :value="p.id" :label="p.name" />
          </el-select>
          <el-select
            style="width: 130px"
            v-model="chip"
            clearable
            placeholder="芯片类型"
            aria-label="芯片筛选"
          >
            <el-option v-for="c in chips" :key="c" :value="c" />
          </el-select>
          <el-select
            style="width: 126px"
            v-model="service"
            clearable
            placeholder="推理类型"
            aria-label="推理筛选"
          >
            <el-option value="视频流服务" /><el-option value="图片服务" />
          </el-select>
          <el-input
            v-model="text"
            :prefix-icon="Search"
            clearable
            placeholder="搜索应用、项目或相机"
            style="width: 220px"
          />
          <el-button
            :icon="Refresh"
            aria-label="刷新应用"
            title="刷新应用"
            :loading="busy"
            @click="refresh()"
          />
        </div>
      </div>
      <el-alert
        v-if="failed"
        title="应用列表刷新失败，请重试。以下为上次获取的数据。"
        type="error"
        :closable="false"
      />
      <el-table :data="pageRows" row-key="id" v-loading="busy && !rows.length" class="apps">
        <el-table-column label="应用名称" min-width="255">
          <template #default="{ row }">
            <div class="identity">
              <ApplicationCover v-if="row.hasCover" :id="row.id" />
              <div v-else class="symbol">
                <el-icon><component :is="row.imageOnly ? Picture : VideoCamera" /></el-icon>
              </div>
              <div>
                <button class="app-name" @click="details(row)">{{ row.name }}</button>
                <small
                  >#{{ row.id }}　{{ row.chip || 'NVIDIA GPU' }} ·
                  {{ row.imageOnly ? '图片服务' : '视频流服务' }}</small
                >
              </div>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="所属项目" min-width="130" show-overflow-tooltip>
          <template #default="{ row }">{{ projectName(row) }}</template>
        </el-table-column>
        <el-table-column label="编辑版本" width="95">
          <template #default="{ row }"
            ><el-button link type="primary" @click="details(row, 'versions')">{{
              row.currentVersion ? 'v' + row.currentVersion : '待配置'
            }}</el-button></template
          >
        </el-table-column>
        <el-table-column label="运行状态" min-width="120">
          <template #default="{ row }"
            ><button class="badge" :class="status(row)" @click="details(row)">
              <i class="dot"></i>{{ labels[status(row)] }}
            </button></template
          >
        </el-table-column>
        <el-table-column label="运行版本 / 相机" min-width="154">
          <template #default="{ row }">
            <button v-if="row.instances.length" class="runtime" @click="details(row)">
              <span>{{ versions(row) }}</span>
              <small
                >{{ camera(row.instances[0])
                }}{{ row.instances.length > 1 ? ' 等 ' + row.instances.length + ' 个实例' : '' }}</small
              >
            </button>
            <span v-else class="muted">{{ row.imageOnly ? '单图调试' : '—' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="最近修改" width="146">
          <template #default="{ row }">{{ date(row.updateTime || row.createTime) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="318" fixed="right">
          <template #default="{ row }">
            <div class="ops">
              <el-button link type="primary" @click="details(row)">详情</el-button>
              <el-button link type="primary" @click="open(row)">{{ edit ? '编排' : '查看编排' }}</el-button>
              <el-button v-if="row.projectId&&row.chip==='BM1684X'&&row.currentVersion" link type="primary"
                @click="router.push({name:'publications',query:{project:row.projectId,version:row.versionId}})">发布预检</el-button>
              <template v-if="edit">
                <el-button link type="primary" @click="testTemplate(row)">测试</el-button>
                <el-button
                  v-if="canBatch(row)"
                  link type="primary" @click="batch.open(row)"
                >批量测试</el-button>
                <el-button v-if="row.status === '1' && manage(row)" link type="primary" @click="toggle(row)"
                  >启用</el-button
                >
                <el-button
                  v-else-if="row.projectId && deployable(row)"
                  link
                  type="primary"
                  @click="details(row, 'deploy')"
                  >云端部署</el-button
                >
                <el-button
                  v-else-if="!row.imageOnly && ready(row) && !row.projectId && row.status === '0'"
                  link
                  :type="row.instances.length === 1 ? 'danger' : 'primary'"
                  @click="
                    row.instances.length === 1
                      ? stop(row.instances[0], row)
                      : row.instances.length
                        ? details(row)
                        : start(row)
                  "
                  >{{
                    row.instances.length === 1 ? '停止' : row.instances.length ? '运行管理' : '启动'
                  }}</el-button
                >
                <el-dropdown trigger="click" @command="(cmd) => action(cmd, row)">
                  <button class="more" :aria-label="'更多操作 ' + row.name">
                    <el-icon><MoreFilled /></el-icon>
                  </button>
                  <template #dropdown
                    ><el-dropdown-menu>
                      <el-dropdown-item command="rename">重命名</el-dropdown-item>
                      <el-dropdown-item v-if="row.currentVersion" command="copy">复制应用</el-dropdown-item>
                      <el-dropdown-item
                        v-if="manage(row)"
                        command="toggle"
                        divided
                        :disabled="!!row.instances.length"
                        >{{ row.status === '1' ? '启用应用' : '停用应用' }}</el-dropdown-item
                      >
                      <el-dropdown-item
                        v-if="!row.projectId || (!row.currentVersion && manage(row))"
                        command="remove"
                        :disabled="!!row.instances.length"
                        ><span class="danger">删除应用</span></el-dropdown-item
                      >
                    </el-dropdown-menu></template
                  >
                </el-dropdown>
              </template>
            </div>
          </template>
        </el-table-column>
        <template #empty>
          <section class="empty" v-if="!busy && !failed">
            <template v-if="rows.length || text || phase || chip || service || scope !== -1">
              <h3>没有符合条件的应用</h3>
              <el-button @click="reset">清空筛选</el-button>
            </template>
            <template v-else>
              <h3>暂无应用</h3>
              <p>
                {{ edit ? '可以从模板创建新的应用，稍后继续配置。' : '当前权限下暂无可查看的应用。' }}
              </p>
              <el-button v-if="edit" @click="creator.open()">高级创建</el-button>
        <el-button v-if="edit" type="primary" :icon="Plus" @click="releasePage(true)">用模板制作</el-button>
            </template>
          </section>
        </template>
      </el-table>
      <footer>
        <span>每 10 秒刷新运行状态</span>
        <el-pagination
          v-if="filtered.length"
          v-model:current-page="page"
          :page-size="12"
          :total="filtered.length"
          layout="total, prev, pager, next"
        />
      </footer>
    </section>

    <TemplateTest ref="tester" />
    <BatchTest ref="batch" />
    <SmartApplication ref="smart" :project-id="scope" :projects="projects" />
    <CreateApplication ref="creator" :project-id="scope" :projects="projects" />

    <el-drawer
      v-model="drawer"
      size="min(940px, 96vw)"
      destroy-on-close
      class="app-detail"
      @closed="selectedId = null"
    >
      <template #header
        ><div v-if="selected">
          <h2>{{ selected.name }}</h2>
          <small
            >{{ projectName(selected) }}　·　{{
              selected.currentVersion ? '编辑版本 v' + selected.currentVersion : '待配置'
            }}
            · {{ selected.chip || 'NVIDIA GPU'
            }}{{ selected.templateName ? ' · 初始模板 ' + selected.templateName : '' }}</small
          >
        </div></template
      >
      <template v-if="selected">
        <el-tabs v-model="tab">
          <el-tab-pane label="运行实例" name="instances">
            <div class="drawer-actions">
              <span>{{ selected.nodeCount }} 个节点 · {{ selected.modelCount }} 个推理组件</span>
              <el-button v-if="deployable(selected)" type="primary" @click="deployment(selected.versionId)"
                >部署应用</el-button
              >
              <el-button
                v-else-if="
                  edit &&
                  !selected.projectId &&
                  ready(selected) &&
                  !selected.imageOnly &&
                  selected.status === '0' &&
                  !selected.instances.length
                "
                type="primary"
                @click="start(selected)"
                >启动应用</el-button
              >
            </div>
            <el-empty v-if="!selected.instances.length" :description="idleText(selected)" :image-size="86">
              <el-button v-if="edit" @click="open(selected)">打开编排</el-button>
            </el-empty>
            <section class="instance" v-for="inst in selected.instances" :key="inst.runKey">
              <div>
                <strong>{{ camera(inst) }}</strong
                >　v{{ inst.version }}　{{ inst.trial ? '试运行' : '正式输出' }}
                <small
                  >{{ health(inst) }}　·　{{ inst.frames }} 帧　·　{{ inst.fps ?? '—' }} FPS　·　{{
                    inst.alerts
                  }}
                  次告警</small
                >
              </div>
              <div>
                <el-button :disabled="!inst.running" @click="preview = inst.runKey">预览</el-button>
                <el-button
                  v-if="edit && (!inst.bindingId || canControl(selected))"
                  type="danger"
                  plain
                  @click="stop(inst)"
                  >{{ inst.trial ? '结束试运行' : '停止实例' }}</el-button
                >
              </div>
            </section>
          </el-tab-pane>
          <el-tab-pane label="版本历史" name="versions">
            <el-empty v-if="!selected.currentVersion" description="应用待配置，保存编排后生成 v1" />
            <section class="instance" v-for="v in history" :key="v.id">
              <div>
                <strong>v{{ v.version }}</strong
                >　{{ v.version === selected.currentVersion ? '最新保存' : '' }}
                <small>{{ date(v.createTime) }}　·　{{ v.dag.nodes.length }} 个节点　·　{{ v.remark }}</small>
              </div>
              <div>
                <el-button @click="open(selected, v.id)">打开编排</el-button>
                <el-button v-if="edit && v.version !== selected.currentVersion" @click="restore(v)"
                  >恢复为新版</el-button
                >
                <el-button v-if="deployable(selected)" type="primary" plain @click="deployment(v.id)"
                  >部署此版</el-button
                >
              </div>
            </section>
          </el-tab-pane>
          <el-tab-pane label="运行记录" name="runs">
            <el-table :data="records" empty-text="暂无运行记录">
              <el-table-column label="版本" width="80"
                ><template #default="{ row }"
                  >v{{ history.find((v) => v.id === row.versionId)?.version ?? '—' }}</template
                ></el-table-column
              >
              <el-table-column prop="cameraId" label="相机 ID" width="88" />
              <el-table-column label="启动时间" min-width="150"
                ><template #default="{ row }">{{ date(row.startedAt) }}</template></el-table-column
              >
              <el-table-column label="结束时间" min-width="150"
                ><template #default="{ row }">{{ date(row.stoppedAt) }}</template></el-table-column
              >
              <el-table-column label="状态" min-width="110"
                ><template #default="{ row }">{{ runState(row) }}</template></el-table-column
              >
            </el-table>
            <small>最近 50 条记录</small>
          </el-tab-pane>
          <el-tab-pane v-if="deployable(selected)" label="部署与回滚" name="deploy">
            <Deployments
              v-if="tab === 'deploy'"
              :key="selected.id + '-' + deployVersion"
              :pid="selected.projectId"
              :pipeline-id="selected.id"
              :initial-version="deployVersion"
              @changed="syncDetail"
            />
          </el-tab-pane>
        </el-tabs>
      </template>
    </el-drawer>
    <el-dialog
      title="实例预览"
      width="min(850px,95vw)"
      :model-value="!!preview"
      @close="preview = ''"
      destroy-on-close
    >
      <img class="stream" v-if="preview" :src="pipelineApi.overlayUrl(preview)" alt="应用运行画面" />
    </el-dialog>
  </main>
</template>
<script setup>
import { computed, onMounted, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { DataLine, Plus, Refresh, Search, VideoCamera, Picture, MoreFilled } from '@element-plus/icons-vue'
import { pipelineApi } from '../../../api/pipeline'
import request from '../../../api/request'
import { useUserStore } from '../../../store/user'
import BatchTest from './BatchTest.vue'
import TemplateTest from './TemplateTest.vue'
import SmartApplication from './SmartApplication.vue'
import CreateApplication from './CreateApplication.vue'
import ApplicationCover from './ApplicationCover.vue'
import Deployments from '../projects/Deployments.vue'

const router = useRouter(),
  route = useRoute(),
  user = useUserStore()
const edit = computed(() => user.hasPerm('ai:pipeline:edit'))
const rows = ref([]),
  projects = ref([]),
  busy = ref(false),
  failed = ref(false)
const text = ref(''),
  phase = ref(''),
  scope = ref(Number(route.query.project) || -1),
  page = ref(1)
const smart = ref()
const creator = ref(),
  chip = ref(''),
  service = ref('')
function releasePage(create = false) {
  router.push({name:'publications',query:{project:scope.value>0?scope.value:undefined,create:create?'1':undefined}})
}
const chips = computed(() => [...new Set(rows.value.map((r) => r.chip || 'NVIDIA GPU'))])
const ready = (r) => r.currentVersion > 0 && (!r.chip || r.chip === 'NVIDIA GPU')
const canBatch = (row) =>
  edit.value && row.projectId && ready(row) && user.hasPerm('ai:training:query') && user.hasPerm('ai:pipeline:query')
const drawer = ref(false),
  selectedId = ref(),
  tab = ref('instances'),
  history = ref([]),
  records = ref([]),
  preview = ref(''),
  deployVersion = ref()
const selected = computed(() => rows.value.find((r) => r.id === selectedId.value))
const project = (r) => projects.value.find((p) => p.id === r.projectId)
const projectName = (r) => project(r)?.name || '独立应用'
const manage = (r) => !r.projectId || project(r)?.manage
const canControl = (r) => manage(r) && user.hasPerm('camera:query')
const deployable = (r) =>
  edit.value &&
  r.projectId &&
  canControl(r) &&
  user.hasPerm('camera:list') &&
  ready(r) &&
  !r.imageOnly &&
  r.status === '0'
const camera = (i) => i.cameraName || '相机 #' + i.cameraId
const versions = (r) => [...new Set(r.instances.map((i) => 'v' + i.version))].join(' / ')
const date = (s) => (s ? new Date(s + 'Z').toLocaleString('sv-SE').slice(0, 16) : '—')
const all = computed(() => rows.value.flatMap((r) => r.instances).filter((i) => i.running))
const formal = computed(() => all.value.filter((i) => !i.trial).length)
const trials = computed(() => all.value.length - formal.value)
const labels = { '': '全部', live: '运行中', trial: '试运行', idle: '未运行', error: '异常', off: '已停用' }
function status(r) {
  if (r.instances.some((i) => !i.running || i.stalled)) return 'error'
  if (r.instances.some((i) => !i.trial)) return 'live'
  if (r.instances.length) return 'trial'
  return r.status === '1' ? 'off' : 'idle'
}
function idleText(r) {
  if (r.status === '1') return '应用已停用'
  if (!r.currentVersion) return '应用待配置，请打开编排并保存第一个版本'
  if (r.chip === 'BM1684X') return '前往发布预检，再下发到盒子。运行情况请在盒子详情查看。'
  if (!ready(r)) return r.chip + ' 设备尚未接入，仅可配置'
  if (r.imageOnly) return '图像输入应用，请在编排中上传图片调试'
  return r.projectId ? '尚无运行实例，请选择版本部署' : '暂无运行实例'
}
const health = (i) =>
  !i.running ? '实例已离线' : i.stalled ? '视频源或推理异常' : i.frames ? '运行中' : '等待首帧'
function runState(r) {
  if (r.live?.running) return r.live.error ? '异常' : r.live.trial ? '试运行' : '运行中'
  if (r.state === 'error' || r.errorMessage) return '失败'
  return r.state === 'running' ? '已离线' : '已停止'
}
const matches = computed(() =>
  rows.value.filter((r) => {
    if (scope.value !== -1 && (r.projectId || 0) !== scope.value) return false
    if (chip.value && (r.chip || 'NVIDIA GPU') !== chip.value) return false
    if (service.value && (r.imageOnly ? '图片服务' : '视频流服务') !== service.value) return false
    return [r.name, '#' + r.id, projectName(r), ...r.instances.map(camera)]
      .join(' ')
      .toLowerCase()
      .includes(text.value.trim().toLowerCase())
  }),
)
const inPhase = (r, k) =>
  !k || status(r) === k || (k === 'trial' && r.instances.some((i) => i.running && i.trial))
const tabs = computed(() =>
  Object.entries(labels).map(([key, name]) => ({
    key,
    name,
    count: matches.value.filter((r) => inPhase(r, key)).length,
  })),
)
const filtered = computed(() => matches.value.filter((r) => inPhase(r, phase.value)))
const pageRows = computed(() => filtered.value.slice(12 * (page.value - 1), 12 * page.value))
watch([text, phase, scope, chip, service], () => {
  page.value = 1
})
watch(
  () => filtered.value.length,
  (n) => {
    page.value = Math.min(page.value, Math.max(1, Math.ceil(n / 12)))
  },
)
function reset() {
  scope.value = -1
  chip.value = service.value = text.value = phase.value = ''
}
let serial = 0,
  timer,
  pending = false
async function refresh(quiet = false) {
  const id = ++serial
  pending = true
  if (!quiet) busy.value = true
  try {
    const { data } = await pipelineApi.applications()
    if (id !== serial) return
    rows.value = data.rows
    projects.value = data.projects
    if (selectedId.value && !selected.value) drawer.value = false
    if (preview.value && !all.value.some((x) => x.runKey === preview.value)) preview.value = ''
    failed.value = false
  } catch {
    if (id === serial) failed.value = true
  } finally {
    if (id === serial) busy.value = pending = false
  }
}
async function loadDetail(id) {
  const [versions, runs] = await Promise.all([
    pipelineApi.versions(id),
    pipelineApi.listRuns({ pipelineId: id }),
  ])
  if (selectedId.value === id) {
    history.value = versions.data
    records.value = runs.data.rows
  }
}
async function syncDetail() {
  await refresh(true)
  if (selected.value) await loadDetail(selected.value.id)
}
function details(r, key = 'instances') {
  selectedId.value = r.id
  tab.value = key
  deployVersion.value = r.versionId
  drawer.value = true
  history.value = []
  records.value = []
  return loadDetail(r.id)
}
function deployment(id) {
  deployVersion.value = id
  tab.value = 'deploy'
}
onMounted(async () => {
  let ticks = 0
  timer = setInterval(() => {
    ticks++
    if (pending || failed.value || document.hidden) return
    if (ticks % 5 === 0 || (drawer.value && tab.value === 'instances')) refresh(true)
  }, 2000)
  await refresh()
  const r = rows.value.find((r) => r.id === +route.query.app)
  if (r && route.query.batch && canBatch(r)) return batch.value?.open(r, route.query.batch)
  if (r) await details(r, route.query.deploy && deployable(r) ? 'deploy' : 'instances')
})
onBeforeUnmount(() => clearInterval(timer))
watch(tab, (v) => {
  if (v === 'runs' && selected.value) loadDetail(selected.value.id)
  if (v === 'instances' && selected.value) refresh(true)
})

const batch = ref()
const tester = ref()
async function testTemplate(row) {
  const { data } = await pipelineApi.get(row.id)
  tester.value?.open(data.dag, data.name, data.currentVersion ? 'v' + data.currentVersion : '待配置')
}
function open(r, version) {
  router.push({
    path: '/ai/pipeline',
    query: { from: 'apps', app: r.id, project: r.projectId || undefined, version },
  })
}
const confirm = (msg) =>
  ElMessageBox.confirm(msg, '确认操作', {
    type: 'warning',
    confirmButtonText: '确认',
    cancelButtonText: '取消',
  })
    .then(() => true)
    .catch(() => false)
async function rename(r, copy) {
  const value = await ElMessageBox.prompt('应用名称', copy ? '复制应用' : '重命名', {
    inputValue: copy ? r.name.slice(0, 124) + ' 副本' : r.name,
    inputValidator: (v) => (!!v?.trim() && v.trim().length <= 128) || '请输入 1 到 128 个字',
  }).catch(() => null)
  if (!value) return
  const name = value.value.trim()
  if (copy) {
    const { dag } = (await pipelineApi.get(r.id)).data
    await pipelineApi.create({ name, copyFrom: r.id, dag: { ...dag, id: 'draft', name } })
    ElMessage.success('已复制最新编排，不复制运行实例')
    reset()
    page.value = 1
  } else await pipelineApi.update(r.id, { name })
  await refresh()
}
async function restore(v) {
  const r = selected.value
  if (!(await confirm('将 v' + v.version + ' 的编排保存为新版本？正在运行的实例保持不变。'))) return
  await pipelineApi.update(r.id, { dag: { ...v.dag, name: r.name }, remark: '恢复自 v' + v.version })
  await syncDetail()
  deployVersion.value = selected.value?.versionId
  ElMessage.success('已恢复为新的编辑版本')
}
async function toggle(r) {
  const off = r.status === '1'
  if (!(await confirm((off ? '启用' : '停用') + '应用「' + r.name + '」？'))) return
  await pipelineApi.update(r.id, { status: off ? '0' : '1' })
  await refresh()
}
async function action(cmd, r) {
  if (cmd === 'toggle') return toggle(r)
  if (cmd === 'remove') {
    if (!(await confirm('删除「' + r.name + '」及其全部版本和运行记录？删除后无法恢复。'))) return
    await pipelineApi.remove(r.id)
    return refresh()
  }
  return rename(r, cmd === 'copy')
}
async function start(r) {
  if (!(await confirm('启动「' + r.name + '」的最新编辑版本？将连接已配置的视频源并执行输出节点。'))) return
  await pipelineApi.start(r.id)
  await refresh()
  const updated = rows.value.find((x) => x.id === r.id)
  if (updated) await details(updated)
}
async function stop(i, app = selected.value) {
  const id = app.projectId
  if (
    !(await confirm(
      '确认' + (i.trial ? '结束试运行' : '停止实例') + '？仅影响「' + camera(i) + '」上的当前实例。',
    ))
  )
    return
  if (i.bindingId)
    await request.post('/ai/projects/' + id + '/deploy', {
      action: i.trial ? 'abort' : 'stop',
      binding: i.bindingId,
      runKey: i.runKey,
    })
  else await pipelineApi.stopRun(i.runKey)
  await syncDetail()
}
</script>
<style scoped>
.app-hub {
  --ink: #172e48;
  --dim: #60768e;
  --line: #dde6ef;
  --blue: #145ed8;
  color: var(--ink);
  max-width: 1750px;
  margin: auto;
  padding: 8px 4px;
}
.title-row,
.filters,
.overview,
.actions,
.phases,
.ops,
.identity,
.instance,
.drawer-actions,
footer {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.title-row,
.filters,
.drawer-actions,
.instance,
footer {
  justify-content: space-between;
}
.title-row {
  margin: 4px 0 24px;
}
h1,
h2,
h3 {
  margin: 0;
  color: var(--ink);
  font-weight: 650;
}
h1 {
  font-size: 26px;
}
h2,
h3 {
  font-size: 18px;
}
.overview {
  margin-top: 10px;
  color: var(--dim);
  font-size: 13px;
  gap: 22px;
}
.overview b {
  color: var(--ink);
  font-size: 15px;
}
.dot {
  display: inline-block;
  width: 7px;
  height: 7px;
  border-radius: 100%;
  background: currentColor;
  vertical-align: middle;
  margin-right: 7px;
}
.live {
  color: #007e6d;
}
.trial {
  color: #145ed8;
}
.error,
.danger {
  color: #c33934;
}
.off {
  color: #788698;
}
.idle {
  color: #526981;
}
.catalog {
  border-radius: 12px;
  background: white;
  border: 1px solid var(--line);
  overflow: hidden;
  box-shadow: 0 3px 8px #1d456605;
}
.filters {
  padding: 14px 20px;
}
.actions {
  flex-wrap: wrap;
}
.actions,
.ops,
.identity {
  gap: 10px;
}
.actions :deep(.el-button),
.ops :deep(.el-button) {
  margin: 0;
}
.phases {
  gap: 5px;
}
:where(button:not(.el-button)) {
  border: 0;
  font: inherit;
  color: inherit;
  background: none;
  cursor: pointer;
  padding: 0;
}
.phases button {
  padding: 8px 10px;
  border-radius: 6px;
  font-size: 14px;
  color: var(--dim);
}
.phases button span {
  margin-left: 4px;
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}
.phases button[aria-pressed='true'],
.phases button:hover {
  background: #edf4ff;
  color: var(--blue);
}
.phases button[aria-pressed='true'] {
  font-weight: 600;
}
.apps {
  --el-table-header-bg-color: #f6f9fc;
  --el-table-header-text-color: #506781;
  --el-table-text-color: var(--ink);
  --el-table-border-color: #e7edf4;
  font-size: 13px;
}
.apps :deep(td.el-table__cell) {
  padding: 14px 0;
}
.apps :deep(.el-table__cell:first-child .cell) {
  padding-left: 20px;
}
.identity,
.ops {
  flex-wrap: nowrap;
}
.identity div:last-child {
  min-width: 0;
}
.symbol {
  display: grid;
  place-items: center;
  flex: none;
  width: 36px;
  height: 36px;
  border-radius: 10px;
  color: var(--blue);
  background: #ecf4ff;
  font-size: 18px;
}
.app-name {
  font-size: 14px;
  font-weight: 600;
  overflow-wrap: anywhere;
  text-align: left;
}
.app-name:hover,
.runtime:hover,
.more:hover {
  color: var(--blue);
}
.runtime {
  text-align: left;
}
.badge {
  font-weight: 500;
}
small,
.muted,
footer {
  font-size: 12px;
  color: var(--dim);
  line-height: 1.7;
}
small {
  display: block;
  margin-top: 3px;
}
.more {
  display: grid;
  place-items: center;
  width: 26px;
  height: 28px;
}
.empty {
  padding: 62px 16px;
  line-height: 1.6;
  white-space: normal;
}
.empty p {
  margin: 6px 0 28px;
  color: var(--dim);
}
footer {
  padding: 14px 20px;
}
.instance {
  padding: 18px 0;
  border-bottom: 1px solid var(--line);
}
.drawer-actions {
  font-size: 14px;
  color: var(--dim);
  margin: 8px 0;
}
.stream {
  display: block;
  max-height: 65vh;
  width: 100%;
  object-fit: contain;
  background: #f0f5fc;
}
@media (max-width: 800px) {
  .filters {
    padding: 10px;
  }
  .empty {
    padding: 26px 10px;
  }
  .app-hub {
    padding: 0;
  }
  .title-row {
    margin-bottom: 16px;
  }
}
</style>
