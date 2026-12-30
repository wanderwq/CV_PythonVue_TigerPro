<template>
  <div class="projects" v-loading="busy">
    <header>
      <div>
        <h2>{{ state.project?.name || '项目中心' }}</h2>
        <p>从数据发布到应用运行，按版本追溯每一次变更。</p>
      </div>
      <div class="tools">
        <el-select v-model="pid" filterable style="width: 220px;max-width:100%" placeholder="选择项目" @change="switchProject">
          <el-option
            v-for="p in projects"
            :key="p.id"
            :label="p.name + ' · #' + p.id"
            :value="p.id"
          /> </el-select
        ><el-button v-if="!store.customer&&store.hasPerm('ai:training:add')" @click="create">新建项目</el-button
        ><el-button v-if="state.project?.org" @click="router.push({name:'aiBuilds',query:{project:pid}})">模型训练与构建</el-button>
        <el-button :disabled="!pid" @click="load">刷新</el-button>
      </div>
    </header>
    <el-empty v-if="!pid" :description="projects.length ? '请选择要使用的项目，数据和应用将保存在该项目中。' : '暂无可访问的项目。请联系项目负责人添加成员，或由有权限的同事创建项目。'" />
    <section v-else-if="state.project">
      <div class="steps" role="group" aria-label="项目步骤">
        <button v-for="(step,i) in steps" :key="step.name" :class="{chosen:step.tabs.includes(tab)}"
          :aria-current="step.tabs.includes(tab) ? 'step' : undefined" @click="tab = step.tabs[0]">
          <span>{{ i + 1 }}</span><b>{{ step.name }}</b><small>{{ step.summary }}</small>
        </button>
      </div>
      <nav aria-label="项目功能">
        <button v-for="i in visibleTabs" :key="i" :class="{active:i===tab,secondary:i===4}"
          :aria-pressed="i===tab" @click="tab=i">{{ tabs[i] }}</button>
      </nav>
      <div class="tools" v-if="tab === 3 && canDeploy">
        <h3>云端算力部署</h3>
          <el-button v-if="store.hasPerm('ai:edge:list') && state.project.org" @click="router.push({name:'edgeDeploy',query:{project:pid}})">下发到盒子</el-button>
        <el-button type="primary" @click="router.push({path:'/ai/applications',query:{project:pid}})">应用管理与编排</el-button>
      </div>
      <p v-if="tab === 4">这里管理项目之间的数据与模型版本共享。<el-button v-if="store.hasPerm('ai:resource:list')" link type="primary" @click="router.push({name:'resources',query:{project:pid}})">进入资源中心</el-button><el-button v-if="store.hasPerm('ai:edge:list') && state.project.org" link type="primary" @click="router.push({ name:'edgeLicenses', query:{project:pid} })">查看套餐与用量</el-button></p>
      <template v-if="tab === 0">
        <div class="tools">
          <h3>数据集版本</h3>
          <el-button @click="training('dataset')">上传与构建</el-button>
          <el-button @click="training('annotate', data.datasetId)">检查标注</el-button>
          <el-button v-if="canEdit" type="primary" @click="panel = 'data'">发布数据快照</el-button>
        </div>
        <p>保留训练、验证和独立测试划分。普通派生草稿复制训练与验证图片。逐文件修复草稿还保留独立测试分组，修正测试标注请另建系列。</p>
      </template>
      <template v-if="tab === 1">
        <div class="tools">
          <h3>新建训练任务</h3>
          <el-button @click="training('job')">全部训练任务</el-button>
        </div>
        <div class="form">
          <label>任务名称<el-input v-model="job.jobName" placeholder="默认沿用数据集名称" /></label>
          <label
            >冻结的数据版本<el-select v-model="job.snapshotId" filterable
              ><el-option
                v-for="a in datasets.filter(usable)"
                :key="a.id"
                :value="a.id"
                :label="label(a)" /></el-select
          ></label>
          <label
            >微调起点<el-select
              v-model="job.parentModelId"
              clearable
              placeholder="选择已有版本或用预训练基座"
            >
              <el-option
                v-for="a in models.filter(
                  (a) => a.rights.includes(a.rights.includes('view')?'train':'copy') && a.info.filename.endsWith('.pt'),
                )"
                :key="a.id"
                :label="label(a)"
                :value="a.id"
              /> </el-select
          ></label>
          <label v-if="!job.parentModelId"
            >预训练基座<el-select v-model="job.baseModel"
              ><el-option
                v-for="name in ['yolo11s.pt', 'yolo11n.pt', 'yolov8s.pt', 'yolov8n.pt']"
                :key="name"
                :value="name" /></el-select
          ></label>
          <label v-for="[key, title, min, max] in fields" :key="key"
            >{{ title }}<el-input-number :min="min" :max="max" v-model="job[key]"
          /></label>
          <label>设备<el-input v-model="job.device" placeholder="0 或 cpu" /></label>
        </div>
        <div class="tools">
          <el-button v-if="store.hasPerm('ai:training:add')" :disabled="!job.snapshotId" type="primary" @click="submit('jobs', job)"
            >创建待启动任务</el-button
          ><span>创建后请手动启动，断点续训沿用原快照。</span>
        </div>
        <el-table :data="state.jobs" empty-text="暂无项目训练">
          <el-table-column label="任务" prop="jobName" /><el-table-column label="数据 / 起点"
            ><template #default="{ row }"
              >#{{ row.snapshotId }} · {{ row.baseModel }}</template
            ></el-table-column
          >
          <el-table-column label="状态"
            ><template #default="{ row }"
              >{{ row.status }} · {{ row.currentEpoch }} / {{ row.totalEpochs }}</template
            ></el-table-column
          >
          <el-table-column label="操作"
            ><template #default="{ row }">
              <el-button link type="primary" @click="training('job', row.id)">查看 / 启动</el-button>
              <el-button
                link
                v-if="canEdit && row.status === 'done'"
                @click="() => {
                  model.jobId = row.id
                  model.modelId = null
                  panel = 'model'
                }"
                >登记模型</el-button
              >
            </template></el-table-column
          >
        </el-table>
      </template>
      <template v-if="tab === 2">
        <div class="tools">
          <h3>模型版本与评估</h3>
          <el-button v-if="canEdit" @click="panel = 'model'">登记模型版本</el-button
          ><el-button type="primary" @click="panel = 'compare'">同图对比与审核</el-button>
        </div>
        <p>训练指标仅供参考，评估集、预处理与阈值相同才可直接比较。历史任务未绑定快照时标记为未核实。</p>
      </template>
      <template v-if="tab === 0 || tab === 2">
        <el-table :data="tab === 0 ? datasets : models" empty-text="还没有版本，请先发布数据或登记模型。">
          <el-table-column label="资产 / 版本" min-width="185"
            ><template #default="{ row }"
              ><b>{{ label(row) }}</b>
              <p>
                {{ row.project === pid ? '本项目' : row.project ? '授权自项目 #' + row.project : '平台定向下发' }} ·
                {{ row.digest.slice(0, 10) }}
              </p></template
            ></el-table-column
          >
          <el-table-column label="来源" min-width="160"
            ><template #default="{ row }">
              <div>
                {{ row.info.job ? '训练 #' + row.info.job : row.info.modelKey || (row.source?'数据集 #' + row.source:row.info.splitBasis||'指定版本') }}
              </div>
              <span v-if="row.parent">父版本 #{{ row.parent }}</span>
              <span v-if="row.info.snapshotId">数据 #{{ row.info.snapshotId }}</span>
              <el-tag v-if="row.info.legacy" type="warning">历史来源未核实</el-tag>
            </template></el-table-column
          >
          <el-table-column :label="tab === 0 ? '训练 / 验证 / 测试' : '评估与指标'" min-width="180"
            ><template #default="{ row }">
              <template v-if="row.info.counts"
                >{{ row.info.counts.train }} / {{ row.info.counts.val }} / {{ row.info.counts.test }}
                <p>
                  文件 +{{ row.info.added }}　−{{ row.info.removed }}　改 {{ row.info.modified }}
                </p></template
              >
              <template v-else
                >{{ verdict(row) }}
                <p>{{ metrics(row.info.metrics) }}</p></template
              >
            </template></el-table-column
          >
          <el-table-column label="操作" min-width="225"
            ><template #default="{ row }">
              <el-button link type="primary" @click="detail = row">详情</el-button>
              <el-button link v-if="row.rights.includes('copy')" @click="fork(row)">{{
                tab === 0 ? '派生草稿' : '复制'
              }}</el-button>
              <el-button
                link
                v-if="canEdit && row.rights.includes('delegate')"
                @click="() => {
                  grant.asset = row.id
                  panel = 'grant'
                }"
                >授权</el-button
              >
              <el-button link v-if="row.rights.includes('download')" @click="download(row)">下载</el-button>
              <el-button v-if="tab===2 && state.project.org && state.project.manage && store.hasPerm('ai:pipeline:query') && store.hasPerm('ai:pipeline:edit') && row.rights.includes('use')"
                link type="primary" @click="router.push({name:'publications',query:{project:pid,model:row.id}})">制作应用</el-button>
              <el-button link type="primary" v-if="usable(row)" @click="useAsset(row)">{{
                tab === 0 ? '去训练' : '对比'
              }}</el-button>
            </template></el-table-column
          >
        </el-table>
      </template>
      <p v-if="tab === 3 && canDeploy">此处只管理云端算力上的实例。盒子的摄像头和任务请在现场边缘平台配置。</p>
      <p v-if="tab === 3 && !canDeploy">当前工作身份没有应用查看权限，请联系企业管理员。</p>
      <Deployments v-if="tab === 3 && canDeploy" :key="pid" :pid="pid" />
      <template v-if="tab === 4">
        <div class="tools">
          <h3>版本授权</h3>
          <el-button v-if="canEdit&&!store.customer" @click="members">设置项目成员</el-button>
        </div>
        <p>
          仅覆盖选中的版本。复制允许派生独立副本及微调，已导出文件无法收回。再授权不能超出上游权限或期限。
        </p>
        <el-table :data="state.grants">
          <el-table-column label="版本 ID" prop="asset" /><el-table-column label="来源 → 目标"
            ><template #default="{ row }">#{{ row.issuer }} → #{{ row.target }}</template></el-table-column
          >
          <el-table-column label="权限"
            ><template #default="{ row }">{{
              row.rights.map((k) => ({...rights,train:'二次训练',view:'查看',deploy:'下发设备'})[k]).join('、')
            }}</template></el-table-column
          >
          <el-table-column label="到期时间"
            ><template #default="{ row }">{{ date(row.expires) }}</template></el-table-column
          >
          <el-table-column label="操作"
            ><template #default="{ row }"
              ><el-button link type="danger" v-if="canEdit && row.active && row.issuer === pid" @click="revoke(row)"
                >撤销</el-button
              ><span v-else>{{ row.active ? '有效' : '已失效' }}</span></template
            ></el-table-column
          >
        </el-table>
      </template>
      <template v-if="tab === 5">
        <el-table :data="state.activity">
          <el-table-column label="时间"
            ><template #default="{ row }">{{ date(row.created) }}</template></el-table-column
          >
          <el-table-column label="操作" prop="action" /><el-table-column label="操作人 ID" prop="author" />
          <el-table-column label="版本 ID" prop="asset" /><el-table-column label="记录" min-width="240"
            ><template #default="{ row }"
              ><el-button link v-if="row.info.datasetId" @click="training('annotate', row.info.datasetId)"
                >标注草稿 #{{ row.info.datasetId }}</el-button
              >
              <div class="long">{{ row.info }}</div></template
            ></el-table-column
          >
        </el-table>
      </template>
    </section>
    <el-dialog v-model="panelOpen" width="min(840px,94vw)" :title="titles[panel]" destroy-on-close>
      <el-form label-position="top" v-loading="busy">
        <template v-if="panel === 'members'">
          <el-form-item label="项目成员">
            <el-select v-model="selectedMembers" multiple filterable placeholder="按姓名搜索本组织成员">
              <el-option v-for="m in memberOptions" :key="m.id" :value="m.id" :label="m.name + ' · #' + m.id" />
            </el-select>
          </el-form-item>
          <p>仅显示当前组织的有效成员。保存后移除已失效的任职，项目负责人保持不变。</p>
          <el-button type="primary" @click="saveMembers">保存成员</el-button>
        </template>
        <template v-if="panel === 'data'">
          <el-form-item label="已构建数据集或派生草稿"
            ><el-select v-model="data.datasetId" filterable
              ><el-option
                v-for="ds in sources"
                :key="ds.id"
                :value="ds.id"
                :label="ds.name + ' #' + ds.id + ' · ' + ds.status" /></el-select
          ></el-form-item>
          <el-form-item label="父数据版本"
            ><el-select v-model="data.parent" filterable clearable placeholder="首次发布可留空"
              ><el-option
                v-for="a in datasets.filter((a) => a.rights.includes('copy'))"
                :key="a.id"
                :value="a.id"
                :label="label(a)" /></el-select
          ></el-form-item>
          <el-form-item label="数据系列名称"
            ><el-input v-model="data.family" placeholder="默认沿用父版本或数据集名称"
          /></el-form-item>
          <p v-if="route.query.repair">若修改了独立测试标注，请填写全新的系列名称，保留原评测基线。</p>
          <el-checkbox v-model="data.groupSources">按拍摄来源划分训练与验证集</el-checkbox>
          <p v-if="data.groupSources">使用「来源__帧号」命名，例如 A01__0001.jpg。同一拍摄来源只进入一个集合，独立测试集保持锁定。</p>
          <el-checkbox v-model="data.negative">我已确认空标注是负样本</el-checkbox>
          <p>请先检查标注。发布会复制文件、校验重复图片和标注坐标，并冻结训练、验证及测试划分。</p>
          <el-button type="primary" :disabled="!data.datasetId" @click="submit('data', data)"
            >确认发布不可变版本</el-button
          >
        </template>
        <template v-if="panel === 'model'">
          <el-form-item label="训练产物"
            ><el-select v-model="model.jobId" clearable filterable @change="model.modelId = null"
              ><el-option
                v-for="j in finished"
                :key="j.id"
                :value="j.id"
                :label="j.jobName + ' #' + j.id" /></el-select
          ></el-form-item>
          <el-form-item label="或从已有模型导入"
            ><el-select v-model="model.modelId" clearable filterable @change="model.jobId = null"
              ><el-option
                v-for="m in available"
                :key="m.id"
                :label="m.modelName + ' · ' + m.modelKey"
                :value="m.id" /></el-select
          ></el-form-item>
          <el-form-item label="模型系列名称"
            ><el-input v-model="model.family" placeholder="同系列使用同一名称"
          /></el-form-item>
          <el-button
            type="primary"
            :disabled="!model.jobId && !model.modelId"
            @click="submit('models', model)"
            >登记候选版本</el-button
          >
        </template>
        <template v-if="panel === 'grant'">
          <el-form-item :label="'授权版本 #' + grant.asset + ' · 目标项目 ID'"
            ><el-input-number :min="1" v-model="grant.target"
          /></el-form-item>
          <el-checkbox-group v-model="grant.rights"
            ><el-checkbox v-for="(v, k) in rights" :key="k" :value="k">{{
              v
            }}</el-checkbox></el-checkbox-group
          >
          <el-form-item label="有效天数"
            ><el-input-number :min="1" :max="365" v-model="grant.days"
          /></el-form-item>
          <el-button type="primary" @click="submit('grant', grant)">确认授权</el-button>
        </template>
        <template v-if="panel === 'compare'">
          <div class="tools">
            <el-select
              v-model="compare"
              style="width: 330px"
              filterable
              multiple
              :multiple-limit="2"
              placeholder="选择 1 至 2 个可用版本"
              @change="report = null"
              ><el-option v-for="a in models.filter(usable)" :key="a.id" :value="a.id" :label="label(a)"
            /></el-select>
            置信度
            <el-input-number v-model="conf" :min="0.01" :max="0.99" :step="0.05" @change="report = null" />
            <input type="file" accept="image/*" @change="evaluate" />
          </div>
          <div class="tools">
            <el-select
              v-model="evaluationSet"
              placeholder="可选 · 冻结评估集"
              style="width: 230px"
              @change="report = null"
            >
              <el-option
                v-for="a in datasets.filter((a) => a.project === pid)"
                :key="a.id"
                :value="a.id"
                :label="label(a)"
              />
            </el-select>
            <el-radio-group v-model="split" @change="report = null"
              ><el-radio-button value="val">验证集</el-radio-button
              ><el-radio-button value="test">独立测试</el-radio-button></el-radio-group
            >
            <el-button :disabled="!compare.length || !evaluationSet" @click="evaluateSet"
              >按数据集复测</el-button
            >
          </div>
          <p>置信度用于单图。数据集评估使用统一验证设置，耗时较长，仅在空闲时执行。</p>
          <div v-if="report" class="pair">
            <div v-for="(r, i) in report.results" :key="i">
              <b>版本 #{{ compare[i] }}</b>
              <p v-if="r.metrics">{{ metrics(r.metrics) }}</p>
              <template v-else>
                · {{ r.count }} 框<img :src="'data:image/jpeg;base64,' + r.imageBase64" alt="同图评估结果" />
                <p>
                  {{
                    r.detections
                      .slice(0, 8)
                      .map((d) => d.className + ' ' + d.confidence)
                      .join('，') || '未检出'
                  }}
                </p></template
              >
              <el-button @click="review(compare[i], false)">退回</el-button
              ><el-button type="primary" @click="review(compare[i], true)">允许试运行</el-button>
            </div>
          </div>
        </template>
      </el-form>
    </el-dialog>
    <el-dialog :model-value="!!detail" @close="detail = null" title="版本详情与来源">
      <pre>{{ JSON.stringify(detail, null, 2) }}</pre>
    </el-dialog>
  </div>
</template>
<script setup>
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useUserStore } from '../../../store/user'
import { rememberProject, validTab, preferredProject } from './history'
import Deployments from './Deployments.vue'
import request from '../../../api/request'
const router = useRouter(),
  route = useRoute()
const store = useUserStore()
const tabs = ['数据版本', '训练任务', '模型评估', '云端算力部署', '共享授权', '操作记录']
const titles = {
  members: '设置项目成员',
  data: '发布数据快照',
  model: '登记模型版本',
  grant: '按版本授权',
  compare: '同图对比 · 选择版本后上传图片',
}
const rights = { use: '使用', download: '下载', copy: '复制', delegate: '再授权' }
const fields = [
  ['epochs', '训练轮数', 1, 500],
  ['batch', '批大小', 1, 256],
  ['imgsz', '图像尺寸', 160, 2048],
  ['workers', '加载进程', 0, 32],
  ['patience', '早停轮数', 1, 200],
]
const busy = ref(false),
  projects = ref([]),
  pid = ref(),
  state = ref({}),
  panel = ref(''),
  detail = ref(),
  tab = ref(validTab(route.query.tab))
const canEdit = computed(() => state.value.project?.manage && store.hasPerm('ai:training:edit'))
const canDeploy = computed(() => store.hasPerm('ai:pipeline:list') && store.hasPerm('ai:pipeline:query'))
const memberOptions = ref([]), selectedMembers = ref([])
const job = reactive({
  jobName: '',
  baseModel: 'yolo11s.pt',
  device: '0',
  workers: 8,
  epochs: 100,
  batch: 4,
  imgsz: 960,
  patience: 20,
})
const data = reactive({ negative: false }),
  model = reactive({}),
  grant = reactive({ rights: ['use'], days: 30 })
const compare = ref([]),
  conf = ref(0.25),
  report = ref(),
  sources = ref([]),
  finished = ref([]),
  available = ref([])
const panelOpen = computed({
  get: () => !!panel.value,
  set: (v) => {
    if (!v) panel.value = ''
  },
})
const datasets = computed(() => state.value.assets?.filter((a) => a.kind === 'data') || [])
const models = computed(() => state.value.assets?.filter((a) => a.kind === 'model') || [])
const steps = computed(() => [
  { name:'数据', tabs:[0], summary:datasets.value.length + ' 个数据版本' },
  { name:'模型', tabs:[1,2], summary:models.value.length + ' 个模型版本' },
  { name:'部署', tabs:[3], summary:'云端算力与实例' },
])
const visibleTabs = computed(() => [
  ...(steps.value.find(step => step.tabs.includes(tab.value))?.tabs || []), 4, 5,
])
const label = (a) => a.family + ' · v' + a.version + ' (#' + a.id + ')'
const usable = (a) => a.kind==='data' && a.rights.includes('view') ? a.rights.includes('train') : a.rights.includes('use')
const date = (x) => new Date(x + 'Z').toLocaleString()
const metrics = (m) =>
  Object.entries(m || {})
    .filter(([k]) => /map|precision|recall/i.test(k))
    .map(([k, v]) => k + ' ' + Number(v).toFixed(4))
    .join(' · ')
const verdict = (a) =>
  state.value.activity.find((e) => e.asset === a.id && ['允许试运行', '退回评估'].includes(e.action))
    ?.action || '待评估'
const base = () => '/ai/projects/' + pid.value
const post = (path, obj) => request.post(base() + '/' + path, obj, { timeout: 0 })
const training = (tab, id) =>
  router.push({ path: '/ai/training', query: { tab, project: pid.value, [tab === 'job' ? 'jobId' : 'datasetId']: id } })
const prompt = (title, value = '') =>
  ElMessageBox.prompt(title, '项目中心', { inputValue: value })
    .then((r) => r.value)
    .catch(() => null)
const confirm = (msg) =>
  ElMessageBox.confirm(msg, '请确认')
    .then(() => true)
    .catch(() => false)
async function load() {
  if (!pid.value) return
  const id = pid.value
  const res = await request.get(base())
  if (id === pid.value) {
    state.value = res.data
    rememberProject(store, id, tab.value)
  }
}
async function init(id) {
  projects.value = (await request.get('/ai/projects')).data
  pid.value = id ? projects.value.find((p) => p.id === Number(id))?.id : preferredProject(store, projects.value)?.id
  if (id && !pid.value) ElMessage.warning('当前组织无法访问此项目，请重新选择')
  await load()
}
async function switchProject(fromUrl = false) {
  panel.value = ''
  state.value = {}
  evaluationSet.value = null
  report.value = null
  compare.value = []
  detail.value = null
  job.snapshotId = job.parentModelId = data.datasetId = data.parent = model.jobId = model.modelId = undefined
  data.family = model.family = ''
  data.negative = false
  tab.value = fromUrl === true ? validTab(route.query.tab) : 0
  if (fromUrl !== true) await router.replace({ path: '/ai/projects', query: { project: pid.value } })
  await load()
}
async function create() {
  const revision = store.contextRevision
  const name = await prompt('项目名称')
  if (revision !== store.contextRevision || route.name !== 'aiProjects') return
  if (name?.trim()) {
    const p = (await request.post('/ai/projects', { name: name.trim() })).data
    await init(p.id)
    await switchProject()
  }
}
async function saveMembers() {
  if (busy.value) return
  busy.value = true
  try {
    await request.put(base() + '/members', {members: selectedMembers.value})
    panel.value = ''
    await load()
  } finally { busy.value = false }
}
async function members() {
  if (state.value.project.org) {
    const id = pid.value
    const options = (await request.get(base() + '/member-options')).data
    if (id !== pid.value) return
    memberOptions.value = options
    selectedMembers.value = options.filter(m => state.value.project.members.includes(m.id)).map(m => m.id)
    panel.value = 'members'
    return
  }
  const v = await prompt(
    '成员用户 ID，以英文逗号分隔。保存后替换现有成员列表。',
    state.value.project.members.join(','),
  )
  if (v === null) return
  await request.put(base() + '/members', {
    members: v
      .split(',')
      .filter((s) => s.trim())
      .map(Number),
  })
  await load()
}
async function submit(path, obj) {
  if (busy.value) return
  busy.value = true
  try {
    const res = await post(path, obj)
    panel.value = ''
    await load()
    tab.value = { data: 0, jobs: 1, models: 2, grant: 4, review: 2 }[path] ?? tab.value
    ElMessage.success(path === 'jobs' ? '任务 #' + res.data.id + ' 已创建，等待手动启动' : '已保存')
  } finally {
    busy.value = false
  }
}
function useAsset(a) {
  if (a.kind === 'data') {
    if (state.value.project.org && store.hasPerm('ai:edge:list')) {
      return router.push({name:'aiBuilds', query:{project:pid.value, dataset:a.id}})
    }
    job.snapshotId = a.id
    tab.value = 1
  } else {
    report.value = null
    compare.value = [a.id]
    panel.value = 'compare'
  }
}
async function fork(a) {
  if (!(await confirm('从 ' + label(a) + ' 派生独立副本？'))) return
  const r = (await post('fork/' + a.id, {})).data
  if (r.datasetId) {
    data.datasetId = r.datasetId
    data.parent = a.id
    data.family = a.family
    ElMessage.success('草稿 #' + r.datasetId + ' 已创建，可检查标注')
  }
  await load()
}
async function download(a) {
  const blob = await request.get(base() + '/download/' + a.id, { responseType: 'blob', timeout: 0 })
  const link = document.createElement('a')
  link.href = URL.createObjectURL(blob)
  link.download = a.family + '-v' + a.version + (a.kind === 'data' ? '.zip' : a.info.filename.slice(5))
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 30000)
}
async function revoke(a) {
  if (await confirm('撤销版本 #' + a.asset + ' 的授权及下游授权？依赖此授权的运行实例将停止。'))
    await submit('revoke/' + a.id, {})
}
const evaluationSet = ref(),
  split = ref('val')
async function evaluateSet() {
  if (!(await confirm('确认用选定的数据集和模型开始评估？这会占用 GPU 0。'))) return
  const form = new FormData()
  compare.value.forEach((id) => form.append('models', id))
  form.append('dataset', evaluationSet.value)
  form.append('split', split.value)
  busy.value = true
  report.value = null
  try {
    report.value = (await post('compare', form)).data
  } finally {
    busy.value = false
  }
}
async function evaluate(e) {
  const file = e.target.files[0]
  e.target.value = ''
  if (!file || !compare.value.length) return ElMessage.warning('先选择模型版本')
  const form = new FormData()
  compare.value.forEach((id) => form.append('models', id))
  form.append('conf', conf.value)
  form.append('file', file)
  busy.value = true
  report.value = null
  try {
    report.value = (await post('compare', form)).data
  } finally {
    busy.value = false
  }
}
async function review(asset, approve) {
  const reason = await prompt('确认已复核评估结果，填写版本 #' + asset + ' 的审核理由')
  if (reason) await submit('review', { report: report.value.report, asset, reason, approve })
}
const rows = async (path) => (await request.get(path, { params: { pageSize: 1000 } })).data.rows
watch(panel, async (v) => {
  if (v === 'data') sources.value = (await rows('/ai/training/datasets')).filter(ds => !ds.projectId || ds.projectId === pid.value)
  if (v === 'model') {
    finished.value = (await rows('/ai/training/jobs')).filter(
      (j) => j.status === 'done' && (!j.projectId || j.projectId === pid.value),
    )
    available.value = (await rows('/ai/model')).filter((m) => ['object-detection', 'image-classification', 'pose-estimation', 'instance-segmentation', 'image-segmentation', 'oriented-object-detection'].includes(m.task))
  }
})
watch(tab, value => {
  if (!pid.value || !state.value.project || route.name !== 'aiProjects') return
  rememberProject(store, pid.value, value)
  if (validTab(route.query.tab) !== value)
    router.replace({path:'/ai/projects',query:{project:pid.value,tab:value}})
})
watch(() => route.query.project, id => {
  if (route.name !== 'aiProjects' || !id || Number(id) === pid.value) return
  pid.value = projects.value.find(p => p.id === Number(id))?.id
  if (!pid.value) ElMessage.warning('当前组织无法访问此项目，请重新选择')
  switchProject(true)
})
watch(() => route.query.tab, value => { tab.value = validTab(value) })
onMounted(async () => {
  const opening = route.query.create === '1'
  if (opening) await router.replace({path:'/ai/projects'})
  await init(route.query.project)
  if(route.query.repair&&pid.value&&canEdit.value){
    const parent=datasets.value.find(r=>r.id===Number(route.query.parent)&&r.rights.includes('copy'))
    const ds=(await rows('/ai/training/datasets?projectId='+pid.value)).find(r=>r.id===Number(route.query.repair))
    if(parent&&ds&&ds.projectId===pid.value){
      data.datasetId=ds.id;data.parent=parent.id;data.family=parent.family
      panel.value='data'
    }else ElMessage.warning('找不到修复草稿或父版本，请检查项目和权限。')
  }
  if (opening && store.hasPerm('ai:training:add') && route.name === 'aiProjects') await create()
})
</script>
<style scoped>
.projects {
  color: #162e48;
  display: grid;
  gap: 16px;
  min-width: 0;
}
header,
section {
  border-radius: 12px;
  padding: 20px;
  background: white;
  border: 1px solid #dae5ef;
  min-width: 0;
}
header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  color: #172e48;
  background: #eaf3ff;
  border-color: #d9e7f8;
}
h2,
h3,
p {
  margin: 0;
}
p,
.tools span {
  font-size: 13px;
  line-height: 1.65;
  color: #51677f;
  margin: 6px 0 12px;
}
header p {
  color: #46617d;
  margin: 6px 0 0;
}
.steps {display:grid;grid-template-columns:repeat(3,minmax(0,1fr));border:1px solid var(--el-border-color);border-radius:9px;overflow:hidden;margin-bottom:14px}
.steps button {display:flex;align-items:center;gap:10px;padding:16px;background:transparent;color:var(--el-text-color-regular);border:0;cursor:pointer}
.steps button + button {border-left:1px solid var(--el-border-color)}
.steps span {display:grid;place-items:center;width:24px;height:24px;border:1px solid currentColor;border-radius:50%}
.steps b {font-size:16px}
.steps small {margin-left:auto;font-size:13px}
.steps .chosen,.steps button:hover {background:var(--el-color-primary-light-9);color:var(--el-color-primary)}
.steps .chosen span {background:var(--el-color-primary);color:white}
@media(max-width:1000px){.steps small {display:none}.steps button {padding:12px 4px;justify-content:center;gap:6px}.steps b{font-size:14px}}
nav,
.tools {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}
nav {
  padding-bottom: 15px;
  border-bottom: 1px solid #e2e9f2;
  margin-bottom: 16px;
}
nav button {
  cursor: pointer;
  border-radius: 7px;
  border: none;
  background: #f1f5fa;
  color: #315372;
  font-size: 14px;
  padding: 11px 14px;
}
nav .secondary { margin-left: auto; }
nav button:hover {
  color: #115bce;
}
nav .active,
nav .active:hover {
  background: #135bd2;
  color: white;
}
small {
  margin-right: 7px;
  opacity: 0.8;
}
.tools {
  margin: 12px 0;
}
.tools :deep(.el-button) {
  margin: 0;
}
.tools h3 {
  margin-right: auto;
}
.form,
.pair {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(218px, 1fr));
  gap: 18px;
  margin: 18px 0;
}
label {
  display: grid;
  gap: 8px;
  font-size: 14px;
}
.pair img {
  width: 100%;
  margin: 8px 0;
  border-radius: 6px;
}
pre,
.long {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  font-size: 13px;
}
</style>
