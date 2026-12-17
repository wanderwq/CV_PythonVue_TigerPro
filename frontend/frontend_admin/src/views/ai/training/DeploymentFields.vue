<template>
  <div class="registration-fields">
    <el-form-item label="应用场景" required>
      <el-select :model-value="form.scene" placeholder="选择应用场景" filterable
        @change="scene => form = changeScene(form, scene, jobId)">
        <el-option v-for="item in scenes" :key="item.category" :value="item.category" :label="item.category" />
        <el-option :value="customScene" :label="customScene" />
      </el-select>
    </el-form-item>
    <el-form-item v-if="form.scene === customScene" label="场景名称" required>
      <el-input v-model="form.custom" maxlength="64" placeholder="例如，输电线路巡检" />
    </el-form-item>
    <el-form-item label="模型名称" required>
      <el-input v-model="form.modelName" maxlength="128" placeholder="显示名称" />
    </el-form-item>
    <el-form-item label="模型标识" required>
      <el-input v-model="form.modelKey" maxlength="64" placeholder="唯一英文标识" />
    </el-form-item>
  </div>
  <p class="scene-help">场景将保存为模型分类，可在模型管理中筛选。注册不会改变识别类别或启动应用。</p>
</template>

<script setup>
import { scenes, customScene, changeScene } from './deployment.js'

defineProps({ jobId: { type: Number, required: true } })
const form = defineModel({ type: Object, required: true })
</script>

<style scoped>
.registration-fields {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 254px), 1fr));
  gap: 0 16px;
}
.registration-fields :deep(.el-form-item) { min-width: 0; margin-bottom: 12px; }
.registration-fields :deep(.el-select) { width: 100%; }
.scene-help { margin: 0 0 14px; font-size: 13px; line-height: 1.6; color: var(--el-text-color-secondary); }
</style>
