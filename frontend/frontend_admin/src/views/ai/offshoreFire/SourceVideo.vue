<template>
  <div class="source-video">
    <div class="source-line">
      <span>{{ video.scene }}</span>
      <a v-if="video.sourceUrl" :href="video.sourceUrl" target="_blank" rel="noopener noreferrer">查看来源 ↗</a>
    </div>
    <div v-if="video.credit" class="credit">{{ video.credit }}</div>
    <div v-if="video.sampleStarts" class="offsets">
      <span>原片起点</span>
      <el-button
        v-for="second in video.sampleStarts" :key="second"
        :type="second === startSec ? 'primary' : 'default'"
        :disabled="busy" :aria-pressed="second === startSec"
        @click="$emit('select', second)"
      >{{ second }} 秒</el-button>
    </div>
    <el-button link type="primary" :loading="loading" @click="toggle">
      {{ source ? '收起原片' : '播放原片' }}
    </el-button>
    <span v-if="video.sampleStarts" class="credit"> · 预览和分析使用所选起点</span>
    <video
      v-if="source" ref="player" :src="source" controls playsinline muted
      @loadedmetadata="seek" @error="playbackError"
    />
  </div>
</template>

<script setup>
import { onBeforeUnmount, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { offshoreFireApi } from '../../../api/offshoreFire'

const props = defineProps({
  video: { type: Object, required: true },
  startSec: { type: Number, default: 0 },
  busy: Boolean,
})
defineEmits(['select'])
const source = ref('')
const player = ref(null)
const loading = ref(false)
let disposed = false

function seek() {
  if (!player.value || !player.value.readyState) return
  player.value.currentTime = props.startSec
  player.value.play().catch(() => { /* Playback can also be started with the native controls. */ })
}

function clearVideo() {
  player.value?.pause()
  if (source.value) URL.revokeObjectURL(source.value)
  source.value = ''
}

function playbackError() {
  clearVideo()
  ElMessage.warning('浏览器无法播放该视频格式，仍可使用单帧预览和服务端分析。')
}

async function toggle() {
  if (source.value) return clearVideo()
  if (loading.value) return
  loading.value = true
  try {
    const blob = await offshoreFireApi.video(props.video.key)
    if (!disposed) source.value = URL.createObjectURL(blob)
  } catch {
    // The shared request interceptor reports download errors.
  } finally {
    loading.value = false
  }
}

watch(() => props.startSec, seek)
onBeforeUnmount(() => {
  disposed = true
  clearVideo()
})
</script>

<style scoped>
.source-video { width: 100%; margin-top: 8px; line-height: 1.6; color: #334155; }
.source-line, .offsets { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.source-line { justify-content: space-between; }
.source-line a { color: #1463b8; text-decoration: none; }
.credit { font-size: 12px; color: #64748b; }
.offsets { margin: 8px 0 4px; }
.offsets .el-button { margin-left: 0; padding: 5px 8px; }
video { width: 100%; display: block; max-height: 245px; margin-top: 6px; border-radius: 6px; background: #101929; }
</style>
