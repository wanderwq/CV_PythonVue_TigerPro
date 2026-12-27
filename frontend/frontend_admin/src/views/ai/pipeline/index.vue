<template>
  <div class="eva-studio" :class="{ immersive }" ref="studio">
    <header class="eva-topbar">
      <strong>高级节点编排</strong><span>/</span>
      <input class="application-name" aria-label="应用名称" v-model="form.name" maxlength="128" />
      <span class="revision" :class="{ dirty }">{{
        dirty ? '未保存版本' : editId && !history.length ? '待配置' : 'v' + (history.find((h) => h.id === oldId)?.version || 1)
      }}</span>
      <span v-if="targetChip" class="revision">{{ targetChip }}{{ targetChip === 'BM1684X' ? ' · 边缘预览' : targetChip !== 'NVIDIA GPU' ? ' · 仅配置' : '' }}</span>
      <button title="查看和切换配置版本" @click="openList">
        <el-icon><Clock /></el-icon>
      </button>
      <div class="spacer"></div>
      <el-select class="template-choice" v-model="templateId" placeholder="选择模板" @change="applyTemplate">
        <el-option v-for="t in templates" :key="t.id" :label="t.name" :value="t.id" />
      </el-select>
      <button @click="leave" title="关闭应用配置">
        <el-icon><Close /></el-icon>
      </button>
    </header>
    <div class="compact-advice" role="status">
      复杂编排建议在电脑上编辑。{{dirty?(recoverable?'本页草稿已暂存，换设备前请保存版本。':'请先保存版本再离开。'):'已保存的版本可在电脑上继续编辑。'}}
    </div>
    <div v-if="mainTab === 'flow'" class="tools">
      <button title="添加节点" :class="{ chosen: library }" @click="library = !library">
        <el-icon><DocumentAdd /></el-icon>
      </button>
      <button title="删除选中项" @click="removeCurrent">
        <el-icon><Delete /></el-icon>
      </button>
      <button title="放大" @click="zoomIn()">
        <el-icon><ZoomIn /></el-icon>
      </button>
      <button title="缩小" @click="zoomOut()">
        <el-icon><ZoomOut /></el-icon>
      </button>
      <button title="适应画布" @click="fitGraph">
        <el-icon><Aim /></el-icon>
      </button>
      <button title="切换全屏编辑" @click="toggleSize">
        <el-icon><FullScreen /></el-icon>
      </button>
      <div class="spacer"></div>
      <button title="水平布局" :class="{ chosen: layout === 'horizontal' }" @click="arrange('horizontal')">
        <el-icon><More /></el-icon>
      </button>
      <button title="垂直布局" :class="{ chosen: layout === 'vertical' }" @click="arrange('vertical')">
        <el-icon style="transform: rotate(90deg)"><More /></el-icon>
      </button>
      <button title="应用列表" @click="openList">
        <el-icon><Grid /></el-icon>
      </button>
      <button title="显示网格" :class="{ chosen: grid }" @click="grid = !grid">
        <el-icon><Menu /></el-icon>
      </button>
      <button title="画布居中" @click="centerGraph">
        <el-icon><Position /></el-icon>
      </button>
    </div>
    <div v-show="mainTab === 'flow'" class="eva-body">
      <aside v-if="library" class="eva-rail library">
        <div class="rail-hd">
          添加节点
          <button title="搜索插件" @click="searchOpen = !searchOpen">
            <el-icon><Search /></el-icon>
          </button>
          <div class="spacer"></div>
          <button title="关闭插件库" @click="library = false">
            <el-icon><Close /></el-icon>
          </button>
        </div>
        <el-input
          v-if="searchOpen || search"
          v-model="search"
          autofocus
          placeholder="搜索名称或用途"
          clearable
        />
        <div class="categories">
          <button
            v-for="g in componentGroups"
            :key="g.key"
            :class="{ active: category === g.key }"
            @click="chooseGroup(g.key)"
          >
            {{ g.label }}
          </button>
        </div>
        <section v-for="[name, list] in sections" :key="name">
          <button
            class="fold"
            :aria-expanded="!!search || expanded === name"
            @click="expanded = expanded === name ? '' : name"
          >
            {{ name }}<el-icon><ArrowDown v-if="expanded === name || search" /><ArrowRight v-else /></el-icon>
          </button>
          <template v-if="expanded === name || search">
            <button
              v-for="nt in list"
              :key="nt.type"
              class="plugin"
              :title="describe(nt)"
              draggable="true"
              @dragstart="$event.dataTransfer.setData('application/vueflow', nt.type)"
              @click="addComponent(nt.type)"
            >
              <b>{{ nt.label }}</b
              ><small>{{ describe(nt) }}</small>
            </button>
          </template>
        </section>
        <el-empty v-if="!shownPlugins.length" description="无匹配插件" :image-size="36" />
      </aside>
      <div
        ref="canvasRef"
        class="eva-canvas"
        @drop="onCanvasDrop"
        @dragover.prevent
        @contextmenu.capture.prevent="onCanvasContextMenu"
      >
        <VueFlow
          id="eva-pipeline"
          v-model:nodes="nodes"
          v-model:edges="edges"
          :node-types="nodeTypes"
          :edge-types="edgeTypes"
          :min-zoom="0.12"
          :max-zoom="2"
          :default-viewport="{ x: 0, y: 0, zoom: 0.9 }"
          :default-edge-options="defaultEdgeOptions"
          :connection-radius="20"
          :elevate-edges-on-select="true"
          @node-click="onNodeClick"
          @pane-click="onPaneClick"
          @edge-click="onEdgeClick"
          @connect="onConnect"
          @node-drag-stop="onNodeDragStop"
        >
          <Background v-if="grid" :variant="bgVariant" pattern-color="#abc1dd" :gap="22" />
        </VueFlow>
      </div>
      <aside v-if="selected || listOpen" class="eva-rail inspector">
        <div class="rail-hd">
          {{ selected ? selectedMetaLabel : '应用与版本' }}
          <div class="spacer"></div>
          <button title="关闭属性面板" @click="onPaneClick">
            <el-icon><Close /></el-icon>
          </button>
        </div>
        <template v-if="selected">
          <p v-if="metaOf(selectedNodeType).remote" class="service-note">
            需配置服务器服务别名。调试和试运行不会调用该服务。
          </p>
          <el-form v-if="selected" label-position="top" size="default">
            <p v-if="selectedNodeType === 'source.rtsp' && targetChip==='BM1684X'">下发到盒子后，在边缘平台创建任务并选择一台摄像头。</p>
            <el-form-item v-else-if="selectedNodeType === 'source.rtsp'" label="云端摄像头 ID">
              <el-input-number v-model="editConfig.cameraId" :min="1" @change="applyEditConfig" />
            </el-form-item>
            <template v-else-if="metaOf(selectedNodeType).model">
              <el-form-item v-if="projectId" label="模型版本 · 冻结权重">
                <el-select filterable v-model="editConfig.releaseId" @change="bindModel">
                  <el-option
                    v-for="a in versions"
                    :key="a.id"
                    :label="a.family + ' · v' + a.version + ' #' + a.id"
                    :value="a.id"
                  />
                </el-select>
              </el-form-item>
              <el-form-item v-else label="检测模型标识">
                <el-select filterable allow-create v-model="editConfig.modelKey" @change="bindModel">
                  <el-option
                    v-for="m in legacyModels"
                    :key="m.id"
                    :label="m.modelName + ' · ' + m.modelKey"
                    :value="m.modelKey"
                  />
                </el-select>
              </el-form-item>
            </template>
            <template v-else-if="selectedNodeType === 'logic.alert'">
              <el-form-item label="ruleIds（空=全部启用）">
                <el-input v-model="ruleIdsText" placeholder="1,2,3" @change="applyRuleIds" />
              </el-form-item>
              <el-form-item label="保存告警">
                <el-switch v-model="editConfig.persist" @change="applyEditConfig" />
              </el-form-item>
            </template>
            <template v-else-if="selectedNodeType === 'sink.webhook'">
              <el-form-item label="url">
                <el-input v-model="editConfig.url" @change="applyEditConfig" />
              </el-form-item>
              <el-form-item label="secret">
                <el-input v-model="editConfig.secret" placeholder="可选 HMAC" @change="applyEditConfig" />
              </el-form-item>
            </template>
            <template v-else-if="selectedNodeType === 'sink.mqtt'">
              <el-form-item label="topic">
                <el-input
                  v-model="editConfig.topic"
                  placeholder="alerts/{site}/{ruleKey}"
                  @change="applyEditConfig"
                />
              </el-form-item>
              <el-form-item label="qos">
                <el-input-number v-model="editConfig.qos" :min="0" :max="2" @change="applyEditConfig" />
              </el-form-item>
              <el-form-item label="site">
                <el-input v-model="editConfig.site" placeholder="default" @change="applyEditConfig" />
              </el-form-item>
            </template>
            <template v-else-if="selectedNodeType === 'logic.vlm_gate'">
              <el-form-item label="enabled">
                <el-switch v-model="editConfig.enabled" @change="applyEditConfig" />
              </el-form-item>
              <el-form-item label="timeoutSec">
                <el-input-number
                  v-model="editConfig.timeoutSec"
                  :min="5"
                  :max="60"
                  @change="applyEditConfig"
                />
              </el-form-item>
              <el-form-item label="useCrop">
                <el-switch v-model="editConfig.useCrop" @change="applyEditConfig" />
              </el-form-item>
              <el-form-item label="onBusy">
                <el-select v-model="editConfig.onBusy" @change="applyEditConfig">
                  <el-option label="忙碌时放行" value="pass" />
                  <el-option label="忙碌时丢弃" value="drop" />
                </el-select>
              </el-form-item>
              <el-form-item label="prompt">
                <el-input v-model="editConfig.prompt" type="textarea" :rows="3" @change="applyEditConfig" />
              </el-form-item>
            </template>
            <template v-else-if="selectedNodeType === 'composite.mtmc'">
              <el-form-item label="cameraIds">
                <el-input v-model="mtmcCamsText" placeholder="1,2,3" @change="applyMtmcCams" />
              </el-form-item>
              <el-form-item label="persistEvents">
                <el-switch v-model="editConfig.persistEvents" @change="applyEditConfig" />
              </el-form-item>
              <el-form-item label="enablePerson">
                <el-switch v-model="editConfig.enablePerson" @change="applyEditConfig" />
              </el-form-item>
              <el-form-item label="enableVehicle">
                <el-switch v-model="editConfig.enableVehicle" @change="applyEditConfig" />
              </el-form-item>
              <el-form-item label="appearThresh">
                <el-input-number
                  v-model="editConfig.appearThresh"
                  :min="0.2"
                  :max="0.95"
                  :step="0.02"
                  @change="applyEditConfig"
                />
              </el-form-item>
            </template>
            <el-form-item
              v-if="['detect.yolo', 'logic.classes'].includes(selectedNodeType)"
              label="类别名称或编号 · 逗号分隔"
            >
              <el-input
                :model-value="editConfig.classes?.join(', ')"
                placeholder="留空不过滤"
                @change="setClasses"
              />
            </el-form-item>
            <el-form-item
              v-if="
                [
                  'logic.roi',
                  'logic.count',
                  'logic.region_crop',
                  'logic.alert',
                  'logic.pixels',
                  'logic.cross_time',
                  'logic.zone_enter', 'logic.zone_dwell',
                  'logic.gray',
                ].includes(selectedNodeType)
              "
              label="感兴趣区域"
            >
              <RegionEditor
                v-model="editConfig.region"
                :image="sampleUrl"
                :camera-id="form.cameraId"
                @change="applyEditConfig"
              />
            </el-form-item>
            <el-form-item
              v-if="
                ['logic.cross', 'logic.alert', 'logic.direction', 'logic.facing'].includes(selectedNodeType)
              "
              label="方向线"
            >
              <RegionEditor
                line
                v-model="editConfig.line"
                :image="sampleUrl"
                :camera-id="form.cameraId"
                @change="applyEditConfig"
              />
            </el-form-item>
            <el-form-item v-if="selectedNodeType === 'logic.join'" label="匹配范围">
              <el-select v-model="editConfig.scope" @change="applyEditConfig">
                <el-option label="同一目标 · 父目标或位置重合" value="target" />
                <el-option label="同一帧 · 位置可不同" value="frame" />
              </el-select>
            </el-form-item>
            <el-form-item v-if="selectedNodeType === 'logic.join'" label="组合条件">
              <el-select v-model="editConfig.mode" @change="applyEditConfig">
                <el-option label="同时满足 AND" value="and" /><el-option label="任一满足 OR" value="or" />
              </el-select>
            </el-form-item>
            <el-form-item v-for="(f, k) in metaOf(selectedNodeType).fields" :key="k" :label="f[0]">
              <el-input-number
                v-model="editConfig[k]"
                :min="f[2]"
                :max="f[3]"
                :step="f[3] === 1 ? 0.05 : 1"
                @change="applyEditConfig"
              />
            </el-form-item>
            <el-form-item v-if="selectedNodeType === 'sink.overlay'" label="显示区域"
              ><el-switch v-model="editConfig.drawRegion" @change="applyEditConfig"
            /></el-form-item>
            <BeltEditor v-if="selectedNodeType === 'logic.belt'" :key="selectedId" :image="sampleUrl"
              :sections="editConfig.sections" @file="loadSample" @change="setField('sections', $event)" />
            <p v-if="selectedNodeType === 'logic.relative_size'" class="geometry-help">
              类别用逗号分隔。仅测量保留所有框。筛选只输出绿色通过项，橙色待复核和灰色低于阈值仅供查看。单类煤流模型请保持仅测量。
            </p>
            <p v-else-if="['logic.rotate', 'logic.orient'].includes(selectedNodeType)" class="geometry-help">
              {{ describe(metaOf(selectedNodeType)) }}
            </p>
            <p v-else-if="metaOf(selectedNodeType).branchLabels" class="geometry-help">
              {{ describe(metaOf(selectedNodeType)) }} 从右侧「全部」连接下一步可保留所有框。分支请连接下游的 frame 端口。复核仅作标记，不创建工单。
              <strong v-if="selectedNodeType === 'logic.confidence_bands' && editConfig.medium >= editConfig.high">
                中分下限必须小于高分下限。
              </strong>
            </p>
            <ConfigFields :fields="metaOf(selectedNodeType).params" :config="editConfig" @set="setField" />
            <details :key="selectedId" v-if="Object.keys(metaOf(selectedNodeType).advanced || {}).length">
              <summary>高级配置</summary>
              <ConfigFields
                :fields="metaOf(selectedNodeType).advanced"
                :config="editConfig"
                @set="setField"
              />
            </details>
            <details class="io">
              <summary>组件说明与连线</summary>
              {{ describe(metaOf(selectedNodeType)) }}
              <p>上游　{{ adjacent(true) }}</p>
              <p>下游　{{ adjacent(false) }}</p>
            </details>
            <div v-if="runKey && editConfig.preview" class="debug">
              <el-button @click="livePreview">查看运行中节点</el-button>
              <img v-if="liveUrl" :src="liveUrl" alt="节点预览" />
            </div>
            <div class="debug" v-if="editConfig.preview !== false">
              <b>节点预览</b>
              <p>上传图片执行当前图，预览所选节点。单帧不发送告警。</p>
              <label v-if="needsReference"
                >参考图<input type="file" accept="image/*" @change="reference = $event.target.files[0]"
              /></label>
              <input type="file" accept="image/*" aria-label="上传图片调试" @change="previewFile" />
              <el-button v-if="testing" link type="primary" @click="stopNodePreview">停止等待</el-button>
              <el-button v-else-if="sample" link type="primary" @click="previewNode">重跑当前图片</el-button>
              <p v-if="testing" role="status">正在检测，首次加载模型可能需要约一分钟。</p>
              <p v-if="previewError" role="alert">{{previewError}}</p>
              <template v-if="preview">
                <img
                  :src="'data:' + (preview.mime || 'image/jpeg') + ';base64,' + preview.image"
                  alt="节点输出"
                />
                <GeometryResult :stats="preview.nodes[selectedId]" />
                <ReviewResult :stats="preview.nodes[selectedId]" />
                <small>{{ preview.nodes[selectedId]?.ms }} ms · {{ preview.boxes.length }} 个目标</small>
                <details>
                  <summary>查看结果与耗时</summary>
                  <pre>{{
                    JSON.stringify(
                      { nodes: preview.nodes, boxes: preview.boxes, report: preview.report },
                      null,
                      2,
                    )
                  }}</pre>
                </details>
              </template>
            </div>
            <el-button type="danger" plain @click="removeSelected">删除节点</el-button>
          </el-form>
        </template>
        <template v-else>
          <el-select
            v-if="history.length"
            :model-value="oldId"
            placeholder="打开历史版本"
            @change="switchHistory"
          >
            <el-option
              v-for="v in history"
              :key="v.id"
              :value="v.id"
              :label="'v' + v.version + ' · ' + v.createTime?.slice(0, 16)"
            />
          </el-select>
          <div class="rail-hd">
            <span>流水线列表</span>
            <el-button link type="primary" @click="loadList">刷新</el-button>
          </div>
          <div
            v-for="row in rows"
            :key="row.id"
            class="rail-card"
            :class="{ active: editId === row.id }"
            @click="onPick(row)"
          >
            <div class="rail-card-hd">
              <strong>{{ row.name }}</strong>
              <el-tag size="small" type="info">{{ row.currentVersion ? 'v' + row.currentVersion : '待配置' }}</el-tag>
            </div>
            <div class="rail-card-meta">#{{ row.id }}</div>
            <div class="rail-card-acts" @click.stop>
              <el-button type="primary" size="small" v-if="row.currentVersion && (!row.chip || row.chip === 'NVIDIA GPU')" v-permission="'ai:pipeline:edit'" @click="onStart(row)">
                查看运行
              </el-button>
              <el-button
                size="small"
                type="danger"
                plain
                v-permission="'ai:pipeline:edit'"
                @click="onRemove(row)"
                >删除</el-button
              >
            </div>
          </div>
          <el-empty v-if="!rows.length" description="暂无流水线" :image-size="48" />
        </template>
      </aside>
    </div>

    <div v-show="mainTab === 'params'" class="eva-params">
      <el-form label-width="110px" size="default" class="params-form">
        <el-form-item label="摄像头 ID">
          <el-input-number v-model="form.cameraId" :min="1" />
        </el-form-item>
        <el-form-item label="Webhook">
          <el-input v-model="form.webhookUrl" placeholder="模板用，可选" />
        </el-form-item>
        <el-form-item label="MQTT Topic">
          <el-input v-model="form.mqttTopic" placeholder="alerts/{site}/{ruleKey}" />
        </el-form-item>
        <el-form-item label="MTMC 相机">
          <el-input v-model="form.cameraIdsText" placeholder="1,2" />
        </el-form-item>
        <el-form-item label="DAG JSON">
          <el-switch v-model="showJson" />
        </el-form-item>
        <el-input v-if="showJson" :model-value="dagJson" type="textarea" :rows="14" class="mono" readonly />
      </el-form>
    </div>

    <div v-show="mainTab === 'run'" class="eva-run">
      <div class="run-toolbar">
        <span v-if="runKey" class="hint">runKey: {{ runKey }}</span>
        <el-button size="small" :disabled="!runKey" @click="goWall">监控墙</el-button>
        <el-button
          size="small"
          type="danger"
          :disabled="!runKey"
          v-permission="'ai:pipeline:edit'"
          @click="onStop"
        >
          停止
        </el-button>
      </div>
      <img v-if="runKey" :src="overlaySrc" class="preview" @error="bust++" />
      <el-empty v-else description="从右侧列表启动流水线后显示标注画面" />
      <pre v-if="liveStats" class="stats">{{ liveStats }}</pre>
    </div>

    <!-- 组件管理弹窗 -->
    <TemplateTest ref="tester" />
    <footer class="studio-footer">
      <button @click="toManagement()">应用管理</button><button @click="openList">应用列表</button><button @click="newApp">另存为</button>
      <button @click="mainTab = mainTab === 'params' ? 'flow' : 'params'">
        {{ mainTab === 'params' ? '返回画布' : '参数配置' }}
      </button>
      <button @click="mainTab = mainTab === 'run' ? 'flow' : 'run'">
        {{ mainTab === 'run' ? '返回画布' : '运行预览' }}
      </button>
      <button @click="$router.push('/ai/pipeline/metrics')">流水线指标</button>
      <div class="spacer"></div>
      <button v-if="projectId && history.length && !imageSource && (!targetChip || targetChip === 'NVIDIA GPU')" @click="goDeploy">项目部署</button>
      <button v-if="projectId && editId && history.length && targetChip==='BM1684X'" :disabled="busy"
        class="to-wizard" @click="backToWizard">{{dirty?'保存并返回向导':'返回向导'}}</button>
      <button v-if="projectId && editId && history.length" :disabled="dirty||busy"
        @click="toPublication">发布预检</button>
      <button @click="onValidate">校验</button>
      <el-button v-permission="'ai:pipeline:edit'" type="primary" @click="testTemplate">测试应用</el-button>
      <el-button type="primary" plain v-permission="'ai:pipeline:edit'" :loading="busy" @click="onSave"
        >保存版本</el-button
      >
    </footer>
    <el-dialog
      v-model="compDialog"
      title="添加组件"
      width="420px"
      class="eva-comp-dialog"
      align-center
      draggable
      destroy-on-close
      :close-on-click-modal="true"
    >
      <div v-for="group in componentGroups" :key="group.key" class="comp-group">
        <div class="comp-group-hd">{{ group.label }} · {{ group.items.length }}</div>
        <div class="comp-grid">
          <button
            v-for="nt in group.items"
            :key="nt.type"
            type="button"
            class="comp-btn"
            :style="{ borderLeftColor: nt.color || '#409eff' }"
            @click="addComponent(nt.type)"
          >
            <span class="comp-dot" :style="{ background: nt.color || '#409eff' }" />
            <span class="comp-label">{{ nt.label }}</span>
          </button>
        </div>
      </div>
    </el-dialog>

    <!-- 画布右键菜单 -->
    <Teleport to="body">
      <div
        v-if="ctxMenu.visible"
        class="eva-ctx-overlay"
        @click="closeCtxMenu"
        @contextmenu.prevent="closeCtxMenu"
      >
        <div
          class="eva-ctx-menu"
          :class="ctxMenu.target === 'pane' ? 'ctx-menu-add' : 'ctx-menu-node'"
          :style="ctxMenuStyle"
          @click.stop
          @contextmenu.prevent
        >
          <!-- 空白画布：仅添加节点 -->
          <template v-if="ctxMenu.target === 'pane'">
            <div class="ctx-section-hd">添加节点</div>
            <div class="ctx-picker">
              <button
                v-for="nt in paletteTypes"
                :key="nt.type"
                type="button"
                class="ctx-picker-item"
                @click="ctxAddComponent(nt.type)"
              >
                <span class="ctx-dot" :style="{ background: nt.color || '#409eff' }" />
                {{ nt.label }}
              </button>
              <div v-if="!paletteTypes.length" class="ctx-empty">加载中…</div>
            </div>
          </template>

          <!-- 节点上：仅编辑 / 删除 -->
          <template v-else>
            <button type="button" class="ctx-item" @click="ctxEditNode">编辑节点</button>
            <button type="button" class="ctx-item ctx-danger" @click="ctxDeleteNode">删除节点</button>
          </template>
        </div>
      </div>
    </Teleport>
  </div>
</template>

<script setup>
import { computed, markRaw, nextTick, onBeforeUnmount, onMounted, provide, reactive, ref, watch } from 'vue'
import { useRouter, useRoute, onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import request from '../../../api/request'
import { useUserStore } from '../../../store/user'
import RegionEditor from '../projects/RegionEditor.vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  Clock,
  Close,
  DocumentAdd,
  Delete,
  ZoomIn,
  ZoomOut,
  Aim,
  FullScreen,
  More,
  Grid,
  Menu,
  Position,
  Search,
  ArrowDown,
  ArrowRight,
} from '@element-plus/icons-vue'
import ConfigFields from './ConfigFields.vue'
import BeltEditor from './BeltEditor.vue'
import GeometryResult from './GeometryResult.vue'
import ReviewResult from './ReviewResult.vue'
import { VueFlow, useVueFlow } from '@vue-flow/core'
import { Background, BackgroundVariant } from '@vue-flow/background'

import '@vue-flow/core/dist/style.css'
import '@vue-flow/core/dist/theme-default.css'
import '@vue-flow/controls/dist/style.css'
import { pipelineApi } from '../../../api/pipeline'
import TemplateTest from './TemplateTest.vue'
import PipelineNode from './PipelineNode.vue'
import PipelineEdge from './PipelineEdge.vue'
import { defaultHandlesForMeta, applyAutoRouteHandles } from './handleGeometry'
import { previewFailure, advancedReason, canKeepCanvas, draftKey, readDraft, writeDraft } from './authoring.js'
import { applyNodeConfig } from './pipelineGraphState'

let graphSource = {}
const router = useRouter()
const route = useRoute()
const projectId = ref(Number(route.query.project) || null)
const versions = ref([]),
  legacyModels = ref([]),
  history = ref([]),
  oldId = ref()
const search = ref(''),
  category = ref('in'),
  testing = ref(false),
  sample = ref(),
  preview = ref()
const descriptions = {
  'source.rtsp': '从摄像头或视频文件读取图像，多个应用共用相机流',
  'detect.yolo': '输入原图或裁剪图，输出类别、分数与原图坐标框',
  'track.bytetrack': '跨帧分配跟踪 ID，连接越界计数或告警',
  'logic.alert': '按启用的规则判断事件，可限定监测区域',
  'logic.vlm_gate': '通过视觉模型复核事件',
  'sink.overlay': '渲染画面，输出检测框、跟踪编号与分数',
  'sink.db': '保存告警事件至告警中心',
  'sink.webhook': '向指定 HTTP 服务推送事件',
  'sink.mqtt': '发布结构化 MQTT 消息',
  'composite.mtmc': '跨多个摄像头关联目标身份',
}
const describe = (nt) => nt.description || descriptions[nt.type] || nt.label
function adjacent(up) {
  return (
    edges.value
      .filter((e) => (up ? e.target : e.source) === selectedId.value)
      .map((e) => nodes.value.find((n) => n.id === (up ? e.source : e.target))?.data.label)
      .join('、') || '无'
  )
}
function goDeploy() {
  if (route.query.from === 'apps' && editId.value) return toManagement(true)
  router.push({ path: '/ai/projects', query: { project: projectId.value, tab: 3 } })
}
const copyFrom = ref(), copyRevision = ref()
const targetChip = ref()
const imageSource = computed(() => nodes.value.some(n => n.data.nodeType === 'source.image'))
function newApp() {
  if (editId.value) {copyFrom.value = editId.value;copyRevision.value = oldId.value}
  editId.value = null
  history.value = []
  oldId.value = null
  form.name += ' 副本'
  ElMessage.info('已转为草稿，保存后创建新应用')
}
function setClasses(s) {
  editConfig.classes = s
    .split(/[,，]/)
    .map((x) => x.trim())
    .filter(Boolean)
  applyEditConfig()
}
function bindModel() {
  delete editConfig.modelId
  if (projectId.value) delete editConfig.modelKey
  applyEditConfig()
}
async function loadVersions() {
  versions.value = projectId.value && useUserStore().hasPerm('ai:training:query')
    ? (await request.get('/ai/projects/' + projectId.value)).data.assets.filter(
        (a) => a.kind === 'model' && a.rights.includes('use'),
      )
    : []
}
async function switchHistory(id){
  if(!await canLeaveCanvas())return
  canvasReady.value=false
  try{
    if(openHistory(id))await restoreCanvas()
    await nextTick()
  }finally{canvasReady.value=true}
}
function openHistory(id) {
  const version = history.value.find((v) => v.id === id)
  if (!version) {
    ElMessage.warning('该版本不可访问，请重新选择。')
    return false
  }
  oldId.value = id
  dagToGraph({ ...version.dag, name: form.name })
  baseline.value = dagJson.value
  return true
}
const liveUrl = ref()
function clearLive() {
  if (liveUrl.value) URL.revokeObjectURL(liveUrl.value)
  liveUrl.value = null
}
onBeforeUnmount(clearLive)
async function livePreview() {
  const blob = await request.get(
    '/ai/pipeline/runs/' +
      encodeURIComponent(runKey.value) +
      '/nodes/' +
      encodeURIComponent(selectedId.value) +
      '/frame',
    { responseType: 'blob' },
  )
  clearLive()
  liveUrl.value = URL.createObjectURL(blob)
}
function loadSample(e) {
  preview.value = null
  sample.value = e.target.files[0]
  e.target.value = ''
  if (sampleUrl.value) URL.revokeObjectURL(sampleUrl.value)
  sampleUrl.value = sample.value ? URL.createObjectURL(sample.value) : null
}
function previewFile(e) {
  loadSample(e)
  if (sample.value) previewNode()
}
const previewError = ref('')
let nodeRequest
function stopNodePreview() {
  nodeRequest?.abort()
  nodeRequest = null
  testing.value = false
  previewError.value = ''
}
onBeforeUnmount(stopNodePreview)
async function previewNode() {
  const dag = graphToDag(),
    key = selectedId.value
  const body = new FormData()
  const file = sample.value
  body.append('file', file)
  if (reference.value && needsReference.value) body.append('reference', reference.value)
  body.append('node', key)
  body.append('dag', JSON.stringify(dag))
  stopNodePreview()
  preview.value = null
  const controller = new AbortController()
  nodeRequest = controller
  testing.value = true
  try {
    const res = await pipelineApi.testFrame(null, body, controller.signal)
    if (controller===nodeRequest && file === sample.value && key === selectedId.value && JSON.stringify(dag) === JSON.stringify(graphToDag()))
      preview.value = res.data
  } catch (error) {
    if (controller===nodeRequest) previewError.value = previewFailure(error)
  } finally {
    if (controller===nodeRequest) {
      testing.value = false
      nodeRequest = null
    }
  }
}
const { screenToFlowCoordinate, updateNodeInternals, zoomIn, zoomOut, fitView, setViewport } = useVueFlow({
  id: 'eva-pipeline',
})
const nodeTypes = { eva: markRaw(PipelineNode) }
const edgeTypes = { eva: markRaw(PipelineEdge) }
const bgVariant = BackgroundVariant.Dots
const defaultEdgeOptions = {
  type: 'default',
  animated: false,
  selectable: true,
  interactionWidth: 24,
  style: { stroke: '#494a50', strokeWidth: 1.5 },
}

const rows = ref([])
const templates = ref([])
const templateId = ref(route.query.template || 'application')
const nodeTypeMeta = ref([])
const editId = ref(null)
const busy = ref(false)
const runKey = ref('')
const bust = ref(0)
const liveStats = ref('')
const showJson = ref(false)
const selectedId = ref('')
watch([selectedId, runKey], clearLive)
const editConfig = reactive({})
const ruleIdsText = ref('')
const mtmcCamsText = ref('1,2')
const nodes = ref([])
const edges = ref([])
const canvasRef = ref(null)
const mainTab = ref('flow')
const compDialog = ref(false)
const ctxMenu = reactive({
  visible: false,
  x: 0,
  y: 0,
  target: 'pane',
  nodeId: '',
  flowPos: { x: 80, y: 160 },
})
let pollTimer = null
let nodeSeq = 1

const form = reactive({
  name: '安防检测告警',
  cameraId: 1,
  webhookUrl: '',
  mqttTopic: '',
  cameraIdsText: '1,2',
})

const library = ref(window.innerWidth>1440 && route.query.from!=='wizard'),
  listOpen = ref(false),
  grid = ref(false),
  immersive = ref(true),
  layout = ref('horizontal')
const studio = ref(),
  expanded = ref('视频任务'),
  searchOpen = ref(false),
  baseline = ref(''),
  reference = ref()
const sampleUrl = ref()
const needsReference = computed(() =>
  nodes.value.some((n) => ['detect.diff', 'detect.change', 'logic.pixels'].includes(n.data.nodeType)),
)
const dirty = computed(() => !editId.value || dagJson.value !== baseline.value)
const recoverable=ref(false), canvasReady=ref(false)
const owner=useUserStore(), initialContext=owner.contextRevision
let initialGraph=''
const hasEdits=()=>canvasReady.value && initialContext===owner.contextRevision &&
  (editId.value ? dirty.value : dagJson.value!==initialGraph)
function canvasKey(){
  if(!projectId.value||!editId.value||!oldId.value||!owner.hasPerm('ai:pipeline:edit')||
      initialContext!==owner.contextRevision)return null
  return draftKey(owner,projectId.value,'graph-'+editId.value+'-'+oldId.value)
}
function keepCanvas(){
  const key=canvasKey()
  if(!key||!canvasReady.value||busy.value)return
  if(!hasEdits()){writeDraft(key,null);recoverable.value=false;return}
  const dag=graphToDag()
  if(!canKeepCanvas(dag)){writeDraft(key,null);recoverable.value=false;return}
  recoverable.value=writeDraft(key,{dag})
}
async function canLeaveCanvas(){
  if(!hasEdits())return true
  if(busy.value)return false
  keepCanvas()
  const action=await ElMessageBox.confirm(
    recoverable.value?'节点或连线有修改。可保存为新版本，或只在此标签页保留草稿后离开。':'当前编排尚未保存，离开后修改会丢失。',
    '离开前保存编排？',{confirmButtonText:'保存并离开',cancelButtonText:recoverable.value?'保留草稿离开':'放弃修改并离开',
      distinguishCancelAndClose:true,closeOnClickModal:false}).catch(reason=>reason)
  return action==='cancel'||(action==='confirm'&&!!(await onSave()))
}
function warnBeforeClose(event){
  if(hasEdits()){
    keepCanvas()
    event.preventDefault()
    event.returnValue=''
  }
}
async function restoreCanvas(){
  const key=canvasKey(), saved=key&&readDraft(key)?.dag
  if(!saved||saved.projectId!==projectId.value||!canKeepCanvas(saved))return
  const action=await ElMessageBox.confirm('这个版本在当前标签页有未保存的节点修改。恢复只影响当前画布。','恢复编排草稿',
    {confirmButtonText:'恢复草稿',cancelButtonText:'放弃草稿',distinguishCancelAndClose:true}).catch(reason=>reason)
  if(action==='confirm'){
    dagToGraph(saved)
    recoverable.value=true
  }else if(action==='cancel')writeDraft(key,null)
}
onBeforeRouteLeave(canLeaveCanvas)
onBeforeRouteUpdate((to,from)=>to.fullPath===from.fullPath||canLeaveCanvas())
function chooseGroup(key) {
  category.value = key
  search.value = ''
  expanded.value = sections.value[0]?.[0] || ''
}
function setField(key, value) {
  editConfig[key] = value
  applyEditConfig()
}
function openList() {
  mainTab.value = 'flow'
  selectedId.value = ''
  listOpen.value = true
}
function toManagement(deploy = false) {
  router.push({ path: '/ai/applications', query: { project: projectId.value || undefined,
    app: deploy ? editId.value : undefined, deploy: deploy ? 1 : undefined } })
}
function toPublication(){
  if(!oldId.value || !projectId.value)return
  return router.push({name:'publications',query:{project:projectId.value,version:oldId.value}})
}
async function backToWizard(){
  const reason = advancedReason(graphToDag())
  if (reason) {
    const compatible = history.value.find(v=>!advancedReason(v.dag))
    const choice=await ElMessageBox.confirm(reason+'，当前模板无法完整展示。'+
      (dirty.value?'将先保存当前高级编排为新版本。':'')+
      '复制完整编排将保留所有节点、连线和现场参数。向导只编辑参数，不改动节点。'+
      (compatible?'也可以复制兼容模板的 V'+compatible.version+'。':'')+'原应用与历史版本均保留。',
      '保留自定义编排',{confirmButtonText:'复制完整编排',cancelButtonText:compatible?'复制兼容的 V'+compatible.version:'留在高级编排',
        distinguishCancelAndClose:true,closeOnClickModal:false}).catch(action=>action)
    if((choice!=='confirm'&&!(choice==='cancel'&&compatible))||busy.value)return
    if(dirty.value&&!(await onSave()))return
    const original=choice==='confirm'?history.value.find(v=>v.id===oldId.value):compatible
    if(!original)return ElMessage.warning('来源版本已变化，请刷新后重试')
    const name=form.name.slice(0,112)+(choice==='confirm'?' · 编排副本':' · 模板副本')
    const {data}=await pipelineApi.create({name,copyFrom:editId.value,sourceVersion:original.id,
      dag:{...original.dag,name,id:'draft'}})
    return router.push({name:'publications',query:{project:projectId.value,version:data.versionId}})
  }
  if (dirty.value && !(await onSave())) return
  return toPublication()
}
async function leave() {
  if(route.query.from==='wizard' && oldId.value) {
    if(dirty.value){
      const ok=await ElMessageBox.confirm('保存为新版本后返回发布页，原版本保留。','还有未保存的节点修改',
        {confirmButtonText:'保存并返回',cancelButtonText:'继续编辑'}).catch(()=>false)
      if(!ok || !(await onSave()))return
    }
    return toPublication()
  }
  if (route.query.from === 'apps') return toManagement()
  if (projectId.value) goDeploy()
  else router.push('/')
}
function centerGraph() {
  library.value = false
  onPaneClick()
  fitGraph()
}
function toggleSize() {
  immersive.value = !immersive.value
  fitGraph()
}
let lastViewport = window.innerWidth
function refitNarrowGraph() {
  if (window.innerWidth === lastViewport) return
  if (Math.min(lastViewport,window.innerWidth)<=850) fitGraph()
  lastViewport = window.innerWidth
}
function fitGraph() {
  nextTick(() =>
    requestAnimationFrame(() => {
      const root = canvasRef.value
      if (!root || !nodes.value.length || !root.clientWidth) return
      const libraryPanel = studio.value.querySelector('.library')
      const inspector = studio.value.querySelector('.inspector')
      const stacked = window.innerWidth <= 600
      const left = stacked ? 0 : libraryPanel?.offsetWidth || 0
      const right = stacked ? 0 : inspector?.offsetWidth || 0
      const railHeight = Math.max(libraryPanel?.offsetHeight||0, inspector?.offsetHeight||0)
      const height = root.clientHeight - (stacked && railHeight ? railHeight + 12 : 0)
      if (!stacked && root.clientWidth-left-right<360) return fitView({ padding: 0.18, maxZoom: 1 })
      const xs = nodes.value.map((n) => n.position.x),
        ys = nodes.value.map((n) => n.position.y)
      const minX = Math.min(...xs),
        minY = Math.min(...ys)
      const w = Math.max(...xs) + 286 - minX,
        h = Math.max(...ys) + 108 - minY
      const zoom = Math.max(
        0.12,
        Math.min(1, (root.clientWidth - left - right - (stacked ? 24 : 86)) / w, (height - 48) / h),
      )
      setViewport({
        x: (root.clientWidth + left - right - w * zoom) / 2 - minX * zoom,
        y: (height - h * zoom) / 2 - minY * zoom,
        zoom,
      })
    }),
  )
}
function removeCurrent() {
  const selectedEdges = edges.value.filter((e) => e.selected)
  if (selectedEdges.length) edges.value = edges.value.filter((e) => !e.selected)
  else removeSelected()
}
function arrange(mode) {
  layout.value = mode
  const level = new Map(nodes.value.map((n) => [n.id, 0]))
  for (let i = 0; i < nodes.value.length; i++) {
    let changed = false
    for (const e of edges.value) {
      if (level.get(e.target) <= level.get(e.source)) {
        level.set(e.target, level.get(e.source) + 1)
        changed = true
      }
    }
    if (!changed) break
    if (i === nodes.value.length - 1) return ElMessage.warning('请先移除循环连线')
  }
  const counts = {}
  nodes.value = nodes.value.map((n) => {
    const col = level.get(n.id),
      row = counts[col] || 0
    counts[col] = row + 1
    const position = mode === 'horizontal' ? { x: col * 342, y: row * 190 } : { x: row * 330, y: col * 180 }
    return { ...n, position }
  })
  fitGraph()
}
const paletteTypes = computed(() => (nodeTypeMeta.value || []).filter((t) => (t.phase ?? 0) <= 3))

const componentGroups = computed(() => {
  const items = paletteTypes.value
  const buckets = [
    {
      key: 'in',
      label: '输入',
      pred: (t) => t.category === 'source' || String(t.type).startsWith('source.'),
    },
    {
      key: 'algo',
      label: '推理',
      pred: (t) => ['detect', 'composite'].includes(t.category) || /^(detect|composite)\./.test(t.type),
    },
    {
      key: 'biz',
      label: '后处理',
      pred: (t) => t.category === 'track' || t.category === 'logic' || String(t.type).startsWith('logic.'),
    },
    { key: 'out', label: '输出', pred: (t) => t.category === 'sink' || String(t.type).startsWith('sink.') },
  ]
  return buckets
    .map((b) => ({ ...b, items: items.filter((t) => (t.section ? t.section === b.label : b.pred(t))) }))
    .filter((b) => b.items.length)
})

const shownPlugins = computed(() =>
  search.value.trim()
    ? paletteTypes.value.filter((nt) =>
        (nt.label + describe(nt) + nt.type).toLowerCase().includes(search.value.trim().toLowerCase()),
      )
    : componentGroups.value.find((g) => g.key === category.value)?.items || [],
)
const sections = computed(() => {
  const grouped = new Map()
  for (const nt of shownPlugins.value) {
    const key = nt.group || '平台扩展'
    if (!grouped.has(key)) grouped.set(key, [])
    grouped.get(key).push(nt)
  }
  return [...grouped].sort(([a], [b]) => Number(a === '平台扩展') - Number(b === '平台扩展'))
})
const graphPhase = computed(() => {
  let p = 0
  for (const n of nodes.value) {
    const meta = metaOf(n.data?.nodeType)
    p = Math.max(p, Number(meta.phase || 0))
  }
  return Math.max(1, p)
})

const selected = computed(() => nodes.value.find((n) => n.id === selectedId.value) || null)
const selectedNodeType = computed(() => selected.value?.data?.nodeType || '')
const selectedMetaLabel = computed(() => metaOf(selectedNodeType.value).label || selectedNodeType.value)

const dagJson = computed(() => JSON.stringify(graphToDag(), null, 2))
watch(dagJson,keepCanvas,{flush:'post'})
watch([selectedId, dagJson], () => {
  stopNodePreview()
  preview.value = null
})

const overlaySrc = computed(() => {
  if (!runKey.value) return ''
  return pipelineApi.overlayUrl(runKey.value, bust.value)
})

const ctxMenuStyle = computed(() => {
  const pad = 8
  const isPane = ctxMenu.target === 'pane'
  const menuW = isPane ? 176 : 132
  const menuH = isPane ? 168 : 76
  let x = ctxMenu.x
  let y = ctxMenu.y
  if (typeof window !== 'undefined') {
    x = Math.min(x, window.innerWidth - menuW - pad)
    y = Math.min(y, window.innerHeight - menuH - pad)
  }
  return { left: `${x}px`, top: `${y}px` }
})

const metaOf = (type) =>
  (nodeTypeMeta.value || []).find((t) => t.type === type) || { label: type, color: '#409eff' }

function defaultConfig(type) {
  const meta = metaOf(type)
  if (meta.section) {
    const basic = type === 'source.rtsp' ? { cameraId: form.cameraId } : {}
    for (const [k, f] of Object.entries(meta.fields || {})) basic[k] = f[1]
    for (const [k, spec] of Object.entries({ ...meta.params, ...meta.advanced })) basic[k] = spec.default
    return basic
  }

  if (type === 'logic.join') return { mode: 'and', scope: 'target' }
  if (metaOf(type).fields)
    return Object.fromEntries(Object.entries(metaOf(type).fields).map(([k, v]) => [k, v[1]]))

  if (type === 'logic.alert') return { ruleIds: [], persist: true }
  if (type === 'logic.vlm_gate') {
    return {
      enabled: true,
      timeoutSec: 12,
      useCrop: true,
      onBusy: 'pass',
      onFail: 'pass',
      prompt: '请判断是否为真实安防告警。仅返回 JSON：{"confirm": true|false, "reason": "..."}',
    }
  }
  if (type === 'composite.mtmc') {
    const cams = String(form.cameraIdsText || '1,2')
      .split(',')
      .map((s) => Number(s.trim()))
      .filter((n) => Number.isFinite(n) && n > 0)
    return {
      cameraIds: cams.length >= 2 ? cams : [1, 2],
      enablePerson: true,
      enableVehicle: true,
      persistEvents: true,
      ownSession: true,
      sampleFps: 4,
      appearThresh: 0.48,
    }
  }
  if (type === 'sink.webhook') return { url: form.webhookUrl || '', event: 'alert.fired', secret: '' }
  if (type === 'sink.mqtt') {
    return {
      topic: form.mqttTopic || 'alerts/{site}/{ruleKey}',
      qos: 1,
      event: 'alert.fired',
      site: 'default',
    }
  }
  if (type === 'sink.overlay') return { drawRegion: false }
  return {}
}

function makeFlowNode(id, type, config = {}, position = { x: 80, y: 160 }, extra = {}) {
  const meta = metaOf(type)
  const cfg = { ...defaultConfig(type), ...config }
  if (projectId.value && meta.model) {
    delete cfg.modelKey
    delete cfg.modelId
  }
  return {
    id,
    type: 'eva',
    position,
    data: {
      savedMeta: extra.savedMeta,
      nodeType: type,
      model: meta.model,
      remote: meta.remote,
      section: meta.section,
      group: meta.group,
      count:
        Object.keys({ ...meta.fields, ...meta.params, ...meta.advanced }).length +
        (meta.model ? 1 : 0) +
        ([
          'logic.roi',
          'logic.count',
          'logic.region_crop',
          'logic.belt',
          'logic.cross',
          'logic.gray',
          'logic.pixels',
          'logic.direction',
          'logic.cross_time',
          'logic.zone_enter', 'logic.zone_dwell',
          'logic.facing',
        ].includes(type)
          ? 1
          : 0),
      config: cfg,
      color: meta.color || '#409eff',
      label: meta.label || type,
      portsIn: meta.portsIn || [],
      portsOut: meta.portsOut || [],
      branchLabels: meta.branchLabels,
      handles: extra.handles || defaultHandlesForMeta(meta),
    },
  }
}

function graphToDag() {
  return {
    ...graphSource,
    id: editId.value ? `pipeline_${editId.value}` : 'draft',
    version: graphSource.version ?? 1,
    projectId: projectId.value,
    name: form.name,
    nodes: nodes.value.map((n) => ({
      ...n.data.savedMeta,
      id: n.id,
      type: n.data.nodeType,
      config: { ...(n.data.config || {}) },
      position: { x: n.position.x, y: n.position.y },
      handles: n.data.handles,
    })),
    edges: edges.value.map((e) => {
      const bend = e.data?.bend
      if (!bend && !e.data?.savedMeta && e.sourceHandle === 'source' && e.targetHandle === 'target') return [e.source, e.target]
      return {
        ...e.data?.savedMeta,
        source: e.source,
        target: e.target,
        sourceHandle: e.sourceHandle || 'source',
        targetHandle: e.targetHandle || 'target',
        bend,
      }
    }),
  }
}

function portFor(s, t, out) {
  const a = nodes.value.find((n) => n.id === s)?.data,
    b = nodes.value.find((n) => n.id === t)?.data
  const port = a?.portsOut.find((k) => b?.portsIn.includes(k))
  if (out) return a?.portsOut.indexOf(port) > 0 && port !== 'frame' ? 'out-' + port : 'source'
  return b?.portsIn.indexOf(port) > 0 ? 'in-' + port : 'target'
}
function dagToGraph(dag) {
  const {nodes: originalNodes, edges: originalEdges, ...metadata} = dag
  graphSource = metadata
  listOpen.value = false
  nodes.value = (dag.nodes || []).map((n, i) =>
    makeFlowNode(n.id, n.type, n.config || {}, n.position || { x: 48 + i * 200, y: 180 }, {
      handles: n.handles,
      savedMeta: n,
    }),
  )
  edges.value = (dag.edges || []).map((e, i) => {
    const pair = Array.isArray(e) ? e : [e.from || e.source, e.to || e.target]
    const [s, t] = pair
    const edgeData = Array.isArray(e) ? {} : { bend: e.bend, savedMeta:e }
    return {
      id: `e_${s}_${t}_${i}`,
      type: 'eva',
      source: s,
      target: t,
      sourceHandle: e.sourceHandle || portFor(s, t, true),
      targetHandle: e.targetHandle || portFor(s, t, false),
      data: edgeData,
      ...defaultEdgeOptions,
      ...(edgeData.bend ? { type: 'eva' } : {}),
    }
  })
  selectedId.value = ''
  const src = nodes.value.find((n) => n.data.nodeType === 'source.rtsp')
  if (src?.data?.config?.cameraId) form.cameraId = src.data.config.cameraId
  if (dag.name) form.name = dag.name
  // 按相对位置自动排布连接点（阶梯布局：下→左 / 右→上）
  if (!dag.nodes?.every(n=>n.handles)) nextTick(() => autoRouteAllEdges())
  fitGraph()
}

function autoRouteAllEdges() {
  if (!nodes.value.length || !edges.value.length) return
  // 仅自动更新仍为 auto 的连接点；手动拖过的端点保留
  const routed = applyAutoRouteHandles(nodes.value, edges.value)
  nodes.value = nodes.value.map((n, i) => {
    const r = routed[i]
    if (!r) return n
    const prev = n.data?.handles || {}
    const next = { ...r.data.handles }
    if (prev.source?.auto === false) next.source = prev.source
    if (prev.target?.auto === false) next.target = prev.target
    return { ...n, data: { ...n.data, handles: next } }
  })
}

function onNodeDragStop() {
  autoRouteAllEdges()
}

function syncCameraIntoGraph() {
  nodes.value = nodes.value.map((n) => {
    if (n.data.nodeType !== 'source.rtsp') return n
    return {
      ...n,
      data: { ...n.data, config: { ...n.data.config, cameraId: form.cameraId } },
    }
  })
}

function applyEditConfig() {
  if (!selectedId.value) return
  const result = applyNodeConfig(nodes.value, selectedId.value, editConfig, form.cameraId)
  nodes.value = result.nodes
  form.cameraId = result.cameraId
}

function applyRuleIds() {
  editConfig.ruleIds = String(ruleIdsText.value || '')
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean)
    .map(Number)
  applyEditConfig()
}

function applyMtmcCams() {
  editConfig.cameraIds = String(mtmcCamsText.value || '')
    .split(',')
    .map((s) => Number(s.trim()))
    .filter((n) => Number.isFinite(n) && n > 0)
  applyEditConfig()
}

function onCanvasDrop(ev) {
  const type = ev.dataTransfer.getData('application/vueflow')
  if (!type || !canvasRef.value) return
  const position = screenToFlowCoordinate({ x: ev.clientX, y: ev.clientY })
  addNodeAt(type, position)
}

function addComponent(type) {
  const r = canvasRef.value.getBoundingClientRect()
  const pos = screenToFlowCoordinate({ x: r.x + r.width / 2, y: r.y + r.height / 2 })
  pos.x -= 128
  pos.y += 110
  while (
    nodes.value.some((n) => Math.abs(n.position.x - pos.x) < 240 && Math.abs(n.position.y - pos.y) < 105)
  )
    pos.y += 130
  addNodeAt(type, pos)
  fitGraph()
  compDialog.value = false
}

function addNodeAt(type, position) {
  if (type.startsWith('source.')) {
    const old = nodes.value.find((n) => n.data.nodeType.startsWith('source.'))
    if (old) {
      const replacement = makeFlowNode(old.id, type, {}, old.position)
      nodes.value = nodes.value.map((n) => (n === old ? replacement : n))
      selectNode(replacement)
      return
    }
  }
  let id
  do {
    id = `n_${type.split('.').pop()}_${nodeSeq++}`
  } while (nodes.value.some((n) => n.id === id))
  nodes.value = [...nodes.value, makeFlowNode(id, type, defaultConfig(type), position)]
  selectNode(nodes.value.at(-1))
}

function patchNodeHandle(nodeId, role, handle) {
  nodes.value = nodes.value.map((n) => {
    if (n.id !== nodeId) return n
    return {
      ...n,
      data: {
        ...n.data,
        handles: {
          ...(n.data.handles || {}),
          [role]: { ...handle, auto: false },
        },
      },
    }
  })
  // Handle 的 CSS 位置改变后，显式刷新 Vue Flow 缓存的端口坐标，
  // 否则连线端点可能要等到下一次节点移动才会跟上。
  nextTick(() => updateNodeInternals([nodeId]))
}

provide('patchNodeHandle', patchNodeHandle)

function patchEdgeBend(edgeId, bend) {
  edges.value = edges.value.map((e) => {
    if (e.id !== edgeId) return e
    const prev = { ...(e.data?.bend || {}) }
    const next = { ...prev }
    if ('centerX' in bend) {
      if (Number.isFinite(bend.centerX)) next.centerX = bend.centerX
      else delete next.centerX
    }
    if ('centerY' in bend) {
      if (Number.isFinite(bend.centerY)) next.centerY = bend.centerY
      else delete next.centerY
    }
    const hasBend = Number.isFinite(next.centerX) || Number.isFinite(next.centerY)
    return {
      ...e,
      data: {
        ...(e.data || {}),
        bend: hasBend ? next : undefined,
      },
    }
  })
}

provide('patchEdgeBend', patchEdgeBend)
provide('getFlowNode', (id) => nodes.value.find((n) => n.id === id))

function onEdgeClick() {
  // 保持连线可交互，避免 vue-flow 将 edge 标记为 inactive
}

function onConnect(params) {
  const a = nodes.value.find((n) => n.id === params.source)?.data
  const b = nodes.value.find((n) => n.id === params.target)?.data
  if (!a || !b) return
  const from = params.sourceHandle?.startsWith('out-') ? params.sourceHandle.slice(4) : a.portsOut[0]
  const to = params.targetHandle?.startsWith('in-') ? params.targetHandle.slice(3) : b.portsIn[0]
  const channel = a.branchLabels?.[from] ? 'frame' : from
  if (channel !== to && !(channel === 'result' && to === 'frame')) return ElMessage.warning('端口类型不匹配')

  if (
    params.source === params.target ||
    edges.value.some((e) => e.source === params.source && e.target === params.target)
  )
    return ElMessage.warning('不能重复连接或自连接')
  const id = `e_${params.source}_${params.target}_${Date.now()}`
  edges.value = [
    ...edges.value,
    {
      ...params,
      id,
      type: 'eva',
      sourceHandle: params.sourceHandle || 'source',
      targetHandle: params.targetHandle || 'target',
      ...defaultEdgeOptions,
    },
  ]
  nextTick(() => autoRouteAllEdges())
}

function selectNode(node) {
  if(window.innerWidth<=1440)library.value=false
  listOpen.value = false
  selectedId.value = node.id
  Object.keys(editConfig).forEach((k) => delete editConfig[k])
  Object.assign(editConfig, { ...(node.data?.config || {}) })
  ruleIdsText.value = (editConfig.ruleIds || []).join(',')
  mtmcCamsText.value = (editConfig.cameraIds || []).join(',')
}

function onNodeClick({ node }) {
  selectNode(node)
}

function onPaneClick() {
  listOpen.value = false
  closeCtxMenu()
  selectedId.value = ''
}

function flowPosFromEvent(event) {
  try {
    return screenToFlowCoordinate({ x: event.clientX, y: event.clientY })
  } catch (_) {
    if (!canvasRef.value) return { x: 80, y: 160 }
    const bounds = canvasRef.value.getBoundingClientRect()
    return { x: event.clientX - bounds.left, y: event.clientY - bounds.top }
  }
}

function openCtxMenu(event, target, nodeId = '') {
  ctxMenu.visible = true
  ctxMenu.target = target
  ctxMenu.nodeId = nodeId
  ctxMenu.x = event.clientX
  ctxMenu.y = event.clientY
  ctxMenu.flowPos = flowPosFromEvent(event)
}

function closeCtxMenu() {
  ctxMenu.visible = false
}

function onCanvasContextMenu(event) {
  const nodeWrap = event.target?.closest?.('.vue-flow__node')
  if (nodeWrap) {
    const nodeId = nodeWrap.getAttribute('data-id')
    const node = nodes.value.find((n) => n.id === nodeId)
    if (node) {
      selectNode(node)
      openCtxMenu(event, 'node', node.id)
      return
    }
  }
  if (selectedId.value) {
    openCtxMenu(event, 'node', selectedId.value)
    return
  }
  openCtxMenu(event, 'pane')
}

function ctxAddComponent(type) {
  addNodeAt(type, { ...ctxMenu.flowPos })
  closeCtxMenu()
}

function ctxEditNode() {
  if (!ctxMenu.nodeId) return
  const node = nodes.value.find((n) => n.id === ctxMenu.nodeId)
  if (node) selectNode(node)
  closeCtxMenu()
}

function ctxDeleteNode() {
  if (!ctxMenu.nodeId) return
  removeNode(ctxMenu.nodeId)
  closeCtxMenu()
}

function removeNode(id) {
  nodes.value = nodes.value.filter((n) => n.id !== id)
  edges.value = edges.value.filter((e) => e.source !== id && e.target !== id)
  if (selectedId.value === id) {
    selectedId.value = ''
  }
}

function removeSelected() {
  if (!selectedId.value) return
  removeNode(selectedId.value)
}

async function applyTemplate() {
  if(!await canLeaveCanvas())return
  const params = {
    cameraId: form.cameraId,
    webhookUrl: form.webhookUrl || undefined,
    mqttTopic: form.mqttTopic || undefined,
  }
  if (templateId.value === 'tpl_mtmc_composite') {
    params.cameraIds = form.cameraIdsText || '1,2'
  }
  const res = await pipelineApi.getTemplate(templateId.value, params)
  dagToGraph(route.query.from === 'apps' && (editId.value || nodes.value.length)
    ? { ...res.data, name: form.name } : res.data)
  if (templateId.value === 'application') {
    const roi = nodes.value.find((n) => n.data.nodeType === 'logic.roi')
    if (roi) {
      roi.selected = true
      selectNode(roi)
    }
  }
}

async function onValidate() {
  try {
    syncCameraIntoGraph()
    await pipelineApi.validate({ dag: graphToDag(), phase: graphPhase.value })
    ElMessage.success(`DAG 校验通过（Phase ${graphPhase.value}）`)
  } catch (e) {
    ElMessage.error(e?.response?.data?.message || e.message || '校验失败')
  }
}

async function loadList() {
  const res = await pipelineApi.list({ pageNum: 1, pageSize: 50 })
  rows.value = res.data.rows || []
}

async function onPick(row) {
  if(!await canLeaveCanvas())return
  const res = await pipelineApi.get(row.id)
  const switching=canvasReady.value
  canvasReady.value=false
  try{
  editId.value = row.id
  copyFrom.value = undefined
  targetChip.value = res.data.chip
  form.name = res.data.name
  projectId.value = res.data.dag?.projectId || null
  await loadVersions()
  history.value = (await request.get('/ai/pipeline/' + row.id + '/versions')).data
  oldId.value = res.data.currentVersion ? res.data.versionId : undefined
  templateId.value = ''
  dagToGraph(res.data.dag || {})
  form.name = res.data.name
  await nextTick()
  baseline.value = dagJson.value
  mainTab.value = 'flow'
  if(switching)await restoreCanvas()
  }finally{canvasReady.value=switching}
}

const tester = ref()
function testTemplate() {
  const version = history.value.find(v => v.id === oldId.value)?.version
  tester.value.open(graphToDag(), form.name, dirty.value || !version ? '当前画布' : 'v' + version)
}

async function onSave() {
  if(busy.value)return false
  const previous = oldId.value
  const previousKey=canvasKey()
  busy.value = true
  try {
    syncCameraIntoGraph()
    const dag = graphToDag()
    await pipelineApi.validate({ dag, phase: graphPhase.value })
    let savedVersion
    if (editId.value) {
      const res=await pipelineApi.update(editId.value, { name: form.name, sourceVersion:previous, dag, phase: graphPhase.value })
      savedVersion=res.data.versionId
      ElMessage.success('已保存新版本')
    } else {
      const res = await pipelineApi.create({ name: form.name, copyFrom: copyFrom.value, sourceVersion:copyRevision.value, dag, phase: graphPhase.value })
      editId.value = res.data.id
      savedVersion=res.data.versionId
      ElMessage.success('已创建')
    }
    history.value = (await request.get('/ai/pipeline/' + editId.value + '/versions')).data
    oldId.value = savedVersion
    baseline.value = dagJson.value
    if(previousKey)writeDraft(previousKey,null)
    recoverable.value=false
    await loadList()
    return !!oldId.value
  } catch (e) {
    ElMessage.error(e?.response?.data?.message || e.message || '保存失败')
  } finally {
    busy.value = false
  }
}

async function onStart(row) {
  const saved = (await pipelineApi.get(row.id)).data
  if (saved.dag?.projectId) {
    projectId.value = saved.dag.projectId
    return goDeploy()
  }
  const existing = (await pipelineApi.listRuns({ pipelineId: row.id })).data.rows?.find(
    (r) => r.live?.running,
  )
  if (existing) {
    runKey.value = existing.runKey
    mainTab.value = 'run'
    return refreshLive()
  }
  try {
    const res = await pipelineApi.start(row.id)
    runKey.value = res.data.runKey
    bust.value = Date.now()
    localStorage.setItem(scopeKey('pipeline-run-key'), runKey.value)
    localStorage.setItem(scopeKey('pipeline-camera-id'), String(res.data.cameraId || form.cameraId))
    ElMessage.success('已启动')
    mainTab.value = 'run'
    await refreshLive()
  } catch (e) {
    ElMessage.error(e?.response?.data?.message || '启动失败')
  }
}

async function onStop() {
  if (!runKey.value) return
  await pipelineApi.stopRun(runKey.value)
  ElMessage.success('已停止')
  runKey.value = ''
  liveStats.value = ''
}

async function onRemove(row) {
  await ElMessageBox.confirm(`删除流水线 #${row.id}？`, '确认', { type: 'warning' })
  await pipelineApi.remove(row.id)
  if (editId.value === row.id) editId.value = null
  ElMessage.success('已删除')
  await loadList()
}

function scopeKey(name) {
  const user = useUserStore()
  return [name, user.userInfo?.id, user.contextOrgId].join('/')
}

function goWall() {
  const cam = localStorage.getItem(scopeKey('pipeline-camera-id')) || form.cameraId
  router.push({ path: '/camera/wall', query: { ai: 'pipeline', cameraId: cam } })
}

async function refreshLive() {
  if (!runKey.value) return
  try {
    const res = await pipelineApi.getRun(runKey.value)
    const live = res.data.live
    liveStats.value = live ? JSON.stringify({ stats: live.stats, lastEvents: live.lastEvents }, null, 2) : ''
  } catch (_) {
    /* ignore */
  }
}

watch(
  () => form.cameraId,
  () => syncCameraIntoGraph(),
)

function onCtxKeydown(ev) {
  if (ev.key === 'Escape') {
    closeCtxMenu()
    onPaneClick()
  }
}

onMounted(async () => {
  const nt = await pipelineApi.nodeTypes()
  nodeTypeMeta.value = nt.data.rows || []
  const tpl = await pipelineApi.templates()
  templates.value = tpl.data.rows || []
  if (route.query.app) {
    await onPick({ id: +route.query.app })
    if (route.query.version && +route.query.version !== oldId.value && !openHistory(+route.query.version)) {
      return router.replace({name:'publications',query:{project:route.query.project,version:route.query.version}})
    }
    await restoreCanvas()
    if(route.query.from==='wizard'){
      const requested=route.query.node
      const node=nodes.value.find(n=>requested?n.id===requested:n.data.nodeType==='detect.yolo')
      if(node){node.selected=true;selectNode(node)}
      else if(requested)ElMessage.warning('原节点已移除，请核对应用版本和画布。')
      fitGraph()
    }
  } else {
    await loadVersions()
    if (!templates.value.some((t) => t.id === templateId.value)) templateId.value = templates.value[0]?.id
    await applyTemplate()
    if (route.query.from === 'apps' && route.query.name) form.name = String(route.query.name).slice(0, 128)
  }
  if (useUserStore().hasPerm('ai:model:list'))
    request.get('/ai/model', { params: { pageSize: 1000 } }).then((r) => {
      legacyModels.value = r.data.rows.filter((m) =>
        [
          'object-detection',
          'pose-estimation',
          'image-classification',
          'instance-segmentation',
          'image-segmentation',
          'oriented-object-detection',
        ].includes(m.task),
      )
    })
  await nextTick()
  initialGraph=dagJson.value
  canvasReady.value=true
  window.addEventListener('beforeunload',warnBeforeClose)
  await loadList()
  pollTimer = setInterval(refreshLive, 2000)
  window.addEventListener('keydown', onCtxKeydown)
  window.addEventListener('resize', refitNarrowGraph)
})

onBeforeUnmount(() => {
  if (sampleUrl.value) URL.revokeObjectURL(sampleUrl.value)
  if (pollTimer) clearInterval(pollTimer)
  window.removeEventListener('keydown', onCtxKeydown)
  window.removeEventListener('resize', refitNarrowGraph)
  window.removeEventListener('beforeunload',warnBeforeClose)
})
</script>

<style scoped>
.eva-studio {
  --eva-ink: #172e48;
  --eva-muted: #536b84;
  --eva-line: #dbe4ee;
  --eva-blue: #145ed8;
  --el-color-primary: #145ed8;
  --el-fill-color-blank: #fff;
  --el-fill-color-light: #edf5ff;
  --el-fill-color: #e9f0f9;
  --el-text-color-regular: #36506b;
  --el-text-color-primary: #172e48;
  --el-text-color-placeholder: #536b84;
  --el-border-color: #cbd9e9;
  --el-border-color-light: #dbe4ee;
  --el-bg-color: #fff;
  display: flex;
  flex-direction: column;
  position: relative;
  height: calc(100dvh - 100px);
  min-height: 400px;
  background: #f1f6fc;
  color: #172e48;
  font-size: 14px;
  line-height: 1.5;
}
.eva-studio.immersive {
  position: fixed;
  inset: 0;
  height: 100dvh;
  z-index: 1900;
}
.eva-topbar{overflow:auto;white-space:nowrap}
.eva-topbar,
.studio-footer,
.tools,
.rail-hd,
.categories {
  display: flex;
  align-items: center;
  gap: 8px;
}
.eva-topbar,
.studio-footer {
  flex: none;
  height: 56px;
  padding: 0 24px;
  background: #fff;
  border-bottom: 1px solid #dbe4ee;
}
.studio-footer {
  border-top: 1px solid #dbe4ee;
  overflow: auto;
  white-space: nowrap;
}
.spacer {
  flex: 1;
}
.application-name {
  background: transparent;
  color: #172e48;
  border: 0;
  field-sizing: content;
  min-width: 28px;
  max-width: 34vw;
  padding: 4px;
  font: inherit;
}
.revision {
  white-space: nowrap;
  color: #104da7;
  background: #e7f1ff;
  border-radius: 14px;
  font-size: 12px;
  padding: 3px 9px;
}
.revision.dirty {
  color: #8a5415;
  background: #fff2df;
}
.template-choice {
  width: 202px;
}
.eva-studio button:not(.el-button) {
  display: flex;
  align-items: center;
  justify-content: center;
  background: none;
  border: 0;
  font: inherit;
  cursor: pointer;
  color: #536b84;
  padding: 6px;
  gap: 6px;
}
.eva-studio button:not(.el-button):hover {
  color: #145ed8;
}
.eva-studio button .el-icon {
  font-size: 17px;
}
.tools {
  height: 56px;
  flex: none;
  padding: 0 9px;
  overflow: auto;
}
.eva-studio .tools button {
  width: 40px;
  min-width: 36px;
  height: 40px;
  border-radius: 11px;
  color: #145ed8;
}
.eva-studio .tools button:hover,
.eva-studio .tools button.chosen {
  background: #e1eeff;
}
.tools button .el-icon {
  font-size: 20px;
}
.eva-body {
  flex: 1;
  min-height: 0;
  position: relative;
}
.eva-canvas {
  position: absolute;
  inset: 0;
  user-select: none;
}
.eva-canvas :deep(.vue-flow) {
  height: 100%;
  width: 100%;
  background: #f1f6fc;
}
.eva-canvas :deep(.vue-flow__edge.selected path) {
  stroke: #308aff !important;
  stroke-width: 3 !important;
}
.eva-rail {
  position: absolute;
  top: 8px;
  bottom: 16px;
  box-sizing: border-box;
  width: clamp(220px, 19vw, 288px);
  padding: 14px 12px;
  background: #fff;
  color: #172e48;
  border: 1px solid #dbe4ee;
  border-radius: 9px;
  z-index: 8;
  overflow: auto;
  scrollbar-width: thin;
  scrollbar-color: #b9cce0 transparent;
  box-shadow: 0 2px 10px #17426b18;
}
.library {
  left: 16px;
}
.inspector {
  right: 16px;
  padding: 14px 17px;
}
.rail-hd {
  font-size: 17px;
  font-weight: 600;
  margin: 0 3px 16px;
}
.rail-hd button[title='搜索插件'] {
  color: #145ed8;
}
.categories {
  gap: 12px;
  margin: 8px 0 18px;
  justify-content: space-between;
}
.eva-studio .categories button {
  font-size: 14px;
  padding: 4px 3px;
  white-space: nowrap;
}
.eva-studio .categories button.active {
  color: #145ed8;
  border-bottom: 2px solid #145ed8;
}
.library section + section {
  border-top: 1px solid #dbe4ee;
}
.eva-studio button.fold {
  justify-content: space-between;
  width: 100%;
  font-size: 15px;
  font-weight: 600;
  padding: 11px 0;
  color: #172e48;
}
.eva-studio button.fold .el-icon {
  font-size: 12px;
  color: #536b84;
}
.eva-studio button.plugin {
  display: grid;
  width: 100%;
  justify-content: stretch;
  gap: 4px;
  text-align: left;
  cursor: grab;
  color: #172e48;
  background: #f7fafe;
  border: 1px solid #dbe4ee;
  border-radius: 12px;
  padding: 10px 12px;
  margin: 0 0 12px;
}
.eva-studio button.plugin:hover {
  color: #172e48;
  border-color: #145ed8;
  background: #edf5ff;
}
.plugin b {
  font-size: 15px;
}
.plugin small {
  font-size: 13px;
  color: #536b84;
  line-height: 1.45;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.debug,
.io {
  font-size: 12px;
  color: #536b84;
  line-height: 1.65;
}
.debug {
  padding: 12px;
  margin-bottom: 16px;
  background: #f1f6fc;
  border-radius: 7px;
}
.geometry-help { font-size:13px; line-height:1.6; color:#47657e; margin:0 0 14px }
.debug img,
.debug input {
  width: 100%;
  margin: 5px 0;
}
.debug pre {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
details {
  margin: 15px 0;
}
summary {
  cursor: pointer;
  color: #405d79;
  font-size: 14px;
  margin-bottom: 10px;
}
.service-note {
  font-size: 13px;
  color: #795015;
}
.inspector :deep(.el-form-item__label) {
  color: #38536d;
}
.inspector :deep(.el-switch) {
  --el-switch-on-color: #1378f5;
  --el-switch-off-color: #a6bdd8;
}
.inspector :deep(.el-select),
.inspector :deep(.el-input-number) {
  width: 100%;
}
.eva-rail .rail-card {
  background: #f8fbff;
  border: 1px solid #dbe4ee;
}
.studio-footer .el-button {
  background: transparent;
  border-color: #145ed8;
  color: #145ed8;
}
.compact-advice{display:none}
@media (max-width: 850px) {
  .compact-advice{display:block;background:#fff5dc;color:#714700;font-size:13px;padding:7px 12px;line-height:1.5}
  .eva-topbar,.studio-footer{overflow-x:auto;min-width:0;flex-shrink:0}
  .eva-topbar>*{flex-shrink:0}
  .eva-topbar .application-name{width:150px}
  .eva-rail {
    width: 212px;
  }
  .categories {
    gap: 4px;
  }
  .template-choice {
    display: none;
  }
  .eva-topbar,
  .studio-footer {
    padding: 0 10px;
  }
}
@media (max-width: 600px) {
  .eva-rail {
    width: calc(100% - 24px);
    max-height: 45%;
    left: 12px;
    bottom: 10px;
    top: auto;
  }
  .inspector {
    z-index: 9;
  }
  .tools {
    gap: 0;
  }
  .eva-studio .tools button {
    min-width: 30px;
  }
  .eva-topbar {
    display:grid;
    grid-template-columns:auto minmax(0,1fr) 32px 32px;
    gap:4px;
    padding-block:6px;
    height:auto;
  }
  .eva-topbar>span:first-of-type,.eva-topbar .spacer{display:none}
  .eva-topbar .application-name{width:100%;max-width:none;min-width:0}
  .eva-topbar .revision{grid-row:2;justify-self:start}
  .eva-topbar .revision:nth-of-type(3){grid-column:2/-1}
  .studio-footer .to-wizard{order:-2}
  .studio-footer .el-button:last-child{order:-1;margin:0}
  .studio-footer>*{flex-shrink:0}
}
.rail-card {
  border: 1px solid var(--eva-line);
  border-radius: 12px;
  padding: 12px;
  margin-bottom: 10px;
  cursor: pointer;
  background: #fafcff;
  transition:
    border-color 0.15s,
    box-shadow 0.15s;
}
.rail-card:hover,
.rail-card.active {
  border-color: var(--eva-blue);
  box-shadow: 0 4px 14px rgba(64, 158, 255, 0.12);
}
.rail-card-hd {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  align-items: center;
}
.rail-card-meta {
  margin-top: 4px;
  font-size: 12px;
  color: var(--eva-muted);
}
.rail-card-acts {
  margin-top: 10px;
  display: flex;
  gap: 6px;
}

.eva-params,
.eva-run {
  flex: 1;
  overflow: auto;
  padding: 16px 20px;
  background: #f1f6fc;
}
.params-form {
  max-width: 640px;
}
.run-toolbar {
  display: flex;
  gap: 8px;
  align-items: center;
  margin-bottom: 12px;
}
.hint {
  color: var(--eva-muted);
  font-size: 12px;
  margin-right: auto;
}
.preview {
  width: 100%;
  max-height: 420px;
  object-fit: contain;
  background: #f5f8fc;
  border-radius: 8px;
}
.stats {
  margin-top: 10px;
  font-size: 11px;
  background: #edf3fa;
  padding: 10px;
  border-radius: 8px;
  max-height: 220px;
  overflow: auto;
}
.mono :deep(textarea) {
  font-family: ui-monospace, Consolas, monospace;
  font-size: 12px;
}

.comp-group {
  margin-bottom: 10px;
}
.comp-group:last-child {
  margin-bottom: 0;
}
.comp-group-hd {
  font-weight: 600;
  font-size: 12px;
  color: var(--eva-muted);
  margin-bottom: 6px;
  padding-bottom: 4px;
  border-bottom: 1px dashed var(--eva-line);
}
.comp-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 6px;
}
.comp-btn {
  display: flex;
  align-items: center;
  gap: 6px;
  text-align: left;
  border: 1px solid var(--eva-line);
  border-left-width: 3px;
  border-radius: 6px;
  background: #fff;
  padding: 6px 8px;
  min-height: 32px;
  cursor: pointer;
  font-size: 12px;
  line-height: 1.25;
  color: var(--eva-ink);
  transition:
    background 0.12s,
    border-color 0.12s;
}
.comp-btn:hover {
  background: #f0f7ff;
  border-color: var(--eva-blue);
}
.comp-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  flex-shrink: 0;
}
.comp-label {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.eva-ctx-overlay {
  position: fixed;
  inset: 0;
  z-index: 3000;
}
.eva-ctx-menu {
  position: fixed;
  background: #fff;
  border: 1px solid var(--eva-line);
  border-radius: 6px;
  box-shadow: 0 6px 18px rgba(0, 0, 0, 0.1);
  padding: 2px 0;
  font-size: 12px;
}
.eva-ctx-menu.ctx-menu-add {
  min-width: 176px;
}
.eva-ctx-menu.ctx-menu-node {
  min-width: 132px;
}
.ctx-section-hd {
  padding: 5px 10px 3px;
  font-size: 11px;
  font-weight: 600;
  color: var(--eva-muted);
}
.ctx-item {
  display: block;
  width: 100%;
  border: none;
  background: transparent;
  padding: 7px 10px;
  text-align: left;
  color: var(--eva-ink);
  cursor: pointer;
  font-size: 12px;
  line-height: 1.2;
}
.ctx-item:hover {
  background: #f0f7ff;
  color: var(--eva-blue);
}
.ctx-danger {
  color: #f56c6c;
}
.ctx-danger:hover {
  background: #fef0f0;
  color: #f56c6c;
}
.ctx-picker {
  max-height: min(140px, 25vh);
  overflow-y: auto;
  overflow-x: hidden;
  padding: 0 2px 4px;
}
.ctx-picker-item {
  display: flex;
  align-items: center;
  gap: 6px;
  width: 100%;
  border: none;
  background: transparent;
  padding: 4px 8px;
  text-align: left;
  font-size: 11px;
  color: var(--eva-ink);
  cursor: pointer;
  border-radius: 4px;
  line-height: 1.25;
}
.ctx-picker-item:hover {
  background: #f0f7ff;
  color: var(--eva-blue);
}
.ctx-dot {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  flex-shrink: 0;
}
.ctx-empty {
  padding: 8px 10px;
  font-size: 11px;
  color: var(--eva-muted);
  text-align: center;
}
</style>

<style>
/* 弹窗紧凑：挂到 body，需非 scoped */
.eva-comp-dialog.el-dialog {
  border-radius: 10px;
  margin-top: 12vh !important;
}
.eva-comp-dialog .el-dialog__header {
  padding: 12px 14px 8px;
  margin-right: 0;
  cursor: move;
  user-select: none;
}
.eva-comp-dialog .el-dialog__title {
  font-size: 15px;
  font-weight: 650;
}
.eva-comp-dialog .el-dialog__headerbtn {
  top: 12px;
  right: 12px;
}
.eva-comp-dialog .el-dialog__body {
  padding: 4px 14px 14px;
  max-height: min(52vh, 420px);
  overflow: auto;
}
</style>
