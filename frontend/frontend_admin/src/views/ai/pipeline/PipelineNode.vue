<script setup>
import { computed } from 'vue'
import { Handle, Position } from '@vue-flow/core'
import { Grid, VideoCamera, Cpu, Connection } from '@element-plus/icons-vue'
const props = defineProps({ data: Object, selected: Boolean })
const kind = computed(() => props.data.nodeType)
const subtitle = computed(() => props.data.section || '后处理')
const colors = { frame: '#8894ec', event: '#ffb042', result: '#9cce42', image: '#e15daa', encoded: '#f58943' }
const hasRegion = computed(() =>
  [
    'logic.roi',
    'logic.region_crop',
    'logic.count',
    'logic.pixels',
    'logic.zone_dwell',
    'logic.gray',
    'logic.cross_time',
  ].includes(kind.value),
)
const state = computed(() => {
  if (props.data.model)
    return props.data.config.releaseId || props.data.config.modelKey || props.data.config.modelId
      ? '已选择模型'
      : '未选择模型'
  const c = props.data.config
  if (kind.value === 'logic.belt') return c.sections?.length >= 2 ? c.sections.length + ' 对带边' : '待标定'
  if (kind.value === 'logic.rotate') return c.angle + '°'
  if (kind.value === 'logic.orient') return c.target
  if (kind.value === 'logic.relative_size') return c.policy + ' · ' + c.percent + '%'
  if (hasRegion.value) return props.data.config.region?.length ? '已绘制 ROI' : '未绘制 ROI'
  if (props.data.remote) return props.data.config.service ? '服务已选' : '待接入'
  return ''
})
const ports = (list) => list?.filter((x) => x !== 'frame' || kind.value !== 'logic.result') || []
function portStyle(type, i, n) {
  return { top: ((i + 1) * 100) / (n + 1) + '%', background: colors[type] || '#91c84d' }
}
</script>
<template>
  <div class="eva-node" :class="{ selected }">
    <Handle
      v-for="(port, i) in data.portsIn"
      :key="'i' + port"
      :id="i ? 'in-' + port : 'target'"
      type="target"
      :position="Position.Left"
      :style="portStyle(port, i, data.portsIn.length)"
      :title="port"
    />
    <div class="line">
      <b>{{ data.label }}</b> <span v-if="data.model" class="badge">模型节点</span
      ><span v-else-if="hasRegion" class="badge roi">ROI 节点</span>
    </div>
    <small>{{ data.count ? '共 ' + data.count + ' 个可配置参数' : '无需配置' }}</small>
    <div class="line bottom">
      <el-icon
        ><component :is="subtitle === '输入' ? VideoCamera : subtitle === '推理' ? Cpu : Connection"
      /></el-icon>
      {{ subtitle }} <el-icon><Grid /></el-icon>{{ data.group || '平台扩展' }}
      <span v-if="state" class="state" :class="{ ok: state.startsWith('已') }">{{ state }}</span>
    </div>
    <Handle
      v-for="(port, i) in ports(data.portsOut)"
      :key="'o' + port"
      :id="i ? 'out-' + port : 'source'"
      type="source"
      :position="Position.Right"
      :style="portStyle(port, i, ports(data.portsOut).length)"
      :title="port"
    />
  </div>
</template>
<style scoped>
.eva-node {
  position: relative;
  width: 256px;
  padding: 12px 14px 10px;
  border-radius: 10px;
  background: #fff;
  border: 1px solid #bbcee3;
  color: #172e48;
  box-shadow: 0 3px 7px #1e42691f;
}
.eva-node.selected {
  outline: 2px solid #187dff;
  box-shadow: 0 0 22px #086ef51a;
}
.line {
  display: flex;
  align-items: center;
  gap: 5px;
  font-size: 15px;
  line-height: 21px;
}
small {
  font-size: 11px;
  color: #536b84;
}
.bottom {
  border-top: 1px solid #dbe4ee;
  margin-top: 9px;
  padding-top: 7px;
  color: #536b84;
  font-size: 11px;
}
.badge,
.state {
  margin-left: auto;
  white-space: nowrap;
  color: #104da7;
  background: #e5efff;
  font-size: 10px;
  border-radius: 5px;
  padding: 0 6px;
}
.roi {
  background: #f1e8fc;
  color: #65338c;
}
.state {
  color: #805013;
  background: #fff1dc;
}
.state.ok {
  background: #e3f4e9;
  color: #12653d;
}
.eva-node :deep(.vue-flow__handle) {
  width: 10px;
  height: 10px;
  border: 1px solid #f7fbff;
  z-index: 2;
}
.eva-node :deep(.vue-flow__handle:hover) {
  box-shadow: 0 0 0 6px #3284fc40;
}
</style>
