<template>
  <el-image v-if="url && zoom" :src="url" :alt="model.modelName + '实测结果'"
    fit="contain" :preview-src-list="[url]" preview-teleported :z-index="4000"
    tabindex="0" aria-label="放大实测图" @keyup.enter="$event.currentTarget.querySelector('img')?.click()" />
  <img v-else-if="url" :src="url" :alt="model.modelName + '实测结果'" />
  <span v-else class="placeholder">{{ failed ? '预览不可用' : '正在加载…' }}</span>
</template>

<script setup>
import { ref, watch } from 'vue'
import { modelApi } from '../../../api/ai'
const props = defineProps({model:Object, zoom:Boolean, part:{type:String,default:'thumb'}})
const url = ref('')
const failed = ref(false)
watch(() => [props.model.id, props.model.example?.created, props.part], async (_, __, cleanup) => {
  let active = true
  url.value = ''
  failed.value = false
  cleanup(() => { active=false; if (url.value) URL.revokeObjectURL(url.value) })
  try {
    const blob = await modelApi.exampleImage(props.model.id,props.part)
    if (active) url.value = URL.createObjectURL(blob)
  } catch { if (active) failed.value = true }
}, { immediate:true })
</script>

<style scoped>
.el-image, img { display:block; width:100%; height:100%; object-fit:contain; }
.placeholder { color:#9fb5c9; font-size:13px; }
</style>
