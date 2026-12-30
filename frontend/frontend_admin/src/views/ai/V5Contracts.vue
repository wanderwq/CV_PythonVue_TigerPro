<template>
  <section class="contracts" v-loading="busy">
    <header>
      <div>
        <h2>合同与授权</h2>
        <p>{{ staff ? '先登记客户和合同，再确认线下收款。由平台 admin 核对后发码。' : '查看已发放的授权，确认额度后激活。' }}</p>
      </div>
      <div class="tools">
        <el-select v-model="org" filterable placeholder="选择客户组织" aria-label="客户组织"
                   style="width:240px" :disabled="busy" @change="choose">
          <el-option v-for="c in options.customers" :key="c.id" :value="c.id" :label="c.name + ' · ' + c.id"/>
        </el-select>
        <el-button @click="refresh" :disabled="busy || !org">刷新</el-button>
      </div>
    </header>
    <el-alert v-if="error" type="error" :title="error" :closable="false"/>
    <el-empty v-if="!busy && !org && !error" description="暂无可查看的客户，请核对当前组织和合同查看范围。"/>
    <template v-if="data">
      <el-card shadow="never">
        <header>
          <div>
            <h3>{{ data.client?.company || customer?.name }} <span v-if="data.client?.contact"> · {{ data.client.contact }}</span></h3>
            <p>统一到期时间 {{ formatExpiry(data.account.Until) || '尚未激活' }} · 账本修订 {{ data.account.Revision }}</p>
          </div>
          <div class="tools" v-if="options.writable">
            <el-button v-if="can('manage')" @click="open('client', data.client)">{{ data.client?.company ? '修改客户资料' : '登记客户' }}</el-button>
            <el-button v-if="can('manage')" @click="open('template')">新建套餐模板</el-button>
            <el-button type="primary" v-if="can('manage')&&data.client?.company" @click="open('create')">录入合同</el-button>
            <small v-if="can('manage')&&!data.client?.company">先登记客户，保存后即可录入合同</small>
            <el-button type="primary" v-if="data.activate" @click="open('activate')">激活授权</el-button>
          </div>
        </header>
        <div class="meters">
          <div v-for="(name,k) in metrics" :key="k">
            <small>{{ name }}</small>
            <strong>{{ quota(data.account.Limits[k]) }}</strong>
            <span v-if="k in data.account.Used">已用 {{data.account.Used[k]}} · 预留 {{data.account.Reserved[k]}}</span>
            <span v-else>套餐总额</span>
          </div>
        </div>
      </el-card>

      <el-alert v-if="data.rows.some(r=>r.frozen)" title="部分合同正在核对，相关发码、作废和激活已暂停。已激活的应用可继续使用。" type="warning" :closable="false"/>
      <el-card shadow="never">
        <div class="tools" v-if="data.lastCheck || can('review')">
          <span v-if="data.lastCheck">
            {{data.lastCheck.manual ? '最近人工核对' : '最近自动核对'}} {{stamp(data.lastCheck.at)}} · 修订 {{data.lastCheck.revision}}
            {{Object.keys(data.lastCheck.issues).length ? ' · 存在待核对项目' : ' · 未发现差异'}}
          </span>
          <span v-else>尚未完成每日核对</span>
          <el-button v-if="can('review') && options.writable" link type="primary" @click="recheck">重新核对合同与回执</el-button>
        </div>
        <el-alert v-for="(n,reason) in data.lastCheck?.issues" :key="reason" :title="reason+'（'+n+' 项）'" type="warning" :closable="false"/>
        <el-tabs v-model="tab" @tab-change="switchTab">
          <el-tab-pane label="合同与发放" name="contracts">
            <el-table :data="data.rows" empty-text="暂无合同记录">
              <el-table-column type="expand">
                <template #default="{ row }">
                  <div class="details">
                    <p>客户主体　{{ row.company }}　{{row.owner ? '负责人　' + row.owner : ''}}</p>
                    <p>约定服务　{{ row.service }}</p>
                    <p>授权增量　{{ entitlement(row.Limits) }}　统一延期 {{row.Months}} 个月</p>
                    <p v-if="row.proof">线下收款凭证引用　{{ row.proof }}　经办人 #{{ row.cashier }}</p>
                    <p v-if="row.reviewer">{{row.direct?"管理员确认":"复核人"}} #{{ row.reviewer }}　{{row.reason}}</p>
                    <p v-if="row.activated">激活时间　{{ stamp(row.activated) }}</p>
                    <p v-if="row.canHandover">原经办人 #{{row.pendingActor}} 已停用。管理员可说明原因后重试原单。</p>
                    <p v-else-if="row.pendingActor">等待 #{{ row.pendingActor }} 重新确认原操作，请勿重复开单。</p>
                  </div>
                </template>
              </el-table-column>
              <el-table-column label="合同编号" prop="number" min-width="140"/>
              <el-table-column label="约定服务期" min-width="196"><template #default="{row}">{{row.start}} 至 {{row.end}}</template></el-table-column>
              <el-table-column label="用途" prop="purpose" min-width="105"/>
              <el-table-column label="状态" min-width="120"><template #default="{row}">
                <el-tag type="danger" v-if="row.frozen">争议冻结</el-tag>
                <el-tag v-else :type="tone(row.status)">{{ statuses[row.status] }}</el-tag>
              </template></el-table-column>
              <el-table-column label="授权码" min-width="110"><template #default="{row}">{{ row.suffix ? '••••' + row.suffix : '—' }}</template></el-table-column>
              <el-table-column v-if="staff && options.writable" label="下一步" min-width="170">
                <template #default="{row}">
                  <template v-if="row.frozen">
                    <el-button v-if="can('review') && row.frozenBy!==options.actor" link type="primary" @click="open('correct',row)">更正并解冻</el-button>
                    <span v-else>等待独立复核</span>
                  </template>
                  <template v-else>
                  <el-button link type="primary" v-if="can('manage') && ['draft','rejected'].includes(row.status)" @click="open('pay',row)">登记收款</el-button>
                  <template v-if="can('review') && row.status==='paid'">
                    <span v-if="!options.platform && [row.creator,row.cashier].includes(options.actor)">待他人复核</span>
                    <el-button v-else link type="primary" @click="open('review',row)">复核合同</el-button>
                  </template>
                  <template v-if="can('issue') && ['approved','issued','issuing','voided','voiding'].includes(row.status)">
                    <span v-if="!options.platform && row.cashier===options.actor">请另一人经办</span>
                    <span v-else-if="row.pendingActor && row.pendingActor!==options.actor && !row.canHandover">待原经办人重试</span>
                    <el-button v-else-if="['issued','voiding'].includes(row.status)" type="danger" link @click="open('void',row)">
                      {{ row.status==='issued' ? '作废未激活码' : '重试作废' }}
                    </el-button>
                    <el-button v-else type="primary" link @click="open('issue',row)">
                      {{ {approved:'发放授权码',voided:'重新发码',issuing:'重试原发码'}[row.status] }}
                    </el-button>
                  </template>
                  <el-button v-if="can('review') && !['issuing','voiding'].includes(row.status)" link type="danger" @click="open('freeze',row)">争议冻结</el-button>
                  </template>
                </template>
              </el-table-column>
            </el-table>
          </el-tab-pane>

          <el-tab-pane v-if="can('reconcile')" label="月度对账" name="statement">
            <div class="tools">
              <el-date-picker v-model="month" :clearable="false" type="month" value-format="YYYY-MM" @change="loadStatement(1)"/>
              <el-button @click="loadStatement(1)">核对账本</el-button>
              <el-button :disabled="!report" @click="download">导出 CSV</el-button>
            </div>
            <template v-if="report">
              <p>套餐到期时间 {{formatExpiry(report.until) || '尚未激活'}} · 账本修订 {{report.revision}} · 训练使用累计卡时，存储为当前占用。空白表示历史读数不可核实。</p>
              <el-alert v-if="report.incomplete" :closable="false" type="warning" :title="'账期历史不完整，仅可核实 ' + stamp(report.since) + ' 以后的记录。'"/>
              <el-alert v-for="item in report.problems" :key="item.revision" type="warning" :closable="false" :title="'修订 ' + item.revision + ' · ' + item.reason"/>
              <el-table :data="report.items">
                <el-table-column prop="name" label="额度" min-width="150"/>
                <el-table-column v-for="(name,key) in columns" :key="key" :label="name" min-width="100">
                  <template #default="{row}">{{quota(row[key])}}</template>
                </el-table-column>
              </el-table>
              <h3>授权流水</h3>
              <el-table :data="report.rows" empty-text="本月暂无授权变化">
                <el-table-column prop="revision" label="修订" width="70"/>
                <el-table-column label="北京时间" min-width="172"><template #default="{row}">{{stamp(row.timestamp)}}</template></el-table-column>
                <el-table-column label="业务" min-width="136"><template #default="{row}">{{row.action}} {{row.operation}}</template></el-table-column>
                <el-table-column label="关联单据" min-width="154" show-overflow-tooltip><template #default="{row}">{{row.restricted ? '其他项目' : row.contract || row.order}}</template></el-table-column>
                <el-table-column label="经办人" prop="actor" width="80"/>
                <el-table-column label="变动（设备 / 路 / 模型）" min-width="190"><template #default="{row}">{{row.delta.Devices}} / {{row.delta.Streams}} / {{row.delta.Models}}</template></el-table-column>
              </el-table>
              <el-pagination v-if="report.count>100" layout="prev,pager,next" :page-size="100" :current-page="page" :total="report.count" @current-change="loadStatement"/>
            </template>
          </el-tab-pane>
          <el-tab-pane v-if="staff" label="办理记录" name="audit">
            <p>最近 100 项操作。完整授权流水请到月度对账查询。</p>
            <el-table :data="data.logs">
              <el-table-column label="时间" min-width="170"><template #default="{row}">{{stamp(row.at)}}</template></el-table-column>
              <el-table-column label="业务标识" prop="key"/>
              <el-table-column label="经办人" prop="actor"/>
              <el-table-column label="操作" prop="action"/>
              <el-table-column label="说明" min-width="170"><template #default="{row}">{{ row.reason || row.proof || row.roles?.join(' / ') }}
                <div v-if="row.previousActor">原经办人 #{{row.previousActor}}</div>
                <div v-if="row.reference">更正凭证 {{row.reference}}</div>
                <div v-if="row.dispute">原争议 {{row.dispute}}</div>
              </template></el-table-column>
            </el-table>
          </el-tab-pane>
          <el-tab-pane v-if="can('admin')" label="运营岗位" name="staff">
            <p>按客户任命运营经办人。经办人同时需要合同查看、对应岗位菜单和组织数据权限。清空岗位并保存可撤销任命。</p>
            <el-button type="primary" v-if="options.writable" @click="open('appointment')">任命经办人</el-button>
            <el-table :data="data.appointments">
              <el-table-column prop="username" label="账号"/>
              <el-table-column label="岗位"><template #default="{row}">{{row.roles.map(r=>jobs[r]).join('、') || '已撤销'}}</template></el-table-column>
              <el-table-column v-if="options.writable" label="操作"><template #default="{row}"><el-button link type="primary" @click="open('appointment',row)">调整</el-button></template></el-table-column>
            </el-table>
          </el-tab-pane>
        </el-tabs>
      </el-card>
    </template>

    <el-dialog v-model="show" :title="titles[action]" width="min(640px,94vw)" :close-on-click-modal="false" destroy-on-close>
      <el-form label-position="top" @submit.prevent>
        <template v-if="action==='client'">
          <el-form-item label="客户主体"><el-input v-model="form.company" maxlength="100"/></el-form-item>
          <el-form-item label="客户联系人"><el-input v-model="form.contact" maxlength="80"/></el-form-item>
        </template>
        <template v-if="action==='appointment'">
          <el-form-item label="用户名"><el-input v-model="form.username" :disabled="!!form.version" maxlength="64"/></el-form-item>
          <el-checkbox-group v-model="form.roles"><el-checkbox v-for="(name,k) in jobs" :key="k" :value="k">{{name}}</el-checkbox></el-checkbox-group>
        </template>
        <el-form-item v-if="action==='template'" label="套餐名称"><el-input v-model="form.name" maxlength="40"/></el-form-item>
        <template v-if="action==='create'">
          <div class="pair">
            <el-form-item label="合同编号"><el-input v-model="form.number" maxlength="60"/></el-form-item>
            <el-form-item label="负责人"><el-input v-model="form.owner" maxlength="80"/></el-form-item>
            <el-form-item label="合同开始日"><el-date-picker v-model="form.start" type="date" value-format="YYYY-MM-DD"/></el-form-item>
            <el-form-item label="合同结束日"><el-date-picker v-model="form.end" type="date" value-format="YYYY-MM-DD"/></el-form-item>
          </div>
          <el-form-item label="约定服务范围"><el-input v-model="form.service" maxlength="300"/></el-form-item>
          <div class="pair">
            <el-form-item label="用途"><el-select v-model="form.purpose"><el-option v-for="x in ['开通','扩容','续期','扩容并续期']" :key="x" :value="x"/></el-select></el-form-item>
            <el-form-item label="套餐模板（留空为自定义）">
              <el-select v-model="form.templateId" clearable @change="loadTemplate">
                <el-option v-for="t in data.templates" :key="t.id" :value="t.id" :label="t.name"/>
              </el-select>
            </el-form-item>
          </div>
        </template>
        <template v-if="action==='create'||action==='template'">
          <p>以下为增加量。0 表示不增加，-1 表示无限制。模型训练个数只做统计。</p>
          <div class="pair">
            <el-form-item v-for="(name,key) in metrics" :key="key" :label="name">
              <el-input-number v-model="form.Limits[key]" :min="-1" :max="10000000" :precision="0" :disabled="!!form.templateId"/>
            </el-form-item>
            <el-form-item label="统一延长（月）"><el-input-number v-model="form.Months" :min="1" :max="120" :disabled="!!form.templateId" :precision="0"/></el-form-item>
          </div>
          <p>合同日期用于登记。权益自激活时生效，在账户现有到期日或激活日中较晚的一天起算。</p>
        </template>
        <template v-if="['pay','review','issue','void'].includes(action)">
          <h3>{{form.company}} · {{form.number}}</h3>
          <p>{{form.service}}　{{form.start}} 至 {{form.end}}</p>
          <p>{{form.purpose}}　{{entitlement(form.Limits)}}　统一延期 {{form.Months}} 个月</p>
          <el-form-item v-if="action==='pay'" label="线下收款凭证引用"><el-input v-model="form.proof" maxlength="160" placeholder="例如财务凭证编号，请勿填写银行卡或密码"/></el-form-item>
          <p v-else>登记人 #{{form.cashier}}　收款凭证 {{form.proof}}</p>
          <el-radio-group v-if="action==='review'" v-model="form.approved">
            <el-radio :value="true">复核通过</el-radio><el-radio :value="false">退回</el-radio>
          </el-radio-group>
          <el-form-item v-if="(action==='review' && form.approved===false) || (action==='void' && form.status==='issued')" label="原因">
            <el-input v-model="form.reason" maxlength="160"/>
          </el-form-item>
          <el-form-item v-if="form.canHandover" :label="'接手原因（沿用原经办人 #'+form.pendingActor+' 的订单）'">
            <el-input v-model="form.handoverReason" maxlength="160" placeholder="填写交接记录或工单编号"/>
          </el-form-item>
          <el-alert v-if="action==='issue'" type="warning" title="完整授权码仅本次显示。请通过安全渠道交付客户。" :closable="false"/>
        </template>
        <template v-if="action==='freeze' || action==='correct'">
          <h3>{{form.company}} · {{form.number}}</h3>
          <p v-if="action==='freeze'">仅冻结本合同后续办理和未使用授权码。已部署应用不会停止。解冻须由另一位复核人办理。</p>
          <template v-else>
            <p>关联争议 {{form.dispute}}。更正记录会保留原单和原始流水，解冻不会直接修改额度。</p>
            <el-form-item label="更正凭证或关联补充合同编号"><el-input v-model="form.reference" maxlength="120"/></el-form-item>
          </template>
          <el-form-item :label="action==='freeze'?'冻结原因':'更正说明及核实结果'"><el-input v-model="form.reason" maxlength="160"/></el-form-item>
        </template>
        <template v-if="action==='activate'">
          <el-form-item label="授权码"><el-input v-model="form.code" type="password" show-password maxlength="100" @input="quote=null"/></el-form-item>
          <template v-if="quote">
            <p>本次增加　{{entitlement(quote.Added)}}</p><p>激活后总额　{{entitlement(quote.Limits)}}</p>
            <p>统一延期 {{quote.Months}} 个月，到期时间 {{formatExpiry(quote.Until) || '—'}}。</p>
          </template>
        </template>
      </el-form>
      <template #footer>
        <el-button @click="show=false" :disabled="busy">取消</el-button>
        <el-button type="primary" @click="submit" :loading="busy">{{action==='activate' ? (quote ? '确认激活' : '核对权益') : '确认'}}</el-button>
      </template>
    </el-dialog>
    <el-dialog :model-value="!!issued" title="请安全交付授权码" width="min(490px,94vw)" :close-on-click-modal="false" @close="issued=''">
      <el-input :model-value="issued" readonly @focus="$event.target.select()"/>
      <p>关闭后只显示末六位。遗失时可作废未激活码后重新发放。</p>
      <template #footer><el-button type="primary" @click="issued=''">已妥善保存</el-button></template>
    </el-dialog>
  </section>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import request from '../../api/request'
import { useUserStore } from '../../store/user'
import { formatExpiry } from './accountUsage.js'

const route = useRoute()
const base = '/v5/contracts'
const metrics = {Hours:'训练时长（卡时）', GB:'存储（GB）', Devices:'设备（台）', Streams:'应用（路）', Models:'模型（个）'}
const jobs = {manage:'客户、合同和收款', review:'独立复核'}
const columns = {opening:'期初总额', initialUsed:'期初占用', initialHeld:'期初预留', added:'新增额度', taken:'新增占用',
  released:'释放', closing:'期末总额', used:'已用', held:'预留', free:'剩余'}
const titles = {freeze:'争议冻结',correct:'更正并解冻',client:'客户档案', template:'保存客户套餐', create:'录入合同', pay:'登记线下收款', review:'复核收款与权益',
  issue:'确认发码', void:'作废未激活码', appointment:'任命运营岗位', activate:'激活授权'}
const statuses = {draft:'待收款', paid:'待复核', approved:'待发码', rejected:'已退回', issuing:'发码待确认', issued:'待激活',
  voiding:'作废待确认', voided:'已作废', activated:'已激活', disputed:'待核对'}
const options = ref({customers:[]}), org = ref(null), data = ref(null), error = ref(''), busy = ref(false)
const tab = ref('contracts'), report = ref(null), page = ref(1)
const month = ref(new Date(Date.now()+8*3600000).toISOString().slice(0,7))
const form = ref({}), quote = ref(null), issued = ref(''), show = ref(false), action = ref('')
const customer = computed(() => options.value.customers.find(c => c.id === org.value))
const can = role => data.value?.roles.includes(role)
const staff = computed(() => Object.keys(jobs).some(can))
const tone = s => s === 'activated' ? 'success' : ['rejected','disputed'].includes(s) ? 'danger' : 'info'
const quota = n => n === -1 ? '无限制' : n ?? '—'
const stamp = t => t ? new Date(t*1000).toLocaleString('zh-CN', {timeZone:'Asia/Shanghai', hour12:false}) : ''
const entitlement = limits => Object.keys(metrics).map(k => metrics[k] + ' ' + quota(limits[k])).join('、')
const rid = () => [...crypto.getRandomValues(new Uint8Array(16))].map(x => x.toString(16).padStart(2,'0')).join('')
const url = () => base + '/' + org.value
const store = useUserStore()
let generation = 0

async function run(fn) {
  if (busy.value) return
  const start = generation
  busy.value = true
  error.value = ''
  try {
    await fn()
  } catch (e) {
    if (start === generation) error.value = e.response?.data?.message || e.message || '暂时无法读取，请稍后重试'
  } finally {
    if (start === generation) busy.value = false
  }
}
async function read() {
  data.value = (await request.get(url())).data
}
async function readStatement(n) {
  report.value = null
  report.value = (await request.get(url() + '/statement', {params:{month:month.value,offset:(n-1)*100}, timeout:60000})).data
  page.value = n
}
function choose() {
  data.value = report.value = null
  tab.value = 'contracts'
  run(read)
}
function recheck() {
  run(async () => {
    await request.post(url() + '/recheck', {}, {timeout:60000})
    await read()
    if (tab.value === 'statement') await readStatement(1)
  })
}
function refresh() {
  run(async () => {
    await read()
    if (tab.value === 'statement') await readStatement(1)
  })
}
function switchTab(t) { if (t === 'statement') loadStatement(1) }
function loadStatement(n) { run(() => readStatement(n)) }
function download() {
  run(async () => {
    const file = await request.get(url() + '/statement', {params:{month:month.value,format:'csv'},responseType:'blob',timeout:60000})
    const a = document.createElement('a')
    a.href = URL.createObjectURL(file)
    a.download = '授权对账-' + org.value + '-' + month.value + '.csv'
    a.click()
    setTimeout(() => URL.revokeObjectURL(a.href), 1000)
  })
}
function open(name,row={}) {
  action.value = name
  form.value = {Months:12, Limits:{Hours:0,GB:0,Devices:0,Streams:0,Models:0}, purpose:'开通', roles:[],
    ...JSON.parse(JSON.stringify(row))}
  if (['freeze','correct'].includes(name)) form.value.reason = ''
  quote.value = null
  show.value = true
}
function loadTemplate(id) {
  const selected = data.value.templates.find(x => x.id === id)
  if (selected) Object.assign(form.value,{Months:selected.Months,Limits:{...selected.Limits}})
  else form.value.templateId = null
}
function submit() {
  run(async () => {
    const name = action.value
    const f = form.value
    const payload = Object.fromEntries(({
      freeze:['number','version','reason'], correct:['number','version','reason','reference'],
      issue:['number','version','handoverReason'], void:['number','version','reason','handoverReason'], pay:['number','version','proof'],
      review:['number','version','approved','reason'], appointment:['username','version','roles']
    }[name] || Object.keys(f)).map(k => [k,f[k]]))
    if (options.value.platform && ['review','issue','void'].includes(name)) payload.direct=true
    const endpoint = url()
    let result
    if (name === 'activate') {
      if (!quote.value) {
        const body = {Code:f.code,Request:rid(),Revision:data.value.account.Revision}
        const {data:offer} = await request.post(endpoint + '/quote',body)
        if (f.code === body.Code) quote.value = {...offer, body:{...body,Request:rid()}}
        return
      }
      result = await request.post(endpoint + '/activate',quote.value.body)
    } else {
      try {
        result = await request.post(endpoint + '/' + name,payload)
      } catch (e) {
        if (['issue','void'].includes(name)) {
          show.value = false
          await read()
        }
        throw e
      }
    }
    show.value = false
    if (result.data?.code) issued.value = result.data.code
    ElMessage.success('办理成功')
    await read()
    if (tab.value === 'statement') await readStatement(1)
  })
}
watch(show, value => {
  if (!value) {
    quote.value = null
    if (action.value === 'activate') form.value.code = ''
  }
})
watch([() => store.contextRevision, () => route.query.customer], () => {
  generation++
  options.value = {customers:[]}
  org.value = data.value = report.value = null
  issued.value = ''
  busy.value = show.value = false
  tab.value = 'contracts'
  run(async () => {
    options.value = (await request.get(base + '/options')).data
    const selected = route.query.customer
    org.value = selected == null ? options.value.customers[0]?.id
      : options.value.customers.find(c => String(c.id) === selected)?.id
    if (selected != null && !org.value) throw new Error('无权访问该客户，请重新选择客户')
    if (org.value) await read()
  })
}, {immediate:true})
</script>

<style scoped>
.contracts { padding: 20px; color: var(--el-text-color-primary); display:grid; min-width:0; gap:18px; grid-template-columns:minmax(0,1fr) }
.contracts header,.tools { display:flex; gap:12px; align-items:center; flex-wrap:wrap }
.contracts header { justify-content:space-between }
.contracts .tools :deep(.el-button + .el-button) { margin-left:0 }
h2,h3 { margin: 6px 0 10px; font-weight:600 }
p { color:var(--el-text-color-regular); line-height:1.7; margin:6px 0 12px; overflow-wrap:anywhere }
.meters,.pair { display:grid; grid-template-columns:repeat(auto-fit,minmax(155px,1fr)); gap:14px; margin-top:10px }
.pair { grid-template-columns:1fr 1fr; gap:0 14px }
.meters div { padding:16px; background:var(--el-fill-color-light); border-radius:8px }
.meters span,.meters small { font-size:13px; color:var(--el-text-color-secondary) }
.meters strong { display:block; margin:6px 0; font-size:22px; font-weight:600 }
.details { margin:10px 22px }
.contracts :deep(.el-pagination) { margin-top:16px }
@media (max-width:620px) { .contracts { padding:10px } .pair { grid-template-columns:1fr } }
</style>
