<template>
  <img v-if="url" :src="url" alt="应用封面" />
</template>
<script setup>
import { ref, watch } from 'vue'
import { pipelineApi } from '../../../api/pipeline'
const props = defineProps({ id: Number })
const url = ref('')
watch(
  () => props.id,
  async (id, _, cleanup) => {
    let active = true
    cleanup(() => {
      active = false
      if (url.value) URL.revokeObjectURL(url.value)
      url.value = ''
    })
    try {
      const blob = await pipelineApi.cover(id)
      if (active) url.value = URL.createObjectURL(blob)
    } catch {
      /* The application may have been removed during a list refresh. */
    }
  },
  { immediate: true },
)
</script>
<style scoped>
img {
  width: 64px;
  height: 36px;
  border-radius: 6px;
  object-fit: cover;
}
</style>
