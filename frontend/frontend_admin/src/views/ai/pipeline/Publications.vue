<template>
  <main class="publish" v-loading="loading">
    <header>
      <div><h2>制作与发布应用</h2><p>选模板和模型 → 设置现场参数 → 测试效果 → 审核发布。发布不扣应用和模型授权。</p></div>
      <div class="actions">
        <el-select :model-value="pid" aria-label="客户项目" placeholder="选择客户项目" style="width:220px" @change="changeProject">
          <el-option v-for="p in projects" :key="p.id" :value="p.id" :label="p.name"/>
        </el-select>
        <el-button @click="go('aiApplications')">返回应用中心</el-button>
        <el-button v-if="canEdit" type="primary" @click="openWizard()">用模板制作</el-button>
      </div>
    </header>
    <el-alert v-if="notice" :title="notice" type="warning" :closable="false"/>
    <div class="actions" v-if="!createDialog&&canEdit&&(unfinished||wizardFailed)">
      <span>{{wizardStatus}}</span>
      <el-button link type="primary" @click="openWizard()">继续制作</el-button>
      <el-button v-if="wizardFailed" link @click="reloadWizard">重新加载草稿</el-button>
    </div>
    <el-empty v-if="!project" description="请选择一个有权限的客户项目"/>
    <div v-else class="workspace">
      <aside>
        <header><h3>应用版本</h3><el-button link @click="load(vid)">刷新</el-button></header>
        <el-input v-model.trim="filter" clearable placeholder="搜索应用名称或编号"/>
        <el-radio-group v-model="category" size="small" @change="filter=''">
          <el-radio-button value="all">全部</el-radio-button>
          <el-radio-button value="ready">已发布</el-radio-button>
          <el-radio-button value="draft">草稿与审核</el-radio-button>
        </el-radio-group>
        <button v-for="r in visibleVersions" :key="r.id" class="revision" :class="{chosen:r.id===vid}" @click="pick(r)">
          <strong>{{r.name}}</strong>
          <span><b>V{{r.version}} · #{{r.app}}</b><el-tag size="small" :type="r.digest&&r.active?'success':'info'">{{!r.active?'已停用':r.digest?'已发布':r.review?.state==='pending'?'待审核':'待发布'}}</el-tag></span>
        </button>
        <p v-if="!versions.length">此项目还没有自建应用版本。用模板开始制作，或在应用中心查看已收到的应用。</p>
        <p v-else-if="!visibleVersions.length">没有符合条件的版本。<el-button link type="primary" @click="filter='';category='all'">清空筛选</el-button></p>
      </aside>
      <section v-if="current&&!visibleVersions.includes(current)" class="intro">请从筛选结果选择版本，或清空筛选继续当前版本。</section>
      <div v-else-if="current" class="detail">
        <section>
          <header>
            <div><h3>{{current.name}} · V{{current.version}}</h3>
              <el-tag v-if="contract.sop" size="small" type="primary">包装齐套 SOP</el-tag>
              <p>{{manifest?.chip||'待核对适配设备'}}　·　摄像头在盒子上选择</p>
            </div>
            <div class="actions">
              <el-select v-if="manifest?.graph?.nodes?.length&&user.hasPerm('ai:pipeline:list')" v-model="focusNode" aria-label="要定位的编排节点" placeholder="定位到节点" style="width:186px">
                <el-option v-for="n in manifest.graph.nodes" :key="n.id" :value="n.id" :label="titles[n.type]+' · '+n.id"/>
              </el-select>
              <el-button v-if="user.hasPerm('ai:pipeline:list')" @click="advanced()">高级节点编排</el-button>
              <el-button v-if="current.digest && canDeliver" type="primary" :disabled="!ready" @click="go('edgeDeploy',{customer:project.org,app:manifest.app,version:current.version})">下发到盒子</el-button>
            </div>
          </header>
          <el-alert v-for="issue in report?.issues" :key="issue" :title="issue" type="warning" :closable="false" show-icon/>
          <div v-if="report?.issues.length" class="actions">
            <template v-for="(action,i) in report.actions" :key="i">
              <el-button v-if="action.kind==='build'&&user.hasPerm('ai:training:list')" link type="primary"
                 @click="go('aiBuilds',{model:action.model})">核对并补构建 · 模型 #{{action.model}}</el-button>
              <el-button v-if="action.kind==='grant'&&user.hasPerm('ai:resource:list')" link type="primary"
                 @click="go('resources',{kind:'model'})">核对模型授权 · {{action.node}}</el-button>
              <el-button v-if="action.kind==='edit'&&user.hasPerm('ai:pipeline:list')" link type="primary"
                 @click="advanced(action.node)">{{action.node?'检查节点 '+action.node:'检查编排与适配'}}</el-button>
            </template>
          </div>
          <template v-if="manifest">
            <p>包含 {{manifest.models.length}} 个模型，各应用共用同一模型只计一次。可以在盒端单独调整 {{editableCount}} 项参数。</p>
            <details><summary>编排图与模型详情</summary>
            <div class="diagram">
              <svg :width="diagram.width" :height="diagram.height" role="img" aria-label="编排分支">
                <defs><marker id="tip" markerWidth="8" markerHeight="8" refX="7" refY="3" orient="auto"><path d="M0,0 L7,3 L0,6" fill="#8ba1bc"/></marker></defs>
                <path v-for="(line,i) in diagram.lines" :key="i" :d="line" fill="none" stroke="#8ba1bc" stroke-width="1.5" marker-end="url(#tip)"/>
                <g v-for="n in diagram.nodes" :key="n.id" :transform="'translate('+n.x+','+n.y+')'">
                  <rect width="124" height="52" rx="7" fill="var(--el-bg-color)" stroke="var(--el-border-color)"/>
                  <text x="62" y="21" text-anchor="middle" font-size="13" fill="var(--el-text-color-primary)">{{titles[n.type]}}</text>
                  <text x="62" y="39" text-anchor="middle" font-size="11" fill="var(--el-color-primary)">{{n.id.slice(0,16)}}</text>
                </g>
              </svg>
            </div>
            <h4>模型依赖 · {{manifest.models.length}} 个授权标识</h4>
            <div v-for="m in manifest.dependencies" :key="m.id" class="model">
              <b>{{m.model}} · V{{m.version}}　构建 #{{m.build}}</b><el-tag type="success" size="small">{{m.precision}} 已校验</el-tag>
              <p>{{m.decoder}} · {{m.input.join(' × ')}} · {{m.labels.join(' / ')}}</p>
              <small>BMODEL　{{m.bmodel}}</small><small>ONNX　{{m.digest}}</small>
            </div>
            <p v-if="manifest.review">复核模型 · {{manifest.review.vlm}} · V{{manifest.review.version}} · 单独占用模型授权，同一模型跨应用复用。</p>
            <p v-if="report?.capabilities">{{report.capabilities.name}} · {{report.capabilities.chip}} · {{report.capabilities.uses.join(' / ')}} <template v-if="report.capabilities.minimum">· 盒端 ≥ {{report.capabilities.minimum}}</template></p>
            </details>
          </template>
        </section>
        <section v-if="fields">
          <header><h3>{{contract.sop?'工序与现场参数':'现场参数'}}</h3>
            <small v-if="!locked">{{saveStatus}}
              <el-button v-if="saveStatus.includes('失败')" link type="primary" @click="flushFields">重试</el-button>
              <el-button v-if="issue||saveStatus.includes('刷新')||saveStatus.includes('失败')" link type="primary" @click="discardLocal">放弃本地更改并刷新</el-button>
            </small>
          </header>
          <p v-if="current.review">提交人 #{{current.review.actor}} · {{pending?'待其他管理员审核':current.review.state==='approved'?'审核通过':current.review.state==='rejected'?'已退回':'已撤回'}} {{current.review.note}}</p>
          <div v-if="!contract.sop && (reviewers.length || contract.verification)" class="visual-review">
            <el-switch :model-value="!!contract.verification" :disabled="locked" active-text="用 VLM 复核候选告警" @change="toggleReview"/>
            <template v-if="contract.verification">
              <p>专用模型先在盒端检测。命中告警规则后，现场须明确授权，才能向指定节点发送画面。需盒端 7.10.0 及以上。断网或超时无法完成复核。</p>
              <el-select :model-value="contract.verification.digest" :disabled="locked" aria-label="复核模型" @change="setReviewer">
                <el-option v-for="item in reviewers" :key="item.digest" :value="item.digest" :label="item.vlm+' · V'+item.version"/>
              </el-select>
              <el-input v-model="contract.verification.question" aria-label="复核问题" :disabled="locked" maxlength="240" show-word-limit placeholder="例如，画面中是否有人进入警戒区？"/>
              <el-checkbox v-model="contract.verification.editable" :disabled="locked">允许现场按任务修改复核问题</el-checkbox>
              <p>图片试验只验证本地检测和告警规则，视觉复核请在已授权的现场任务中验证。</p>
            </template>
          </div>
          <PackingSop v-if="contract.sop" v-model="contract.sop" :project="pid" :sources="manifest?.dependencies||models.filter(m=>current?.detectors?.includes(m.id))" :labels="sopLabels" :locked="locked"/>
          <p>可调项由每个任务单独保存。关闭开关后，盒子只能使用云端默认值。</p>
          <p v-if="!contract.sop">提高置信度可减少误报，也可能漏检。告警间隔限制同一任务重复提醒的频率。自定义区域请保留常规默认值，并允许现场绘制多边形。</p>
          <details v-if="!contract.sop" :open="!!fields.Advanced"><summary>更多规则</summary>
          <p>勾选需要启用的规则。连续帧与持续时间同时满足才会告警，命中中断或采样间隔超过 2 秒时重新累计。</p>
          <details class="rule-help"><summary>查看规则含义和调整建议</summary>
            <p v-for="(hint,k) in tips" :key="k"><b>{{extra[k][0]}}</b>　{{hint}}</p>
          </details>
          <el-checkbox v-for="(v,k) in extra" :key="k" :disabled="locked" :model-value="!!fields.Advanced?.[k]" @change="toggleRule(k,$event)">{{v[0]}}</el-checkbox>
          </details>
          <div ref="fieldTable" class="scroll">
            <table>
              <thead><tr><th>参数</th><th>默认值</th><th>允许范围</th><th>现场可调</th></tr></thead>
              <tbody>
                <tr v-for="(name,k) in allowedNumeric" :key="k" :data-field="k" :class="{fault:invalidField?.key===k}" @focusin="selectFieldNode(k)"><td>{{name}}</td>
                  <td><el-input-number v-model="fields[k].Default" :aria-label="name+'默认值'" :disabled="locked" :controls="false" :precision="0"/></td>
                  <td><el-input-number v-model="fields[k].Min" :disabled="locked" :controls="false" :precision="0"/> 至
                    <el-input-number v-model="fields[k].Max" :disabled="locked" :controls="false" :precision="0"/></td>
                  <td><el-switch v-model="fields[k].Editable" :disabled="locked"/></td></tr>
                <tr v-for="(rule,k) in fields.Advanced" :key="k" :data-field="k" :class="{fault:invalidField?.key===k}" @focusin="selectFieldNode(k)"><td>{{extra[k][0]}}</td>
                  <td><el-input-number v-model="rule.Default" :disabled="locked" :min="rule.Min" :max="rule.Max" :controls="false" :precision="0"/></td>
                  <td><el-input-number v-model="rule.Min" :disabled="locked" :min="extra[k][1]" :max="rule.Max" :controls="false" :precision="0"/> 至
                    <el-input-number v-model="rule.Max" :disabled="locked" :min="rule.Min" :max="extra[k][2]" :controls="false" :precision="0"/></td>
                  <td><el-switch v-model="rule.Editable" :disabled="locked"/></td></tr>
                <tr v-if="!contract.sop" data-field="Region" :class="{fault:invalidField?.key==='Region'}" @focusin="selectFieldNode('Region')"><td>检测区域</td>
                  <td><el-select v-model="fields.Region.Default" :disabled="locked" style="width:112px"><el-option v-for="k in fields.Region.Options" :key="k" :value="k" :label="regions[k]"/></el-select></td>
                  <td><el-select multiple collapse-tags collapse-tags-tooltip v-model="fields.Region.Options" :disabled="locked" style="width:200px">
                    <el-option v-for="(name,k) in regions" :key="k" :value="k" :label="name"/></el-select></td>
                  <td><el-switch v-model="fields.Region.Editable" :disabled="locked"/></td></tr>
              </tbody>
            </table>
          </div>
          <p v-if="issue" class="invalid" role="alert">{{issue}} <el-button v-if="invalidField" type="danger" link @click="locateField">定位错误字段</el-button></p>
          <template v-if="manifest && user.hasPerm('ai:pipeline:edit')">
            <RuleCheck v-if="!issue&&!contract.sop" :key="current.id" :project="pid" :graph="manifest.graph" :dependencies="manifest.dependencies" :titles="titles" :fields="fields"/>
            <p v-if="contract.sop">图片可检查模型类别和置信度。完整工序需在 7.7.0 或更新的盒端使用连续画面试跑。</p>
            <div v-for="m of manifest.dependencies" :key="m.id">
              <b>检查模型效果 · {{m.labels.join(' / ')}}</b>
              <SampleCheck v-if="!issue" :project="pid" :model="m.id" :confidence="fields.Confidence.Default"/>
            </div>
          </template>
          <details v-if="report?.digest"><summary>查看预检摘要</summary><small>SHA-256　{{report.digest}}</small></details>
          <header class="bottom">
            <el-tag :type="ready?'success':'warning'">{{ready?(current.digest?'已发布 · 依赖有效':'预检通过'):report?.issues.length?'预检未通过':'请重新预检'}}</el-tag>
            <div class="actions">
              <el-button :type="!ready?'primary':'default'" :disabled="!!issue||checking" :loading="checking" @click="check">重新预检</el-button>
              <template v-if="canEdit&&!current.digest">
                <template v-if="pending">
                  <el-button v-if="current.review.mine" @click="decide('withdraw')">撤回送审</el-button>
                  <template v-else-if="!user.customer||user.customer.manager">
                    <el-button @click="decide('reject')">退回修改</el-button>
                    <el-button type="primary" :disabled="!publishable" @click="publish">审核并发布</el-button>
                  </template>
                </template>
                <template v-else>
                  <el-button v-if="!user.customer?.manager||current.review" type="primary" :disabled="!ready" @click="decide('submit')">提交审核</el-button>
                  <el-button v-if="direct&&!current.review" :disabled="!publishable" @click="publish">{{user.customer?.manager?'发布企业应用':'平台直接发布'}}</el-button>
                </template>
              </template>
              <el-button v-if="canEdit&&current.digest&&user.hasPerm('ai:pipeline:list')" @click="advanced()">编辑并保存新版本</el-button>
            </div>
          </header>
        </section>
      </div>
      <section v-else class="intro">
        <h3>{{canEdit?'从模型制作应用':'查看应用版本'}}</h3>
        <p>已训练的模型可按包装齐套 SOP、目标检测、越线、聚集或计数模板制作应用。摄像头留到盒端配置。</p>
        <el-button v-if="!models.length&&user.hasPerm('ai:training:list')" type="primary" @click="go('aiBuilds')">去训练或构建模型</el-button>
        <el-button v-else-if="canEdit" type="primary" @click="openWizard()">选择模板与模型</el-button>
        <p v-if="!canEdit">需要制作权限时，请联系项目管理员。</p>
      </section>
    </div>
    <el-dialog v-model="createDialog" title="用模板制作应用" width="min(610px,94vw)" align-center :close-on-click-modal="false">
      <div class="actions" v-if="wizardStatus"><small role="status">{{wizardStatus}}</small>
        <el-button v-if="wizardFailed" link @click="flushWizard">重试</el-button>
        <el-button v-if="wizardFailed" link @click="reloadWizard">重新加载草稿</el-button>
      </div>
      <el-form label-position="top" :disabled="loading">
        <el-form-item label="1　选择业务目标">
          <div class="goals">
            <button v-for="item in presets" :key="item.id" :aria-pressed="preset===item.id" type="button"
              @click="choosePreset(item)"><b>{{item.title}}</b><span>{{item.hint}}</span></button>
          </div>
        </el-form-item>
        <div v-if="preset==='packing'" class="packing-note">
          <b>开箱入位 → 主件 → 配件和说明书 → 合盖 → 贴标 → 出件</b>
          <p>单摄像头、单工位、一次一件。请选能区分开箱、合盖、主件、配件包、说明书、标签和空槽的同一模型。下一步可设置顺序、时限和类别对应关系。</p>
          <p v-if="badPackingModel" class="invalid" role="alert">当前模型不足 7 个不同类别，请重新选择或补充工位样本并训练。</p>
        </div>
        <el-form-item v-if="models.length" label="2　绑定检测模型">
          <el-select v-model="model" filterable placeholder="选择已构建的项目模型">
            <el-option v-for="m in models" :key="m.id" :value="m.id" :label="(m.source?m.source+' · ':'')+(m.name?m.name+' · ':'')+m.labels.join(' / ')+' · V'+m.version+' · 构建 #'+m.build+(m.expires?' · 授权至 '+new Date(m.expires).toLocaleString():'')"/>
          </el-select>
        </el-form-item>
        <el-form-item v-if="models.length" label="3　应用名称"><el-input v-model.trim="name" maxlength="80" placeholder="例如，包装一号工位"/></el-form-item>
        <p v-if="models.length">保存为待发布版本，下一步可调整默认值、选择现场可改参数和测试图片。</p>
      </el-form>
      <el-alert v-if="notice" :title="notice" type="warning" :closable="false"/>
      <el-alert v-else-if="!models.length" title="没有可用的盒子模型，请先训练或将已有模型构建为 BM1684X 版本。" type="info" :closable="false"/>
      <template #footer><div class="actions">
        <el-button @click="createDialog=false">取消</el-button>
        <el-button v-if="(!models.length||notice||badPackingModel)&&user.hasPerm('ai:training:list')" @click="go('aiBuilds',{model:requestedModel})">前往构建</el-button>
        <el-button v-if="models.length&&user.hasPerm('ai:pipeline:list')" :loading="loading" :disabled="!model||!name.trim()||badPackingModel" @click="create(true)">保存并进入高级编排</el-button>
        <el-button v-if="models.length" type="primary" :loading="loading" :disabled="!model||!name.trim()||badPackingModel" @click="create(false)">下一步 · 设置规则</el-button>
      </div></template>
    </el-dialog>
  </main>
</template>
<script setup>
import {preferredProject, rememberProject} from '../projects/history.js'
import {draftKey,readDraft,writeDraft,requestedItem,presets,presetFields} from './authoring.js'
import {useWizardDraft} from './useWizardDraft.js'
import RuleCheck from './RuleCheck.vue'
import SampleCheck from './SampleCheck.vue'
import PackingSop from './PackingSop.vue'
import {timeIssue,versionDraft} from './packingSop.js'
import {ref,computed,onMounted,watch} from 'vue'
import {canPublish} from './publicationAccess.js'
import {useRoute,useRouter,onBeforeRouteLeave,onBeforeRouteUpdate} from 'vue-router'
import {ElMessage,ElMessageBox} from 'element-plus'
import request from '../../../api/request'
import {useUserStore} from '../../../store/user'
const user=useUserStore(),router=useRouter(),route=useRoute()
const pid=ref(),vid=ref(),projects=ref([]),models=ref([]),versions=ref([]),loading=ref(false)
const requestedModel=ref(),saveStatus=ref(''),checking=ref(false),notice=ref(''),filter=ref(''),category=ref('all'),preset=ref('detect')
const createDialog=ref(false),name=ref('目标检测'),model=ref(),contract=ref(),report=ref(),snapshot=ref('')
const fields=computed(()=>contract.value?.fields)
const reviewers=ref([])
function toggleReview(enabled){
  if(enabled && reviewers.value.length)contract.value.verification={...reviewers.value[0],question:'画面中是否出现需要告警的目标？',editable:false}
  else delete contract.value.verification
}
function setReviewer(digest){
  const model=reviewers.value.find(item=>item.digest===digest)
  if(model)Object.assign(contract.value.verification,model)
}
const reviewIssue=computed(()=>{
  const v=contract.value?.verification
  if(!v)return ''
  if(!reviewers.value.some(item=>item.digest===v.digest))return '复核模型不可用，请重新选择或关闭复核。'
  if(!v.question?.trim()||v.question.length>240||/[\r\n]/.test(v.question))return '复核问题须为 1 至 240 字的单行文本。'
  return ''
})
const badPackingModel=computed(()=>preset.value==='packing' && !!model.value &&
  new Set(requestedItem(models.value,model.value)?.labels||[]).size<7)
const titles={'source.rtsp':'摄像头输入','detect.yolo':'目标检测','logic.alert':'告警判断','logic.classes':'类别过滤','track.bytetrack':'目标跟踪','sink.db':'事件记录','sink.overlay':'画面叠加'}
const numeric={Confidence:'置信度（%）',Interval:'告警间隔（秒）'}
const allowedNumeric=computed(()=>contract.value?.sop?{Confidence:numeric.Confidence}:numeric)
const regions={full:'全画面',left:'左半区',right:'右半区',top:'上半区',bottom:'下半区',polygon:'自定义多边形'}
const extra={MinFrames:['连续帧（帧）',1,300,1],Duration:['持续时间（秒）',0,3600,0],MinObjects:['最少目标（个）',1,300,1],TrackAge:['轨迹保留（帧）',1,300,15],LineY:['水平线高度（%）',0,100,50],MinArea:['最小面积（%）',0,100,0],Mode:['规则模式',1,4,1]}
const tips={
  Mode:'1 常规检测，2 越过水平线，3 聚集，4 目标计数。按业务选一种。若现场只需调整阈值，请关闭模式的现场可调开关。',
  MinFrames:'需要连续命中的帧数。偶发误报可调高。越线通常只在跨线瞬间命中，建议保留 1 帧。',
  Duration:'从首帧命中起计时。短暂经过不需提醒时可调高。瞬时越线建议保留 0 秒。',
  MinObjects:'同一帧至少需要几个符合条件的目标。聚集模式最低 2 个，人数误报多时可提高。',
  TrackAge:'同类目标短时消失后仍保留轨迹的帧数。遮挡多可提高，不同目标被误认成同一个时调低。',
  LineY:'越线模式下，从画面顶部向下计算水平线的位置。50% 为画面中央，目标中心跨线时触发。请按出入口高度调整。',
  MinArea:'目标框占整幅画面的面积下限。远处小目标造成误报时可提高，小目标漏检时降低。'
}
function toggleRule(k,on){
  const f=fields.value
  if(!on){delete f.Advanced[k];if(!Object.keys(f.Advanced).length)delete f.Advanced;return}
  f.Advanced??={}
  const [,Min,Max,Default]=extra[k]
  f.Advanced[k]={Min,Max,Default,Editable:true}
}
const project=computed(()=>projects.value.find(p=>p.id===pid.value))
const current=computed(()=>versions.value.find(r=>r.id===vid.value))
const canEdit=computed(()=>project.value?.manage&&user.hasPerm('ai:pipeline:edit'))
const visibleVersions=computed(()=>versions.value.filter(r=>{
  if(category.value==='draft'&&r.digest||category.value==='ready'&&!r.digest)return false
  return (r.name+' #'+r.app).toLowerCase().includes(filter.value.toLowerCase())
}))
const editableCount=computed(()=>Object.values({...fields.value,...fields.value?.Advanced}).filter(f=>f.Editable===true).length+(contract.value?.verification?.editable?1:0))
const focusNode=ref(), fieldTable=ref()
function selectFieldNode(key){
  const kind=['MinFrames','Duration','Interval'].includes(key)?'logic.alert':'detect.yolo'
  const rows=manifest.value?.graph.nodes||[]
  if(!rows.some(n=>n.id===focusNode.value&&n.type===kind))focusNode.value=rows.find(n=>n.type===kind)?.id
}
function locateField(){
  const field=invalidField.value
  if(!field)return
  const row=fieldTable.value?.querySelector('[data-field="'+field.key+'"]')
  row?.scrollIntoView({behavior:'smooth',block:'center'})
  row?.querySelectorAll('input')[field.index]?.focus({preventScroll:true})
}
const issue=computed(()=>invalidField.value?.message||timeIssue(contract.value?.sop)||reviewIssue.value)
const invalidField=computed(()=>{
  const f=fields.value
  if(!f)return ''
  for(const [k,label] of Object.entries({...numeric,...Object.fromEntries(Object.keys(f.Advanced||{}).map(k=>[k,extra[k][0]]))})){
    const {Min,Max,Default}=f[k]||f.Advanced[k]
    const [,low,high]=extra[k]||[null,k==='Confidence'?1:0,k==='Confidence'?100:86400]
    if(![Min,Max,Default].every(Number.isInteger)||Min<low||Max>high||Default<Min||Default>Max)
      return {key:k,index:!Number.isInteger(Min)||Min<low||Min>high?1:!Number.isInteger(Max)||Max>high||Max<Min?2:0,
        message:label+'范围必须在 '+low+' 至 '+high+' 之间，默认值须在范围内。'}
  }
  if(!f.Region.Options.includes(f.Region.Default)||f.Region.Default==='polygon'||(!f.Region.Editable&&f.Region.Options.includes('polygon')))
    return {key:'Region',index:0,message:'请选普通区域作为默认值。允许多边形时需打开现场可调。'}
  return ''
})
const canDeliver=computed(()=>project.value?.manage&&user.hasPerm('ai:edge:deliver')&&user.hasPerm('ai:edge:list'))
const direct=ref(false)
const pending=computed(()=>current.value?.review?.state==='pending')
const locked=computed(()=>pending.value||!!current.value?.digest||!canEdit.value)
const manifest=computed(()=>report.value?.manifest)
const sopLabels=computed(()=>manifest.value?.dependencies[0]?.labels||
  requestedItem(models.value,current.value?.model)?.labels||[])
const ready=computed(()=>manifest.value&&!report.value.issues.length&&snapshot.value===JSON.stringify(contract.value))
const publishable=computed(()=>canPublish(current.value,canEdit.value,direct.value,ready.value))
const path=()=>'/ai/projects/'+pid.value+'/publications'
const go=(target,extra={})=>router.push({name:target,query:{project:pid.value,...extra}})
const diagram=computed(()=>{
  const {nodes,edges}=manifest.value.graph
  const positions=new Map(), rows=[]
  for(const node of nodes){
    const col=Math.max(0,...edges.filter(e=>e[1]===node.id).map(e=>positions.get(e[0]).col+1))
    const row=rows[col]||0
    rows[col]=row+1
    positions.set(node.id,{...node,col,x:10+col*166,y:row*72+10})
  }
  const height=Math.max(...rows)*72
  for(const n of positions.values())n.y+=(height-rows[n.col]*72)/2
  const lines=edges.map(([a,b])=>{
    const s=positions.get(a),t=positions.get(b)
    return 'M'+(s.x+124)+' '+(s.y+26)+' C'+(s.x+150)+' '+(s.y+26)+' '+(t.x-26)+' '+(t.y+26)+' '+t.x+' '+(t.y+26)
  })
  return {width:rows.length*166-20,height,nodes:[...positions.values()],lines}
})
const key=id=>draftKey(user,pid.value,id)
const fieldStamp=r=>JSON.stringify([r.generation,r.fields,r.review?.state,r.review?.digest,...(r.sop?[r.sop]:[]),...(r.verification?[r.verification]:[])])
let saveTimer, saving
async function flushFields(){
  clearTimeout(saveTimer)
  while(saving){if(!await saving)return false}
  if(locked.value||!current.value||!fields.value)return true
  const row=current.value, value=JSON.stringify(contract.value)
  if(value===JSON.stringify(versionDraft(row)))return true
  if(issue.value){ElMessage.warning(issue.value);return false}
  const payload=JSON.parse(value)
  saveStatus.value='正在保存参数…'
  saving=request.put(path()+'/'+row.id+'/draft',{generation:row.generation??0,...payload}).then(({data})=>{
    row.generation=data.generation
    Object.assign(row,{verification:null},payload)
    const changed=JSON.stringify(contract.value)!==value
    writeDraft(key(row.id),changed?{stamp:fieldStamp(row),...contract.value}:null)
    saveStatus.value=changed?'参数有更改':'参数已自动保存到项目'
    return true
  }).catch(e=>{
    saveStatus.value=e.response?.status===409?'其他窗口已修改或已送审，请核对后刷新':'草稿保存失败，请检查网络后重试'
    return false
  }).finally(()=>{saving=null})
  return await saving && (value===JSON.stringify(contract.value) || flushFields())
}
const {sync:syncWizard,flush:flushWizard,status:wizardStatus,value:unfinished,generation:wizardGeneration,
  failed:wizardFailed,reset:resetWizard}=useWizardDraft({path,key,canEdit,createDialog,name,model,preset})
onBeforeRouteLeave(async()=>await flushWizard()&&await flushFields())
onBeforeRouteUpdate(async to=>{
  if(to.query.project==null||String(pid.value)===String(to.query.project))return true
  return await flushWizard()&&await flushFields()
})
async function reloadWizard(){
  if(!await ElMessageBox.confirm('将放弃当前标签页未同步的向导内容，并重新读取项目草稿。','重新加载草稿').catch(()=>false))return
  createDialog.value=false
  resetWizard()
  await load(vid.value)
  openWizard()
}
watch(contract, f=>{
  if(locked.value||!f||!current.value)return
  const changed=JSON.stringify(versionDraft(current.value))!==JSON.stringify(f)
  const saved=writeDraft(key(vid.value),changed?{stamp:fieldStamp(current.value),...f}:null)
  clearTimeout(saveTimer)
  saveStatus.value=!changed?'':saved?'本地草稿待同步':'浏览器未能保存草稿，请勿关闭页面'
  if(changed&&!issue.value)saveTimer=setTimeout(flushFields,600)
},{deep:true,flush:'sync'})
function choosePreset(item){
  if(!name.value||presets.some(p=>p.title===name.value))name.value=item.title
  preset.value=item.id
}
function openWizard(requested){
  notice.value=''
  const draft=unfinished.value
  preset.value=presets.find(p=>p.id===draft?.preset)?.id||'detect'
  name.value=typeof draft?.name==='string'?draft.name:'目标检测'
  const expected=requested??draft?.model
  requestedModel.value=expected
  model.value=expected!=null?requestedItem(models.value,expected)?.id:models.value.length===1?models.value[0].id:undefined
  if(expected!=null&&!model.value)notice.value='原模型没有可用的项目构建。请检查权限或前往构建，也可以明确选择其他模型。'
  createDialog.value=true
}
let checkSeq=0,loadSeq=0
async function check(){
  if(!vid.value||issue.value||!await flushFields())return
  const value=JSON.stringify(contract.value),id=vid.value,seq=++checkSeq
  checking.value=true;report.value=null
  try{
    const {data}=await request.post(path()+'/'+id+'/check',JSON.parse(value),{timeout:40000})
    if(seq===checkSeq&&id===vid.value){snapshot.value=value;report.value=data}
  }finally{if(seq===checkSeq)checking.value=false}
}
async function discardLocal(){
  if(!await ElMessageBox.confirm('保留云端最新参数，放弃此标签页尚未同步的调整？','刷新应用版本').catch(()=>false))return
  contract.value=JSON.parse(JSON.stringify(versionDraft(current.value)))
  writeDraft(key(vid.value),null)
  await load(vid.value)
}
async function pick(r,loaded=false){
  if(!loaded&&!await flushFields())return
  checkSeq++;checking.value=false;saveStatus.value='';notice.value=''
  focusNode.value=undefined
  vid.value=r?.id
  const saved=r&&!locked.value?readDraft(key(r.id)):null
  const f=saved?.fields
  const origin=r&&saved?.fromVersion&&versions.value.find(other=>other.id===saved.fromVersion&&other.app===r.app)
  const valid=f?.Confidence&&f.Interval&&Array.isArray(f.Region?.Options)&&
    !!saved.sop===!!r.sop&&(!saved.sop||saved.sop.labels)&&
    Object.keys(f.Advanced||{}).every(k=>Object.hasOwn(extra,k))&&
    (saved.stamp===fieldStamp(r)||(origin&&!r.review&&!r.generation))
  contract.value=r?JSON.parse(JSON.stringify(versionDraft(valid?saved:r))):null
  report.value=null
  if(r){
    if(route.name==='publications')router.replace({name:'publications',query:{project:pid.value,version:r.id}})
    await check()
  }
}
async function load(id){
  if(!pid.value||!await flushWizard()||!await flushFields())return
  loading.value=true
  const seq=++loadSeq
  try{
    const {data}=await request.get(path())
    if(seq!==loadSeq)return
    syncWizard(data.wizard)
    versions.value=data.versions
    direct.value=data.direct
    reviewers.value=data.reviewers||[]
    models.value=data.models
    const row=id!=null?requestedItem(versions.value,id):versions.value[0]
    await pick(row,true)
    if(id!=null&&!row) notice.value='目标应用版本不属于此项目或已失效。请重新选择。'
  }finally{if(seq===loadSeq)loading.value=false}
}
async function changeProject(next){
  if(!await flushWizard()||!await flushFields())return
  pid.value=next
  versions.value=[];models.value=[];reviewers.value=[];report.value=null;contract.value=null
  filter.value='';category.value='all'
  rememberProject(user,pid.value,0)
  const creating=route.query.create==='1'
  router.replace({query:{project:pid.value}})
  return load().then(()=>{if(creating&&canEdit.value)openWizard()})
}
async function advanced(node=focusNode.value){
  if(!current.value||!await flushFields())return
  return go('aiPipeline',{app:current.value.app,version:vid.value,from:'wizard',node})
}
async function create(openAdvanced){
  if(!requestedItem(models.value,model.value)||!canEdit.value||loading.value||badPackingModel.value)return
  if(!await flushWizard()||!await flushFields())return
  loading.value=true
  try{
    const {data}=await request.post(path()+'/indicator',{name:name.value,model:model.value,preset:preset.value,wizardGeneration:wizardGeneration.value})
    createDialog.value=false;category.value='all';filter.value=''
    resetWizard()
    await load(data)
    if(data!==vid.value)return
    if(!current.value?.generation&&preset.value!=='detect'){
      contract.value.fields=presetFields(fields.value,preset.value)
      await check()
    }
    if(openAdvanced)await advanced()
    else ElMessage.success('已保存待发布版本，请核对现场参数和效果')
  }finally{loading.value=false}
}
async function decide(action){
  const id=vid.value
  const body={action,digest:current.value.review?.digest}
  if(action==='submit'){
    if(!await flushFields()||!ready.value||vid.value!==id)return
    Object.assign(body,{...contract.value,digest:report.value.digest,generation:current.value.generation})
  }else{
    body.note=(await ElMessageBox.prompt('请填写原因',action==='reject'?'退回修改':'撤回送审').catch(()=>null))?.value
    if(!body.note?.trim())return
  }
  loading.value=true
  try{
    await request.post(path()+'/'+id+'/review',body,{timeout:40000})
    writeDraft(key(id),null)
    await load(id)
  }finally{loading.value=false}
}
async function publish(){
  if(!publishable.value||!await flushFields())return
  const projectId=pid.value, versionId=vid.value, digest=report.value.digest
  const ok=await ElMessageBox.confirm('发布后此版本的编排、依赖与参数不可更改。需要调整时请保存新版本。','发布 '+current.value.name+' V'+current.value.version).catch(()=>false)
  if(!ok)return
  if(projectId!==pid.value || versionId!==vid.value || !publishable.value || digest!==report.value.digest){
    ElMessage.warning('应用版本或预检结果已更新，请重新确认')
    return
  }
  loading.value=true
  try{
    await request.post(path()+'/'+versionId+'/publish',{...contract.value,digest,generation:current.value.generation},{timeout:40000})
    writeDraft(key(versionId),null);category.value='all'
    ElMessage.success('应用版本已发布，可以下发到盒子')
    await load(vid.value)
  }finally{loading.value=false}
}
onMounted(async()=>{
  projects.value=(await request.get('/ai/projects/publication-projects')).data.filter(p=>p.org)
  pid.value=(route.query.project!=null?requestedItem(projects.value,route.query.project):preferredProject(user,projects.value))?.id
  if(!pid.value)return
  rememberProject(user,pid.value,0)
  const {model:requested,version,create}=route.query
  await load(version)
  if(requested!=null||create==='1'){
    if(canEdit.value)openWizard(requested)
    else notice.value='当前账号没有制作权限，请联系项目管理员。'
  }
})
</script>
<style scoped>
.visual-review{display:grid;gap:10px;padding:12px 16px;border-radius:10px;background:var(--el-fill-color-light);margin:12px 0}
.visual-review p{margin:0;line-height:1.7}
tr.fault{background:var(--el-color-danger-light-9);outline:1px solid var(--el-color-danger);outline-offset:-1px}
.publish{max-width:1500px;margin:auto;padding:16px;color:var(--el-text-color-primary)}
header,.actions,.revision span,.model{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
header,.revision span{justify-content:space-between}
.actions .el-button{margin:0}
h2,h3,h4{margin:0}h2{font-size:22px}h3{font-size:17px}h4{margin-top:16px}
p,small,li{font-size:13px;line-height:1.7;color:var(--el-text-color-secondary);margin:6px 0;overflow-wrap:anywhere}
.workspace{display:grid;grid-template-columns:250px minmax(0,1fr);gap:18px;margin-top:18px;align-items:start}
aside,section{background:var(--el-bg-color);border:1px solid var(--el-border-color-light);border-radius:12px;padding:20px}
.revision{border:1px solid var(--el-border-color-light);width:100%;background:transparent;color:inherit;border-radius:8px;cursor:pointer;text-align:left;padding:13px;margin:7px 0}
.revision strong{display:block;margin-bottom:8px;overflow-wrap:anywhere;font-size:15px}
.revision span{color:var(--el-text-color-secondary);font-size:12px}
.revision.chosen,.revision:hover{border-color:var(--el-color-primary);background:var(--el-color-primary-light-9)}
.detail{display:grid;gap:16px;min-width:0}.detail section{min-width:0}
.model{padding:14px;background:var(--el-fill-color-light);border-radius:8px;gap:6px;margin:12px 0}
.model p,small{width:100%;display:block;margin:0;font-size:12px}
small{font-family:monospace}
.scroll,.diagram{overflow:auto}.diagram{background:var(--el-fill-color-light);border-radius:8px;margin:14px 0}
.diagram svg{display:block;margin:auto}
table{width:100%;min-width:590px;border-collapse:collapse;font-size:14px;text-align:left;margin-bottom:12px}
td,th{padding:10px 6px;border-bottom:1px solid var(--el-border-color-light)}
td .el-input-number{width:80px}
.bottom{margin-top:14px}.intro{padding:30px}.intro li{font-size:15px;margin:14px 0}
details{margin:12px 0}summary{font-size:14px;color:var(--el-color-primary);cursor:pointer}
aside .el-radio-group{display:flex;margin:10px 0}aside :deep(.el-radio-button__inner){padding:7px}
.invalid{color:var(--el-color-danger)}
.goals{display:grid;grid-template-columns:1fr 1fr;gap:10px;width:100%}
.goals button:first-child{grid-column:1/-1}
.packing-note{margin:0 0 14px;background:var(--el-fill-color-light);padding:13px;border-radius:8px;font-size:13px;line-height:1.6}
.goals button{font:inherit;line-height:1.5;cursor:pointer;text-align:left;color:inherit;border:1px solid var(--el-border-color);padding:12px;border-radius:8px;background:transparent}
.goals button[aria-pressed=true]{border-color:var(--el-color-primary);background:var(--el-color-primary-light-9)}
.goals span{display:block;font-size:13px;color:var(--el-text-color-secondary)}
.publish :deep(.el-dialog){max-height:92dvh;display:flex;flex-direction:column}
.publish :deep(.el-dialog__body){overflow:auto}
@media(max-width:950px){.workspace{grid-template-columns:1fr}.publish{padding:4px}.revision{max-width:240px;margin-right:8px}}
</style>
