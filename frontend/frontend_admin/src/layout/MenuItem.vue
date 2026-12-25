<template>
  <el-sub-menu v-if="item.children" :index="item.key">
    <template #title>
      <el-icon><component :is="item.icon" /></el-icon>
      <span class="nav-name" :title="item.name">{{ item.name }}</span>
    </template>
    <MenuItem v-for="child in item.children" :key="child.key || activeMenuKey(child)" :item="child" />
  </el-sub-menu>

  <el-menu-item v-else :index="activeMenuKey(item)" :route="{ path: item.path, query: item.query }">
    <el-icon><component :is="item.icon || 'Link'" /></el-icon>
    <template #title><span class="nav-name" :title="item.name">{{ item.name }}</span></template>
  </el-menu-item>
</template>

<script setup>
import { activeMenuKey } from './navigation'

defineProps({ item: { type: Object, required: true } })
</script>

<style scoped>
.nav-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
