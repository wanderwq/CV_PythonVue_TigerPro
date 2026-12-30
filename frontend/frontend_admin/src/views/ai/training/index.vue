<template>
  <div class="training-root">
    <div v-if="route.query.project" class="toolbar">
      <el-button @click="$router.push({ path:'/ai/projects', query:{ project: route.query.project } })">返回项目 #{{ route.query.project }}</el-button>
      <span>这里管理上传和标注草稿，已发布的数据版本可在项目中查看。</span>
      <el-button type="primary" plain @click="openProject()">查看或发布数据版本</el-button>
      <el-button v-if="hasFeature('train')" @click="router.push({name:'aiBuilds',query:{project:route.query.project}})">盒子模型训练与构建</el-button>
      <span v-if="activeTab==='job'">下表仅列出常规训练，盒子训练记录请在“盒子模型训练与构建”查看。</span>
    </div>
    <el-tabs v-model="activeTab" type="border-card" :before-leave="beforeLeave">
      <el-tab-pane v-if="hasFeature('train')" label="训练向导" name="guide" lazy>
        <el-empty v-if="route.query.project" description="项目训练使用固定版本。先上传和标注数据，再到项目中心选择数据版本。">
          <el-button @click="activeTab = 'dataset'">上传与标注</el-button>
          <el-button type="primary" @click="openProject()">选择项目数据版本</el-button>
        </el-empty>
        <TrainingGuide v-else-if="activeTab==='guide'" ref="guide" :key="route.query.datasetId" :requested="route.query.datasetId"
          @dataset="openDsDialog" @preview="previewDs" @extract="openExtractDialog"
          @job="configureGuidedJob" @monitor="openJobDetail" @resume="resumeJob"
          @changed="loadDatasets(); loadJobs()" />
      </el-tab-pane>
      <!-- ── 数据集管理 ── -->
      <el-tab-pane :label="route.query.project?'上传与标注草稿':'数据集管理'" name="dataset">
        <el-alert class="workflow-alert" type="success" :closable="false"
          :title="route.query.project?'上传样本 → 检查标注 → 构建数据集 → 到项目发布数据版本 → 训练模型':'上传与标注 → 构建数据集 → 训练与评估 → 选择应用场景 → 注册到模型管理'" />
        <div class="toolbar">
          <el-input v-model="dsQuery.name" placeholder="数据集名称" clearable style="width:200px" @keyup.enter="searchDatasets" @clear="searchDatasets" />
          <el-button @click="searchDatasets">查询</el-button>
          <el-button v-if="hasFeature('data')" type="primary" :icon="Plus" @click="openDsDialog()">新建数据集</el-button>
          <el-button @click="openProject()">项目版本管理</el-button>
          <el-button v-if="!route.query.project" type="warning" plain @click="applyBadmintonPreset">羽毛球自训预设</el-button>
          <el-button :icon="Refresh" @click="loadDatasets">刷新</el-button>
        </div>
        <el-table :data="datasets" v-loading="dsLoading" border stripe>
          <el-table-column prop="name" label="名称" min-width="140" />
          <el-table-column label="格式" width="110">
            <template #default="{ row }">
              <el-tag size="small" type="info">{{ formatLabel(row.format) }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="类别" min-width="200">
            <template #default="{ row }">
              <el-tooltip
                v-if="(row.classNames || []).length"
                placement="top"
                :show-after="200"
              >
                <template #content>
                  <div class="class-tip">{{ (row.classNames || []).join('、') }}</div>
                </template>
                <div class="class-cell">
                  <el-tag
                    v-for="c in (row.classNames || []).slice(0, 3)"
                    :key="c"
                    size="small"
                    class="class-tag"
                  >{{ c }}</el-tag>
                  <el-tag
                    v-if="(row.classNames || []).length > 3"
                    size="small"
                    type="info"
                    class="class-more"
                  >+{{ row.classNames.length - 3 }}</el-tag>
                </div>
              </el-tooltip>
              <span v-else class="class-empty">—</span>
            </template>
          </el-table-column>
          <el-table-column label="关联模型版本" min-width="168">
            <template #default="{ row }">
              <span v-if="!row.revisions?.length">—</span>
              <div v-for="rev in row.revisions" :key="rev.jobId">
                <el-button link type="primary" :title="rev.name"
                  @click="router.push({ path:'/ai/model', query:{ versions:rev.family, number:rev.number } })">
                  系列 #{{ rev.family }} · V{{ rev.number }}
                </el-button>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="训练 / 验证" width="120">
            <template #default="{ row }">{{ row.trainCount }} / {{ row.valCount }}</template>
          </el-table-column>
          <el-table-column label="状态" width="100">
            <template #default="{ row }">
              <el-tag :type="dsStatusType(row.status)" size="small">{{ dsStatusText(row.status) }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="createTime" label="创建时间" width="170" />
          <el-table-column label="操作" width="485" fixed="right" class-name="col-actions">
            <template #default="{ row }">
              <div class="row-actions">
                <el-upload v-if="row.format !== 'import'" :show-file-list="false" :auto-upload="false" multiple
                  :accept="uploadAccept(row.format)"
                  :on-change="(f) => onDsUpload(row, f)">
                  <el-button size="small" :icon="Upload">上传</el-button>
                </el-upload>
                <el-button v-if="row.format !== 'import'" size="small" :icon="VideoCamera" @click="openExtractDialog(row)">抽帧</el-button>
                <el-button v-if="row.format !== 'import'" size="small" type="warning" @click="openAnnotate(row)">标注</el-button>
                <el-button v-if="['auto','yolo','yolo_flat'].includes(row.format)" size="small" @click="analyzeDraft(row)">检查标注</el-button>
                <el-button size="small" @click="previewDs(row)">预览</el-button>
                <el-button size="small" type="success" :loading="row._building" @click="buildDs(row)">构建</el-button>
                <el-button v-if="row.projectId" size="small" type="primary" plain @click="openProject(row.projectId)">项目版本</el-button>
                <el-button v-else-if="row.status === 'ready'" size="small" type="primary" plain
                  @click="router.push({path:route.path, query:{tab:'guide',datasetId:row.id}})">去训练</el-button>
                <el-button size="small" :icon="Edit" @click="openDsDialog(row)">编辑</el-button>
                <el-button size="small" type="danger" :icon="Delete" @click="removeDs(row)">删除</el-button>
              </div>
            </template>
          </el-table-column>
        </el-table>
        <el-pagination class="pager" v-model:current-page="dsPage" v-model:page-size="dsSize"
          :total="dsTotal" layout="total, prev, pager, next" @current-change="loadDatasets" />
      </el-tab-pane>

      <!-- ── 数据标注 ── -->
      <el-tab-pane v-if="hasFeature('annotate')" label="数据标注" name="annotate" lazy>
        <div v-if="route.query.repairFrom&&Number(route.query.datasetId)===annotateDatasetId" class="row-actions">
          <span>修复草稿 #{{annotateDatasetId}} · 原版本 #{{route.query.repairFrom}} 保留。修改测试标注后请另建数据系列。</span>
          <el-button type="primary" plain @click="publishRepair">保存标注后去发布</el-button>
        </div>
        <el-tabs v-model="annotateSubTab" :before-leave="checkAnnotation" type="card" class="annotate-sub-tabs">
          <el-tab-pane label="标注工具" name="canvas">
            <AnnotateToolsPanel ref="annotateRef" :initial-dataset-id="annotateDatasetId" />
          </el-tab-pane>
          <el-tab-pane label="质量检测" name="quality" lazy>
            <QualityPanel ref="qualityRef" @repair="openAnnotate" :initial-dataset-id="annotateDatasetId" />
          </el-tab-pane>
          <el-tab-pane label="格式转换" name="convert" lazy>
            <ConvertPanel ref="convertRef" :initial-dataset-id="annotateDatasetId" />
          </el-tab-pane>
        </el-tabs>
      </el-tab-pane>

      <!-- ── 训练任务 ── -->
      <el-tab-pane v-if="hasFeature('train')" label="训练任务" name="job">
        <div class="toolbar">
          <el-select v-model="jobQuery.status" placeholder="状态" clearable style="width:130px" @change="loadJobs">
            <el-option label="待训练" value="pending" />
            <el-option label="训练中" value="running" />
            <el-option label="取消中" value="cancelling" />
            <el-option label="已完成" value="done" />
            <el-option label="失败" value="failed" />
            <el-option label="已取消" value="cancelled" />
          </el-select>
          <el-button v-if="route.query.project" type="primary" @click="openProject(route.query.project, 1)">项目训练配置</el-button>
          <el-button v-else type="primary" :icon="Plus" @click="openJobDialog()">新建任务</el-button>
          <el-button :icon="Refresh" @click="loadJobs">刷新</el-button>
        </div>
        <el-table :data="jobs" v-loading="jobLoading" border stripe>
          <el-table-column prop="jobName" label="任务名称" min-width="140">
            <template #default="{ row }">
              <el-button v-if="row.revision" link type="primary" @click="router.push({path:'/ai/model',query:{versions:row.revision.family,number:row.revision.number}})">V{{ row.revision.number }} · 版本历史</el-button>
              {{ row.jobName }}
            </template>
          </el-table-column>
          <el-table-column prop="datasetName" label="数据集" min-width="120" />
          <el-table-column prop="baseModel" label="基座模型" width="120" />
          <el-table-column label="进度" min-width="180">
            <template #default="{ row }">
              <el-progress :percentage="row.progress || 0" :status="jobProgressStatus(row)" />
              <span class="epoch-hint" v-if="row.status === 'running'">
                {{ row.currentEpoch }} / {{ row.totalEpochs }} epoch
              </span>
            </template>
          </el-table-column>
          <el-table-column label="mAP50" width="90">
            <template #default="{ row }">
              {{ fmtMetric(row.latestMetrics, 'metrics/mAP50(B)') }}
            </template>
          </el-table-column>
          <el-table-column label="状态" width="100">
            <template #default="{ row }">
              <el-tag :type="jobStatusType(row.status)" size="small">{{ jobStatusText(row.status) }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="300" fixed="right">
            <template #default="{ row }">
              <el-button size="small" type="primary" v-if="!row.currentEpoch && ['pending', 'failed', 'cancelled'].includes(row.status)"
                @click="startJob(row)">启动</el-button>
              <el-button v-if="row.currentEpoch && ['cancelled', 'failed'].includes(row.status)"
                size="small" type="primary" :loading="resumingId === row.id" @click="resumeJob(row)">断点续训</el-button>
              <el-button
                size="small"
                type="warning"
                v-if="row.status === 'running' || row.status === 'cancelling'"
                :loading="cancellingId === row.id"
                @click="cancelJob(row)"
              >{{ row.status === 'cancelling' ? '取消中' : '取消' }}</el-button>
              <el-button size="small" @click="openJobDetail(row)">监控</el-button>
              <el-button size="small" type="danger" :icon="Delete" :disabled="!!row.revision" @click="removeJob(row)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>
        <el-pagination class="pager" v-model:current-page="jobPage" v-model:page-size="jobSize"
          :total="jobTotal" layout="total, prev, pager, next" @current-change="loadJobs" />
      </el-tab-pane>

      <!-- ── 格式说明 ── -->
      <el-tab-pane label="格式说明" name="formats">
        <div class="format-list" v-loading="formatsLoading">
          <el-card v-for="f in formatOptions" :key="f.value" shadow="never" class="format-card">
            <template #header>
              <div class="format-card-hd">
                <el-tag type="primary" size="small">{{ f.value }}</el-tag>
                <span class="format-card-title">{{ f.label }}</span>
              </div>
            </template>
            <p class="guide-summary">{{ f.summary }}</p>
            <div class="guide-section">
              <div class="guide-label">目录结构</div>
              <pre class="guide-tree">{{ f.directoryTree }}</pre>
            </div>
            <el-descriptions :column="1" border size="small" class="guide-desc">
              <el-descriptions-item label="必需文件">{{ f.requiredFiles }}</el-descriptions-item>
              <el-descriptions-item label="类别填写">{{ f.classNames }}</el-descriptions-item>
              <el-descriptions-item label="训练比例">{{ f.splitRatio }}</el-descriptions-item>
              <el-descriptions-item label="上传类型">{{ f.uploadTypes }}</el-descriptions-item>
              <el-descriptions-item label="示例">{{ f.example }}</el-descriptions-item>
            </el-descriptions>
            <ul v-if="f.notes?.length" class="guide-notes">
              <li v-for="(n, i) in f.notes" :key="i">{{ n }}</li>
            </ul>
          </el-card>
        </div>
      </el-tab-pane>
    </el-tabs>

    <!-- 数据集对话框 -->
    <el-dialog v-model="dsDialog" :title="dsForm.id ? '编辑数据集' : '新建数据集'" width="600px" @closed="resetDsForm">
      <el-form :model="dsForm" label-width="110px">
        <el-form-item label="名称" required>
          <el-input v-model="dsForm.name" placeholder="如：水位尺数据集" />
        </el-form-item>
        <el-form-item label="数据格式" required>
          <el-select v-model="dsForm.format" style="width:100%" @change="onFormatChange">
            <el-option v-for="f in formatOptions" :key="f.value" :label="f.label" :value="f.value" />
          </el-select>
        </el-form-item>
        <!-- 格式详细说明 -->
        <el-collapse v-if="selectedFormatSpec" class="format-guide">
          <el-collapse-item title="格式详细说明（目录结构 / 要求 / 示例）" name="guide">
            <div class="guide-block">
              <p class="guide-summary">{{ selectedFormatSpec.summary }}</p>
              <div class="guide-section">
                <div class="guide-label">目录结构</div>
                <pre class="guide-tree">{{ selectedFormatSpec.directoryTree }}</pre>
              </div>
              <el-descriptions :column="1" border size="small" class="guide-desc">
                <el-descriptions-item label="必需文件">{{ selectedFormatSpec.requiredFiles }}</el-descriptions-item>
                <el-descriptions-item label="类别填写">{{ selectedFormatSpec.classNames }}</el-descriptions-item>
                <el-descriptions-item label="训练比例">{{ selectedFormatSpec.splitRatio }}</el-descriptions-item>
                <el-descriptions-item label="上传类型">{{ selectedFormatSpec.uploadTypes }}</el-descriptions-item>
                <el-descriptions-item label="示例">{{ selectedFormatSpec.example }}</el-descriptions-item>
              </el-descriptions>
              <ul v-if="selectedFormatSpec.notes?.length" class="guide-notes">
                <li v-for="(n, i) in selectedFormatSpec.notes" :key="i">{{ n }}</li>
              </ul>
            </div>
          </el-collapse-item>
        </el-collapse>
        <el-form-item v-if="dsForm.format === 'import'" label="本地路径" required>
          <el-input v-model="dsForm.sourcePath"
            placeholder="如 F:/python_project/.../backend/yolo_dataset" />
          <div class="field-hint">仅允许项目目录内的已有 YOLO/VOC 数据集路径</div>
        </el-form-item>
        <el-form-item label="类别" :required="needClassNames">
          <el-select v-model="dsForm.classNames" multiple filterable allow-create default-first-option
            :placeholder="classNamesPlaceholder" style="width:100%" />
        </el-form-item>
        <el-form-item v-if="showSplitRatio" label="训练比例">
          <el-slider v-model="dsForm.splitRatio" :min="0.5" :max="0.95" :step="0.05" show-input />
        </el-form-item>
        <el-form-item label="说明">
          <el-input v-model="dsForm.description" type="textarea" :rows="2" />
        </el-form-item>
        <el-alert v-if="selectedFormatSpec?.summary" type="info" :closable="false"
          :title="selectedFormatSpec.summary" />
      </el-form>
      <template #footer>
        <el-button @click="dsDialog = false">取消</el-button>
        <el-button type="primary" :loading="dsSaving" @click="saveDs">保存</el-button>
      </template>
    </el-dialog>

    <!-- 视频抽帧 -->
    <el-dialog v-model="extractDialog" title="视频抽帧" width="520px" @closed="resetExtractForm">
      <el-form :model="extractForm" label-width="110px">
        <el-form-item label="数据集">
          <el-input :model-value="extractForm.datasetName" disabled />
        </el-form-item>
        <el-form-item label="选择视频" required>
          <el-upload :show-file-list="true" :auto-upload="false" :limit="1" accept="video/*"
            :on-change="onExtractVideoPick" :on-remove="() => { extractForm.file = null }">
            <el-button :icon="VideoCamera">选择视频</el-button>
          </el-upload>
        </el-form-item>
        <el-form-item label="抽帧间隔">
          <el-input-number v-model="extractForm.frameInterval" :min="1" :max="30" />
          <span class="field-hint-inline">每 N 帧保存 1 张（10s@30fps 间隔1≈300张）</span>
        </el-form-item>
        <el-form-item label="最大帧数">
          <el-input-number v-model="extractForm.maxFrames" :min="10" :max="2000" :step="10" />
        </el-form-item>
        <el-form-item label="起始秒">
          <el-input-number v-model="extractForm.startSec" :min="0" :max="600" :step="0.5" />
        </el-form-item>
        <el-form-item label="结束秒">
          <el-input-number v-model="extractForm.endSec" :min="0" :max="600" :step="0.5" />
          <span class="field-hint-inline">0 表示到视频末尾</span>
        </el-form-item>
        <el-alert type="info" :closable="false"
          title="抽帧图片保存到 raw/images/，完成后请到「数据标注」页画框，再点击「构建」生成训练集。" />
      </el-form>
      <template #footer>
        <el-button @click="extractDialog = false">取消</el-button>
        <el-button type="primary" :loading="extracting" @click="submitExtract">开始抽帧</el-button>
      </template>
    </el-dialog>

    <!-- 新建训练任务 -->
    <el-dialog v-model="jobDialog" title="新建训练任务" width="720px" @closed="resetJobForm">
      <el-form :model="jobForm" label-width="120px" class="job-form">
        <el-form-item v-if="seriesOptions.length" label="模型系列">
          <el-select :model-value="series?.key" placeholder="独立任务（可选已有系列）" clearable filterable @change="chooseSeries">
            <el-option v-for="o in seriesOptions" :key="o.key" :value="o.key" :label="o.label" />
          </el-select>
        </el-form-item>
        <el-form-item v-if="series" label="调优版次">
          <strong>{{ series.name }} · V{{ series.nextNumber }}</strong>
          <span class="epoch-hint">{{ series.parentNumber ? '基于 V' + series.parentNumber + ' 微调' : '更换基座，独立训练' }} · 创建后手动启动</span>
        </el-form-item>
        <el-form-item v-if="series" label="调优说明">
          <el-input v-model="series.note" placeholder="记录数据、参数或调优目标的变化" maxlength="300" />
        </el-form-item>
        <el-form-item label="任务名称" required>
          <el-input v-model="jobForm.jobName" placeholder="如：水位尺-v1" />
        </el-form-item>
        <el-form-item label="数据集" required>
          <el-select v-model="jobForm.datasetId" :disabled="!!guidedDataset" placeholder="选择已构建的数据集" style="width:100%">
            <el-option v-for="d in readyDatasets" :key="d.id" :label="`${d.name} (${d.trainCount}/${d.valCount})`" :value="d.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="基座模型">
          <span v-if="series?.parentNumber">{{ series.baseName }} · {{ head ? 'ONNX' : 'PT' }}</span>
          <el-select v-else v-model="jobForm.baseModel" style="width:100%" filterable>
            <el-option-group v-for="g in baseModelGroups" :key="g.label" :label="g.label">
              <el-option v-for="o in g.options" :key="o.value" :label="o.label" :value="o.value">
                <span>{{ o.label }}</span>
                <span v-if="o.hint" class="opt-hint">{{ o.hint }}</span>
              </el-option>
            </el-option-group>
          </el-select>
        </el-form-item>
        <template v-if="head">
          <el-form-item label="检测头微调">
            <el-alert type="info" :closable="false" title="保留原始权重，训练分类和定位输出层，另存 ONNX。"
              :description="`固定输入 ${head.width} × ${head.height}，最多 ${head.count} 类。CPU 提取特征，所选设备训练检测头，随机水平翻转。请核对原始通道，不确定时选新建。`" />
          </el-form-item>
          <el-form-item v-if="headError" label="类别映射">
            <el-alert type="warning" :closable="false" :title="headError" />
          </el-form-item>
          <el-form-item v-else v-for="(name,i) in headNames" :key="i" :label="name" required>
            <el-select v-model="channels[i]" placeholder="选择对应通道">
              <el-option label="新建分类输出（不继承该类权重）" :value="-1" />
              <el-option v-for="n in head.count" :key="n" :value="n-1"
                :disabled="channels.includes(n-1) && channels[i] !== n-1"
                :label="`原通道 ${n-1} ${head.names[n-1] || ''}`" />
            </el-select>
          </el-form-item>
        </template>
        <el-form-item label="训练轮数">
          <el-input-number v-model="jobForm.epochs" :min="1" :max="500" />
        </el-form-item>
        <el-form-item label="Batch">
          <el-input-number v-model="jobForm.batch" :min="1" :max="64" />
        </el-form-item>
        <el-form-item v-if="!head" label="图像尺寸">
          <el-input-number v-model="jobForm.imgsz" :min="320" :max="1280" :step="32" />
        </el-form-item>
        <el-form-item label="早停 patience">
          <el-input-number v-model="jobForm.patience" :min="0" :max="200" />
          <span class="field-hint-inline">验证指标无提升时提前停止（0=关闭）</span>
        </el-form-item>
        <el-form-item label="设备">
          <el-radio-group v-model="jobForm.device">
            <el-radio value="cpu">CPU</el-radio>
            <el-radio value="0">GPU (cuda:0)</el-radio>
          </el-radio-group>
        </el-form-item>

        <template v-if="!head">
        <el-form-item v-if="jobForm.device !== 'cpu'" label="加载进程数">
          <el-input-number v-model="jobForm.workers" :min="0" :max="16" :precision="0" />
          <span class="field-hint-inline">workers，设为 0 时由训练进程读取数据</span>
        </el-form-item>
        <el-divider content-position="left">数据增强</el-divider>
        <el-form-item label="增强模式">
          <div class="aug-field">
            <div class="aug-field-row">
              <el-switch
                v-model="jobForm.enhancedAug"
                inline-prompt
                active-text="增强"
                inactive-text="标准"
              />
              <el-tooltip placement="top" :show-after="200">
                <template #content>
                  <div class="aug-tip-box">
                    标准模式仅使用 mosaic / mixup / copy_paste / scale / fliplr。<br>
                    增强模式额外开启几何变换、HSV 颜色扰动、随机擦除，并默认启用余弦学习率（cos_lr）。<br>
                    适合小样本或场景多变的数据；强度过大可能让收敛变慢、验证指标抖动。
                  </div>
                </template>
                <el-icon class="aug-help"><QuestionFilled /></el-icon>
              </el-tooltip>
            </div>
            <div class="aug-desc">开启后追加旋转/透视/HSV/擦除等，并启用 cos_lr</div>
          </div>
        </el-form-item>

        <div class="aug-grid">
          <el-form-item v-for="p in basicAugParams" :key="p.key">
            <template #label>
              <span class="aug-label">
                {{ p.key }}
                <el-tooltip placement="top" :show-after="200">
                  <template #content>
                    <div class="aug-tip-box">{{ p.detail }}</div>
                  </template>
                  <el-icon class="aug-help"><QuestionFilled /></el-icon>
                </el-tooltip>
              </span>
            </template>
            <div class="aug-field">
              <el-input-number
                v-model="jobForm[p.key]"
                :min="p.min"
                :max="p.max"
                :step="p.step"
                :precision="p.precision"
                controls-position="right"
              />
              <div class="aug-desc">{{ p.summary }}</div>
            </div>
          </el-form-item>
        </div>

        <template v-if="jobForm.enhancedAug">
          <div class="aug-grid">
            <el-form-item v-for="p in enhancedAugParams" :key="p.key">
              <template #label>
                <span class="aug-label">
                  {{ p.key }}
                  <el-tooltip placement="top" :show-after="200">
                    <template #content>
                      <div class="aug-tip-box">{{ p.detail }}</div>
                    </template>
                    <el-icon class="aug-help"><QuestionFilled /></el-icon>
                  </el-tooltip>
                </span>
              </template>
              <div class="aug-field">
                <el-switch v-if="p.type === 'switch'" v-model="jobForm[p.key]" />
                <el-input-number
                  v-else
                  v-model="jobForm[p.key]"
                  :min="p.min"
                  :max="p.max"
                  :step="p.step"
                  :precision="p.precision"
                  controls-position="right"
                />
                <div class="aug-desc">{{ p.summary }}</div>
              </div>
            </el-form-item>
          </div>
        </template>
        <el-alert type="info" :closable="false" class="aug-tip">
          <template #title>
            鼠标悬停参数旁「?」可查看详细说明。数值多为概率或幅度：0 表示关闭该增强；过大可能导致过拟合/难收敛。
          </template>
        </el-alert>
        </template>
      </el-form>
      <template #footer>
        <el-button @click="jobDialog = false">取消</el-button>
        <el-button type="primary" :loading="jobSaving" :disabled="!!headError" @click="saveJob">创建</el-button>
      </template>
    </el-dialog>

    <!-- 训练监控抽屉 -->
    <el-drawer
      v-model="detailOpen"
      :title="`训练监控 — ${detailJob?.jobName || ''}`"
      size="78%"
      destroy-on-close
      class="monitor-drawer"
    >
      <div v-if="detailJob" class="monitor-shell">
        <!-- 概览头部 -->
        <section class="monitor-hero">
          <div class="hero-top">
            <div class="hero-info">
              <h3 class="hero-title">{{ detailJob.jobName }}</h3>
              <div class="hero-meta">
                <span><b>数据集</b> {{ detailJob.datasetName || '—' }}</span>
                <span class="meta-dot">·</span>
                <span><b>基座</b> {{ detailJob.baseModel || '—' }}</span>
                <span class="meta-dot">·</span>
                <span><b>设备</b> {{ detailDevice }}</span>
                <span v-if="detailJob.hyperparams"><b>Workers</b> {{ detailJob.hyperparams.workers ?? 0 }}</span>
                <span v-if="detailJob.hyperparams?.resumeEpoch"><b>续训起点</b> 第 {{ detailJob.hyperparams.resumeEpoch + 1 }} 轮</span>
              </div>
            </div>
            <el-tag :type="jobStatusType(detailJob.status)" effect="dark" size="large" round>
              {{ jobStatusText(detailJob.status) }}
            </el-tag>
          </div>

          <div class="stat-grid">
            <div class="stat-card stat-primary">
              <div class="stat-label">训练进度</div>
              <div class="stat-value">{{ detailJob.progress || 0 }}<span class="stat-unit">%</span></div>
            </div>
            <div class="stat-card">
              <div class="stat-label">Epoch</div>
              <div class="stat-value">{{ detailJob.currentEpoch || 0 }}<span class="stat-unit"> / {{ detailJob.totalEpochs || 0 }}</span></div>
            </div>
            <div class="stat-card">
              <div class="stat-label">mAP50</div>
              <div class="stat-value stat-accent">{{ detailMap50 }}</div>
            </div>
            <div class="stat-card">
              <div class="stat-label">mAP50-95</div>
              <div class="stat-value">{{ detailMap5095 }}</div>
            </div>
          </div>

          <div class="progress-block">
            <el-progress
              :percentage="detailJob.progress || 0"
              :stroke-width="14"
              :status="detailJob.status === 'done' ? 'success' : detailJob.status === 'failed' ? 'exception' : ''"
            />
          </div>
          <el-alert v-if="detailJob.errorMessage" type="error" :closable="false" :title="detailJob.errorMessage" show-icon class="hero-alert" />
        </section>

        <!-- 分区内容 -->
        <el-tabs v-model="monitorTab" class="monitor-tabs">
          <el-tab-pane label="训练参数" name="parameters">
            <TrainingParameters :values="detailJob.hyperparams" />
          </el-tab-pane>
          <el-tab-pane label="训练曲线" name="charts">
            <div v-if="chartUrls.length" class="chart-grid">
              <div v-for="c in chartUrls" :key="c.name" class="chart-item">
                <div class="chart-title">{{ c.label }}</div>
                <img :src="c.url" class="chart-img" :alt="c.label" />
              </div>
            </div>
            <el-empty v-else description="训练进行中或完成后将显示 loss / mAP 曲线图" />
          </el-tab-pane>

          <el-tab-pane label="实时日志" name="logs">
            <div class="log-panels">
              <div class="log-panel">
                <div class="panel-hd">
                  <span class="panel-title">训练日志</span>
                  <el-tag size="small" type="info">stdout</el-tag>
                </div>
                <el-scrollbar height="360px" class="log-box">
                  <pre class="log-pre">{{ trainLogText || '（等待训练输出…）' }}</pre>
                </el-scrollbar>
              </div>
              <div class="log-panel">
                <div class="panel-hd">
                  <span class="panel-title">验证日志</span>
                  <el-tag size="small" type="warning">val</el-tag>
                </div>
                <el-scrollbar height="360px" class="log-box">
                  <pre class="log-pre">{{ valLogText || '（暂无验证日志）' }}</pre>
                </el-scrollbar>
              </div>
            </div>
          </el-tab-pane>

          <el-tab-pane label="指标历史" name="metrics">
            <el-table :data="metricsRows" size="small" border stripe max-height="420" empty-text="暂无指标数据">
              <el-table-column prop="epoch" label="Epoch" width="80" align="center" fixed />
              <el-table-column label="box_loss" min-width="100" align="center">
                <template #default="{ row }">{{ fmtNum(row['train/box_loss']) }}</template>
              </el-table-column>
              <el-table-column label="cls_loss" min-width="100" align="center">
                <template #default="{ row }">{{ fmtNum(row['train/cls_loss']) }}</template>
              </el-table-column>
              <el-table-column label="mAP50" min-width="100" align="center">
                <template #default="{ row }">{{ fmtNum(row['metrics/mAP50(B)'] ?? row.mAP50) }}</template>
              </el-table-column>
              <el-table-column label="mAP50-95" min-width="110" align="center">
                <template #default="{ row }">{{ fmtNum(row['metrics/mAP50-95(B)'] ?? row['mAP50-95']) }}</template>
              </el-table-column>
            </el-table>
          </el-tab-pane>

          <el-tab-pane label="模型应用" name="workflow">
            <div class="workflow-grid">
              <!-- 验证 -->
              <div class="workflow-card">
                <div class="wf-hd">
                  <span class="wf-step">01</span>
                  <div>
                    <div class="wf-title">模型验证</div>
                    <div class="wf-desc">在验证集上评估精度指标</div>
                  </div>
                </div>
                <div class="wf-body">
                  <el-button type="primary" :loading="validating" :disabled="detailJob.status !== 'done'" @click="runValidate">
                    开始验证
                  </el-button>
                  <el-progress
                    v-if="valProgress.status && valProgress.status !== 'idle'"
                    :percentage="valProgress.progress || 0"
                    class="wf-progress"
                  />
                  <el-descriptions v-if="valResult" :column="1" border size="small" class="wf-result">
                    <el-descriptions-item v-for="(v, k) in valResult" :key="k" :label="k">{{ v }}</el-descriptions-item>
                  </el-descriptions>
                </div>
              </div>

              <!-- 测试 -->
              <div class="workflow-card">
                <div class="wf-hd">
                  <span class="wf-step">02</span>
                  <div>
                    <div class="wf-title">推理测试</div>
                    <div class="wf-desc">上传单张图片查看检测效果</div>
                  </div>
                </div>
                <div class="wf-body">
                  <span v-if="headJob" class="wf-desc">按模型固定输入尺寸测试，置信度 0.25</span>
                  <DetectionSettings v-else-if="detailOpen && detailJob.status === 'done'" ref="testSettings" job
                    :id="detailJob.id" :key="detailJob.id" />
                  <div class="wf-actions">
                    <el-upload :show-file-list="false" :auto-upload="false" accept="image/*" :on-change="onTestPick" :disabled="testing">
                      <el-button :icon="Upload" :disabled="detailJob.status !== 'done'">选择图片</el-button>
                    </el-upload>
                    <el-button type="primary" :loading="testing" :disabled="!testFile || (!headJob && !testSettings?.ready) || detailJob.status !== 'done'" @click="runTest">
                      运行推理
                    </el-button>
                  </div>
                  <div v-if="testFile" class="wf-desc">{{ testFile.name }}</div>
                  <DetectionSummary :result="testResult" />
                  <div v-if="testResult?.imageBase64" class="test-preview">
                    <el-image :src="'data:image/jpeg;base64,' + testResult.imageBase64" fit="contain" preview-teleported
                      :preview-src-list="['data:image/jpeg;base64,' + testResult.imageBase64]" alt="检测结果" />
                    <p v-if="!testResult.inference">检出 <b>{{ testResult.count }}</b> 个目标</p>
                  </div>
                  <div v-else class="wf-placeholder">训练完成后可上传测试图</div>
                </div>
              </div>

              <!-- 导出 -->
              <div class="workflow-card">
                <div class="wf-hd">
                  <span class="wf-step">03</span>
                  <div>
                    <div class="wf-title">模型导出</div>
                    <div class="wf-desc">{{ headJob ? '下载已验证的 ONNX 权重' : '导出为 ONNX 或 TorchScript' }}</div>
                  </div>
                </div>
                <div class="wf-body">
                  <div class="wf-actions">
                    <el-radio-group v-if="!headJob" v-model="exportFmt" size="small">
                      <el-radio-button value="onnx">ONNX</el-radio-button>
                      <el-radio-button value="torchscript">TorchScript</el-radio-button>
                    </el-radio-group>
                    <el-button type="success" :loading="exporting" :disabled="detailJob.status !== 'done'" @click="runExport">
                      导出
                    </el-button>
                  </div>
                  <div v-if="exportInfo" class="export-info">
                    <el-icon><Document /></el-icon>
                    <span>{{ exportInfo.fileName }} ({{ fmtSize(exportInfo.size) }})</span>
                    <el-button link type="primary" @click="downloadExport">下载</el-button>
                  </div>
                </div>
              </div>

              <!-- 部署 -->
              <div class="workflow-card wf-span">
                <div class="wf-hd">
                  <span class="wf-step">04</span>
                  <div>
                    <div class="wf-title">部署到模型管理</div>
                    <div class="wf-desc">选择应用场景，注册当前任务的最佳权重</div>
                  </div>
                </div>
                <div class="wf-body wf-deploy">
                  <el-form :model="deployForm" label-position="top" :disabled="deploying" class="deploy-form" @submit.prevent>
                    <DeploymentFields v-model="deployForm" :job-id="detailJob.id" />
                  </el-form>
                  <div class="wf-actions">
                    <el-button type="primary" :loading="deploying" :disabled="detailJob.status !== 'done'" @click="runDeploy">
                      注册到模型管理
                    </el-button>
                    <el-tag v-if="detailJob.outputModelId" type="success" effect="plain">
                      已登记 #{{ detailJob.outputModelId }}
                    </el-tag>
                    <el-button v-if="detailJob.outputModelId && !detailJob.projectId" link type="primary"
                      @click="router.push({path:'/ai/model', query:{versions:detailJob.outputModelId}})">版本管理</el-button>
                  </div>
                </div>
              </div>
            </div>
          </el-tab-pane>
        </el-tabs>
      </div>
    </el-drawer>

    <!-- 数据集预览 -->
    <el-dialog v-model="previewOpen" :title="`数据集预览 — ${previewData?.dataset?.name || ''}`" width="640px">
      <div v-if="previewData">
        <SampleLabels v-if="previewOpen&&previewData.dataset?.id&&previewData.dataset.format!=='import'&&user.hasPerm('ai:training:query')" :key="previewData.dataset.id" :draft="previewData.dataset.id"/>
        <el-descriptions :column="2" border size="small" class="preview-desc">
          <el-descriptions-item label="格式">{{ formatLabel(previewData.dataset?.format) }}</el-descriptions-item>
          <el-descriptions-item label="检测格式">
            {{ previewData.formatLabel || previewData.detectedFormat || '未检测' }}
          </el-descriptions-item>
          <el-descriptions-item label="data.yaml">{{ previewData.hasDataYaml ? '有' : '无' }}</el-descriptions-item>
          <el-descriptions-item label="COCO JSON">{{ previewData.cocoJsonCount ?? 0 }} 个</el-descriptions-item>
          <el-descriptions-item label="LabelMe 配对">{{ previewData.labelmePairs ?? 0 }} 组</el-descriptions-item>
          <el-descriptions-item label="文件数">{{ previewData.fileCount ?? 0 }}</el-descriptions-item>
          <el-descriptions-item v-if="previewData.annotation" label="标注进度">
            已标 {{ previewData.annotation.annotated }} / 共 {{ previewData.annotation.total }}
            （{{ previewData.annotation.totalBoxes }} 框）
          </el-descriptions-item>
          <el-descriptions-item v-if="previewData.yamlNames?.length" label="YAML 类别" :span="2">
            <el-tag v-for="n in previewData.yamlNames" :key="n" size="small" style="margin:2px">{{ n }}</el-tag>
          </el-descriptions-item>
        </el-descriptions>
        <el-table :data="previewData.files || []" size="small" border max-height="320" class="mt12">
          <el-table-column prop="name" label="文件" min-width="280" show-overflow-tooltip />
          <el-table-column label="大小" width="100">
            <template #default="{ row }">{{ fmtSize(row.size) }}</template>
          </el-table-column>
        </el-table>
      </div>
    </el-dialog>

    <div class="doc-links">
      <el-link :href="ANNOTATION_DOC_URL" target="_blank" type="primary" :underline="false">
        <el-icon class="doc-link-icon"><Document /></el-icon>
        数据标注功能说明
      </el-link>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted, onBeforeUnmount, watch, nextTick } from 'vue'
import { useRoute, useRouter, onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus, Refresh, Edit, Delete, Upload, Document, VideoCamera, QuestionFilled } from '@element-plus/icons-vue'
import { useUserStore } from '../../../store/user'
import { modelApi, trainingApi } from '../../../api/ai'
import DetectionSettings from '../DetectionSettings.vue'
import DetectionSummary from '../DetectionSummary.vue'
import TrainingParameters from '../TrainingParameters.vue'
import TrainingGuide from './TrainingGuide.vue'
import AnnotateToolsPanel from './annotateTools.vue'
import SampleLabels from './SampleLabels.vue'
import QualityPanel from './quality.vue'
import DeploymentFields from './DeploymentFields.vue'
import { deploymentForm, registrationPayload, registrationError } from './deployment.js'
import ConvertPanel from './convert.vue'

const route = useRoute()
const router = useRouter()

const ANNOTATION_DOC_URL = 'https://github.com/5758703/CV_PythonVue_TigerPro/blob/main/docs/数据标注功能说明.md'

const guide = ref(null)
const guidedDataset = ref(null)
function checkAnnotation() {
  if (!annotateRef.value?.dirty) return true
  ElMessage.warning('请先保存当前标注或还原修改后再离开')
  return false
}
function beforeLeave() {
  return checkAnnotation() && (guide.value?.canLeave() ?? true)
}
onBeforeRouteLeave(checkAnnotation)
onBeforeRouteUpdate(checkAnnotation)
function openProject(project = route.query.project, tab = 0) {
  router.push({ path: '/ai/projects', query: { project, tab } })
}
function publishRepair(){
  if(checkAnnotation())router.push({name:'aiProjects',query:{project:route.query.project,tab:0,
    repair:annotateDatasetId.value,parent:route.query.repairFrom}})
}
function searchDatasets() {
  dsPage.value = 1
  loadDatasets()
}
const activeTab = ref('dataset')
const annotateSubTab = ref('canvas')
const annotateRef = ref(null)
const qualityRef = ref(null)
const convertRef = ref(null)
const annotateDatasetId = ref(null)

const formatsLoading = ref(false)
const dsLoading = ref(false)
const datasets = ref([])
const dsPage = ref(1)
const dsSize = ref(10)
const dsTotal = ref(0)
const dsQuery = reactive({ name: '' })
const dsDialog = ref(false)
const dsSaving = ref(false)
const formatOptions = ref([])
const dsForm = reactive({
  id: null, name: '', format: 'auto', classNames: [], splitRatio: 0.8,
  description: '', sourcePath: ''
})
const previewOpen = ref(false)
const previewData = ref(null)

const extractDialog = ref(false)
const extracting = ref(false)
const extractForm = reactive({
  datasetId: null,
  datasetName: '',
  file: null,
  frameInterval: 1,
  maxFrames: 250,
  startSec: 0,
  endSec: 0,
})

const needClassNames = computed(() => !['yolo', 'auto', 'coco', 'labelme', 'import'].includes(dsForm.format))
const showSplitRatio = computed(() => !['yolo', 'import'].includes(dsForm.format))
const selectedFormatSpec = computed(() =>
  formatOptions.value.find(f => f.value === dsForm.format) || null
)
const classNamesPlaceholder = computed(() => {
  if (['yolo', 'auto'].includes(dsForm.format)) return '可选；YOLO 可从 data.yaml 自动读取'
  if (dsForm.format === 'coco') return '可选；不填则使用 COCO JSON categories 全部类别'
  if (dsForm.format === 'labelme') return '可选；不填则汇总所有 shapes[].label'
  if (dsForm.format === 'import') return '可选；导入时可从标注文件推断'
  return '输入类别名后回车，如 WaterGuage'
})

function formatLabel(fmt) {
  const f = formatOptions.value.find(x => x.value === fmt)
  if (f) return f.label.split('（')[0]
  const map = {
    auto: '自动检测', voc: 'VOC', voc_standard: 'VOC标准', yolo: 'YOLO',
    yolo_flat: 'YOLO扁平', coco: 'COCO', labelme: 'LabelMe', import: '本地导入'
  }
  return map[fmt] || fmt || '-'
}

function uploadAccept(fmt) {
  if (fmt === 'yolo' || fmt === 'yolo_flat') {
    return '.jpg,.jpeg,.png,.bmp,.txt,.yaml,.yml,.zip'
  }
  if (fmt === 'voc_standard') {
    return '.jpg,.jpeg,.png,.bmp,.xml,.zip'
  }
  if (fmt === 'coco' || fmt === 'labelme') {
    return '.jpg,.jpeg,.png,.bmp,.json,.zip'
  }
  return '.jpg,.jpeg,.png,.bmp,.xml,.txt,.json,.zip'
}

function onFormatChange() {
  if (dsForm.format === 'import') {
    dsForm.sourcePath = dsForm.sourcePath || 'F:/python_project/CV_PyhonVue_Tigerpro/backend/yolo_dataset'
  }
}

async function loadFormats() {
  formatsLoading.value = true
  try {
    const res = await trainingApi.datasetFormats()
    formatOptions.value = res.data || []
  } catch {
    formatOptions.value = [
      { value: 'auto', label: '自动检测' },
      { value: 'voc', label: 'Pascal VOC' },
      { value: 'yolo', label: 'YOLO 原生' },
      { value: 'import', label: '本地导入' },
    ]
  } finally { formatsLoading.value = false }
}

const jobDatasets = ref(null)
const readyDatasets = computed(() => guidedDataset.value ? [guidedDataset.value]
  : (jobDatasets.value ?? datasets.value).filter(d => d.status === 'ready' && !d.projectId))

async function loadJobDatasets() {
  const rows = []
  for (let pageNum = 1; ; pageNum++) {
    const { data } = await trainingApi.listDatasets({ pageNum, pageSize: 100 })
    rows.push(...data.rows)
    if (!data.rows.length || rows.length >= data.total) break
  }
  jobDatasets.value = rows
}

function dsStatusType(s) {
  return { draft: 'info', ready: 'success', error: 'danger' }[s] || 'info'
}
function dsStatusText(s) {
  return { draft: '草稿', ready: '就绪', error: '错误' }[s] || s
}

async function loadDatasets() {
  dsLoading.value = true
  try {
    const res = await trainingApi.listDatasets({ pageNum: dsPage.value, pageSize: dsSize.value, name: dsQuery.name, projectId:route.query.project })
    datasets.value = res.data.rows
    dsTotal.value = res.data.total
  } finally { dsLoading.value = false }
}

function openDsDialog(row) {
  if (row) {
    Object.assign(dsForm, {
      id: row.id, name: row.name, format: row.format || 'auto',
      classNames: [...row.classNames], splitRatio: row.splitRatio,
      description: row.description || '', sourcePath: row.sourcePath || ''
    })
  } else {
    resetDsForm()
  }
  dsDialog.value = true
}

function resetDsForm() {
  Object.assign(dsForm, {
    id: null, name: '', format: 'auto', classNames: [], splitRatio: 0.8,
    description: '', sourcePath: ''
  })
}

async function saveDs() {
  if (!dsForm.name) {
    ElMessage.warning('请填写名称')
    return
  }
  if (needClassNames.value && !dsForm.classNames.length) {
    ElMessage.warning('请填写类别')
    return
  }
  if (dsForm.format === 'import' && !dsForm.sourcePath.trim()) {
    ElMessage.warning('请填写本地数据集路径')
    return
  }
  dsSaving.value = true
  try {
    const payload = {
      name: dsForm.name, format: dsForm.format, classNames: dsForm.classNames,
      splitRatio: dsForm.splitRatio, description: dsForm.description,
      sourcePath: dsForm.sourcePath || undefined
    }
    if (dsForm.id) {
      const res = await trainingApi.updateDataset(dsForm.id, payload)
      guide.value?.acceptDataset(res.data)
      ElMessage.success('更新成功')
    } else {
      if (route.query.project) payload.projectId = route.query.project
      const res = await trainingApi.addDataset(payload)
      guide.value?.acceptDataset(res.data)
      ElMessage.success('创建成功，请上传数据或构建')
    }
    dsDialog.value = false
    loadDatasets()
  } finally { dsSaving.value = false }
}

async function onDsUpload(row, uploadFile) {
  const fd = new FormData()
  fd.append('files', uploadFile.raw)
  try {
    const res = await trainingApi.uploadDatasetFiles(row.id, fd)
    ElMessage.success(res.message || '上传成功')
  } catch (e) {
    ElMessage.error(e.message || '上传失败')
  }
}

async function buildDs(row) {
  row._building = true
  try {
    const res = await trainingApi.buildDataset(row.id)
    ElMessage.success(res.message)
    loadDatasets()
  } catch (e) {
    ElMessage.error(e.message || '构建失败')
  } finally { row._building = false }
}

async function previewDs(row) {
  try {
    const res = await trainingApi.datasetSamples(row.id)
    previewData.value = res.data
    previewOpen.value = true
  } catch (e) {
    ElMessage.error(e.message || '预览失败')
  }
}

function openExtractDialog(row) {
  extractForm.datasetId = row.id
  extractForm.datasetName = row.name
  extractForm.file = null
  extractForm.frameInterval = 1
  extractForm.maxFrames = 250
  extractForm.startSec = 0
  extractForm.endSec = 0
  extractDialog.value = true
}

function resetExtractForm() {
  extractForm.datasetId = null
  extractForm.datasetName = ''
  extractForm.file = null
}

function onExtractVideoPick(uploadFile) {
  extractForm.file = uploadFile.raw
}

async function submitExtract() {
  if (!extractForm.datasetId || !extractForm.file) {
    ElMessage.warning('请选择视频文件')
    return
  }
  extracting.value = true
  try {
    const fd = new FormData()
    fd.append('file', extractForm.file)
    fd.append('frameInterval', extractForm.frameInterval)
    fd.append('maxFrames', extractForm.maxFrames)
    fd.append('startSec', extractForm.startSec)
    if (extractForm.endSec > 0) fd.append('endSec', extractForm.endSec)
    const res = await trainingApi.extractFrames(extractForm.datasetId, fd)
    ElMessage.success(res.message || '抽帧完成')
    extractDialog.value = false
    loadDatasets()
    if (guide.value) return guide.value.acceptDataset(res.data.dataset)
    annotateDatasetId.value = extractForm.datasetId
    activeTab.value = 'annotate'
    annotateSubTab.value = 'canvas'
    annotateRef.value?.setDatasetId?.(extractForm.datasetId)
    qualityRef.value?.setDatasetId?.(extractForm.datasetId)
    convertRef.value?.setDatasetId?.(extractForm.datasetId)
  } catch (e) {
    ElMessage.error(e.message || '抽帧失败')
  } finally {
    extracting.value = false
  }
}

async function analyzeDraft(row) {
  annotateDatasetId.value=row.id
  activeTab.value='annotate'
  annotateSubTab.value='quality'
  await nextTick()
  await qualityRef.value?.analyze(row.id)
}

async function openAnnotate(row,stem) {
  if (!row.classNames?.length) {
    ElMessage.warning('请先编辑数据集并配置类别名称')
    return
  }
  annotateDatasetId.value = row.id
  activeTab.value = 'annotate'
  annotateSubTab.value = 'canvas'
  await nextTick()
  if(stem)await annotateRef.value?.repair(row.id,stem)
  else annotateRef.value?.setDatasetId?.(row.id)
  qualityRef.value?.setDatasetId?.(row.id)
  convertRef.value?.setDatasetId?.(row.id)
}

async function removeDs(row) {
  await ElMessageBox.confirm(`确定删除数据集「${row.name}」？`, '提示', { type: 'warning' })
  await trainingApi.removeDataset(row.id)
  ElMessage.success('已删除')
  loadDatasets()
}

// ── 训练任务 ──
const jobLoading = ref(false)
const jobs = ref([])
const jobPage = ref(1)
const jobSize = ref(10)
const jobTotal = ref(0)
const jobQuery = reactive({ status: '' })
const jobDialog = ref(false)
const jobSaving = ref(false)
const defaultJobForm = () => ({
  jobName: '',
  datasetId: null,
  baseModel: 'yolo11n.pt',
  epochs: 100,
  batch: 8,
  imgsz: 640,
  patience: 20,
  device: 'cpu',
  workers: 8,
  enhancedAug: false,
  mosaic: 1.0,
  mixup: 0.1,
  copy_paste: 0.1,
  scale: 0.5,
  fliplr: 0.5,
  flipud: 0.5,
  degrees: 15.0,
  translate: 0.15,
  hsv_h: 0.02,
  hsv_s: 0.7,
  hsv_v: 0.5,
  perspective: 0.001,
  shear: 5.0,
  erasing: 0.3,
  cos_lr: true,
})
const jobForm = reactive(defaultJobForm())
const series = ref(null)
const seriesOptions = ref([])
const user = useUserStore()
const hasFeature = key => !user.customer || user.customer.features.includes(key)

async function loadSeries() {
  if (!user.hasPerm('ai:model:query') || !user.hasPerm('ai:training:query')) return
  const { data } = await modelApi.versionOptions()
  seriesOptions.value = data.flatMap(({ family, name, nextNumber, bases }) =>
    [...bases, null].map(base => ({
      family, name, nextNumber, parentNumber:base?.number, baseName:base?.name, headProfile:base?.headProfile,
      key:family + '-' + (base?.number || 0),
      label:name + ' (#' + family + ') · ' + (base ? (base.candidate ? '基于候选 V' : '基于 V') + base.number + ' 微调' : '更换基座训练')
    }))
  )
}

function chooseSeries(key) {
  const option = seriesOptions.value.find(o => o.key === key)
  const previousName = series.value && series.value.name + ' V' + series.value.nextNumber
  if (!jobForm.jobName || jobForm.jobName === previousName) {
    jobForm.jobName = option ? option.name + ' V' + option.nextNumber : ''
  }
  series.value = option ? { ...option, note:'' } : null
  if (option && /^(local|kyeeai):/.test(jobForm.baseModel)) jobForm.baseModel = 'yolo11s.pt'
}

/** 标准数据增强：简要说明 + 悬停详细说明 */
const basicAugParams = [
  {
    key: 'mosaic',
    min: 0, max: 1, step: 0.05, precision: 2,
    summary: '四图拼接概率，提升小目标与上下文',
    detail: 'Mosaic：将 4 张训练图拼成一张再缩放裁剪。概率 0~1，默认 1.0（几乎每张都用）。有利于多尺度与小目标，但末期训练常会自动关闭；设为 0 可完全关闭。',
  },
  {
    key: 'mixup',
    min: 0, max: 1, step: 0.05, precision: 2,
    summary: '两图像素混合概率，增强鲁棒性',
    detail: 'MixUp：按系数线性混合两张图及其标签。概率越高混合越频繁。常用 0~0.15；过大易使边界变糊、收敛变慢。小样本时可适度提高。',
  },
  {
    key: 'copy_paste',
    min: 0, max: 1, step: 0.05, precision: 2,
    summary: '目标实例拷贝粘贴，缓解类别不均',
    detail: 'Copy-Paste：把一张图中的目标实例粘贴到另一张图。适合目标稀疏、类别不平衡的检测任务。分割任务更常见，检测也可受益；过高可能引入不合理遮挡。',
  },
  {
    key: 'scale',
    min: 0, max: 1, step: 0.05, precision: 2,
    summary: '随机缩放增益，模拟远近变化',
    detail: 'Scale：图像随机缩放幅度（相对原图）。例如 0.5 表示约在 0.5×~1.5× 范围缩放（具体以实现为准）。有助于多尺度泛化；过大可能裁掉关键目标。',
  },
  {
    key: 'fliplr',
    min: 0, max: 1, step: 0.05, precision: 2,
    summary: '左右翻转概率（水平镜像）',
    detail: 'Flip Left-Right：水平翻转概率。多数检测任务默认 0.5。若目标有明确左右方向性（如文字、单向交通标志），应降低或设为 0。',
  },
]

/** 增强模式下追加的参数 */
const enhancedAugParams = [
  {
    key: 'flipud',
    min: 0, max: 1, step: 0.05, precision: 2,
    summary: '上下翻转概率（垂直镜像）',
    detail: 'Flip Up-Down：垂直翻转。无人机俯视、医学影像等可开启；地面场景（行人、车辆直立）通常保持 0，避免不合理姿态。',
  },
  {
    key: 'degrees',
    min: 0, max: 45, step: 1, precision: 1,
    summary: '随机旋转角度范围（度）',
    detail: 'Degrees：随机旋转的最大角度（±degrees）。15° 较温和。角度过大易让直立目标“躺倒”，影响框回归；俯视目标可适当加大。',
  },
  {
    key: 'translate',
    min: 0, max: 0.5, step: 0.01, precision: 2,
    summary: '随机平移比例（相对边长）',
    detail: 'Translate：图像随机平移幅度，相对宽高的比例。0.15 表示最多平移约 15%。模拟目标不在画面中心；过大易把目标移出视野。',
  },
  {
    key: 'shear',
    min: 0, max: 20, step: 0.5, precision: 1,
    summary: '剪切变换角度，模拟视角倾斜',
    detail: 'Shear：剪切（错切）变换最大角度。可模拟拍摄时的轻微倾斜。建议 ≤10~15；过大几何畸变严重，框坐标更难学。',
  },
  {
    key: 'perspective',
    min: 0, max: 0.001, step: 0.0001, precision: 4,
    summary: '透视变换强度（通常很小）',
    detail: 'Perspective：透视变换强度。Ultralytics 中数值通常极小（如 0.0001~0.001）。用于模拟近大远小；过大易严重扭曲图像，一般保持默认即可。',
  },
  {
    key: 'hsv_h',
    min: 0, max: 0.1, step: 0.005, precision: 3,
    summary: '色调（Hue）随机扰动幅度',
    detail: 'HSV-H：色相通道抖动。提高可增强光照/滤镜下的颜色鲁棒性。色相敏感任务（按颜色区分类别）应减小；一般 0.015~0.02。',
  },
  {
    key: 'hsv_s',
    min: 0, max: 1, step: 0.05, precision: 2,
    summary: '饱和度（Saturation）扰动幅度',
    detail: 'HSV-S：饱和度抖动，模拟偏色、滤镜。0.7 为较强增强。昏暗或灰度偏多的数据可适当提高；彩色关键任务勿过大。',
  },
  {
    key: 'hsv_v',
    min: 0, max: 1, step: 0.05, precision: 2,
    summary: '明度（Value）扰动幅度',
    detail: 'HSV-V：亮度抖动，模拟曝光不足/过曝。对日夜、室内外混合数据很有用。过大可能压黑细节，建议配合真实光照分布调节。',
  },
  {
    key: 'erasing',
    min: 0, max: 0.9, step: 0.05, precision: 2,
    summary: '随机擦除概率，模拟遮挡',
    detail: 'Random Erasing：随机遮挡一块矩形区域。提升遮挡鲁棒性（树枝、路人遮挡等）。过高会丢失过多信息，建议 0.2~0.4。',
  },
  {
    key: 'cos_lr',
    type: 'switch',
    summary: '余弦退火学习率，末期更稳',
    detail: 'Cosine LR：按余弦曲线衰减学习率，末期更平滑。增强模式默认开启，有助于强增强下的稳定收敛；也可关闭改用默认调度。',
  },
]
const baseModelOptions = ref([])
const head = computed(() => series.value ? series.value.headProfile
  : baseModelOptions.value.find(o => o.value === jobForm.baseModel)?.headProfile)
const headNames = computed(() => readyDatasets.value.find(d => d.id === jobForm.datasetId)?.classNames || [])
const channels = ref([])
const headError = computed(() => {
  if (!head.value || !jobForm.datasetId) return ''
  if (!headNames.value.length) return '请先为数据集配置类别并完成构建'
  if (headNames.value.length > head.value.count) return '数据集类别超出检测头容量，请选择其他基座'
  return ''
})
watch(head, (base, previous) => {
  if (base && !previous) jobForm.device = '0'
})
watch([head, headNames], ([base, names]) => {
  channels.value = base ? names.map(name => base.count === 1 && !base.names.length ? 0 : base.names.indexOf(name)) : []
})
const baseModelGroups = computed(() => {
  const groups = [
    { key: 'yolo11', label: 'YOLO11', options: [] },
    { key: 'kyeeai', label: 'kyeeai · 检测头微调', options: [] },
    { key: 'finetune', label: '本地微调起点', options: [] },
    { key: 'yolov8', label: 'YOLOv8', options: [] },
  ]
  const map = Object.fromEntries(groups.map(g => [g.key, g]))
  for (const o of baseModelOptions.value) {
    if (series.value && !['yolo11','yolov8'].includes(o.group)) continue
    const g = map[o.group] || map.yolov8
    g.options.push(o)
  }
  return groups.filter(g => g.options.length)
})

async function loadBaseModels() {
  try {
    const res = await trainingApi.baseModels()
    baseModelOptions.value = res.data || []
  } catch {
    baseModelOptions.value = [
      { value: 'yolo11n.pt', label: 'YOLO11n', group: 'yolo11' },
      { value: 'yolo11s.pt', label: 'YOLO11s', group: 'yolo11' },
      { value: 'yolov8n.pt', label: 'YOLOv8n', group: 'yolov8' },
    ]
  }
}

async function applyBadmintonPreset() {
  try {
    const res = await trainingApi.badmintonPreset()
    const p = res.data || {}
    const ds = p.dataset || {}
    Object.assign(dsForm, {
      id: null,
      name: ds.name || '羽毛球检测-Roboflow',
      format: ds.format || 'auto',
      classNames: [...(ds.classNames || ['badminton'])],
      splitRatio: ds.splitRatio ?? 0.8,
      description: ds.hint || '',
      sourcePath: '',
    })
    const jb = p.job || {}
    Object.assign(jobForm, {
      jobName: jb.jobName || '羽毛球YOLO11n自训',
      datasetId: null,
      baseModel: jb.baseModel || 'yolo11n.pt',
      epochs: jb.epochs ?? 80,
      batch: jb.batch ?? 8,
      imgsz: jb.imgsz ?? 960,
      device: jb.device || 'cpu',
    })
    activeTab.value = 'dataset'
    dsDialog.value = true
    ElMessage.success('已套用羽毛球自训预设：上传 Roboflow YOLO zip 后构建，再新建训练任务')
    const steps = (p.workflow || []).map((s, i) => `${i + 1}. ${s}`).join('\n')
    if (steps) {
      ElMessageBox.alert(steps, '羽毛球自训流程', { confirmButtonText: '知道了' })
    }
  } catch (e) {
    ElMessage.error(e?.message || '加载预设失败')
  }
}

function jobStatusType(s) {
  return {
    pending: 'info', running: 'warning', cancelling: 'warning',
    done: 'success', failed: 'danger', cancelled: 'info',
  }[s] || 'info'
}
function jobStatusText(s) {
  return {
    pending: '待训练', running: '训练中', cancelling: '取消中',
    done: '已完成', failed: '失败', cancelled: '已取消',
  }[s] || s
}
function jobProgressStatus(row) {
  if (row.status === 'done') return 'success'
  if (row.status === 'failed') return 'exception'
  return ''
}
function fmtMetric(m, key) {
  if (!m || m[key] == null) return '-'
  return Number(m[key]).toFixed(4)
}
function fmtNum(v) {
  if (v == null || v === '') return '-'
  return Number(v).toFixed(4)
}
function fmtSize(n) {
  if (!n) return '0 B'
  if (n < 1024) return n + ' B'
  if (n < 1048576) return (n / 1024).toFixed(1) + ' KB'
  return (n / 1048576).toFixed(1) + ' MB'
}

async function loadJobs() {
  jobLoading.value = true
  try {
    const res = await trainingApi.listJobs({ pageNum: jobPage.value, pageSize: jobSize.value, status: jobQuery.status, projectId:route.query.project })
    jobs.value = res.data.rows
    jobTotal.value = res.data.total
  } finally { jobLoading.value = false }
}

function resetJobForm() {
  series.value = null
  Object.assign(jobForm, defaultJobForm())
}

function configureGuidedJob(dataset) {
  openJobDialog()
  guidedDataset.value = dataset
  jobForm.datasetId = dataset.id
  jobForm.jobName = dataset.name + ' 训练'
  jobForm.device = '0'
}

function openJobDialog(preloaded = false) {
  if (!preloaded) loadSeries()
  guidedDataset.value = null
  resetJobForm()
  if (route.query.preset === 'badminton') {
    jobForm.imgsz = 960
    jobForm.epochs = 80
    jobForm.jobName = '羽毛球YOLO11n自训'
    jobForm.baseModel = 'yolo11n.pt'
  }
  jobDialog.value = true
  if (!preloaded) loadJobDatasets()
  loadBaseModels()
}

async function saveJob() {
  if (!jobForm.jobName || !jobForm.datasetId) {
    ElMessage.warning('请填写任务名称并选择数据集')
    return
  }
  jobSaving.value = true
  try {
    const payload = { ...jobForm }
    if (head.value) payload.channelMap = [...channels.value]
    if (series.value) {
      const { family, nextNumber, parentNumber, note } = series.value
      Object.assign(payload, { revisionFamily:family, nextNumber, parentNumber, revisionNote:note })
    }
    const res = await trainingApi.addJob(payload)
    guide.value?.acceptJob(res.data)
    ElMessage.success('任务已创建，点击「启动」开始训练')
    jobDialog.value = false
    loadJobs()
  } finally { jobSaving.value = false }
}

async function startJob(row) {
  await trainingApi.startJob(row.id)
  ElMessage.success('训练已启动')
  loadJobs()
  openJobDetail(row)
}

const resumingId = ref(null)

async function resumeJob(row) {
  if (resumingId.value !== null) return
  resumingId.value = row.id
  try {
    const { data } = await trainingApi.jobProgress(row.id)
    const cpu = data.hyperparams?.device === 'cpu' || data.framework === 'kyeeai-head'
    let workers = 0
    const text = '从最后完整断点继续，保留模型、优化器和训练历史。'
    if (cpu) {
      await ElMessageBox.confirm(text, '断点续训')
    } else {
      const input = await ElMessageBox.prompt(text + '请输入数据加载进程数（0–16）。', '断点续训', {
        inputValue: String(data.hyperparams?.workers || 8),
        inputPattern: /^(?:[0-9]|1[0-6])$/,
        inputErrorMessage: '请输入 0 到 16 之间的整数',
        confirmButtonText: '继续训练',
      })
      workers = Number(input.value)
    }
    const res = await trainingApi.resumeJob(row.id, workers)
    ElMessage.success(res.message)
    await loadJobs()
    guide.value?.acceptJob(res.data)
    await openJobDetail(res.data)
  } catch (err) {
    if (err !== 'cancel' && err !== 'close') ElMessage.error(err.message || '续训请求失败')
  } finally {
    resumingId.value = null
  }
}

const cancellingId = ref(null)

async function cancelJob(row) {
  if (cancellingId.value === row.id) return
  try {
    await ElMessageBox.confirm(
      row.status === 'cancelling'
        ? '仍在等待训练线程响应，是否再次发送取消请求？'
        : '确定取消该训练任务？将在当前 batch 结束后停止（首轮可能需等待片刻）。',
      '取消训练',
      { type: 'warning', confirmButtonText: '确定取消', cancelButtonText: '返回' },
    )
  } catch {
    return
  }
  cancellingId.value = row.id
  try {
    const res = await trainingApi.cancelJob(row.id)
    ElMessage.success(res.message || '已请求取消')
    row.status = res.data?.status || 'cancelling'
    // 轮询直到真正 cancelled；超时则强制标记（应对后端重启后线程已死）
    let done = false
    for (let i = 0; i < 45; i++) {
      await loadJobs()
      const cur = jobs.value.find(j => j.id === row.id)
      if (!cur || ['cancelled', 'failed', 'done'].includes(cur.status)) {
        if (cur?.status === 'cancelled') ElMessage.success('训练已取消')
        done = true
        break
      }
      await new Promise(r => setTimeout(r, 2000))
    }
    if (!done) {
      try {
        await ElMessageBox.confirm(
          '训练线程长时间未响应（可能后端已重启）。是否强制标记为「已取消」？',
          '强制取消',
          { type: 'warning', confirmButtonText: '强制取消', cancelButtonText: '继续等待' },
        )
        const fr = await trainingApi.cancelJob(row.id, { force: true })
        ElMessage.success(fr.message || '已强制取消')
      } catch { /* 用户选择继续等待 */ }
    }
  } catch (e) {
    ElMessage.error(e?.response?.data?.message || e.message || '取消失败')
  } finally {
    cancellingId.value = null
    loadJobs()
  }
}

async function removeJob(row) {
  await ElMessageBox.confirm(`确定删除任务「${row.jobName}」？`, '提示', { type: 'warning' })
  await trainingApi.removeJob(row.id)
  ElMessage.success('已删除')
  loadJobs()
}

// ── 训练监控 ──
const detailOpen = ref(false)
const detailJob = ref(null)
const monitorTab = ref('charts')
const chartUrls = ref([])
const metricsRows = ref([])
let monitorSession = 0
let pollTimer = null
const chartBlobUrls = []
const trainLogText = ref('')
const valLogText = ref('')
let trainLogOffset = 0
let valLogOffset = 0
const valProgress = ref({ status: 'idle', progress: 0 })

const CHART_LABELS = {
  'results.png': '训练曲线',
  'confusion_matrix.png': '混淆矩阵',
  'F1_curve.png': 'F1 曲线',
  'PR_curve.png': 'PR 曲线',
  'BoxF1_curve.png': '检测框 F1 曲线',
  'BoxPR_curve.png': '检测框 PR 曲线'
}

const detailDevice = computed(() => {
  const job = detailJob.value
  // 列表没有超参数，等待进度接口返回后再显示设备。
  const device = String(job?.hyperparams?.device ?? job?.device ?? '').trim()
  if (!device) return '—'
  if (device.toLowerCase() === 'cpu') return 'CPU'
  const gpu = device.match(/^(?:cuda:)?(\d+)$/i)
  return gpu ? `GPU (cuda:${gpu[1]})` : device
})

const detailMap50 = computed(() =>
  fmtMetric(detailJob.value?.latestMetrics, 'metrics/mAP50(B)')
)
const detailMap5095 = computed(() =>
  fmtMetric(detailJob.value?.latestMetrics, 'metrics/mAP50-95(B)')
)

async function refreshDetail(initial) {
  const session = monitorSession
  const id = detailJob.value.id
  const data = initial || (await trainingApi.jobProgress(id)).data
  if (session !== monitorSession) return
  if (!data?.id) throw new Error('训练监控数据格式异常')
  detailJob.value = data
  metricsRows.value = (data.metricsHistory || []).map((r, i) => ({
    ...r, epoch: r.epoch ?? i + 1
  }))
  chartBlobUrls.forEach(u => URL.revokeObjectURL(u))
  chartBlobUrls.length = 0
  const charts = []
  for (const name of Object.keys(data.charts || {})) {
    try {
      const blob = await trainingApi.getArtifact(id, name)
      if (session !== monitorSession) return
      const url = URL.createObjectURL(blob)
      chartBlobUrls.push(url)
      charts.push({ name, label: CHART_LABELS[name] || name, url })
    } catch { /* 图表尚未生成 */ }
  }
  if (session !== monitorSession) return
  chartUrls.value = charts
  if (!charts.length && data.status === 'done' && monitorTab.value === 'charts') {
    monitorTab.value = metricsRows.value.length ? 'metrics' : 'logs'
  }
}

async function refreshLogs() {
  if (!detailJob.value) return
  const session = monitorSession
  const id = detailJob.value.id
  try {
    const r1 = await trainingApi.jobLogs(id, { type: 'train', offset: trainLogOffset, limit: 8000 })
    if (session !== monitorSession) return
    if (r1.data?.text) {
      trainLogText.value += r1.data.text
      trainLogOffset = r1.data.nextOffset ?? trainLogOffset
    }
  } catch {}
  try {
    const r2 = await trainingApi.jobLogs(id, { type: 'val', offset: valLogOffset, limit: 8000 })
    if (session !== monitorSession) return
    if (r2.data?.text) {
      valLogText.value += r2.data.text
      valLogOffset = r2.data.nextOffset ?? valLogOffset
    }
  } catch {}
}

async function openJobDetail(row, initial) {
  stopPoll()
  const session = ++monitorSession
  deployForm.value = deploymentForm(row)
  detailJob.value = { ...row }
  detailOpen.value = true
  monitorTab.value = 'charts'
  chartUrls.value = []
  metricsRows.value = []
  valResult.value = null
  testResult.value = null
  testFile.value = null
  exportInfo.value = null
  trainLogText.value = ''
  valLogText.value = ''
  trainLogOffset = 0
  valLogOffset = 0
  valProgress.value = { status: 'idle', progress: 0 }
  try {
    await Promise.all([refreshDetail(initial), refreshLogs()])
  } catch {
    if (session === monitorSession) {
      monitorTab.value = 'logs'
      ElMessage.warning('训练指标加载失败，可先查看训练日志')
    }
  }
  if (session === monitorSession) startPoll()
}

function startPoll() {
  stopPoll()
  if (!detailJob.value || !['running', 'pending'].includes(detailJob.value.status)) return
  pollTimer = setInterval(async () => {
    await refreshDetail()
    await refreshLogs()
    loadJobs()
    if (detailJob.value && !['running', 'pending'].includes(detailJob.value.status)) {
      stopPoll()
      loadJobs()
    }
  }, 3000)
}

function stopPoll() {
  if (pollTimer) { clearInterval(pollTimer); pollTimer = null }
}

watch(detailOpen, (v) => {
  if (!v) {
    monitorSession++
    if (route.query.jobId) router.replace({ path:route.path, query:{ ...route.query, jobId:undefined } })
    stopPoll()
    chartBlobUrls.forEach(u => URL.revokeObjectURL(u))
    chartBlobUrls.length = 0
    trainLogText.value = ''
    valLogText.value = ''
    trainLogOffset = 0
    valLogOffset = 0
  }
})
onBeforeUnmount(() => {
  monitorSession++
  stopPoll()
  chartBlobUrls.forEach(u => URL.revokeObjectURL(u))
})

// 验证 / 测试 / 导出 / 部署
const validating = ref(false)
const valResult = ref(null)
const testing = ref(false)
const testSettings = ref(null)
const headJob = computed(() => detailJob.value?.framework === 'kyeeai-head')
const testFile = ref(null)
const testResult = ref(null)
const exporting = ref(false)
const exportFmt = ref('onnx')
const exportInfo = ref(null)
const deploying = ref(false)
const deployForm = ref({})

async function runValidate() {
  validating.value = true
  try {
    await trainingApi.validateJob(detailJob.value.id)
    ElMessage.success('验证已启动')
    const jid = detailJob.value.id
    for (let i = 0; i < 200; i++) {
      await refreshLogs()
      const p = await trainingApi.validateProgress(jid)
      valProgress.value = p.data
      if (p.data.status === 'done') {
        valResult.value = p.data.result
        ElMessage.success('验证完成')
        break
      }
      if (p.data.status === 'error') {
        ElMessage.error(p.data.error || '验证失败')
        break
      }
      await new Promise(r => setTimeout(r, 1500))
    }
  } finally { validating.value = false }
}

function onTestPick(f) { testFile.value = f.raw; testResult.value = null }

async function runTest() {
  if (!testFile.value) return
  const id = detailJob.value.id
  const file = testFile.value
  const fd = new FormData()
  if (headJob.value) fd.append('conf', '0.25')
  else if (!testSettings.value?.append(fd)) return
  testing.value = true
  testResult.value = null
  try {
    fd.append('image', file)
    const res = await trainingApi.testJob(id, fd)
    if (id === detailJob.value?.id && testFile.value === file) testResult.value = res.data
  } finally { testing.value = false }
}

async function runExport() {
  exporting.value = true
  try {
    const res = await trainingApi.exportJob(detailJob.value.id, { format: headJob.value ? 'onnx' : exportFmt.value })
    exportInfo.value = res.data
    ElMessage.success('导出成功')
  } finally { exporting.value = false }
}

async function downloadExport() {
  if (!exportInfo.value?.fileName) return
  const blob = await trainingApi.downloadExportFile(detailJob.value.id, exportInfo.value.fileName)
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = exportInfo.value.fileName
  a.click()
  URL.revokeObjectURL(url)
}

async function runDeploy() {
  const payload = registrationPayload(deployForm.value)
  const error = registrationError(payload)
  if (error) return ElMessage.warning(error)
  const id = detailJob.value.id
  deploying.value = true
  try {
    const res = await trainingApi.deployJob(id, payload)
    ElMessage.success('模型已注册到「' + payload.category + '」')
    if (detailJob.value?.id === id) detailJob.value.outputModelId = res.data.modelId
    loadJobs()
  } finally { deploying.value = false }
}

watch(detailOpen, (v) => {
  if (!v) guide.value?.refreshJob()
})

watch(() => route.query.tab, tab => {
  if ((['guide','job'].includes(tab) && !hasFeature('train')) || (tab==='annotate' && !hasFeature('annotate'))) activeTab.value='dataset'
  else if (['guide', 'dataset', 'annotate', 'job', 'formats'].includes(tab)) activeTab.value = tab
  else if (!tab) activeTab.value = 'dataset'
}, { immediate: true })

// Keep the address aligned with manual tab switches, so pinned links
// still navigate when the user returns to a previously selected tab.
watch(activeTab, tab => {
  if ((route.query.tab || 'dataset') !== tab) {
    router.replace({ path:route.path, query:{ ...route.query, tab, jobId:undefined, datasetId:undefined } })
  }
})

// A direct link may refer to a different page, or change while this view is mounted.
watch(() => route.query.tab === 'job' ? route.query.jobId : undefined, async (id, oldId, onCleanup) => {
  if (!id) {
    if (oldId) detailOpen.value = false
    return
  }
  if (typeof id !== 'string' || !/^[1-9]\d*$/.test(id)) return
  let stale = false
  onCleanup(() => { stale = true })
  const session = monitorSession
  try {
    const { data } = await trainingApi.jobProgress(id)
    if (stale || session !== monitorSession) return
    if (String(data?.id) !== id) throw new Error('训练监控数据格式异常')
    await openJobDetail(data, data)
  } catch {
    if (!stale && session === monitorSession) {
      detailOpen.value = false
      ElMessage.warning('无法打开训练监控，请检查任务编号和访问权限')
    }
  }
}, { immediate: true })

onMounted(async () => {
  loadFormats()
  if(hasFeature('train'))loadBaseModels()
  const datasetLoad = loadDatasets()
  if(hasFeature('train'))loadJobs()
  const { tab, datasetId, series: family, parent } = route.query
  if (tab === 'job' && /^[1-9][0-9]*$/.test(family)) {
    await loadSeries()
    const key = family + '-' + (parent ?? 0)
    if (!seriesOptions.value.some(o => o.key === key)) {
      ElMessage.warning('基座版本不可用，请返回模型管理重新选择')
      return
    }
    await loadJobDatasets()
    openJobDialog(true)
    chooseSeries(key)
    if (datasetId && readyDatasets.value.some(d => String(d.id) === datasetId)) {
      jobForm.datasetId = Number(datasetId)
    }
    jobForm.device = '0'
    router.replace({ path:route.path, query:{ tab:'job' } })
  }
  if (tab === 'annotate' && datasetId) {
    await datasetLoad
    if (!/^[1-9][0-9]*$/.test(datasetId)) return
    try {
      const row = datasets.value.find(item => String(item.id) === datasetId)
        || (await trainingApi.getDataset(datasetId)).data
      if (row && row.format !== 'import') openAnnotate(row,route.query.stem)
      else ElMessage.warning('该数据集不支持在线标注')
    } catch {
      ElMessage.warning('数据集不存在或没有访问权限')
    }
  }
  if (route.query.preset === 'badminton') {
    await applyBadmintonPreset()
    // 清理 query，避免重复弹窗
    router.replace({ path: route.path, query: { ...route.query, preset: undefined } })
  }
})
</script>

<style scoped>
.training-root { padding: 0; }
.toolbar { display: flex; gap: 10px; margin-bottom: 14px; flex-wrap: wrap; align-items: center; }
.opt-hint { float: right; color: #909399; font-size: 12px; margin-left: 12px; }
.pager { margin-top: 14px; justify-content: flex-end; }
.epoch-hint { font-size: 12px; color: #909399; margin-left: 8px; }
.mt16 { margin-top: 16px; }
.ml8 { margin-left: 8px; }

/* 数据集类别列：单行缩略，悬停看全量 */
.class-cell {
  display: flex;
  flex-wrap: nowrap;
  align-items: center;
  gap: 4px;
  overflow: hidden;
  max-width: 100%;
  line-height: 1;
}
.class-tag {
  flex: none;
  max-width: 4.5em;
  overflow: hidden;
}
.class-tag :deep(.el-tag__content) {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 100%;
}
.class-more {
  flex: none;
}
.class-empty { color: #c0c4cc; }
.class-tip {
  max-width: 420px;
  line-height: 1.55;
  word-break: break-word;
}

/* ── 训练监控抽屉 ── */
.monitor-shell {
  padding: 0 4px 24px;
  background: linear-gradient(180deg, #f5f8fc 0%, #f0f2f5 120px, #f0f2f5 100%);
  min-height: 100%;
}
.monitor-hero {
  background: #fff;
  border-radius: 12px;
  padding: 20px 22px;
  margin-bottom: 16px;
  box-shadow: 0 1px 4px rgba(15, 23, 42, 0.06);
  border: 1px solid #e8edf3;
}
.hero-top {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 16px;
  margin-bottom: 18px;
}
.hero-title {
  margin: 0 0 8px;
  font-size: 20px;
  font-weight: 600;
  color: #1d2b3a;
  letter-spacing: 0.02em;
}
.hero-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  color: #64748b;
}
.hero-meta b { color: #475569; font-weight: 600; }
.meta-dot { color: #cbd5e1; }
.stat-grid {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 12px;
  margin-bottom: 16px;
}
.stat-card {
  background: #f8fafc;
  border: 1px solid #e8edf3;
  border-radius: 10px;
  padding: 14px 16px;
  transition: box-shadow 0.2s;
}
.stat-card:hover { box-shadow: 0 2px 8px rgba(15, 23, 42, 0.05); }
.stat-primary {
  background: linear-gradient(135deg, #ecf5ff 0%, #f0f7ff 100%);
  border-color: #c6e2ff;
}
.stat-label {
  font-size: 12px;
  color: #909399;
  margin-bottom: 6px;
}
.stat-value {
  font-size: 22px;
  font-weight: 700;
  color: #303133;
  line-height: 1.2;
}
.stat-accent { color: #409eff; }
.stat-unit {
  font-size: 14px;
  font-weight: 500;
  color: #909399;
}
.progress-block { margin-top: 4px; }
.hero-alert { margin-top: 14px; }

.monitor-tabs {
  background: #fff;
  border-radius: 12px;
  padding: 4px 16px 16px;
  box-shadow: 0 1px 4px rgba(15, 23, 42, 0.06);
  border: 1px solid #e8edf3;
}
.monitor-tabs :deep(.el-tabs__header) {
  margin-bottom: 16px;
}
.monitor-tabs :deep(.el-tabs__item) {
  font-size: 14px;
  font-weight: 500;
  padding: 0 20px;
  height: 44px;
}

.chart-grid {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 14px;
}
.chart-item {
  border: 1px solid #ebeef5;
  border-radius: 10px;
  padding: 12px;
  background: #fafbfc;
  transition: border-color 0.2s;
}
.chart-item:hover { border-color: #c6e2ff; }
.chart-title {
  font-size: 13px;
  font-weight: 600;
  color: #606266;
  margin-bottom: 8px;
}
.chart-img {
  width: 100%;
  border-radius: 6px;
  display: block;
}

.log-panels {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 14px;
}
.log-panel {
  border: 1px solid #e8edf3;
  border-radius: 10px;
  overflow: hidden;
  background: #fff;
}
.panel-hd {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 14px;
  background: #f8fafc;
  border-bottom: 1px solid #e8edf3;
}
.panel-title {
  font-size: 13px;
  font-weight: 600;
  color: #475569;
}
.log-box {
  border: none;
  border-radius: 0;
  padding: 10px 12px;
  background: #0f172a;
}
.log-pre {
  margin: 0;
  color: #cbd5e1;
  font-size: 12px;
  line-height: 1.55;
  white-space: pre-wrap;
  word-break: break-word;
  font-family: Consolas, 'Courier New', monospace;
}

.workflow-grid {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 14px;
}
.workflow-card {
  border: 1px solid #e8edf3;
  border-radius: 12px;
  background: #fafbfc;
  overflow: hidden;
  display: flex;
  flex-direction: column;
}
.workflow-card.wf-span {
  grid-column: 1 / -1;
}
.wf-hd {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  padding: 14px 16px;
  background: #fff;
  border-bottom: 1px solid #eef2f6;
}
.wf-step {
  flex-shrink: 0;
  width: 32px;
  height: 32px;
  border-radius: 8px;
  background: linear-gradient(135deg, #409eff, #337ecc);
  color: #fff;
  font-size: 13px;
  font-weight: 700;
  display: flex;
  align-items: center;
  justify-content: center;
}
.wf-title {
  font-size: 15px;
  font-weight: 600;
  color: #303133;
  margin-bottom: 2px;
}
.wf-desc {
  font-size: 12px;
  color: #909399;
}
.wf-body {
  padding: 14px 16px 16px;
  flex: 1;
}
.wf-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
}
.wf-progress { margin-top: 12px; }
.wf-result { margin-top: 12px; }
.wf-placeholder {
  margin-top: 12px;
  padding: 24px;
  text-align: center;
  font-size: 13px;
  color: #c0c4cc;
  border: 1px dashed #dcdfe6;
  border-radius: 8px;
  background: #fff;
}
.wf-deploy .deploy-form { margin-bottom: 4px; }
.test-preview {
  margin-top: 12px;
  padding: 10px;
  background: #fff;
  border-radius: 8px;
  border: 1px solid #ebeef5;
}
.test-preview .el-image {
  width: 100%;
  height: 220px;
  object-fit: contain;
  border-radius: 6px;
  background: #f5f7fa;
}
.test-preview p {
  font-size: 13px;
  color: #606266;
  margin: 8px 0 0;
  text-align: center;
}
.export-info {
  margin-top: 12px;
  padding: 10px 12px;
  font-size: 13px;
  display: flex;
  align-items: center;
  gap: 8px;
  background: #f0f9eb;
  border: 1px solid #e1f3d8;
  border-radius: 8px;
  color: #529b2e;
}

@media (max-width: 1200px) {
  .stat-grid { grid-template-columns: repeat(2, 1fr); }
  .log-panels { grid-template-columns: 1fr; }
  .workflow-grid { grid-template-columns: 1fr; }
  .chart-grid { grid-template-columns: 1fr; }
}

:deep(.monitor-drawer .el-drawer__body) {
  padding: 12px 20px 20px;
  background: #f0f2f5;
}
:deep(.monitor-drawer .el-drawer__header) {
  margin-bottom: 0;
  padding-bottom: 12px;
  border-bottom: 1px solid #e8edf3;
}

.mt12 { margin-top: 12px; }
.doc-links { margin-top: 16px; font-size: 13px; text-align: center; }
.doc-link-icon { vertical-align: -2px; margin-right: 4px; }
.annotate-sub-tabs :deep(.el-tabs__header) { margin-bottom: 12px; }
.workflow-alert { margin-bottom: 12px; }
.field-hint-inline { font-size: 12px; color: #909399; margin-left: 8px; }
.job-form { max-height: 68vh; overflow-y: auto; padding-right: 4px; }
.aug-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0 12px;
}
.aug-grid :deep(.el-form-item) { margin-bottom: 14px; }
.aug-label {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.aug-help {
  color: #909399;
  cursor: help;
  font-size: 14px;
  vertical-align: middle;
}
.aug-help:hover { color: #409eff; }
.aug-field { display: flex; flex-direction: column; gap: 4px; width: 100%; }
.aug-field-row { display: flex; align-items: center; gap: 8px; }
.aug-desc {
  font-size: 12px;
  line-height: 1.4;
  color: #909399;
}
.aug-tip-box {
  max-width: 320px;
  line-height: 1.5;
  font-size: 13px;
}
.aug-tip { margin: 4px 0 12px; }
.preview-desc { margin-bottom: 8px; }
.format-guide { margin-bottom: 12px; }
.guide-block { font-size: 13px; color: #606266; }
.guide-summary { margin: 0 0 10px; line-height: 1.6; }
.guide-section { margin-bottom: 10px; }
.guide-label { font-weight: 600; color: #303133; margin-bottom: 4px; }
.guide-tree {
  margin: 0; padding: 10px 12px; background: #f5f7fa; border-radius: 6px;
  font-size: 12px; line-height: 1.5; white-space: pre-wrap; font-family: Consolas, monospace;
}
.guide-desc { margin: 10px 0; }
.guide-notes { margin: 8px 0 0; padding-left: 18px; line-height: 1.8; color: #606266; }
.format-list { display: flex; flex-direction: column; gap: 14px; }
.format-card { margin-bottom: 0; }
.format-card-hd { display: flex; align-items: center; gap: 10px; }
.format-card-title { font-weight: 600; font-size: 15px; }
.row-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  white-space: nowrap;
}
.row-actions :deep(.el-upload) {
  display: inline-flex;
  flex-shrink: 0;
}
.row-actions :deep(.el-button + .el-button) {
  margin-left: 0;
}
:deep(.col-actions .cell) {
  white-space: nowrap;
}
</style>
