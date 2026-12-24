<script setup>
defineProps({ stats: Object })
</script>
<template>
  <section v-if="stats?.ready && (stats.stations || stats.angle != null || stats.measurements)" class="geo-summary">
    <template v-if="stats.stations">
      <b>{{ stats.stations }} 对带边 · 箭头为输送方向</b>
      <div>各截面宽度（px）</div>{{ stats.widths.join(' / ') }}
    </template>
    <template v-else-if="stats.angle != null">
      <b>{{ stats.angle < 0 ? '顺时针' : '逆时针' }} {{ Math.abs(stats.angle) }}°</b>
      <span v-if="stats.target"> · {{ stats.target }}</span>
      <div>输出 {{ stats.width }} × {{ stats.height }} · 推理后回映</div>
    </template>
    <template v-else>
      <b>{{ stats.policy }} · 阈值 {{ stats.threshold }}%</b>
      <div>通过 {{ stats.passCount }}　低于 {{ stats.belowCount }}　待复核 {{ stats.reviewCount }}</div>
      <div v-for="(m,i) in stats.measurements" :key="i" class="reading">
        <b>{{ m.label }} · {{ m.percent == null ? '无法测量' : m.percent.toFixed(1)+'%' }}</b>
        <div v-if="m.widthPx">{{ m.spanPx }} / {{ m.widthPx }} px · {{ m.meetsThreshold ? '达到比例' : '低于比例' }}</div>
        {{ m.decision }} · {{ m.reason }}
      </div>
      <small v-if="stats.passCount+stats.belowCount+stats.reviewCount>32">仅列出前 32 个目标</small>
    </template>
  </section>
</template>
<style scoped>
.geo-summary { margin:10px 0; padding:10px; font-size:13px; line-height:1.7; color:#23506a; background:#edf8fc;
  border-left:3px solid #0e8a93; border-radius:4px; max-height:230px; overflow:auto }
.reading { border-top:1px solid #cce5ec; margin-top:6px; padding-top:5px }
</style>
