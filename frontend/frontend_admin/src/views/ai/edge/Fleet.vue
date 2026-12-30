<template>
  <section class="fleet panel">
    <ApplicationShelf v-if="mode==='deploy'&&can('deliver')" :pid="pid" :apps="available" :disabled="!valid || busy"
      :picked="pendingApp?key(pendingApp):''" :missing="missing" @select="begin" @refresh="emit('refresh')"/>
    <el-alert v-if="!can('deliver')&&mode==='deploy'" type="info" title="仅可查看已装应用，请联系项目负责人下发。" :closable="false"/>
    <div class="line">
      <div><h2>我的盒子 · {{ boxes.length }} 台</h2>
        <p>激活占用 1 台设备。应用安装后按路数占用额度，同一客户下的相同模型只占用一次。</p>
      </div>
      <div><el-button v-if="data.admin" @click="products">标准应用目录</el-button>
      <el-button v-if="can('manage')" :disabled="!valid || (!boxes.length && !!binding)" type="primary" @click="open('bind')">激活盒子</el-button></div>
    </div>
    <el-alert v-if="binding" :closable="false" type="info"
      :title="binding.state==='offline'?'激活包已签发，请在下方原订单下载。带回盒端导入后，再上传回执。':'正在等待盒子确认激活，请保持连接。确认后即可继续下发，无需重复激活。'"/>
    <div v-if="resumed.length" class="handoff">
      <b>已找到原订单，请核对进度，无需再次提交。</b>
      <el-button link type="primary" @click="showOrder(resumed[0])">查看原订单</el-button>
    </div>
    <div v-if="pendingApp&&!visible" class="handoff">
      <b>已选 {{pendingApp.Name}} · V{{pendingApp.Version}}</b>
      <p v-if="!binding||boxes.length">{{boxes.length?'可继续选择目标盒子和路数。':'先激活一台盒子，完成后回到这里继续。'}}</p>
      <el-button v-if="boxes.length && can('deliver')" :disabled="!valid" type="primary" @click="begin(pendingApp)">继续下发</el-button>
      <p v-if="draftIssue">当前浏览器不允许保存，请在此页完成下发。</p><p v-else>草稿按账号和项目保存在此浏览器，返回时需重新核对额度。</p>
      <el-button text @click="discard">放弃草稿</el-button>
    </div>
    <el-dialog v-model="showProducts" title="标准应用目录" width="min(780px,94vw)" destroy-on-close>
      <p>版本按逻辑模型编号计量。发布新配置不会更新已安装的应用。</p>
      <el-table :data="catalogEntries" max-height="310">
        <el-table-column label="应用" min-width="160"><template #default="{row}">
          {{row.name}} <el-tag v-if="row.targets" size="small">{{row.targets.editable?'限定词库':'目标已锁定'}}</el-tag>
        </template></el-table-column>
        <el-table-column label="模型编号" min-width="180"><template #default="{row}">{{row.models.join('、')}}</template></el-table-column>
        <el-table-column label="版本" prop="version" width="65"/>
        <el-table-column label="组件"><template #default="{row}">{{row.size?Math.ceil(row.size/1048576)+' MiB':'外接'}}</template></el-table-column>
        <el-table-column label="操作"><template #default="{row}"><el-button link type="primary" @click="editProduct(row)">新版本</el-button></template></el-table-column>
      </el-table>
      <el-button style="margin:16px 0" @click="product={engine:'vlm',name:'',model:'',confidence:50,previous:0}">新增外接 VLM</el-button>
      <el-form v-if="product" label-width="110px">
        <el-form-item label="显示名称"><el-input v-model="product.name" maxlength="48"/></el-form-item>
        <el-form-item v-if="product.engine==='vlm'" label="模型编号"><el-input v-model="product.model" :disabled="!!product.previous" maxlength="48"/></el-form-item>
        <el-form-item v-else label="默认置信度"><el-input-number :min="1" :max="100" v-model="product.confidence"/> %</el-form-item>
        <template v-if="isSam">
          <el-form-item label="目标词范围">
            <el-switch v-model="restrictTargets" active-text="由云端限定" inactive-text="现场自定义"/>
          </el-form-item>
          <template v-if="restrictTargets">
            <el-form-item label="允许列表">
              <el-input v-model="terms" type="textarea" :autosize="{minRows:2,maxRows:4}" placeholder="例如 person,bus,fire truck。每行一个，或用逗号分隔。"/>
            </el-form-item>
            <el-form-item label="默认目标">
              <el-select v-model="defaults" multiple filterable :multiple-limit="5" placeholder="选择 1 至 5 个目标">
                <el-option v-for="word in policy.options" :key="word" :value="word" :label="word"/>
              </el-select>
              <el-checkbox v-model="editable">允许现场按任务选择列表内的 1 至 5 个目标</el-checkbox>
              <small v-if="!editable" style="flex-basis:100%;line-height:1.6">已锁定，现场必须原样使用默认目标。</small>
            </el-form-item>
            <el-alert :title="policy.issue||'限定目标版本要求盒端 7.10.1 或以上，不能用于原三模型组合。发布不会变更已有任务。'"
              :type="policy.issue?'warning':'info'" :closable="false"/>
          </template>
        </template>
        <el-form-item><el-button :loading="busy" :disabled="isSam&&restrictTargets&&!!policy.issue" type="primary" @click="publishProduct">发布配置 v{{product.previous+1}}</el-button></el-form-item>
      </el-form>
    </el-dialog>
    <el-empty v-if="!boxes.length&&!binding" :description="can('manage')?'安装后在盒端「应用与授权」复制注册码，或导出离线申请文件。':'项目还没有设备，请联系有设备管理权限的项目负责人激活盒子。'">
      <router-link :to="{name:'v5Health',query:{customer,project:pid}}">还没安装？查看安装与自检步骤</router-link>
    </el-empty>
    <div v-if="boxes.length" class="line">
      <el-select v-model="chosen" class="chooser" placeholder="选择设备">
        <el-option v-for="b in boxes" :key="b.ID" :value="b.ID" :label="b.Name+' · '+b.Group"/>
      </el-select>
      <span><el-tag :type="node.online?'success':'info'">{{ node.online?'在线':'离线' }}</el-tag> {{ box.SN }} · {{ status.version }} · 上次心跳 {{ stamp(node.seen) }}</span>
    </div>
    <template v-if="box">
      <div class="handoff" v-if="mode!=='tasks'&&Object.keys(box.Apps).length">
        <b>{{box.Name}} · 已安装 {{Object.keys(box.Apps).length}} 个应用</b>
        <p>{{!node.online?'盒子当前离线，以下为上次同步的记录。请到现场查看本机运行情况。':'请在现场网络打开这台盒子的边缘平台，用本机账号登录。添加摄像头 → 创建任务 → 选择应用并启动 → 查看检测结果。'}}</p>
        <el-button size="small" @click="handoff=true">查看交接信息</el-button>
      </div>
      <el-dialog v-model="handoff" title="现场操作指引" width="min(460px,94vw)">
        <p>请复制以下内容交给现场人员。视频地址和本机密码只在盒端填写。</p>
        <el-input type="textarea" readonly :rows="8" :model-value="instructions" @focus="$event.target.select()"/>
        <el-button type="primary" @click="copyInstructions">复制交接信息</el-button>
      </el-dialog>
      <details v-if="node.online"><summary>设备资源与运行负载</summary><div class="metrics">
        <div v-for="(label,k) in metrics" :key="k">{{ label }}<strong>{{ status[k] }}{{ k==='temperature'?' °C':'%' }}</strong></div>
        <div>TPU<strong>{{ status.tpu || "暂无" }}</strong></div>
      </div></details>
      <el-alert v-if="status.error||node.pending" :title="status.error||(status.installing?'设备正在下载或校验模型组件。':'正在等待设备回执，操作进度见下方记录。')" :closable="false" type="warning"/>
      <div class="line" v-if="mode!=='tasks'&&can('manage')">
        <span v-if="node.online && status.availableMiB!=null">可用存储 {{status.availableMiB}} MiB · 可用内存 {{status.memoryMiB}} MiB · 最近推理 {{status.runtimeBudgetMs}} ms</span>
        <span>当前负载建议上限 {{status.capacity||'待采集'}} 路 · 接入上限 {{box.Capacity}} 台</span>
        <el-button v-if="!node.frozen" text type="warning" @click="exception('freeze')">挂失冻结</el-button>
        <el-button v-else-if="data.admin" type="warning" @click="exception('recover')">人工核实解冻</el-button>
        <b v-else>已冻结，联系平台核实</b>
      </div>
      <fieldset :disabled="!!node.pending||busy||node.frozen">
        <template v-if="mode!=='tasks'">
        <div class="line">
          <div><h3>应用与路数</h3>
            <p v-if="counts.allocated">本机分配 {{counts.allocated}} 路 · {{node.online?'运行占用':'上次上报占用'}} {{counts.used}} 路 · 去重后 {{counts.models}} 个模型</p>
            <p v-else>设备已激活。下发应用并分配路数后，即可在盒端关联任务和服务。</p>
          </div>
          <el-button type="primary" v-if="can('deliver')" :disabled="!valid" @click="open('deploy')">下发应用</el-button>
        </div>
        <div class="row" v-for="a in box.Apps" :key="a.ID">
          <b>{{a.Name}} · v{{a.Version}}</b>
          <span>{{node.online?'占用':'上次占用'}} {{ slots(a.ID) }} / {{a.Streams}} 路 · {{status.latency?.[a.ID]?.toFixed(1)||"—"}} ms · {{a.Models.length}} 个模型
            <small v-if="node.online && slots(a.ID)>=a.Streams" class="failed"> · 已满，请先释放或增配</small>
            <small v-if="status.workload?.[a.ID]" style="display:block;line-height:1.7">{{ usageDetail(status.workload[a.ID]) }}</small>
          </span>
          <div v-if="can('deliver')">
            <el-button text :disabled="!valid" @click="open('deploy',a)">增配或升级</el-button>
            <el-button text v-if="(!store.customer||store.customer.manager)&&box.Previous?.[a.ID]" @click="open('rollback',a)">回滚</el-button>
            <small v-if="slots(a.ID)">卸载前请先在盒端停止使用</small><el-button v-if="!store.customer||store.customer.manager" text type="danger" :disabled="!!slots(a.ID)" @click="open('uninstall',a)">卸载</el-button>
          </div>
        </div>
        </template>
        <template v-if="mode!=='deploy'">
        <div class="line">
          <h3>摄像头 · {{Object.keys(box.Cameras).length}} / {{box.Capacity}}</h3>
          <p>请在盒端管理摄像头、创建任务和调整参数。</p>
        </div>
        <div class="row" v-for="(name,ID) in box.Cameras" :key="ID">{{name}}</div>
        <div class="line">
          <h3>任务状态 · {{Object.keys(box.Tasks).length}}</h3>
          <span v-if="!node.online">盒子离线，仅显示上次上报的记录。</span>
          <el-button v-if="data.admin&&can('operate')" :disabled="!node.online" @click="open('watch')">经现场许可预览 60 秒</el-button>
        </div>
        <div class="row" v-for="t in box.Tasks" :key="t.ID">
          <div><b>{{t.Name}} · {{box.Cameras[t.Camera]}}</b>
            <p>{{Object.keys(t.Settings).map(k=>box.Apps[k]?.Name).join('、')}}</p>
            <p v-for="(info,id) in (status.branches?.[t.ID]||{})" :key="id" class="branch">{{box.Apps[id]?.Name}} V{{info.version}} · {{info.frames}} 帧 · {{stamp(info.lastFrame)}}</p>
            <p v-if="t.Issues">{{ Object.values(t.Issues).join('、') }}</p>
            <img v-if="node.online&&status.preview?.[t.ID]" :src="'data:image/jpeg;base64,'+status.preview[t.ID]" alt="任务画面">
          </div>
          <div><span>{{taskState(t).label}}</span><p v-if="status.taskStatus?.[t.ID]?.sampleFPS">检测频率上限 {{status.taskStatus[t.ID].sampleFPS}} 帧/秒</p><p v-if="taskState(t).plan">设备时间 {{taskState(t).plan}}</p></div>
        </div>
        <p v-if="status.mediaConsent">现场许可 · 告警图片{{status.mediaConsent.alerts?'允许同步':'仅留本机'}} · 样本回流{{status.mediaConsent.returnSamples?'允许人工复核':'未授权'}} · 远程预览{{status.mediaConsent.preview?'允许申请':'未授权'}}</p>
        <details v-if="node.online && status.mediaConsent?.alerts && status.events?.length"><summary>近期告警 · {{status.events.length}}</summary><el-button text @click="loadHistory">查看 24 小时内最近 100 条</el-button>
          <div class="line">
            <el-select v-model="filterApp" placeholder="全部应用" clearable><el-option v-for="a in box.Apps" :key="a.ID" :label="a.Name" :value="a.ID"/></el-select>
            <el-select v-model="filterTask" placeholder="全部来源" clearable><el-option v-for="t in box.Tasks" :key="t.ID" :label="t.Name" :value="t.ID"/></el-select>
            <el-date-picker type="datetimerange" v-model="dates" start-placeholder="开始" end-placeholder="结束"/>
          </div>
          <div class="row" v-for="e in filtered" :key="e.time+e.task+e.app">
            <img :src="'data:image/jpeg;base64,'+e.image" alt="告警图">
            {{stamp(e.time)}} · {{box.Tasks[e.task]?.Name}} · {{box.Apps[e.app]?.Name}} · {{e.objects.map(x=>x.label).join('、')}}
            <el-button v-if="data.admin&&data.review&&can('operate')&&status.mediaConsent?.returnSamples&&e.returnSamples" @click="review(e)">复核脱敏样本</el-button>
          </div>
        </details>
        </template>
        <div class="line" v-if="mode==='devices'&&can('manage')">
          <h3>设备维护</h3>
          <div><el-button v-if="!store.customer||store.customer.manager" text @click="open('move')">迁移项目</el-button><el-button text @click="open('group')">调整分组</el-button>
            <template v-if="status.version?.startsWith('7.')">
              <span class="muted">现场修订 {{node.localRevision||0}}</span>
              <template v-if="status.suiteSession&&data.admin">
                <el-button text @click="open('upgrade')">整包升级</el-button>
                <el-button text :disabled="!status.previousSuite||sopBlocksRestore" @click="open('restore')">回退 {{status.previousSuite||'不可用'}}</el-button>
                <small v-if="sopBlocksRestore" class="failed">旧版本不支持包装齐套。请先卸载此设备上的 SOP 应用并确认回执后再回退。</small>
                <el-button text @click="open('reboot')">重启测试平台</el-button>
              </template>
            </template>
            <template v-else-if="data.admin">
              <el-button text @click="open('upgrade')">升级平台</el-button>
              <el-button text @click="open('restore')">回退平台</el-button>
              <el-button text @click="open('reboot')">重启设备</el-button>
            </template>
            <el-button v-if="!store.customer||store.customer.manager" text type="danger" @click="open('unbind')">解绑</el-button>
          </div>
        </div>
      </fieldset>
    </template>
    <template v-if="jobs.length">
      <h3 ref="orders">操作记录</h3><p v-if="jobs.some(j=>j.state==='offline')">离线办理时，请将离线包带回对应盒子导入，再将完成凭证上传到原订单。可在盒端重新导出回执。</p>
      <div v-for="batch in batches" :key="batch.id" class="row">
        <div><b>{{batch.name}} · 批次 {{batch.id.slice(0,6)}}</b>
          <p>已完成 {{batch.done}} / {{batch.total}} 台 · 失败 {{batch.failed.length}} 台 · 已取消 {{batch.cancelled}} 台</p>
          <el-progress :percentage="Math.floor(100*(batch.done+batch.failed.length+batch.cancelled)/batch.total)" :status="batch.failed.length?'exception':undefined"/>
        </div>
        <el-button v-if="batch.failed.length&&can('deliver')" @click="redo(batch.failed)">重新预检失败设备</el-button>
      </div>
      <div class="row" v-for="j in jobs.slice(0,limit)" :key="j.id" :id="'order-'+j.id" :class="{highlight:resumed.includes(j.id)}">
        <span>{{stamp(j.created)}} · 订单 {{j.id.slice(-8)}} · {{boxes.find(b=>b.ID===j.device)?.Name||j.device.slice(-6)}} · {{j.suite&&j.op==='reboot'?'重启测试平台':names[j.op]}} {{j.app}} {{j.version?'V'+j.version:''}} {{j.streams?j.streams+" 路":""}} · 批次 {{j.batch?.slice(0,6)}} · 操作人 #{{j.author}}</span>
        <b :class="{failed:j.state==='failed'}">{{ j.verify?'回执超时，待核实':j.state==='queued'&&j.due>now?'预约 '+stamp(j.due):stages[j.state] }} {{j.reason}}</b>
        <small v-if="j.legacy&&activeJob(j)">旧现场操作已隔离，不能再次投递。{{['sent','offline'].includes(j.state)?'请从原盒子重导本单回执并上传，无法核实时请联系平台管理员。':'请取消尚未交付的旧指令。'}}</small>
        <div v-else-if="activeJob(j)">
          <p>{{reservationText(j)}}</p>
          <small>{{orderHelp(j)}}</small>
        </div>
        <el-button v-if="j.state==='failed'&&j.op==='deploy'&&can('deliver')" link type="primary" @click="redo([j])">按原交付方式重新预检</el-button>
        <div v-if="(j.state==='queued'||((j.legacy||['upgrade','restore','reboot'].includes(j.op))&&j.state==='preparing'))&&allowed(j)">
          <el-button text v-if="j.op==='deploy'&&can('deliver')" @click="exception('reschedule',j)">改期</el-button>
          <el-button text type="danger" @click="exception('cancel',j)">取消订单</el-button>
        </div>
        <el-button v-if="!j.legacy&&j.state==='preparing'&&allowed(j)" @click="retry(j)">恢复交付</el-button>
        <div v-if="(j.state==='offline'||(j.legacy&&j.state==='sent'))&&allowed(j)" class="file-actions">
          <el-button v-if="!j.legacy" text type="primary" :disabled="!!downloading" @click="download(j)">{{downloading===j.id?'已下载 '+received+' MB':'下载离线包'}}</el-button>
          <label class="file-picker">上传回执
            <input type="file" accept=".cms" title="选择 CMS 回执文件" @change="receipt($event,j)">
          </label>
        </div>
      </div>
      <el-button v-if="limit<jobs.length" text @click="limit+=10">查看更多</el-button>
    </template>
    <el-dialog v-model="reviewing" title="复核脱敏样本" width="min(480px,94vw)" @closed="sample=null">
      <template v-if="sample">
        <img :src="'data:image/jpeg;base64,'+sample.image" alt="模糊处理后的样本">
        <p>请确认画面不含敏感信息。样本将写入本项目派生草稿，需后续标注。</p>
        <el-input-number v-model="draft" placeholder="派生草稿编号" :min="1"/>
        <el-button type="primary" :disabled="!draft" @click="approve">已复核，加入草稿</el-button>
      </template>
    </el-dialog>
    <el-dialog v-if="form" class="delivery-dialog" v-model="visible" :title="actionName(form.op)" width="min(610px,94vw)" top="4vh" :close-on-click-modal="false" @closed="form=null">
      <el-form label-position="top" :disabled="busy" @submit.prevent>
        <template v-if="form.op==='bind'">
          <p>激活到项目 · {{projects.find(p=>p.id===pid)?.name}}</p>
          <el-radio-group v-model="claimMode" aria-label="激活方式" @change="resetClaim">
            <el-radio-button value="online">在线激活</el-radio-button>
            <el-radio-button value="file">离线激活</el-radio-button>
          </el-radio-group>
          <template v-if="claimMode==='online'">
            <p>在盒端打开「应用与授权」，等当前注册码登记成功再复制。激活期间请保持盒子联网。</p>
            <el-form-item label="设备注册码" :error="form.device ? onlineCodeHint(form.device) : ''"><el-input v-model.trim="form.device" type="password" show-password autocomplete="off" placeholder="粘贴 PAIR- 开头的注册码" clearable @input="claimIssue=''"/></el-form-item>
          </template>
          <template v-else>
            <p>在盒端「应用与授权」下载申请文件，生成后 24 小时内上传。云端签发离线包后，由现场人员导入并带回回执。</p>
            <el-form-item label="离线申请文件">
              <div class="file-actions">
                <label class="file-picker" :class="{disabled:busy}">{{proof?'重新选择申请文件':'选择申请文件'}}
                  <input type="file" accept=".json,application/json" title="选择 JSON 离线申请文件" @change="importClaim" :disabled="busy">
                </label>
                <span role="status">{{checkingClaim?'正在核验设备签名…':proof?'已选择申请文件':'请选择 JSON 文件'}}</span>
              </div>
              <div v-if="proof">
                <b>已验签 · 设备尾号 {{proof.tail}}</b>
                <p>申请时间 {{stamp(proof.issued)}} · 有效至 {{stamp(proof.expiry)}}</p>
                <p v-if="claimExpired" class="failed">申请已过期，请在这台盒子重新导出。</p>
                <p v-else>请与现场设备尾号核对，确认一致后再激活。</p>
              </div>
            </el-form-item>
          </template>
          <el-alert v-if="claimIssue" type="warning" :title="claimIssue" :closable="false"/>
          <p>确认后预留 1 台，收到有效回执后占用设备额度。应用和模型在下发时另行分配。</p>
        </template>
        <el-select v-else-if="form.op==='move'" v-model="form.destination" placeholder="迁移空设备到同一客户的其他项目"><el-option v-for="p in projects.filter(p=>p.id!==pid&&p.manage)" :key="p.id" :value="p.id" :label="p.name"/></el-select>
        <p v-else-if="form.op!=='deploy'">{{box?.Name}} · {{box?.SN}} {{subject}}</p>
        <el-form-item v-if="form.op==='bind'" label="名称" required><el-input v-model.trim="form.Name" maxlength="90" placeholder="例如 仓库一号盒子"/></el-form-item>
        <el-form-item v-if="['bind','group'].includes(form.op)" label="设备分组"><el-input v-model.trim="form.Group"/></el-form-item>
        <template v-if="form.op==='deploy'">
          <p>当前项目 · {{projects.find(p=>p.id===pid)?.name}}　核对目标设备和路数后再下发</p>
          <el-form-item label="发布版本">
            <el-select v-model="release" placeholder="从应用发布中选择已构建版本">
              <el-option v-for="a in choices" :key="key(a)" :value="key(a)" :label="(['se7-native-v1','se7-targets-v1'].includes(a.Contract.Runtime)?'内置 · ':a.Contract.Runtime?.startsWith('se7-sop-')?'SOP · ':'')+a.Name+' · v'+a.Version"/>
            </el-select>
          </el-form-item>
          <el-alert v-if="selected?.Targets" type="info" :closable="false" :title="'需盒端 7.10.1 · 默认目标 '+selected.Targets.default"
            :description="selected.Targets.editable?'现场可选 1 至 5 个目标，限于 '+selected.Targets.allowed.join('、'):'目标已锁定，现场不能更改。'"/>
          <el-alert v-if="selected?.Contract?.Runtime==='se7-native-v1'" type="info" :closable="false"
            :title="selected.ID.startsWith('p5-native-vlm')?'外接 VLM 按模型编号计量，需在盒端确认发送节点。':'需要支持该应用的边缘平台。重复使用同一模型不重复扣减。'"/>
          <el-alert v-if="selected?.Contract?.Runtime?.startsWith('se7-sop-')" type="info" :closable="false"
            :title="'包装齐套需要边缘平台 '+(selected.Contract.Runtime==='se7-sop-v2'?'7.8.0':'7.7.0')+' 及以上。每个工位一台相机，安装后请在盒端标定槽位及出件区。按应用路数计量，工序不额外占路。'"/>
          <el-form-item label="筛选设备">
            <el-select v-model="group" clearable placeholder="全部分组"><el-option v-for="g in groups" :key="g" :label="g" :value="g"/></el-select>
            <el-checkbox v-model="onlineOnly">仅在线 · {{selected?.Chip||'全部芯片'}}</el-checkbox>
          </el-form-item>
          <p v-if="selected && incompatible.length">不适配 {{selected.Chip}} 的盒子已隐藏 · {{incompatible.map(b=>b.Name+'（'+b.Chip+'）').join('、')}}。请选择匹配版本或联系发布方补构建。</p>
          <p v-if="!filteredBoxes.length">没有符合条件的盒子，请调整筛选或激活兼容设备。</p>
          <el-button v-if="can('manage')" link type="primary" @click="addBox">保留选择，激活新盒子</el-button>
          <el-checkbox-group v-model="targets">
            <div v-for="b in filteredBoxes" :key="b.ID" class="row">
              <el-checkbox :value="b.ID" :label="b.ID" :disabled="!!data.nodes[b.ID]?.frozen||!!data.nodes[b.ID]?.pending">{{b.Name}} · {{b.Group}} · {{data.nodes[b.ID]?.pending?'待回执':data.nodes[b.ID]?.frozen?'冻结':data.nodes[b.ID]?.online?'在线':'离线'}}</el-checkbox>
              <div>原有 {{currentStreams(b)}} 路 → <el-input-number size="small" v-model="allocation[b.ID]" :min="Math.max(currentStreams(b),1)" :max="b.Capacity" :precision="0"/> 路</div>
            </div>
          </el-checkbox-group>
          <p>已选 {{targets.length}} 台 {{boxes.filter(b=>targets.includes(b.ID)).map(b=>b.Name).join("、")}}。填分配总路数，已装应用只能增配。同一模型由客户账户共享，按选择顺序核算。</p>
          <el-alert v-if="changes.length" type="warning" title="核对结果有变化，请确认最新结果" :description="changes.join('；')" :closable="false"/>
          <section v-if="quote" ref="summary" class="quote">
            <h3>本次新增 {{quote.Delta.Streams}} 路应用、{{quote.Delta.Models}} 个模型</h3>
            <p v-if="quote.Capabilities">{{quote.Capabilities.name}} · {{quote.Capabilities.chip}} · {{quote.Capabilities.uses.join(' / ')}} <template v-if="quote.Capabilities.minimum">· 盒端 ≥ {{quote.Capabilities.minimum}}</template></p>
            <p v-if="quote.TargetPolicy">默认目标 {{quote.TargetPolicy.default}} · {{quote.TargetPolicy.editable?'允许从指定列表选 1 至 5 个目标':'已锁定，现场不可更改'}}</p>
            <el-alert v-if="quote.Capabilities?.external" type="warning" :closable="false" title="安装不会自动授权发图。请在现场确认目标节点和画面授权，断网或超时无法完成复核。"/>
            <p>预计剩余应用 {{balance('Streams')}} 路，模型 {{balance('Models')}} 个。已包含在途预留。</p>
            <p>交付方式 · {{form.offline?'离线包':scheduled?'在线预约 '+stamp(scheduled):'在线立即下发'}}</p>
            <p>分配的是授权路数。运行负载仅供参考，增加授权不会增加硬件容量。实际能否启动由盒端检查。</p>
            <div v-for="row in quote.Rows" :key="row.Device" class="row">
              <div><b>{{row.Name||'设备'}} · 尾号 {{row.Device.slice(-6)}}</b>　{{row.Current||0}} → {{row.Streams||0}} 路　{{row.Version}}
                <p v-if="row.Reason" class="failed">{{row.Reason}}</p>
                <template v-else>
                  <p>新增 {{(row.Added||[]).join('、')||'无'}} · 复用 {{(row.Covered||[]).join('、')||'无'}}</p>
                  <p>{{row.Online?'在线':'离线，显示上次上报'}} · {{row.CurrentVersion?'V'+row.CurrentVersion+' → ':''}}V{{selected.Version}} · 接入上限 {{row.Capacity}}</p>
                  <p>完整模型组件约 {{formatMiB(row.Resources?.componentBytes)}}，实际下载量受缓存影响。</p>
                  <template v-if="row.Resources?.fresh">
                    <p>采集于 {{stamp(row.Resources.sampledAt)}} · 可用存储 {{row.Resources.availableMiB??'未知'}} MiB · 可用内存 {{row.Resources.memoryMiB??'未知'}} MiB</p>
                    <p v-if="row.Resources.maxStreams">运行 {{row.Resources.activeStreams??'未知'}} 路 · 预热 {{row.Resources.warmingStreams??'未知'}} 路 · 运行上限 {{row.Resources.maxStreams}} 路</p>
                    <p v-if="row.Resources.cycleMs!=null||row.Resources.equivalentMs!=null"><template v-if="row.Resources.equivalentMs!=null">按任务频率折算 {{row.Resources.equivalentMs}} ms</template><template v-else>最近单轮 {{row.Resources.cycleMs}} ms</template> · 预算 {{row.Resources.budgetMs??'未知'}} ms<span v-if="row.Resources.branchMs!=null"> · 此应用实测 {{row.Resources.branchMs}} ms</span></p>
                    <p v-if="row.Resources.detectorMs!=null">YOLO 检测折算耗时 {{row.Resources.detectorMs}} ms · 预算 160 ms</p>
                    <p v-if="!row.Resources.maxStreams">设备未上报完整运行负载，建议在现场核对。</p>
                  </template>
                  <p class="failed" v-for="note in resourceWarnings(row.Resources)" :key="note">{{note}}</p>
                  <p v-if="!row.Impact">现场依赖待核实，请在盒端确认。</p>
                  <p v-else-if="row.Impact.length">关联项 · {{row.Impact.map(impactLabel).join('、')}}</p>
                  <p v-if="row.CurrentVersion&&row.CurrentVersion!==selected.Version">升级可能中断关联服务。请先在现场停用，失败时保留原版，成功后核对参数再启动。</p>
                  <p v-if="row.Tasks?.length" class="failed">正在运行 · {{row.Tasks.join('、')}}，请先在盒端停止。</p>
                </template>
              </div>
            </div>
          </section>
          <el-alert v-if="scheduleInvalid" type="warning" :closable="false" :title="scheduleWarning"/>
          <el-form-item v-if="!form.offline" label="预约下发（留空立即执行）">
            <el-date-picker type="datetime" v-model="scheduledTime" :clearable="false" placeholder="选择本地时间"/>
            <el-button v-if="scheduled" link type="primary" @click="scheduled=0">取消预约，改为立即下发</el-button>
          </el-form-item>
        </template>
        <el-form-item v-if="maintenance" label="维护时间（留空立即执行，超过两分钟失效）"><el-date-picker type="datetime" v-model="due" placeholder="选择本地时间"/></el-form-item>
        <p v-if="form.op==='watch'">需现场开启预览许可。此次访问会记录操作人和时间。</p>
        <p v-if="form.op==='uninstall'">盒端完成卸载后返还应用路数，最后一次模型引用移除后返还模型授权。受影响的任务将停用并等待重新关联。<template v-if="!status.impact">涉及任务 {{Object.values(box.Tasks).filter(t=>t.Settings[form.ID]).map(t=>t.Name).join('、')||'无'}}。</template></p>
        <p v-if="form.op==='unbind'">将停止任务并移除 {{Object.keys(box.Apps).length}} 个应用。<template v-if="status.version?.startsWith('7.')">删除关联任务和计划，停用关联服务，保留原平台摄像头与历史事件。</template><template v-else>移除测试设备上的视频源和任务。</template>收到成功回执后返还设备额度、应用路数及无其他引用的模型额度。</p>
        <section v-if="['uninstall','unbind'].includes(form.op)&&status.impact" class="quote">
          <b>影响范围 · {{node.online?'最近一次同步':'离线前的记录'}}</b>
          <p v-if="!affected.length">没有关联任务、服务或已启用的巡检。</p>
          <div v-for="(r,i) in affected" :key="i" class="row">
            <span>{{impactLabel(r)}}</span>
            <b>{{form.op==='unbind'&&(r.group==='tasks'||r.cascade)?'删除配置':r.group==='patrols'?'停止巡检':'停用并等待重新关联'}}</b>
          </div>
          <p v-if="node.localRevision!==form.localRevision">现场配置已更新，请关闭后重新确认。</p>
        </section>
        <p v-if="['unbind','uninstall'].includes(form.op)">成功回执后预计返还 {{form.op==='unbind'?counts.allocated:box.Apps[form.ID]?.Streams}} 路，模型按账户最后一次引用结算。{{status.impact?'':'影响范围待核实，请先在现场确认。'}}</p>
        <aside v-if="['unbind','uninstall'].includes(form.op)" class="handoff">
          <b>将移除 {{removing.map(a=>a.Name+' V'+a.Version).join('、')||'当前设备绑定'}}</b>
          <p v-if="refund.unknown.length">模型引用尚未核实完整，返还总数待确认。<span v-if="refund.released.length">已确认可返还 {{refund.released.join('、')}}</span></p>
          <p v-else>按当前已安装的应用计算，预计返还 {{refund.released.length}} 个模型<span v-if="refund.released.length"> · {{refund.released.join('、')}}</span></p>
          <p v-if="refund.shared.length">仍有其他应用引用，继续占用 · {{refund.shared.join('、')}}</p>
          <p v-if="refund.unknown.length" class="failed">待核对的引用 · {{refund.unknown.join('、')}}</p>
          <p>其他订单的安装和卸载可能改变引用，最终以收到回执时的用量为准。</p>
        </aside>
        <el-form-item v-if="form.op==='unbind'" :label="'输入设备编号确认 '+box.ID"><el-input v-model.trim="form.confirm"/></el-form-item>
        <template v-if="maintenance">
          <el-alert v-if="status.needsMaintenanceApproval" :closable="false"
            :title="maintenanceHint || ('现场已批准 '+status.v5Health.approval.version+' 版本，许可截至 '+stamp(status.v5Health.approval.until))"
            :type="maintenanceHint?'warning':'success'"/>
          <p v-if="status.suiteSession">仅维护 18791 和配套测试推理服务，整机和原有服务保持运行。请先停止任务、文件作业及巡检。升级失败时恢复原版本。</p>
          <p>仅在线设备可维护，指令 2 分钟内有效。当前已启用任务（含等待计划）为 {{running||'无'}}。</p>
          <el-form-item :label="'再次输入设备编号确认 '+box.ID"><el-input v-model.trim="form.confirm"/></el-form-item>
        </template>
        <el-checkbox v-else-if="!['watch','bind'].includes(form.op)" v-model="form.offline" :disabled="form.op==='deploy'&&!!scheduled">离线交付，手动导入包并上传回执</el-checkbox>
        <p v-if="form.offline">下载离线包，在盒端「应用与授权」导入并下载回执，再回到本页上传。回执确认前保留原有占用或预留，设备暂时不能接收新操作。</p>
      </el-form>
      <template #footer>
        <el-button :disabled="busy" @click="visible=false">取消</el-button>
        <el-button type="primary" :loading="busy" :disabled="!!maintenanceHint||(form.op==='bind'&&claimMode==='file'&&(!proof||checkingClaim||claimExpired))||(form.op==='deploy'&&(scheduleInvalid||!selected||!targets.length||quote&&!quote.Rows.some(r=>r.Accepted)))" @click="submit()">{{form.op==='deploy'&&!quote?'核对额度':'确认'+actionName(form.op)}}</el-button>
      </template>
    </el-dialog>
  </section>
</template>
<script setup>
import {computed,onMounted,onBeforeUnmount,ref,watch} from 'vue'
import {ElMessage,ElMessageBox} from 'element-plus'
import request from '../../../api/request'
import { nextTick } from 'vue'
import {parseClaim,deviceUsage,taskDisplay,onlineCodeHint,activationFailure} from './activation'
import {key,labels,makeRequest} from './catalog'
import {useRoute} from 'vue-router'
import {useUserStore} from '../../../store/user'
import ApplicationShelf from './ApplicationShelf.vue'
import {targetPolicy,readDraft,writeDraft,matchRelease,resumeDelivery,scheduleBlocked,
  matchingOrders,remainingDraft,retryDraft,continueBinding,reservationText,orderHelp,resourceWarnings,releaseEstimate,impactLabel,quoteChanges} from './delivery'
const route=useRoute(),store=useUserStore()
const props=defineProps({customer:Number,valid:Boolean,state:Object,pid:Number,can:Function,mode:String,projects:Array})
const emit=defineEmits(['refresh'])
const data=ref({nodes:{},jobs:[]}),chosen=ref(''),busy=ref(false),limit=ref(8),now=ref(Date.now()/1000)
const visible=ref(false),form=ref(null),subject=ref(''),release=ref(''),targets=ref([]),due=ref(null),streams=ref(1)
const scheduled=ref(0)
const scheduledTime=computed({
  get:()=>scheduled.value>0?new Date(scheduled.value*1000):null,
  set:value=>{
    // The dedicated cancel button is the only way to clear an existing appointment.
    if(value instanceof Date&&Number.isFinite(value.getTime()))scheduled.value=Math.floor(value.getTime()/1000)||-1
  }
})
const scheduleWarning='预约时间已过或无效，请重新选择未来时间，或明确取消预约后再下发。'
const scheduleInvalid=computed(()=>scheduleBlocked(scheduled.value,form.value?.offline,now.value))
function checkSchedule(){
  now.value=Date.now()/1000
  if(!scheduleInvalid.value)return true
  ElMessage.warning(scheduleWarning)
  return false
}
const names={...labels,move:'迁移项目',camera:'添加摄像头',editCamera:'修改摄像头',deleteCamera:'删除摄像头',probe:'测试连接',watch:'预览任务',reboot:'整机重启',upgrade:'升级平台',restore:'回退平台'}
const stages={cancelled:'已取消',preparing:'准备中',queued:'等待设备',offline:'等待离线回执',sent:'等待执行结果',done:'已完成',failed:'失败'}
const metrics={cpu:'CPU',memory:'内存',disk:'数据分区',root:'系统分区',temperature:'温度'}
const url='/ai/projects/'+props.pid+'/fleet'
const boxes=computed(()=>props.state.Boxes.filter(b=>b.Real))
const box=computed(()=>boxes.value.find(b=>b.ID===chosen.value)||boxes.value[0])
const showProducts=ref(false),catalogEntries=ref([]),product=ref(null)
const isSam=computed(()=>['sam3','sam3_seg'].includes(product.value?.engine))
const restrictTargets=ref(false),terms=ref(''),defaults=ref([]),editable=ref(false)
const policy=computed(()=>targetPolicy(terms.value,defaults.value,editable.value))
async function products(){
 const r=await request.get(url+'/products')
 catalogEntries.value=r.data
 product.value=null
 showProducts.value=true
}
function editProduct(row){
 restrictTargets.value=!!row.targets
 terms.value=row.targets?.allowed.join(',')||''
 defaults.value=row.targets?.default.split(',')||[]
 editable.value=row.targets?.editable??false
 const previous=Math.max(...catalogEntries.value.filter(v=>v.id===row.id).map(v=>v.version))
 product.value={name:row.name,confidence:row.confidence,engine:row.engine,previous,
  model:row.models[0].replace(/^native-(vlm-)?/,'')}
}
async function publishProduct(){
 const payload={...product.value}
 if(isSam.value&&restrictTargets.value){
   if(policy.value.issue)return ElMessage.warning(policy.value.issue)
   payload.targets=policy.value.targets
 }
 const note=!isSam.value?'':payload.targets?'默认目标 '+payload.targets.default+'，'+(payload.targets.editable?'仅可在列表中选择。':'现场不可更改。'):'新版本不限制现场目标词。'
 if(!await ElMessageBox.confirm(note+'将向有权限的项目开放这个配置版本，已安装应用保持原状。','确认发布').catch(()=>false))return
 busy.value=true
 try{await request.post(url+'/products',payload);await products();emit('refresh')}finally{busy.value=false}
}
const node=computed(()=>data.value.nodes[box.value?.ID]||{})
const status=computed(()=>node.value.status||{})
const sopBlocksRestore=computed(()=>{
  const prior=/^7\.(\d+)\.\d+$/.exec(status.value.previousSuite||'')
  return !!prior&&Object.values(box.value?.Apps||{}).some(a=>Number(prior[1])<(a.Contract?.Runtime==='se7-sop-v2'?8:7)&&a.Contract?.Runtime?.startsWith('se7-sop-'))
})
const removing=computed(()=>Object.values(box.value?.Apps||{}).filter(a=>form.value?.op==='unbind'||a.ID===form.value?.ID))
const refund=computed(()=>releaseEstimate(removing.value,props.state.ModelRefs||props.state.Refs))
const affected=computed(()=>(status.value.impact||[]).filter(r=>form.value?.op==='unbind'||r.apps.includes(form.value?.ID)))
const actionName=op=>op==='reboot'&&status.value.suiteSession?'重启测试平台':names[op]
const activeJob=j=>['preparing','sent','offline','queued'].includes(j.state)
const jobs=computed(()=>data.value.jobs)
const binding=computed(()=>jobs.value.find(j=>j.op==='bind'&&['queued','sent','offline','preparing'].includes(j.state)))
const batches=computed(()=>{
 const map=new Map()
 for(const j of jobs.value){
   if(j.op!=='deploy'||!j.appId)continue
   if(!map.has(j.batch))map.set(j.batch,{id:j.batch,name:j.app,total:0,done:0,cancelled:0,failed:[]})
   const b=map.get(j.batch)
   b.total++
   if(j.state==='done')b.done++
   if(j.state==='cancelled')b.cancelled++
   if(j.state==='failed')b.failed.push(j)
 }
 return [...map.values()].filter(b=>b.total>1||b.failed.length).slice(0,8)
})
function redo(rows){
 const a=props.state.Apps.find(a=>a.ID===rows[0].appId&&a.Version===rows[0].version)
 const available=rows.filter(j=>boxes.value.some(b=>b.ID===j.device)&&!data.value.nodes[j.device]?.pending)
 if(!a||!available.length)return ElMessage.warning('原版本或设备已不可用，请刷新核实')
 const restored=retryDraft(available)
 if(!restored)return ElMessage.warning('交付方式或预约时间不同，请按单重新预检')
 chosen.value=available[0].device
 saveDraft(restored)
 begin(a)
}
const available=computed(()=>props.state.Apps.filter(a=>a.Contract))
const choices=computed(()=>available.value.filter(a=>!form.value?.ID||(a.ID===form.value.ID&&a.Version>=box.value.Apps[a.ID].Version)))
const selected=computed(()=>choices.value.find(a=>key(a)===release.value))
const summary=ref(),orders=ref(),handoff=ref(false)
const changes=ref([]),resumed=ref([]),draftIssue=ref(false)
const draftSaved=ref(readDraft(store,props.customer,props.pid))
const pendingApp=computed(()=>matchRelease(available.value,draftSaved.value?.app,draftSaved.value?.version))
const missing=ref(false)
const allowed=j=>props.can(j.legacy?'operate':['deploy','rollback','uninstall'].includes(j.op)?'deliver':'manage')
const instructions=computed(()=>[
  props.projects.find(p=>p.id===props.pid)?.name+' · '+box.value?.Name+' · 尾号 '+box.value?.ID.slice(-6),
  ...Object.values(box.value?.Apps||{}).map(a=>{
    const order=jobs.value.find(j=>j.device===box.value.ID&&j.appId===a.ID&&j.version===a.Version&&j.state==='done')
    return a.Name+' V'+a.Version+' · 已分配 '+a.Streams+' 路'+(order?' · 订单尾号 '+order.id.slice(-8):'')
  }),
  '请在现场网络登录这台盒子的边缘平台。添加摄像头，创建任务，选择应用并启动。请在预览页确认画面和检测结果。'
].join('\n'))
async function copyInstructions(event){
 const area=event.currentTarget.closest('.el-dialog').querySelector('textarea')
 area.focus();area.select()
 try{
   if(navigator.clipboard)await navigator.clipboard.writeText(instructions.value)
   else if(!document.execCommand('copy'))throw Error()
   ElMessage.success('已复制交接信息')
 }catch{ElMessage.info('已选中文本，请手动复制')}
}
function saveDraft(d){
  draftSaved.value=d
  draftIssue.value=writeDraft(store,props.customer,props.pid,d)===false
}
function discard(){saveDraft(null);missing.value=false}
function remember(){
  if(form.value?.op!=='deploy'||!selected.value||!visible.value)return
  saveDraft({app:selected.value.ID,version:selected.value.Version,targets:[...targets.value],allocation:{...allocation.value},
             offline:form.value.offline,due:scheduled.value})
}
function begin(app){
  missing.value=false
  const d=draftSaved.value
  const same=d?.app===app.ID&&d.version===app.Version
  if(!same)saveDraft({app:app.ID,version:app.Version,targets:[],allocation:{}})
  if(!boxes.value.length){
    if(binding.value)return ElMessage.info('已有激活订单，请等待确认或在下方上传回执')
    if(props.can('manage'))open('bind')
    else ElMessage.warning('请联系项目负责人激活设备')
    return
  }
  const restored=resumeDelivery(boxes.value,app,d,data.value.nodes)
  open('deploy')
  release.value=key(app)
  Object.assign(allocation.value,restored.allocation)
  targets.value=restored.targets
  form.value.offline=restored.offline
  scheduled.value=restored.due
  now.value=Date.now()/1000
  if(restored.invalid.length)ElMessage.warning('部分设备、版本或路数已变化，请重新选择')
  remember()
}
function addBox(){
  remember()
  open('bind')
}
const quote=ref(),allocation=ref({}),group=ref(''),onlineOnly=ref(false),history=ref([])
const groups=computed(()=>[...new Set(boxes.value.map(b=>b.Group))])
const currentStreams=b=>b.Apps[selected.value?.ID]?.Streams||0
const balance=k=>quote.value.Limits[k]===-1?'无限制':quote.value.Limits[k]-quote.value.Held[k]
const incompatible=computed(()=>boxes.value.filter(b=>b.Chip!==selected.value?.Chip))
const filteredBoxes=computed(()=>boxes.value.filter(b=>(!group.value||b.Group===group.value)&&(!onlineOnly.value||data.value.nodes[b.ID]?.online)&&(!selected.value||b.Chip===selected.value.Chip)))
const deliveryInputs=[targets,release,allocation,scheduled,()=>form.value?.offline]
let inputRevision=0
watch(deliveryInputs,()=>{quote.value=null;inputRevision++},{deep:true,flush:'sync'})
// Finish version defaults before restoring the draft; persist only the final selection.
watch(release,(_,previous)=>{
  if(previous&&form.value?.op==='deploy'){
    scheduled.value=0
    form.value.offline=false
  }
  targets.value=targets.value.filter(id=>boxes.value.some(b=>b.ID===id&&b.Chip===selected.value?.Chip))
  for(const b of boxes.value)allocation.value[b.ID]=Math.max(currentStreams(b),1)
},{flush:'sync'})
watch(deliveryInputs,remember,{deep:true,flush:'post'})
watch([chosen,()=>status.value.mediaConsent?.epoch,()=>node.value.online],()=>{
 history.value=[];reviewing.value=false;sample.value=null;filterTask.value='';filterApp.value=''
})
async function loadHistory(){
 const id=box.value.ID,epoch=status.value.mediaConsent?.epoch
 const res=await request.get(url+'/'+id+'/history')
 if(box.value?.ID===id&&node.value.online&&epoch===status.value.mediaConsent?.epoch)history.value=res.data
}
const claimMode=ref('online'),proof=ref(null),checkingClaim=ref(false),claimIssue=ref('')
const claimExpired=computed(()=>!!proof.value&&now.value>=proof.value.localExpiry)
let fileRead=0
function resetClaim(){
  fileRead++
  claimIssue.value=''
  proof.value=null
  checkingClaim.value=false
  form.value.device=''
  delete form.value.application
  form.value.offline=claimMode.value==='file'
}
async function importClaim(event){
  const f=event.target.files[0]
  if(!f)return
  resetClaim()
  const id=fileRead, input=event.target, target=form.value
  checkingClaim.value=true
  const same=()=>!closed&&target===form.value&&id===fileRead
  try{
    if(f.size>20000)throw Error()
    const claim=parseClaim(await f.text())
    if(!same())return
    const started=Date.now()/1000
    const {data:verified}=await request.post(url+'/claim-preview',claim)
    if(!same())return
    Object.assign(target,claim)
    proof.value={...verified,localExpiry:started+verified.expiry-verified.now}
    now.value=Date.now()/1000
  }catch(err){
    if(same()){
      input.value=''
      if(!err.response)ElMessage.error('未能核实申请，请检查文件及网络后重试')
    }
  }finally{
    if(same())checkingClaim.value=false
  }
}
async function exception(op,j){
 const body={op,device:j?.device||box.value.ID,id:j?.id}
 if(op==='reschedule'){
  const result=await ElMessageBox.prompt('输入新的本地执行时间，例如 2027-02-01 14:30','调整预约').catch(()=>null)
  if(!result)return
  body.due=Math.floor(Date.parse(result.value.replace(' ','T'))/1000)
  if(!Number.isFinite(body.due))return ElMessage.warning('时间格式不正确')
 }else if(op==='cancel'){
  if(!await ElMessageBox.confirm('仅未领取订单可取消，确认后释放本次预留。','取消订单').catch(()=>false))return
 }else{
  const result=await ElMessageBox.prompt('记录核实依据。冻结只暂停新指令，离线许可和已占用额度保留。',op==='freeze'?'挂失冻结':'人工核实解冻').catch(()=>null)
  if(!result)return
  body.note=result.value
 }
 await request.post(url+'/exception',body)
 await load()
 emit('refresh')
}
const taskState=t=>taskDisplay(t,status.value,node.value.online,now.value)
const running=computed(()=>Object.values(box.value?.Tasks||{}).filter(t=>taskState(t).enabled).map(t=>t.Name).join('、'))
const maintenance=computed(()=>['reboot','upgrade','restore'].includes(form.value?.op))
const maintenanceHint=computed(()=>{
  if(!maintenance.value||!status.value.needsMaintenanceApproval)return ''
  const health=status.value.v5Health
  if(!node.value.online||!health)return '等待设备在线并上报健康状态。'
  if(!health.ready||health.blockers?.length)return health.blockers?.join('、')||'请先完成设备健康检查。'
  const current=status.value.version
  const expected=form.value.op==='restore'?status.value.previousSuite:form.value.op==='reboot'?current:''
  const permit=health.approval
  const start=due.value?Math.max(now.value,due.value.getTime()/1000):now.value
  if(!permit?.version||permit.until<=start||expected&&permit.version!==expected){
    return '请现场管理员在盒端「批次维护许可」批准'+(expected||'目标升级')+'版本。执行时间须在许可有效期内。'
  }
  return ''
})
const usageDetail=r=>[
  ['实时',r.tasks],['视频',r.video],['图片',r.image],['其他',r.other]
].filter(([,n])=>n>0).map(([k,n])=>k+' '+n+' 路').join(' · ').concat(r.queued?'　排队 '+r.queued+' 项（未占路）':'').trim() || '空闲'
const slots=id=>status.value.usage?.[id]??Object.values(box.value.Tasks).filter(t=>t.Running&&t.Settings[id]).length
const counts=computed(()=>deviceUsage(box.value?.Apps,slots))
const formatMiB=n=>Number.isFinite(n)?Math.ceil(n/1048576*10)/10+' MiB':'大小未知'
const stamp=v=>v?new Date(v*1000).toLocaleString('zh-CN'):'暂无'
const filterApp=ref(''), filterTask=ref(''), dates=ref(null), sample=ref(null), reviewing=ref(false), draft=ref()
const filtered=computed(()=>(history.value.length?history.value:status.value.events||[]).filter(e=>
  (!filterApp.value||e.app===filterApp.value)&&(!filterTask.value||e.task===filterTask.value)&&
  (!dates.value||(e.time*1000>=dates.value[0]&&e.time*1000<=dates.value[1]))))
async function review({app,task,time}){
  const body={app,task,time,device:box.value.ID}
  const r=await request.post(url+'/sample',body)
  sample.value={...r.data,body}
  reviewing.value=true
}
async function approve(){
  await request.post(url+'/sample',{...sample.value.body,draft:draft.value,approved:sample.value.digest})
  reviewing.value=false
  ElMessage.success('样本已加入派生草稿')
}
let timer,closed=false,signature
async function load(){
  clearTimeout(timer)
  if(closed)return
  try {
    const d=draftSaved.value
    const pending=[d?.binding,...(d?.requests||[])].filter(id=>typeof id==='string'&&/^[a-f0-9]{32}$/.test(id)).slice(0,65)
    const params=pending.length?{requests:pending.join(',')}:{}
    if(typeof route.query.order==='string'&&/^[a-f0-9]{32}$/.test(route.query.order))params.order=route.query.order
    const res=await request.get(url,{params})
    if(closed)return
    data.value=res.data
    now.value=Date.now()/1000
    const sig=jobs.value.map(j=>j.id+j.state).join()+Object.values(data.value.nodes).map(n=>n.localRevision).join()
    if(signature!==undefined&&signature!==sig)emit('refresh')
    signature=sig
    if(box.value)chosen.value=box.value.ID
  }finally{
    if(!closed)timer=setTimeout(load,status.value.preview?550:4500)
  }
}
async function showOrder(id){
  const idx=jobs.value.findIndex(j=>j.id===id)
  if(idx<0)return ElMessage.info('当前项目没有找到这笔近期订单，请核对项目或查看账户流水。')
  limit.value=Math.max(idx+1,limit.value)
  await nextTick()
  document.getElementById('order-'+id)?.scrollIntoView({block:'center'})
}
// A delayed receipt and the refreshed box list can arrive in either order.
const initialized=ref(false)
const bound=computed(()=>{
  const d=draftSaved.value
  if(!initialized.value||!d?.binding||!props.valid||!props.can('deliver')||props.mode==='tasks')return null
  if(route.query.order&&route.query.order!==d.binding)return null
  if(route.query.app&&(route.query.app!==d.app||route.query.version!==String(d.version)))return null
  return continueBinding(d,jobs.value,boxes.value,store.userInfo?.id)
})
watch([bound,visible,form,busy,pendingApp],async()=>{
  if(closed||!bound.value||visible.value||form.value||busy.value||!pendingApp.value)return
  const {draft,device}=bound.value
  chosen.value=device
  saveDraft(draft)
  begin(pendingApp.value)
  ElMessage.success('盒子已激活，占用 1 台设备。请核对应用与路数。')
  await nextTick()
  if(!closed&&visible.value&&form.value?.op==='deploy'&&targets.value.includes(device))await submit(true)
},{flush:'post'})
onMounted(async()=>{
  if(boxes.value.some(b=>b.ID===route.query.device))chosen.value=route.query.device
  await load()
  if(closed)return
  initialized.value=true
  if(route.query.order){
    if(jobs.value.some(j=>j.id===route.query.order))resumed.value=[route.query.order]
    return showOrder(route.query.order)
  }
  if(props.mode!=='deploy'||!props.can('deliver'))return
  const {app,version}=route.query
  const exact=matchRelease(available.value,app,version)
  const d=draftSaved.value
  const same=d&&(!(app||version)||(app===d.app&&String(d.version)===version))
  if(same&&d.binding){
    const bind=jobs.value.find(j=>j.id===d.binding&&j.op==='bind'&&String(j.author)===String(store.userInfo?.id))
    if(bind&&bind.state==='done'){
      if(!pendingApp.value)missing.value=true
      return
    }
    if(bind&&activeJob(bind))return showOrder(bind.id)
  }
  if(same){
    const matched=matchingOrders(d,jobs.value,store.userInfo?.id)
    if(matched.length){
      resumed.value=matched.map(j=>j.id)
      saveDraft(remainingDraft(d,matched.map(j=>j.device)))
      return showOrder(resumed.value[0])
    }
    if(d.requests?.length){
      ElMessage.warning('未找到原下发请求，请先核对操作记录，确认未提交后再继续。')
      return
    }
  }
  if((app||version)&&!exact){
    missing.value=true
    return
  }
  if(exact&&props.valid)await begin(exact)
  else missing.value=!!draftSaved.value&&!pendingApp.value
})
onBeforeUnmount(()=>{closed=true;clearTimeout(timer)})
function open(op,item={}){
  const b=box.value
  quote.value=null;changes.value=[];group.value='';onlineOnly.value=false
  allocation.value=Object.fromEntries(boxes.value.map(x=>[x.ID,x.Apps[item.ID]?.Streams||1]))
  claimMode.value='online'
  claimIssue.value=''
  proof.value=null
  checkingClaim.value=false
  fileRead++
  form.value={op,request:makeRequest(),device:op==='bind'?'':b?.ID,ID:item.ID||'',Name:item.Name||'',Group:b?.Group||'默认组',
    offline:false,seq:node.value.seq||0,localRevision:node.value.localRevision||0}
  if(op==='rollback')form.value.App={ID:item.ID,Version:b.Previous[item.ID].Version,Streams:item.Streams}
  subject.value=item.Name||''
  targets.value=b?[b.ID]:[]
  streams.value=item.Streams||1
  release.value=item.Streams?key(item):''
  due.value=null
  scheduled.value=0
  visible.value=true
}
async function submit(reviewOnly=false){
  if(busy.value)return
  const f=form.value
  if(f.op==='bind'){
    claimIssue.value=''
    now.value=Date.now()/1000
    if(claimMode.value==='file'&&(!proof.value||claimExpired.value))return ElMessage.warning('请重新导出有效的盒端申请')
    if(claimMode.value==='file'&&!f.application)return ElMessage.warning('请先选择离线申请文件')
    if(claimMode.value==='online'&&onlineCodeHint(f.device))return ElMessage.warning(onlineCodeHint(f.device))
    if(!f.Name||!f.Group)return ElMessage.warning('请填写设备名称与分组')
  }
  if(f.op==='unbind'&&f.confirm!==box.value.ID)return ElMessage.warning('请核对并输入完整设备编号')
  if(maintenance.value)f.due=due.value?Math.floor(due.value.getTime()/1000):0
  let list=[f]
  if(f.op==='deploy'){
    if(!props.valid)return ElMessage.warning('请先续费套餐，再下发或增配')
    const a=selected.value
    if(!a||!targets.value.length)return ElMessage.warning('请选择版本和目标设备')
    if(targets.value.some(id=>data.value.nodes[id]?.pending||data.value.nodes[id]?.frozen))return ElMessage.warning('所选设备有待确认订单或已冻结，请先核对状态')
    if(busy.value||!checkSchedule())return
    const revision=inputRevision
    const before=quote.value
    busy.value=true
    try{
      const r=await request.post(url+'/quote',{app:a.ID,version:a.Version,offline:f.offline,due:scheduled.value,targets:targets.value.map(device=>({device,streams:allocation.value[device]}))},{timeout:60000})
      if(closed||form.value!==f||!visible.value||revision!==inputRevision||!checkSchedule())return
      quote.value=r.data
      changes.value=before?quoteChanges(before,r.data):[]
      if(reviewOnly||!before||changes.value.length){
        await nextTick()
        summary.value?.scrollIntoView({block:'nearest'})
        return
      }
    }catch{quote.value=null;return}
    finally{busy.value=false}
    const accepted=quote.value.Rows.filter(r=>r.Accepted)
    if(!accepted.length)return ElMessage.warning('没有通过预检的目标，请调整设备和路数')
    if(accepted.length<targets.value.length&&!await ElMessageBox.confirm('仅向通过预检的 '+accepted.length+' 台设备下发？','存在未通过的设备').catch(()=>false))return
    if(!quote.value||closed||form.value!==f||!visible.value||revision!==inputRevision||!checkSchedule())return
    list=accepted.map(({Device:device,Seq,LocalRevision},i)=>({...f,device,batch:f.request,request:i?makeRequest():f.request,seq:Seq,localRevision:LocalRevision,
      quoteRevision:quote.value.Revision+i,reviewedDigest:quote.value.Digest,
      App:{ID:a.ID,Version:a.Version,Streams:allocation.value[device]},due:scheduled.value}))
  }

  if(f.op==='deploy'){
    remember()
    saveDraft({...draftSaved.value,requests:list.map(b=>b.request)})
  }
  if(['uninstall','unbind'].includes(f.op))f.quoteRevision=props.state.Revision
  const bindingDraft=f.op==='bind'&&props.mode==='deploy'&&draftSaved.value&&props.can('deliver')?draftSaved.value:null
  if(bindingDraft)saveDraft({...bindingDraft,binding:f.request})
  const acceptedDevices=[]
  let sent=0
  busy.value=true
  try{
    for(const body of list){
      if(f.op==='deploy'&&scheduleBlocked(body.due,body.offline,Date.now()/1000)){
        ElMessage.warning(scheduleWarning)
        break
      }
      try{
        await request.post(url,body,{timeout:90000})
        acceptedDevices.push(body.device)
        sent++
      }
      catch(err){
        if(f.op==='deploy'){
          quote.value=null
          if(!err.response||err.response.status>=500){
            visible.value=false
            ElMessage.warning('提交结果待核对，先查看原订单。刷新后会按请求编号恢复进度。')
            return
          }
          if(list.length===1){f.request=makeRequest();remember();return}
        }else{
          if(bindingDraft&&err.response?.status<500)saveDraft(bindingDraft)
          if(f.op==='bind'&&form.value===f) {
            claimIssue.value=activationFailure(err.response?.status,err.response?.data?.message,!!f.offline)
          }
          return
        }
      }
    }
    if(f.op==='deploy'){
      const remaining=remainingDraft(draftSaved.value,acceptedDevices)
      resumed.value=list.filter(b=>acceptedDevices.includes(b.device)).map(b=>b.request)
      if(remaining){
        ElMessage.warning('已提交 '+sent+' 台，另有 '+remaining.targets.length+' 台未提交，已保留在草稿中。')
        saveDraft(remaining)
        targets.value=remaining.targets
        f.request=makeRequest()
        quote.value=null
        return
      }
      discard()
    }
    visible.value=false
    ElMessage.success('已提交，请查看盒端执行结果')
  }finally{
    busy.value=false
    await load()
    emit('refresh')
    if(sent)orders.value?.scrollIntoView({block:'nearest'})
  }
}
async function retry(j){
  await request.post(url+'/'+j.id+'/retry',{}, {timeout:90000})
  await load()
}
const downloading=ref(''),received=ref(0)
async function download(j){
  if(downloading.value)return
  downloading.value=j.id
  received.value=0
  try{
    const blob=await request.get(url+'/'+j.id+'/file',{responseType:'blob',timeout:0,
      onDownloadProgress:e=>{received.value=(e.loaded/1048576).toFixed(1)}})
    const a=document.createElement('a')
    a.href=URL.createObjectURL(blob);a.download='SE7-'+j.id+'.cms';a.click()
    setTimeout(()=>URL.revokeObjectURL(a.href),30000)
  }finally{downloading.value=''}
}
async function receipt(e,j){
  const file=e.target.files[0]
  e.target.value=''
  if(!file)return
  if(!file.size||file.size>2000000)return ElMessage.warning('请选择有效的 CMS 回执，大小不超过 2 MB')
  const packet=await file.arrayBuffer()
  const {data:result}=await request.post(url+'/'+j.id+'/file',packet,{headers:{'Content-Type':'application/octet-stream'}})
  if(result.repeated)ElMessage.info('这笔订单已处理，未重复结算')
  else if(result.state==='done')ElMessage.success('回执已核对，订单已完成')
  else if(result.state==='failed')ElMessage.warning(result.reason||'盒端未完成操作，请核对失败原因')
  await load()
  emit('refresh')
}
</script>
<style scoped>
.fleet{min-width:0;background:var(--el-bg-color);border:1px solid var(--el-border-color-lighter);border-radius:12px;padding:20px;overflow-wrap:anywhere}
.handoff{background:var(--el-color-primary-light-9);padding:14px;margin:12px 0;border-radius:10px}
.fleet :deep(.delivery-dialog){display:flex;flex-direction:column;max-height:91dvh;margin-bottom:0}
.fleet :deep(.delivery-dialog .el-dialog__body){overflow:auto;min-height:0;padding-right:6px}
.fleet :deep(.el-dialog__footer){flex:none}
.fleet :deep(.el-dialog__header){flex:none}
.file-actions{display:flex;align-items:center;flex-wrap:wrap;gap:6px 12px;max-width:100%;color:var(--el-text-color-secondary)}
.file-picker{position:relative;display:inline-flex;align-items:center;justify-content:center;box-sizing:border-box;min-height:36px;max-width:100%;padding:6px 12px;line-height:1.4;color:var(--el-color-primary);border:1px solid var(--el-color-primary-light-5);border-radius:var(--el-border-radius-base)}
.file-picker:hover{background:var(--el-color-primary-light-9)}
.file-picker:focus-within{outline:2px solid var(--el-color-primary);outline-offset:2px}
.file-picker input{position:absolute;inset:0;width:100%;height:100%;max-width:100%;min-width:0;opacity:0;margin:0;cursor:pointer}
.file-picker.disabled{opacity:.6;pointer-events:none}
@media(max-width:620px){.fleet{padding:10px}.fleet :deep(.el-checkbox){white-space:normal;height:auto;min-height:32px}.fleet :deep(.el-checkbox__label){white-space:normal}.line>*{max-width:100%}}
.quote{padding:12px;background:var(--el-fill-color-light)}.fleet{color:var(--el-text-color-primary)}
.fleet h2,.fleet h3,.fleet p{margin:0}
.fleet p{color:var(--el-text-color-secondary);font-size:13px;line-height:1.65;margin:5px 0}
.line,.row,.metrics{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
.line{margin:12px 0}.row{font-size:14px;border-bottom:1px solid var(--el-border-color-lighter);padding:10px 0}
.metrics{background:var(--el-fill-color-light);padding:15px;border-radius:8px;font-size:13px}
.metrics strong{display:block;margin-top:6px;font-size:16px}
.highlight{box-shadow:inset 3px 0 var(--el-color-primary);padding-left:10px;background:var(--el-color-primary-light-9)}
.branch{font-size:13px;color:var(--el-text-color-secondary)}
.chooser{max-width:310px}.failed{color:var(--el-color-danger)}
fieldset{min-width:0;border:0;padding:0}fieldset:disabled{opacity:.68;pointer-events:none}
img{max-width:280px;width:100%;border-radius:6px}
details{margin-block:16px}summary{cursor:pointer}input{max-width:160px}
</style>
