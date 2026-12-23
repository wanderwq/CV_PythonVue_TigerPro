<template>
  <section class="facts">
    <el-alert v-if="row.warning" :title="row.warning" type="warning" :closable="false" />
    <template v-else>
      <dl>
        <div><dt>参数量</dt><dd>{{ row.paramCount?.toLocaleString('zh-CN') }}</dd></div>
        <div><dt>{{ row.format === 'PT' ? '训练尺寸' : '输入宽 × 高' }}</dt><dd>{{ row.input || '未记录' }}</dd></div>
        <div><dt>权重文件</dt><dd>{{ row.format }} · {{ (row.fileSize / 2 ** 20).toFixed(2) }} MiB</dd></div>
        <div><dt>{{ row.format === 'PT' ? '权重存储类型' : '输入类型' }}</dt><dd>{{ row.dtype }}</dd></div>
      </dl>
      <p v-if="row.inputShape">输入 [{{ row.inputShape.join(', ') }}]　输出 {{ row.outputShapes.map(shape => '[' + shape.join(', ') + ']').join('、') }}　Opset {{ row.opset ?? '—' }}</p>
      <p>{{ row.format === 'PT' ? '按权重记录的网络参数统计，推理尺寸可由应用另行设置。' : '按 ONNX 初始化张量的元素数统计，包含常量。' }}</p>
      <details v-if="row.names?.length" :open="row.names.length <= 10">
        <summary>输出类别（{{ row.names.length }}）</summary>
        <div class="names">
          <span v-for="(label,i) in row.names" :key="i">{{ i }} · {{ label }}<small v-if="row.rawNames?.[i] && row.rawNames[i] !== label"> ({{ row.rawNames[i] }})</small></span>
        </div>
      </details>
      <details v-if="row.training">
        <summary>训练参数 · 任务 #{{ row.training.jobId }} · 实际 {{ row.training.epochs }} 轮<span v-if="row.training.datasetId"> · 数据集 #{{ row.training.datasetId }}</span></summary>
        <TrainingParameters :values="row.training.parameters" />
      </details>
    </template>
  </section>
</template>

<script setup>
import TrainingParameters from '../TrainingParameters.vue'
defineProps({ row: { type: Object, required: true } })
</script>

<style scoped>
.facts { padding:14px 18px; color:#233f57; background:#f6fafc; border-radius:8px; line-height:1.6; font-size:13px }
dl { display:grid; grid-template-columns:repeat(auto-fit,minmax(150px,1fr)); gap:8px; margin:0 }
dt,small,p { color:#567188 }
dd { margin:2px 0; font-weight:600; font-variant-numeric:tabular-nums }
p { margin:6px 0; font-size:12px }
details { margin-top:9px }
summary { color:#17658e; font-weight:600; cursor:pointer }
.names { display:flex; flex-wrap:wrap; gap:6px; max-height:165px; overflow:auto; margin-top:6px }
.names span { border:1px solid #dbe7ef; border-radius:5px; background:white; padding:2px 7px; overflow-wrap:anywhere }
</style>
