<script setup>
defineProps({ stats: Object })
const names = { high: 'H 高分', medium: 'M 中分', low: 'L 低分', review: 'R 复核', clear: 'OK 常规' }
</script>

<template>
  <section v-if="stats?.ready && stats.review" class="review-summary">
    <div class="legend">
      <b v-for="(count, route) in stats.review.counts" :key="route" :class="route">
        {{ names[route] }} {{ count }}
      </b>
    </div>
    <div v-for="r in stats.review.rows" :key="r.index" class="reading">
      <b :class="r.route">#{{ r.index }} {{ names[r.route] }}</b>
      {{ r.label }} · {{ r.score == null ? '无分数' : r.score.toFixed(3) }}
      <div>{{ r.reason }}<template v-if="r.innerIndex"> #{{ r.innerIndex }}（{{ r.innerScore.toFixed(3) }}）</template></div>
      <div v-if="r.innerIndex">面积比 {{ r.ratio }} 倍 · 小框覆盖 {{ (r.coverage * 100).toFixed(1) }}%</div>
    </div>
    <small v-if="stats.count > stats.review.rows.length">仅列出前 32 个目标，分支数量按全部目标统计。</small>
  </section>
</template>

<style scoped>
.review-summary {
  background: #f4f8fe;
  color: #324860;
  border-radius: 6px;
  font-size: 13px;
  padding: 10px;
  max-height: 240px;
  overflow: auto;
  line-height: 1.7;
  margin: 10px 0;
}
.legend { display: flex; flex-wrap: wrap; gap: 4px 12px; }
.reading { padding-top: 6px; margin-top: 6px; border-top: 1px solid #dae6ef; }
.clear, .high { color: #057348; }
.medium { color: #046c93; }
.low { color: #53647b; }
.review { color: #ad4300; }
</style>
