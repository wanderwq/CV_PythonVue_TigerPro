<template>
  <router-view />
</template>

<script setup>
import { watchEffect } from 'vue'
import { useLoginTheme } from './composables/useLoginTheme'
const { isDark } = useLoginTheme()
watchEffect(() => document.documentElement.classList.toggle('dark', isDark.value))
</script>

<style>
html,
body,
#app {
  margin: 0;
  height: 100%;
}
</style>

<style>
:root {
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
  color: #172e48;
  --el-font-family: inherit;
  --el-color-primary: #145ed8;
  --el-color-primary-light-3: #3779e6;
  --el-color-primary-light-5: #75a5ef;
  --el-color-primary-light-7: #b3d1fc;
  --el-color-primary-light-8: #cfe2ff;
  --el-color-primary-light-9: #edf5ff;
  --el-color-primary-dark-2: #104baf;
  --el-text-color-primary: #152c47;
  --el-text-color-regular: #354b64;
  --el-text-color-secondary: #576e87;
  --el-text-color-placeholder: #596f89;
  --el-border-color: #cdd9e7;
  --el-border-color-light: #dfe7ef;
  --el-border-color-lighter: #e6edf4;
  --el-fill-color-light: #f2f6fb;
  --el-border-radius-base: 6px;
  --el-border-radius-small: 4px;
  --el-box-shadow-light: 0 5px 18px #0f30400d;
}
.layout .el-card { --el-card-border-radius: 10px; --el-card-border-color: #dce5ee; }
.layout .el-card__header { font-weight:600; }
.layout .el-table {
  --el-table-header-bg-color:#f3f7fb;
  --el-table-header-text-color:#405873;
  --el-table-row-hover-bg-color:#edf6ff;
  font-variant-numeric:tabular-nums;
}
.nav-popup .el-menu { background:#fff; --el-menu-hover-bg-color:#edf5ff; }
.nav-popup .el-menu-item:hover,.nav-popup .el-sub-menu__title:hover { background:#edf5ff; color:#104da7; }
.nav-popup .el-menu-item.is-active { background:#e4efff; }
:where(a,button):focus-visible { outline: 3px solid #33bce5; outline-offset: 2px; }
</style>
