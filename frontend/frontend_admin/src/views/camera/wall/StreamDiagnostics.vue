<template>
  <el-dialog
    v-model="visible"
    title="流媒体诊断"
    append-to-body
    width="min(1360px, 96vw)"
    @close="stop"
    @closed="$emit('closed')"
  >
    <div class="bar">
      <span>FFmpeg 共享拉流 · 仅检测选定机位，最多 2 路并发</span>
      <el-button :disabled="busy" @click="load">刷新状态</el-button>
      <el-button v-if="busy" @click="stop">停止检测</el-button>
      <el-button v-else type="primary" :disabled="!rows.length" @click="probe(rows)">检测当前列表</el-button>
    </div>
    <el-table :data="rows" max-height="460" stripe>
      <el-table-column label="机位 / 来源" min-width="132">
        <template #default="{ row }">
          <b>{{ row.name }}</b>
          <div>{{ row.type?.toUpperCase() }} · {{ row.status === '0' ? '启用' : '停用' }}</div>
        </template>
      </el-table-column>
      <el-table-column label="取样 / 最近帧" min-width="122">
        <template #default="{ row }">
          {{ row.checked }}
          <div>{{ row.lastFrame ? clock(row.lastFrame * 1000) : '未知' }}</div>
        </template>
      </el-table-column>
      <el-table-column label="原画面" min-width="105">
        <template #default="{ row }">{{ checking.has(row.id) ? '检测中…' : row.state }}</template>
      </el-table-column>
      <el-table-column label="首帧 / 帧龄" min-width="135">
        <template #default="{ row }">{{ ms(row.firstMs) }} / {{ ms(row.ageMs) }}</template>
      </el-table-column>
      <el-table-column label="帧率 / 订阅 / 中断" min-width="142">
        <template #default="{ row }"
          >{{ row.fps ?? '—' }} / {{ row.clients ?? 0 }} / {{ row.retries ?? 0 }}</template
        >
      </el-table-column>
      <el-table-column v-if="playback" label="本页播放 / 首帧" min-width="160">
        <template #default="{ row }">
          <div v-for="slot in playing(row.id)" :key="slot.index">
            #{{ slot.index }} {{ slot.overlay ? '叠加' : '原图' }} · {{ slot.state }} {{ ms(slot.firstMs) }}
          </div>
          <span v-if="!playing(row.id).length">未在本页播放</span>
        </template>
      </el-table-column>
      <el-table-column label="识别叠加" min-width="165">
        <template #default="{ row }">
          <div v-for="t in row.tasks" :key="t.key">
            {{ t.name }} · {{ t.stalled ? '异常' : (t.fps ?? '—') + ' fps' }}
          </div>
          <span v-if="!row.tasks.length">无可见运行任务</span>
        </template>
      </el-table-column>
      <el-table-column label="排查建议" min-width="200">
        <template #default="{ row }">{{ advice(row) }}</template>
      </el-table-column>
      <el-table-column width="80" fixed="right">
        <template #default="{ row }"
          ><el-button link type="primary" :disabled="busy || row.status !== '0'" @click="probe([row])"
            >检测</el-button
          ></template
        >
      </el-table-column>
    </el-table>
    <p>
      服务端首帧为本次检测的等待时间，已有拉流时可复用最近帧。帧龄为服务器收到最新画面至取样时的间隔。未订阅的机位需主动检测。
      <template v-if="playback"
        >本页首帧从格位开始加载计至浏览器首次解码完成，不代表摄像头到屏幕的端到端延迟。</template
      >
    </p>
  </el-dialog>
</template>
<script setup>
import { ref, onBeforeUnmount } from 'vue'
import { cameraApi } from '../../../api/camera'
defineEmits(['closed'])
const props = defineProps({ playback: Function })
const clock = (t) => new Date(t).toLocaleTimeString('zh-CN', { hour12: false })
const sample = () => ({ checked: clock(Date.now()) })
const playing = (id) => (props.playback?.() || []).filter((item) => item.id === id)
const visible = ref(false),
  rows = ref([]),
  checking = ref(new Set()),
  busy = ref(false)
let selected = [],
  controller,
  generation = 0
const ms = (v) => (v == null ? '—' : v + ' ms')
function advice(row) {
  if (row.status !== '0') return '机位已停用'
  if (row.fault) return row.fault + '，检查源配置与网络'
  if (row.state === '停滞') return '超过 3 秒未收到新帧，检查网络和编码'
  if (row.tasks.some((t) => t.stalled)) return '检查应用运行状态与推理负载'
  return row.state === '有画面' ? '若画面滞后，请对照原画面与叠加帧率' : '点击检测获取首帧'
}
async function load() {
  const epoch = ++generation
  const { data } = await cameraApi.wall()
  if (epoch !== generation) return
  rows.value = data.cameras
    .filter((c) => !selected.length || selected.includes(c.id))
    .map((c) => ({ ...c, ...sample(), tasks: data.tasks.filter((t) => t.cameraId === c.id) }))
}
async function open(ids = []) {
  selected = [...ids]
  rows.value = []
  visible.value = true
  await load()
}
function stop() {
  generation++
  controller?.abort()
  checking.value.clear()
  busy.value = false
}
async function probe(list) {
  const queue = list.filter((c) => c.status === '0')
  controller = new AbortController()
  const signal = controller.signal
  busy.value = true
  async function worker() {
    while (queue.length && !signal.aborted) {
      const row = queue.shift()
      checking.value.add(row.id)
      try {
        const { data } = await cameraApi.probe(row.id, signal)
        Object.assign(
          row,
          { firstMs: null, ageMs: null, lastFrame: null, fps: null, fault: null },
          sample(),
          data,
        )
      } catch {
        if (!signal.aborted) Object.assign(row, { state: '检测失败', fault: '检查连接与权限' })
      } finally {
        if (!signal.aborted) checking.value.delete(row.id)
      }
    }
  }
  await Promise.all([worker(), worker()])
  if (!signal.aborted) busy.value = false
}
onBeforeUnmount(stop)
defineExpose({ open })
</script>
<style scoped>
.bar {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 16px;
}
.bar span {
  margin-right: auto;
}
p {
  color: #526886;
  line-height: 1.8;
  margin-bottom: 0;
}
</style>
