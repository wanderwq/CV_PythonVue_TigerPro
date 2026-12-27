<template>
  <main class="edge" v-loading="busy">
    <header>
      <div>
        <h1>{{ current.label }} <el-tag size="small" effect="plain">测试环境</el-tag></h1>
        <p>{{ current.help }}</p>
      </div>
      <div class="tools">
        <el-select aria-label="客户账户" :model-value="customer?.id" :disabled="busy || customers.length<2" @change="selectCustomer">
          <el-option v-for="c in customers" :key="c.id" :label="c.name" :value="c.id"/>
        </el-select>
        <el-select v-if="mode!=='account'" aria-label="工作项目" :model-value="project?.id" @change="selectProject" placeholder="选择项目">
          <el-option v-for="p in customer?.projects" :key="p.id" :label="p.name" :value="p.id"/>
        </el-select>
        <el-button @click="refresh" :disabled="!customer">刷新</el-button>
      </div>
    </header>
    <nav>
      <router-link v-for="(it,i) in steps" :key="it.name" :to="link(it)" :class="{active:mode===it.mode}">
        <span>{{ i+1 }}</span>{{ it.label }}
      </router-link>
    </nav>
    <el-alert v-if="retry" type="warning" :closable="false" title="操作结果待确认，请使用原请求核对，避免重复操作。">
      <el-button @click="send(retry)" :disabled="busy">按原请求重试</el-button>
    </el-alert>
    <el-empty v-if="!state && !busy" :description="failure || '当前身份没有可访问的客户账户'"/>
    <template v-if="state">
      <template v-if="mode==='account'">
        <section class="bar panel">
          <div>
            <h2>{{ customer.name }} <el-tag :type="valid?'success':'warning'">{{ valid?'已激活':state.Until?'套餐已到期':'待激活' }}</el-tag></h2>
            <p>{{ state.Until?'统一到期时间 '+date(state.Until):'客户激活授权码后，主账号和子账号共享额度。' }}</p>
            <el-tag v-if="valid&&state.Until-state.Now<=30*86400" type="warning">套餐将在 {{Math.ceil((state.Until-state.Now)/86400)}} 天内到期，请及时续期</el-tag>
            <p v-if="state.Until && !valid">已下发应用仍可按原授权运行。续费后可继续新增交付。</p>
          </div>
          <div class="tools">
            <el-button v-if="platform" @click="open('issue')">生成套餐授权码</el-button>
            <el-button v-if="can('activate')" type="primary" @click="open('activate')">{{state.Until?'续费或增加额度':'激活授权'}}</el-button>
          </div>
        </section>
        <div v-if="activated" class="notice">套餐已激活。下一步可以使用现成应用或自己训练模型。<router-link to="/index">返回首页</router-link></div>
        <div class="metrics">
          <section class="panel metric" v-for="q in metrics" :key="q.key">
            <h3><el-icon><component :is="q.icon"/></el-icon>{{ q.name }}</h3>
            <div class="digits"><b>{{ number(q.used) }}</b><span v-if="!q.stat"> / {{ q.limit===-1?'无限制':q.limit }}</span> {{ q.unit }}</div>
            <el-progress v-if="!q.stat && q.limit>0" :percentage="Math.min(100,(q.used+q.held)*100/q.limit)" :show-text="false" :stroke-width="6" />
            <div v-else class="rule"/>
            <p>{{ q.stat?'仅统计已完成训练，不限制迭代':q.used==null?'未采集 GPU 用量':q.limit===-1?'不限额度':q.used+q.held>q.limit?'用量超出额度 '+number(q.used+q.held-q.limit)+' '+q.unit+'，请核对明细':'可用 '+number(q.limit-q.used-q.held)+' '+q.unit }}<span v-if="q.held"> · 待确认 {{ q.held }}</span></p>
          </section>
        </div>
        <section class="panel">
          <h2>账户明细</h2>
          <el-alert v-for="q in metrics.filter(q=>!q.stat&&q.limit>0&&q.used+q.held>=q.limit*.9)" :key="q.key" type="warning" :closable="false" :title="q.name+' 已达 '+Math.floor((q.used+q.held)*100/q.limit)+'%（含预留）'"/>
          <el-collapse v-if="state.TrainingDetails?.length"><el-collapse-item title="模型训练明细 · 最近 100 条有权查看的项目训练">
            <el-table :data="state.TrainingDetails"><el-table-column prop="id" label="构建"/><el-table-column prop="project" label="项目"/><el-table-column prop="dataset" label="训练集"/><el-table-column prop="device" label="计算资源"/><el-table-column prop="epochs" label="轮数"/></el-table>
          </el-collapse-item></el-collapse>
          <p>云端训练和编排不扣应用、模型授权。模型跨设备和版本去重。数据集上传按实际保存大小核对额度。卡时只统计启用计量后的训练，仅使用隔离环境已分配的计算卡。</p>
          <el-tabs>
            <el-tab-pane v-if="platform" label="套餐授权码">
              <el-table :data="state.Codes" empty-text="尚未生成套餐授权码">
                <el-table-column label="授权码尾号" prop="Suffix" width="116"/>
                <el-table-column label="期限" width="100"><template #default="{row}">{{ row.Months }} 个月</template></el-table-column>
                <el-table-column label="新增额度" min-width="260"><template #default="{row}">{{ describe(row.Limits) }}</template></el-table-column>
                <el-table-column label="激活时间" min-width="165"><template #default="{row}">{{ row.Redeemed?date(row.Redeemed):'未激活' }}</template></el-table-column>
              </el-table>
            </el-tab-pane>
            <el-tab-pane label="账户流水"><History :events="state.History.filter(v=>!v.Project)"/></el-tab-pane>
            <el-tab-pane label="存储明细">
              <p>统计客户持有的文件。公共模型引用不计入，上传压缩包与实际保存的解压文件分别统计。</p>
              <el-table :data="storage">
                <el-table-column label="文件类型" prop="name"/>
                <el-table-column label="占用空间"><template #default="{row}">{{number(row.bytes/1e9)}} GB</template></el-table-column>
                <el-table-column label="字节数"><template #default="{row}">{{row.bytes.toLocaleString()}}</template></el-table-column>
              </el-table>
            </el-tab-pane>
            <el-tab-pane v-if="state.UsageRecords" label="训练卡时">
              <p>最近 30 次 GPU 训练记录，按实际训练用时乘以卡数累计。排队和 CPU 训练不计卡时。</p>
              <el-table :data="state.UsageRecords" empty-text="暂无 GPU 训练记录">
                <el-table-column label="开始时间" min-width="176"><template #default="{row}">{{new Date(row.Start).toLocaleString('zh-CN')}}</template></el-table-column>
                <el-table-column label="任务编号" prop="Job"/>
                <el-table-column label="卡数" prop="Cards"/>
                <el-table-column label="运行秒数" prop="Seconds"/>
                <el-table-column label="卡时"><template #default="{row}">{{number(row.Cards*row.Seconds/3600)}}</template></el-table-column>
                <el-table-column label="状态"><template #default="{row}">{{row.Closed?'已结算':'未结算'}}</template></el-table-column>
              </el-table>
            </el-tab-pane>
            <el-tab-pane v-if="platform" label="模型引用">
              <el-table :data="Object.entries(state.Refs||{})" empty-text="暂无下发模型">
                <el-table-column label="模型" prop="0"/><el-table-column label="应用引用次数" prop="1"/>
                <el-table-column label="模型授权占用"><template #default>1 个</template></el-table-column>
              </el-table>
            </el-tab-pane>
          </el-tabs>
        </section>
      </template>
      <template v-else-if="!project"><el-empty :description="route.query.project?'该项目不可访问，请重新选择项目':customer.projects.length?'请选择本次使用的项目':'暂无可访问的项目，请返回首页或联系管理员'"><router-link to="/index">返回首页</router-link></el-empty></template>
      <template v-else>
        <div v-if="!valid" class="notice">云套餐{{ state.Until?'已到期':'未激活' }}，新增设备或下发应用前请先
          <router-link :to="link(steps[0])">激活授权</router-link>。已有授权继续有效。</div>
        <div v-if="platform && state.Fleet && !state.HardwareOnly" class="bar">
          <el-radio-group v-model="simulated">
            <el-radio-button :value="false">现场设备</el-radio-button>
            <el-radio-button :value="true">模拟环境</el-radio-button>
          </el-radio-group>
        </div>
        <Fleet v-if="state.Fleet&&!simulated" :key="project.id" :customer="customer.id" :valid="valid" :mode="mode" :pid="project.id" :state="state" :can="can" :projects="customer.projects" @refresh="refresh"/>
        <el-empty v-else-if="!platform" description="盒子服务暂不可用，请联系管理员"/>
        <template v-else>
        <section v-if="mode==='devices'" class="panel">
          <div class="bar">
            <h2>设备清单 · {{ boxes.length }}</h2>
            <div class="tools" v-if="can('manage')">
              <el-button @click="open('terminal')">模拟盒子获取注册码</el-button>
              <el-button :disabled="!valid" @click="open('bind',{Offline:true})">离线激活</el-button>
              <el-button :disabled="!valid" type="primary" @click="open('bind')">在线激活</el-button>
            </div>
          </div>
          <p>注册码由盒子生成。当前仅使用模拟 BM1684X 身份，不连接真实设备。设备激活占用 1 台，解绑后返还。</p>
          <el-table :data="boxes" empty-text="请先从模拟盒子获取设备注册码，再选择激活方式。">
            <el-table-column label="设备 / 分组" min-width="170"><template #default="{row}"><b>{{row.Name}}</b><small>{{row.Group}} · {{row.Chip}}</small></template></el-table-column>
            <el-table-column label="设备 SN" prop="SN" min-width="190" show-overflow-tooltip/>
            <el-table-column label="已装应用" width="100"><template #default="{row}">{{Object.keys(row.Apps).length}}</template></el-table-column>
            <el-table-column label="状态" width="120"><template #default><el-tag type="success">模拟已激活</el-tag></template></el-table-column>
            <el-table-column label="操作" min-width="218"><template #default="{row}">
              <el-button link type="primary" @click="goBox(row,2)">应用下发</el-button>
              <el-button v-if="can('manage')" link @click="open('group',{Device:row.ID,Group:row.Group})">调整分组</el-button>
              <el-button v-if="can('manage')" link type="danger" @click="open('unbind',{Device:row.ID})">解绑</el-button>
            </template></el-table-column>
          </el-table>
        </section>
        <template v-else>
          <section class="panel">
            <div class="bar">
              <div class="tools"><h2>目标盒子</h2>
                <el-select v-model="device" aria-label="目标盒子" placeholder="选择已激活的设备">
                  <el-option v-for="b in boxes" :key="b.ID" :label="b.Name+' · '+b.Group" :value="b.ID"/>
                </el-select>
              </div>
              <el-button v-if="!box" @click="router.push(link(steps[1]))">前往设备激活</el-button>
              <div v-else-if="mode==='deploy'" class="tools">
                <el-button v-if="can('deliver')" :disabled="!valid||busy" @click="open('batch')">批量下发</el-button>
                <el-button v-if="can('deliver')" type="primary" :disabled="!valid" @click="open('deploy')">下发应用</el-button>
              </div>
              <div class="tools" v-else-if="can('operate')">
                <el-button @click="open('camera')">添加模拟摄像头</el-button>
                <el-button type="primary" @click="editTask()" :disabled="!apps.length||!Object.keys(box.Cameras).length">创建任务</el-button>
              </div>
            </div>
            <p v-if="box">{{box.Chip}} · 模拟容量 {{ box.Capacity }} 路 · 本地任务运行情况仅用于验证额度，无现场视频。</p>
            <p v-if="mode==='tasks' && box">每个任务选一个摄像头，可同时使用多个应用。启动时分别占 1 路，停止时释放。先添加摄像头并下发应用。</p>
            <el-table :data="apps" empty-text="还没有已安装应用">
              <el-table-column label="应用" min-width="160"><template #default="{row}"><b>{{row.Name}}</b> · V{{row.Version}}</template></el-table-column>
              <el-table-column label="模型依赖" min-width="180"><template #default="{row}">{{row.Models.join('、')}}</template></el-table-column>
              <el-table-column label="运行 / 授权路数" min-width="145"><template #default="{row}">{{ occupied(row.ID) }} / {{row.Streams}}</template></el-table-column>
              <el-table-column v-if="mode==='deploy' && can('deliver')" label="操作" min-width="164"><template #default="{row}">
                <el-button link type="primary" :disabled="!valid" @click="editDeploy(row)">增配或升级</el-button>
                <el-button v-if="box.Previous?.[row.ID]" link type="warning" :disabled="!valid||occupied(row.ID)>0"
                  @click="open('rollback',{Device:box.ID,App:{ID:row.ID,Version:box.Previous[row.ID].Version,Streams:row.Streams}})">回滚到 V{{box.Previous[row.ID].Version}}</el-button>
                <el-button link type="danger" @click="open('uninstall',{ID:row.ID})">卸载</el-button>
              </template></el-table-column>
            </el-table>
          </section>
          <section v-if="box && mode==='tasks'" class="panel">
            <h2>任务清单</h2>
            <p>已添加摄像头 · {{Object.values(box.Cameras).join('、')||'暂无'}}</p>
            <el-table :data="tasks" empty-text="暂未创建任务">
              <el-table-column label="任务 / 摄像头" min-width="145"><template #default="{row}">{{row.Name}}<small>{{box.Cameras[row.Camera]}}</small></template></el-table-column>
              <el-table-column label="应用 · 置信度 · 告警间隔" min-width="240"><template #default="{row}">
                <div v-for="(s,k) in row.Settings" :key="k">{{ box.Apps[k]?.Name || '应用已卸载' }} · {{s.Confidence}}% · {{s.Interval}} 秒 {{regions[s.Region]}}
                  <el-tag v-if="row.Issues?.[k]" type="warning">{{row.Issues[k]}}，请编辑确认</el-tag>
                </div>
              </template></el-table-column>
              <el-table-column label="模拟状态" width="105"><template #default="{row}"><el-tag :type="row.Running?'success':'info'">{{row.Running?'运行中':'已停止'}}</el-tag></template></el-table-column>
              <el-table-column v-if="can('operate')" label="操作" min-width="148"><template #default="{row}">
                <el-button link type="primary" @click="open(row.Running?'stop':'start',{ID:row.ID})">{{row.Running?'停止':'启动'}}</el-button>
                <el-button link :disabled="row.Running" @click="editTask(row)">编辑</el-button>
                <el-button link type="danger" :disabled="row.Running" @click="open('deleteTask',{ID:row.ID})">删除</el-button>
              </template></el-table-column>
            </el-table>
          </section>
        </template>
        <section v-if="state.Pending.length" class="panel">
          <h2>离线交付 · 待确认</h2>
          <p>下载离线包后在模拟盒子导入，再将生成的回执交回云端。凭证核对前保留额度。</p>
          <div v-for="t in state.Pending" :key="t.ID" class="bar ticket">
            <span>{{labels[t.Action]}} · {{ t.Name || boxes.find(b=>b.ID===t.Device)?.Name }} {{t.App?.Name}} · {{t.ID.slice(0,8)}}</span>
            <div class="tools" v-if="can(['bind','unbind'].includes(t.Action)?'manage':'deliver')">
              <el-button @click="downloadOrder(t)">下载离线包</el-button>
              <el-button @click="open('receive',{ID:t.ID})">模拟盒子导入</el-button>
              <el-button @click="open('confirm',{ID:t.ID})">提交回执</el-button>
            </div>
          </div>
        </section>
        </template>
        <section class="panel"><h2>项目操作记录</h2><History :events="state.History.filter(v=>v.Project===project.id)"/></section>
      </template>
    </template>
    <BatchDelivery v-if="action==='batch'&&state&&project" :state="state" :preview="estimate" :busy="busy"
                   :context="customer.name+' · '+project.name" @close="close" @back="estimate=null" @send="data=>send({url:path(),data})"/>
    <el-dialog :model-value="!!form&&action!=='batch'" :title="title" width="min(560px,94vw)" :close-on-click-modal="false" :show-close="!busy" @close="close">
      <el-form v-if="form" :disabled="busy" label-position="top" @submit.prevent>
        <p>{{ customer.name }}{{isCloud?'':' · '+project.name}}{{form.Device?' · '+boxes.find(b=>b.ID===form.Device)?.Name:''}}</p>
        <template v-if="action==='issue'">
          <el-form-item label="套餐模板">
            <el-select clearable placeholder="选择模板或手动填写" v-model="templateName" @change="applyPlan">
              <el-option v-for="p in state.Templates" :key="p.name" :value="p.name" :label="p.name+' · '+p.Months+' 个月'"/>
            </el-select>
            <el-button link type="primary" @click="savePlan(false)">另存为模板</el-button>
            <el-button v-if="templateName" link type="danger" @click="savePlan(true)">删除此模板</el-button>
          </el-form-item>
          <el-form-item label="套餐期限">
            <el-input-number v-model="form.Months" :min="1" :max="120" :precision="0"/> 个月
          </el-form-item>
          <div v-for="q in metrics.filter(x=>!x.stat)" :key="q.key" class="limit">
            <span>{{q.name}} · {{q.unit}}</span>
            <el-input-number v-model="form.Limits[q.key]" :min="form.Limits[q.key]===-1?-1:0" :precision="0" :max="10000000" :disabled="form.Limits[q.key]===-1"/>
            <el-checkbox :model-value="form.Limits[q.key]===-1" @change="v=>form.Limits[q.key]=v?-1:0">无限制</el-checkbox>
          </div>
          <p>0 表示不新增额度。模型训练个数仅统计。生成后请保存授权码，仅完整展示一次。</p>
        </template>
        <el-form-item v-if="'Code' in form" :label="action==='activate'?'套餐授权码':'设备注册码'">
          <el-input v-model.trim="form.Code" autocomplete="off" :placeholder="action==='activate'?'输入平台管理员提供的授权码':'输入盒子本地页面生成的注册码'"/>
        </el-form-item>
        <p v-if="action==='activate'">{{customer.name}} · 请使用服务商提供的套餐授权码。额度累加，有效期统一顺延，同一码只能使用一次。</p>
        <div v-if="action==='activate' && estimate" class="notice">
          <b>续期 {{estimate.Months}} 个月 · 至 {{date(estimate.Until)}}</b>
          <span>本次增加 · {{describe(estimate.Added)}}</span>
          <span>激活后 · {{describe(estimate.Limits)}}</span>
        </div>
        <el-form-item v-if="'Name' in form" :label="action==='terminal'?'模拟盒子名称':action==='camera'?'摄像头名称':'任务名称'">
          <el-input v-model.trim="form.Name" maxlength="60" placeholder="请输入名称"/>
        </el-form-item>
        <el-form-item v-if="'Group' in form" label="设备分组"><el-input v-model.trim="form.Group" maxlength="60"/></el-form-item>
        <template v-if="action==='deploy'">
          <el-form-item label="应用版本">
            <el-select v-model="chosen" placeholder="选择应用版本" @change="choose">
              <el-option v-for="a in options" :key="key(a)" :value="key(a)" :label="(a.Sample?'[示例] ':a.Policy?'[定向] ':'')+a.Name+' · V'+a.Version" />
            </el-select>
          </el-form-item>
          <p>可选择已发布的 BM1684X 应用或示例。模拟安装校验授权与依赖，不传输权重。</p>
          <template v-if="selected">
            <p v-if="selected.Contract">运行时 {{selected.Contract.Runtime}} · 清单 {{selected.Contract.Digest.slice(0,12)}}</p>
            <p>包含模型 · {{selected.Models.join('、')}}</p>
            <el-form-item :label="'本次分配路数（当前 '+minimum+' 路）'">
              <el-input-number v-model="form.App.Streams" :min="minimum||1" :max="16" :precision="0"/>
            </el-form-item>
            <p v-if="estimate">本次新增 {{estimate.Streams}} 路应用授权，{{estimate.Models}} 个模型授权。提交时将重新校验余额。</p>
            <p v-else>请先核对本次新增额度。已安装的应用只能增配，卸载后可重新分配。</p>
          </template>
        </template>
        <template v-if="action==='task'">
          <el-form-item label="摄像头"><el-select v-model="form.Camera"><el-option v-for="(name,id) in box.Cameras" :key="id" :label="name" :value="id"/></el-select></el-form-item>
          <div v-for="a in apps" :key="a.ID" class="params">
            <el-checkbox :model-value="!!form.Settings[a.ID]" @change="flag=>toggle(a.ID,flag)">{{a.Name}} · V{{a.Version}}</el-checkbox>
            <div v-if="form.Settings[a.ID]" class="tools">
              <label>置信度 % <el-input-number v-model="form.Settings[a.ID].Confidence" :min="a.Contract?.Confidence.Min??1" :max="a.Contract?.Confidence.Max??100" :disabled="a.Contract?.Confidence.Editable===false"  :precision="0" size="small"/></label>
              <label>告警间隔（秒）<el-input-number v-model="form.Settings[a.ID].Interval" :min="a.Contract?.Interval.Min??0" :max="a.Contract?.Interval.Max??86400" :disabled="a.Contract?.Interval.Editable===false"  :precision="0" size="small"/></label>
              <label v-if="a.Contract">检测区域
                <el-select v-model="form.Settings[a.ID].Region" :disabled="!a.Contract.Region.Editable" style="width:115px">
                  <el-option v-for="option in a.Contract.Region.Options" :key="option" :value="option" :label="regions[option]"/>
                </el-select>
              </label>
              <small v-if="box.Tasks[form.ID]?.Issues?.[a.ID]">{{box.Tasks[form.ID].Issues[a.ID]}}，已填入新版默认值，请确认后保存。</small>
            </div>
          </div>
        </template>
        <p v-if="action==='rollback'">恢复「{{box.Apps[form.App.ID].Name}}」至 V{{form.App.Version}}，同时恢复升级前各任务的参数。保留 {{form.App.Streams}} 路，重新核算模型授权。</p>
        <el-checkbox v-if="'Offline' in form" v-model="form.Offline">离线交付，使用文件和回执</el-checkbox>
        <el-form-item v-if="'File' in form || (action==='bind' && form.Offline)" :label="action==='bind'?'注册码文件':action==='confirm'?'回执文件':'离线包'">
          <input type="file" accept=".json" @change="readFile"/>
        </el-form-item>
        <p v-if="action==='unbind'">解绑会使该设备上的全部应用授权失效，确认后返还设备、应用及不再引用的模型额度。请先停止所有任务。</p>
        <p v-if="action==='uninstall'">卸载「{{box.Apps[form.ID].Name}}」将释放 {{box.Apps[form.ID].Streams}} 路及未被其他应用引用的模型。请先停止关联任务。</p>
        <p v-if="['start','stop','deleteTask'].includes(action)">{{labels[action]}}「{{box.Tasks[form.ID].Name}}」。任务启停只改变本地运行占用。</p>
      </el-form>
      <template #footer>
        <el-button :disabled="busy" @click="close">取消</el-button>
        <el-button type="primary" :loading="busy" @click="submit">{{['deploy','activate'].includes(action)&&!estimate?'核对额度':'确认'}}</el-button>
      </template>
    </el-dialog>
    <el-dialog :model-value="!!result" :title="result?.title" width="min(500px,94vw)" :close-on-click-modal="false" @close="result=null">
      <template v-if="result">
        <p>{{customer?.name}} · {{result.tip}}</p>
        <el-input v-if="result.Code" :model-value="result.Code" readonly @focus="$event.target.select()"/>
        <div class="tools result">
          <el-button v-if="result.kind!=='issue'" @click="save(result)">下载{{result.title}}</el-button>
          <el-button v-if="result.Code" :disabled="busy" type="primary" @click="useCode">使用此码激活</el-button>
          <el-button v-else @click="result=null">完成</el-button>
        </div>
      </template>
    </el-dialog>
  </main>
</template>
<script setup>
import {computed,ref,watch,onMounted} from 'vue'
import {useRoute,useRouter} from 'vue-router'
import {ElMessage,ElMessageBox} from 'element-plus'
import request from '../../api/request'
import {useUserStore} from '../../store/user'
import {preferredProject,rememberProject} from './projects/history'
import Fleet from './edge/Fleet.vue'
import BatchDelivery from './edge/BatchDelivery.vue'
import History from './edge/History.vue'
import {labels,steps,fields,key,makeRequest} from './edge/catalog.js'

const store=useUserStore(), route=useRoute(), router=useRouter()
const current=computed(()=>steps.find(s=>s.name===route.name)||steps[0])
const mode=computed(()=>current.value.mode)
const customers=ref([]), platform=ref(false), state=ref(null), busy=ref(false), failure=ref('')
const device=ref(''),form=ref(null),result=ref(null),retry=ref(null),chosen=ref(''),estimate=ref(null),locked=ref('')
const customer=computed(()=>{
  if(route.query.customer)return customers.value.find(c=>String(c.id)===route.query.customer)
  if(route.query.project)return customers.value.find(c=>c.projects.some(p=>String(p.id)===route.query.project))
  return customers.value[0]
})
const project=computed(()=>route.query.project?customer.value?.projects.find(p=>String(p.id)===route.query.project):preferredProject(store,customer.value?.projects||[]))
const valid=computed(()=>state.value?.Until>state.value?.Now)
const simulated=ref(false),activated=ref(false)
const boxes=computed(()=>(state.value?.Boxes||[]).filter(b=>!b.Real))
const box=computed(()=>boxes.value.find(b=>b.ID===device.value))
const apps=computed(()=>Object.values(box.value?.Apps||{}))
const tasks=computed(()=>Object.values(box.value?.Tasks||{}))
const options=computed(()=>(state.value?.Apps||[]).filter(a=>(!locked.value||a.ID===locked.value)&&a.Version>=(box.value?.Apps[a.ID]?.Version||1)))
const selected=computed(()=>options.value.find(a=>key(a)===chosen.value))
const minimum=computed(()=>box.value?.Apps[selected.value?.ID]?.Streams||0)
const action=computed(()=>form.value?.Action)
const title=computed(()=>labels[action.value]||'')
const isCloud=computed(()=>['activate','issue'].includes(action.value))
const can=right=>store.hasPerm('ai:edge:'+right)&&(right==='activate'||project.value?.manage)
const occupied=id=>tasks.value.filter(t=>t.Running&&t.Settings[id]).length
const storage=computed(()=>Object.entries({Datasets:'数据集',Models:'已登记模型',Weights:'训练权重',Runs:'训练运行目录',Versions:'自有冻结版本',PendingModels:'待审模型'})
  .map(([key,name])=>({name,bytes:state.value?.StorageBreakdown?.[key]||0})))
const metrics=computed(()=>fields.map(([key,name,unit,icon])=>{
  const s=state.value
  return {key,name,unit,icon,stat:key==='Trained',used:s.Used[key]??s[key],limit:s.Limits[key],held:s.Reserved[key]||0}
}))
const number=n=>n==null?'—':n>0&&n<.001?'<0.001':Number(n.toFixed(3))
const date=t=>new Date(t*1000).toLocaleString('zh-CN',{hour12:false})
const describe=q=>fields.filter(([k])=>k in q).map(([k,name,unit])=>name+' '+(q[k]===-1?'无限制':q[k]+unit)).join(' · ')
function link(it){
  return {name:it.name,query:{customer:customer.value?.id,project:project.value?.id}}
}
function selectCustomer(id){router.replace({query:{customer:id}})}
function selectProject(id){rememberProject(store,id,0);router.replace({query:{customer:customer.value.id,project:id}})}
function goBox(row,index){const to=link(steps[index]);to.query.device=row.ID;router.push(to)}
let generation=0
function path(cloud=false){
  return '/ai/projects/accounts/'+customer.value.id+'/'+(cloud?0:project.value?.id||0)
}
async function refresh(){
  const serial=++generation
  if(!customer.value){failure.value='当前客户或项目不可访问，请重新选择客户';busy.value=false;state.value=null;return}
  busy.value=true
  try{
    const r=await request.get(path())
    if(serial!==generation)return
    state.value=r.data
    if(project.value && route.query.project)rememberProject(store,project.value.id,0)
    if(!box.value)device.value=boxes.value.find(b=>b.ID===route.query.device)?.ID||boxes.value[0]?.ID
  }catch{if(serial===generation){state.value=null;failure.value='加载失败，请刷新重试'}}
  finally{if(serial===generation)busy.value=false}
}
onMounted(async()=>{
  busy.value=true
  try{
    const {data}=await request.get('/ai/projects/accounts')
    customers.value=data.customers
    platform.value=data.platform
    await refresh()
    if(state.value && mode.value==='account' && route.query.activate==='1'){
      if(can('activate'))open('activate')
      else ElMessage.warning('请联系客户管理员激活套餐')
    }
  }catch{failure.value='无法读取客户账户';busy.value=false}
})
watch(()=>route.fullPath,()=>{
  activated.value=false;simulated.value=false;state.value=null;result.value=null;form.value=null;device.value='';retry.value=null
  if(customers.value.length)refresh()
})
watch(()=>[form.value?.Code,form.value?.App?.Streams,chosen.value,form.value?.Offline],()=>{estimate.value=null})
const templateName=ref('')
function applyPlan(name){
  const p=state.value.Templates.find(t=>t.name===name)
  if(p)Object.assign(form.value,{Limits:{...p.Limits},Months:p.Months})
}
async function savePlan(remove){
  const name=remove?templateName.value:(await ElMessageBox.prompt('输入模板名称','保存当前套餐').catch(()=>null))?.value
  if(!name||remove&&!await ElMessageBox.confirm('删除模板不影响已签发的授权码。','删除 '+name).catch(()=>false))return
  await request.post('/ai/projects/accounts/'+customer.value.id+'/templates',{name,delete:remove,Months:form.value.Months,Limits:form.value.Limits})
  templateName.value=remove?'':name.trim()
  await refresh()
}
function open(Action,data={}){
  templateName.value=''
  if(busy.value)return
  chosen.value='';estimate.value=null;locked.value=''
  const base={Action,Request:makeRequest(),Revision:state.value.Revision}
  if(Action==='issue')Object.assign(base,{Months:1,Limits:{Hours:100,GB:500,Devices:3,Streams:16,Models:4}})
  if(['terminal','camera'].includes(Action))base.Name=''
  if(['activate','bind'].includes(Action))base.Code=''
  if(Action==='bind')base.Group='默认组'
  if(['deploy','uninstall','unbind','bind'].includes(Action))base.Offline=false
  if(['deploy','uninstall','camera','task','start','stop','deleteTask'].includes(Action))base.Device=box.value.ID
  if(['confirm','receive'].includes(Action))base.File=''
  form.value={...base,...data}
  if(Action==='deploy' && route.query.app){
    const target=options.value.find(a=>a.ID===route.query.app && a.Version===Number(route.query.version))
    if(target){chosen.value=key(target);choose()}
  }
}
function editTask(t){
  const settings=JSON.parse(JSON.stringify(t?.Settings||{}))
  for(const id in settings)if(!box.value.Apps[id])delete settings[id]
  open('task',{ID:t?.ID||'',Name:t?.Name||'',Camera:t?.Camera||Object.keys(box.value.Cameras)[0],Settings:settings})
}
const regions={full:'全画面',left:'左半区',right:'右半区',top:'上半区',bottom:'下半区'}
function toggle(id,flag){
  const p=box.value.Apps[id]?.Contract
  if(flag)form.value.Settings[id]=p?{Confidence:p.Confidence.Default,Interval:p.Interval.Default,Region:p.Region.Default}:{Confidence:60,Interval:30}
  else delete form.value.Settings[id]
}
function editDeploy(a){
  open('deploy');locked.value=a.ID
  if(options.value.length){chosen.value=key(options.value.at(-1));choose()}
}
function choose(){
  const a=selected.value
  if(a)form.value.App={ID:a.ID,Version:a.Version,Streams:minimum.value||1}
}
function close(){if(!busy.value)form.value=null}
function useCode(){
  const {Code,kind}=result.value
  result.value=null
  open(kind==='issue'?'activate':'bind',{Code})
}
function save(item){
  const blob=new Blob([JSON.stringify({kind:item.kind,value:item.File||item.Code})],{type:'application/json'})
  const el=document.createElement('a')
  el.href=URL.createObjectURL(blob);el.download='V4-'+item.kind+'.json';el.click()
  setTimeout(()=>URL.revokeObjectURL(el.href),1000)
}
async function readFile(event){
  const file=event.target.files[0], target=form.value
  if(!file)return
  try{
    if(file.size>12000)throw Error()
    const parsed=JSON.parse(await file.text())
    if(parsed.kind!==({bind:'terminal',receive:'order',confirm:'receipt'})[target.Action]||typeof parsed.value!=='string')throw Error()
    target[target.Action==='bind'?'Code':'File']=parsed.value
  }catch{target[target.Action==='bind'?'Code':'File']='';ElMessage.error('请使用对应步骤生成的 V4 文件')}
}
async function downloadOrder(t){
  const r=await request.post(path(),{Action:'file',Request:makeRequest(),Revision:state.value.Revision,ID:t.ID})
  save({kind:'order',File:r.data.File})
}
function submit(){
  const f=form.value
  if(f.Action==='activate'&&/^PAIR-/i.test(f.Code))return ElMessage.warning('这是盒子注册码，请到“我的盒子”激活设备')
  if(f.Action==='deploy'&&!f.App)return ElMessage.warning('请先选择应用')
  if(['Name','Code','File','Group'].some(k=>k in f&&!f[k]))return ElMessage.warning('请填写完整信息或选择文件')
  if(f.Action==='task'&&!Object.keys(f.Settings).length)return ElMessage.warning('请至少选择一个应用')
  const data=JSON.parse(JSON.stringify(f))
  if(f.Action==='deploy'&&!estimate.value)data.Action='estimate'
  if(f.Action==='activate'&&!estimate.value)data.Action='quote'
  send({url:path(isCloud.value),data})
}
async function send(job){
  if(busy.value)return
  busy.value=true
  const serial=generation
  const op=job.data.Action
  try{
    const {data}=await request.post(job.url,job.data)
    if(serial!==generation)return
    retry.value=null
    if(op==='batchEstimate'){estimate.value=data;return}
    if(op==='estimate'||op==='quote'){estimate.value=data.Delta||data;return}
    form.value=null
    if(op==='activate')activated.value=true
    if(op==='batch')ElMessage.success(data.Rows?'已下发 '+data.Count+' 台，跳过 '+(data.Rows.length-data.Count)+' 台，详情见项目操作记录':'请求已处理，请核对操作记录')
    else if(data.Code)result.value={Code:data.Code,kind:op,title:op==='issue'?'套餐授权码':'设备注册码',tip:op==='issue'?'请妥善保存，仅完整展示一次':'仅供本测试客户使用，有效期 24 小时'}
    else if(data.File)result.value={File:data.File,kind:op==='receive'?'receipt':'order',title:op==='receive'?'回执文件':'离线包',tip:op==='receive'?'请下载回执并交回云端确认':'请下载后在下方待确认订单中模拟盒子导入'}
    else ElMessage.success({message:labels[op]+'成功',duration:1600})
    await refresh()
  }catch(e){
    if(serial!==generation)return
    if(op==='batchEstimate'){form.value=null;estimate.value=null;await refresh();return}
    if(e.response?.status===409){form.value=null;retry.value=null;await refresh()}
    else if(!e.response||e.response.status>=500){retry.value=job;form.value=null}
  }finally{if(serial===generation)busy.value=false}
}
</script>
<style scoped>
.edge{display:grid;gap:18px;grid-template-columns:minmax(0,1fr);color:var(--el-text-color-primary)}
header,.bar,.tools,nav,nav a,h1,h2,h3,.notice{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
header,.bar{justify-content:space-between}
h1,h2,h3{margin:0;font-weight:600}h1{font-size:24px}h2{font-size:17px}h3{font-size:14px;color:var(--el-text-color-regular)}
p,small{display:block;font-size:13px;color:var(--el-text-color-secondary);line-height:1.65}
p{margin:7px 0}.tools .el-button{margin:0}.tools .el-select{width:180px}
nav{gap:6px;padding-bottom:2px;border-bottom:1px solid var(--el-border-color)}
nav a{padding:10px 18px 14px;border-bottom:2px solid transparent;text-decoration:none;color:var(--el-text-color-regular);font-size:14px}
nav a.active{border-color:var(--el-color-primary);color:var(--el-color-primary);font-weight:600}
nav span{background:var(--el-fill-color);width:22px;line-height:22px;border-radius:50%;text-align:center;font-size:12px}
nav .active span{background:var(--el-color-primary);color:white}
.panel,.notice{min-width:0;background:var(--el-bg-color);border:1px solid var(--el-border-color-lighter);border-radius:12px;padding:22px}
.notice{padding:12px 16px;font-size:14px;background:var(--el-color-warning-light-9)}.notice a{color:var(--el-color-primary)}
.metrics{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px}
.metric .el-icon{color:var(--el-color-primary);font-size:18px}.metric:nth-child(n+4) .el-icon{color:var(--el-color-success)}
.digits{font-size:14px;color:var(--el-text-color-secondary);margin:16px 0}
.digits b{font-size:29px;font-weight:600;color:var(--el-text-color-primary);font-variant-numeric:tabular-nums}
.rule{height:6px;background:var(--el-fill-color);border-radius:8px}
.metric p{margin-bottom:0}.el-tabs,.el-table,.result{margin-top:16px}
.limit{display:grid;grid-template-columns:1fr 150px 84px;align-items:center;gap:10px;margin:10px 0}
.limit .el-input-number{width:100%}.el-form p{margin-bottom:18px}
.params,.ticket{border-top:1px solid var(--el-border-color-lighter);padding:12px 0}
.params label{font-size:13px}.params .el-input-number{width:115px}
@media(max-width:820px){.metrics{grid-template-columns:repeat(2,minmax(0,1fr))}.panel{padding:14px}.tools .el-select{width:148px}nav a{padding:9px 7px;gap:5px}.limit{grid-template-columns:1fr 110px 70px;font-size:12px}}
@media(max-width:520px){.metrics{gap:8px}.digits b{font-size:21px}.digits{font-size:12px}.metric{padding:12px}nav{display:grid;grid-template-columns:1fr 1fr}.tools{gap:6px}}
</style>
