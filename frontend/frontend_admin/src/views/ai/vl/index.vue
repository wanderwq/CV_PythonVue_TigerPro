<template>
  <div class="vl" v-loading="loading">
    <div class="vl-row between">
      <div class="vl-row">
        <h1>{{ route.meta.title }}</h1>
        <el-tag effect="light">{{ catalog?.model || 'Qwen-VL' }} · 云端</el-tag>
        <el-button
          v-if="catalog && !catalog.ready && page !== 'settings'"
          text
          type="warning"
          @click="router.push('/ai/vl/settings')"
          >接口待配置</el-button
        >
      </div>
      <el-button v-if="page === 'vl'" icon="Timer" @click="router.push('/ai/vl/history')">分析记录</el-button>
      <el-button v-else @click="router.push('/ai/vl')">返回智能分析</el-button>
    </div>
    <template v-if="catalog">
      <Analyze v-if="page === 'vl'" :catalog="catalog" />
      <Records v-else-if="page === 'history'" />
      <section v-else-if="page === 'settings'" class="sheet">
        <div class="vl-row between">
          <h2>云端视觉服务</h2>
          <el-tag :type="catalog.ready ? 'info' : 'warning'">{{
            catalog.ready ? '已配置，未验证连通性' : '应用接口待配置'
          }}</el-tag>
        </div>
        <p class="hint">
          仅大模型识别使用此设置。请管理员在服务端设置 VL_APP_BASE_URL、VL_APP_MODEL 和 VL_APP_API_KEY 并重启
          API。仅使用允许应用后端调用的 HTTPS 视觉接口。密钥不在网页显示。
        </p>
        <h3>推理默认值</h3>
        <fieldset :disabled="!catalog.canEdit">
          <Options :options="catalog.defaults.options" limits />
        </fieldset>
        <p>每次分析前确认发送范围。视频按选中帧逐张请求。识别记录仅本人在当前组织可查。</p>
        <el-button v-if="catalog.canEdit" type="primary" @click="save">保存当前组织设置</el-button>
      </section>
      <Library v-else :catalog="catalog" :prompts="page === 'prompts'" @reload="load" />
    </template>
    <el-empty v-else-if="!loading" description="未能读取算法配置"
      ><el-button @click="load">重试</el-button></el-empty
    >
  </div>
</template>
<script setup>
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { api } from './api'
import Options from './Options.vue'
import Analyze from './Analyze.vue'
import Library from './Library.vue'
import Records from './Records.vue'
import './vl.css'
const route = useRoute(),
  router = useRouter()
const page = route.path.split('/').at(-1)
const catalog = ref(),
  loading = ref(false)
async function load() {
  loading.value = true
  try {
    catalog.value = (await api.catalog()).data
  } finally {
    loading.value = false
  }
}
async function save() {
  catalog.value.defaults = (await api.settings(catalog.value.defaults)).data
  ElMessage.success('配置已保存')
}
load()
</script>
