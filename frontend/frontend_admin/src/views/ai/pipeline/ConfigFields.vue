<script setup>
defineProps({ fields: Object, config: Object })
defineEmits(['set'])
</script>
<template>
  <div v-for="(spec, key) in fields" :key="key" v-show="key !== 'bearing' || config.direction === '自定义'" class="eva-field">
    <label v-if="typeof spec.default === 'boolean'" class="boolean">
      <el-switch :model-value="config[key]" :aria-label="spec.label" @change="$emit('set', key, $event)" />{{
        spec.label
      }}
    </label>
    <template v-else>
      <label
        >{{ spec.label }}
        <strong v-if="['sampleFps', 'coverage'].includes(key)">{{ config[key] }}</strong></label
      >
      <el-select v-if="spec.choices" :model-value="config[key]" @change="$emit('set', key, $event)">
        <el-option v-for="choice in spec.choices" :key="choice" :label="String(choice)" :value="choice" />
      </el-select>
      <el-slider
        v-else-if="['sampleFps', 'coverage'].includes(key)"
        :aria-label="spec.label"
        :min="spec.min"
        :max="spec.max"
        :step="spec.step"
        :model-value="config[key]"
        @update:model-value="$emit('set', key, $event)"
      />
      <el-input-number
        v-else-if="spec.min != null"
        :aria-label="spec.label"
        :min="spec.min"
        :max="spec.max"
        :step="spec.step"
        :model-value="config[key]"
        @change="$emit('set', key, $event ?? spec.default)"
      />
      <el-input
        v-else
        :model-value="config[key]"
        :aria-label="spec.label"
        :type="['positions', 'expression'].includes(key) ? 'textarea' : 'text'"
        @input="$emit('set', key, $event)"
      />
    </template>
  </div>
</template>
<style scoped>
.eva-field {
  margin: 0 0 19px;
}
.eva-field label {
  display: flex;
  align-items: center;
  gap: 10px;
  color: var(--el-text-color-primary, #172e48);
  line-height: 1.4;
  margin-bottom: 8px;
  font-size: 14px;
}
.eva-field strong {
  margin-left: auto;
  font-weight: 500;
}
.eva-field .el-input-number {
  width: 100%;
}
.el-slider {
  width: calc(100% - 12px);
  margin: 0 6px;
}
</style>
