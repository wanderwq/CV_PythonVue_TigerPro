<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import {
  ArrowRight, AudioLines, Boxes, BrainCircuit, ChevronRight, Cpu, Dumbbell, Mic,
  ScanFace, ScanLine, ShieldCheck, Sparkles, Stethoscope, Users, Video, PenTool, ChartNoAxesCombined,
} from 'lucide-vue-next'
import { fetchHealth, fetchOpenApiHealth, fetchPortalSummary } from './api/portal'
import { consoleEntryHref, goConsole, openApiDocsHref, isConsoleLoggedIn } from './config'
import { vPointCloud } from '../../shared/pointCloud'
import { platformName } from '../../shared/platformBrand'

const consoleLoggedIn = ref(isConsoleLoggedIn())
const backendOnline = ref(null)
const summary = ref(null)
const failed = ref(false)
const openApiMeta = ref(null)
const keyword = ref('')
const actions = [
  { title:'算法工坊', icon:ScanLine, path:'/ai/workshop' },
  { title:'数据标注', icon:PenTool, path:'/ai/training', query:{tab:'annotate'} },
  { title:'训练向导', icon:ChartNoAxesCombined, path:'/ai/training', query:{tab:'guide'} },
]
const stats = [
  ['已启用模型','modelTotal'], ['已有权重','readyCount'], ['训练数据集','datasetTotal'],
  ['训练任务','jobTotal'], ['任务种类','taskKinds'], ['模型分类','categoryKinds'],
]
const stepPaths = ['dataset','dataset','annotate','dataset','job','job']
const steps = [
  ['新建数据集', '配置检测类别'],
  ['视频抽帧', '提取高质量样本'],
  ['数据标注', '在线框选与保存'],
  ['构建数据', '自动划分训练集'],
  ['训练任务', '查看曲线和 mAP'],
  ['部署检测', '注册并在线测试'],
]

const recentUpdates = [
  {
    date: '2026-10',
    title: 'CPU 语音识别 6 类 8 模型',
    detail: 'Paraformer、Zipformer、faster-whisper、Parakeet、Moonshine 三规格与 Qwen3-ASR 同页可选，就绪提示、语言范围与字幕导出。',
    path: '/ai/asr',
    tone: 'red',
  },
  {
    date: '2026-10',
    title: '跨镜外观 C++ 运行时',
    detail: '行人 Strong/Youtu 与车辆 ONNX 特征均可走 C++17 + ONNX Runtime，短时 ByteTrack，长时独立 ReID。',
    path: '/ai/mtmc',
    tone: 'blue',
  },
  {
    date: '2026-10',
    title: 'NeuTTS Air 音色克隆',
    detail: '英文即时音色克隆接入文本转语音页，参考音频 + 参考文本生成目标语音。',
    path: '/ai/tts',
    tone: 'pink',
  },
  {
    date: '2026-10',
    title: 'Confucius R2T2 / T3PO',
    detail: '独立语音转写与翻译服务完成 CPU 推理适配，可在模型管理与 ASR/翻译场景选用。',
    path: '/ai/model',
    tone: 'orange',
  },
]

const scenarios = [
  { title: 'CPU 语音识别', description: '6 类 8 模型同页可选：中文、多语种、欧洲语言、英文流式与方言入口，支持字幕导出。', tag: '语音识别', tagTone: 'red', icon: Mic, path: '/ai/asr' },
  { title: '跨镜重识别', description: 'ByteTrack 短时跟踪 + C++ 外观特征，三档门控、证据落库与监控墙叠加。', tag: '跨镜追踪', tagTone: 'blue', icon: Cpu, path: '/ai/mtmc' },
  { title: '音色克隆 TTS', description: 'NeuTTS Air 英文即时克隆：参考音频与参考文本生成目标语音。', tag: '语音合成', tagTone: 'pink', icon: AudioLines, path: '/ai/tts' },
  { title: '腹部 CT 诊断', description: '达摩院 RADAR：腹部增强 CT 多 finding 辅助筛查，支持报告与案例库。', tag: '医学影像', tagTone: 'cyan', icon: Stethoscope, path: '/ai/radar' },
  { title: '深蹲计数', description: 'YOLO / RTMPose 姿态驱动计数，视频回放与实时摄像头会话均可。', tag: '运动健身', tagTone: 'orange', icon: Dumbbell, path: '/ai/scenarios/squat-counting' },
  { title: '生产模型场景', description: '浏览生产场景目录，查看模型状态、接口和专用工作台。', tag: '场景目录', tagTone: 'blue', icon: Boxes, path: '/ai/scenarios' },
  { title: '开放词汇检测', description: 'OmDet-Turbo：输入类别列表做零样本检测，与固定类 YOLO 并存。', tag: '开放词汇', tagTone: 'blue', icon: Sparkles, path: '/ai/image' },
  { title: '多模态定位', description: 'VLM-FO1：自然语言 / REC 细粒度定位，YOLO 候选 + FO1 筛选。', tag: '多模态', tagTone: 'pink', icon: BrainCircuit, path: '/ai/image' },
  { title: '跌倒检测', description: '姿态四指标判定，支持图片、视频与实时摄像头。', tag: '安全监测', tagTone: 'red', icon: ShieldCheck, path: '/ai/fall' },
  { title: '人员离岗检测', description: '多工位在岗判定，支持移动镜头运动补偿。', tag: '行为分析', tagTone: 'orange', icon: Users, path: '/ai/track', query: { scenario: 'absence' } },
  { title: '车辆追踪', description: '车牌 OCR、测速抓拍、运动轨迹与过车记录。', tag: '智慧交通', tagTone: 'blue', icon: ScanLine, path: '/ai/track', query: { scenario: 'vehicle' } },
  { title: '人脸识别', description: 'InsightFace / YuNet+SFace 底库与 1:N 实时识别。', tag: '身份识别', tagTone: 'cyan', icon: ScanFace, path: '/ai/face' },
]

const matches = computed(() => scenarios.filter(item =>
  (item.title + item.description + item.tag).toLowerCase().includes(keyword.value.trim().toLowerCase())
))
const charts = computed(() => [
  ['已启用模型的主要任务', summary.value?.taskDistribution || []],
  ['已启用模型的主要分类', summary.value?.categoryRanking || []],
])
function refreshAuth() {
  consoleLoggedIn.value = isConsoleLoggedIn()
}
async function loadStats() {
  failed.value = false
  try { summary.value = await fetchPortalSummary() }
  catch { failed.value = true }
}
async function checkHealth() {
  try { backendOnline.value = await fetchHealth() }
  catch { backendOnline.value = false }
}
let timer
onMounted(() => {
  window.addEventListener('focus', refreshAuth)
  document.addEventListener('visibilitychange', refreshAuth)
  loadStats()
  checkHealth()
  fetchOpenApiHealth().then(value => { openApiMeta.value = value }).catch(() => {})
  timer = setInterval(checkHealth, 30000)
})
onUnmounted(() => {
  window.removeEventListener('focus', refreshAuth)
  document.removeEventListener('visibilitychange', refreshAuth)
  clearInterval(timer)
})
</script>

<template>
  <header>
    <div class="wrap top">
      <a class="brand" href="#start">{{ platformName }}</a>
      <nav aria-label="门户导航">
        <a href="#training">模型训练</a>
        <a href="#scenarios">应用场景</a>
        <a href="#assets">模型资产</a>
        <a href="#updates">最近更新</a>
        <a :href="openApiDocsHref()" target="_blank" rel="noopener">OpenAPI</a>
      </nav>
      <a class="console" :href="consoleEntryHref()" @click.prevent="goConsole()">
        {{ consoleLoggedIn ? '进入控制台' : '登录控制台' }}<ArrowRight :size="17" />
      </a>
    </div>
  </header>
  <main>
    <section id="start">
      <canvas v-point-cloud aria-hidden="true"></canvas>
      <div class="wrap intro">
        <h1>{{ platformName }}</h1>
        <p>测试视觉、文本和语音模型。<br />标注自己的数据，训练并评估新版本。</p>
        <div class="actions">
          <a v-for="item in actions" :key="item.title" :href="consoleEntryHref(item.path,item.query)"
            @click.prevent="goConsole(item.path,item.query)">
            <component :is="item.icon" :size="18" />{{ item.title }}
          </a>
        </div>
      </div>
    </section>
    <div class="strip">
      <dl class="wrap">
        <div v-for="[label,key] in stats" :key="key"><dt>{{ label }}</dt><dd>{{ summary?.[key] ?? '—' }}</dd></div>
      </dl>
      <p v-if="failed" class="wrap" role="status">暂时无法读取统计数据。<button @click="loadStats">重试</button></p>
    </div>
    <div class="wrap content">
      <section id="training">
        <div class="heading">
          <h2>模型训练</h2>
          <a :href="consoleEntryHref('/ai/training')" @click.prevent="goConsole('/ai/training')">管理数据集 <ArrowRight :size="17" /></a>
        </div>
        <ol>
          <li v-for="([title, detail],i) in steps" :key="title">
            <a :href="consoleEntryHref('/ai/training',{tab:stepPaths[i]})" @click.prevent="goConsole('/ai/training',{tab:stepPaths[i]})">
              <span>0{{ i+1 }}</span>
              <h3>{{ title }}</h3><p>{{ detail }}</p>
              <ChevronRight v-if="i<steps.length-1" class="next" :size="17" />
            </a>
          </li>
        </ol>
      </section>
      <section id="scenarios">
        <div class="heading">
          <h2>应用场景</h2>
          <input v-model="keyword" type="search" placeholder="搜索应用场景" aria-label="搜索应用场景" />
          <a :href="consoleEntryHref('/ai/scenarios')" @click.prevent="goConsole('/ai/scenarios')">全部场景 <ArrowRight :size="17" /></a>
        </div>
        <div class="catalog">
          <a v-for="item in matches" :key="item.title" :href="consoleEntryHref(item.path,item.query)" @click.prevent="goConsole(item.path,item.query)">
            <component :is="item.icon" :size="23" />
            <div><h3>{{ item.title }}</h3><p>{{ item.description }}</p></div>
          </a>
        </div>
        <p v-if="!matches.length">没有匹配的应用场景</p>
      </section>
      <section id="assets">
        <div class="heading">
          <h2>模型资产</h2>
          <a :href="consoleEntryHref('/ai/model')" @click.prevent="goConsole('/ai/model')">管理模型 <ArrowRight :size="17" /></a>
        </div>
        <div class="charts">
          <article v-for="[title,items] in charts" :key="title">
            <h3>{{ title }}</h3>
            <p v-if="!items.length">{{ failed ? '统计数据不可用' : summary ? '暂无数据' : '正在加载…' }}</p>
            <div v-else class="ranking" tabindex="0" :aria-label="title">
              <div v-for="item in items" :key="item.name">
                <span>{{ item.name }}</span>
                <i :style="{width:100*item.value/Math.max(1,...items.map(row => row.value))+'%'}"></i>
                <b>{{ item.value }}</b>
              </div>
            </div>
          </article>
        </div>
      </section>
      <section id="updates">
        <div class="heading">
          <h2>最近更新</h2>
          <a :href="consoleEntryHref('/camera/wall')" @click.prevent="goConsole('/camera/wall')"><Video :size="18" />实时监控</a>
        </div>
        <a class="update" v-for="item in recentUpdates" :key="item.title" :href="consoleEntryHref(item.path)" @click.prevent="goConsole(item.path)">
          <time>{{ item.date }}</time>
          <div><h3>{{ item.title }}</h3><p>{{ item.detail }}</p></div>
          <ArrowRight :size="18" />
        </a>
      </section>
    </div>
  </main>
  <footer>
    <div class="wrap">
      <span :class="{healthy:backendOnline}">{{ backendOnline === null ? '正在检查服务' : backendOnline ? '后端服务在线' : '后端暂不可用' }}</span>
      <span v-if="summary?.jobsRunning != null">队列中 {{ summary.jobsRunning }} 项</span>
      <span v-if="openApiMeta?.uptimeSec != null">OpenAPI 已运行 {{ Math.round(openApiMeta.uptimeSec/60) }} 分钟</span>
      <a :href="openApiDocsHref()" target="_blank" rel="noopener">API 文档 <ArrowRight :size="16" /></a>
    </div>
  </footer>
</template>
