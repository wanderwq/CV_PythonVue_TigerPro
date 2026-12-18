<template>
  <div class="vl-pair">
    <label
      >随机性<input v-model.number="options.temperature" type="number" step="0.1" min="0" max="1"
    /></label>
    <label
      >随机种子<input
        placeholder="默认不指定"
        type="number"
        min="0"
        max="2147483647"
        :value="options.seed"
        @input="options.seed = $event.target.value === '' ? null : Number($event.target.value)"
    /></label>
    <label
      >最大输出 Token<input v-model.number="options.maxTokens" type="number" min="512" max="8192"
    /></label>
    <label>超时（秒）<input v-model.number="options.timeout" type="number" min="10" max="120" /></label>
    <label v-if="limits"
      >单次抽帧上限<input v-model.number="options.frames" type="number" min="1" max="12"
    /></label>
  </div>
</template>
<script setup>
defineProps({ options: Object, limits: Boolean })
</script>
