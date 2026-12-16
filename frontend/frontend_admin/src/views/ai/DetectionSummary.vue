<template>
  <div v-if="result?.inference" class="path">
    实际检测 {{ result.inference.sizes.join(' → ') }} · 正式检出 {{ result.count }} 个
    <span v-if="result.inference.removed"> · 去重 {{ result.inference.removed }} 个</span>
    <div v-if="result.suspects?.length" class="suspects">
      疑似 {{ result.suspects.length }} 个（不计数、不告警）
      <span v-for="(row, i) in result.suspects" :key="i">{{ row.className }} {{ (row.confidence * 100).toFixed(1) }}%</span>
    </div>
  </div>
</template>
<script setup>
defineProps({ result: Object })
</script>
<style scoped>
.path { margin: 10px 0; font-size:13px; line-height:1.7; color:var(--el-text-color-regular); }
.suspects { padding:6px 10px; margin-top:4px; color:#805000; background:#fff6db; border-radius:5px; }
.suspects span { display:inline-block; margin-left:8px; font-weight:600; }
</style>
