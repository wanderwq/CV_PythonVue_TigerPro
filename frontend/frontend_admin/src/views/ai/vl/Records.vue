<template>
  <section class="sheet">
    <div class="vl-row between">
      <h2>我的分析记录</h2>
      <el-radio-group
        v-model="source"
        @change="($event) => { page = 1; load() }"
      >
        <el-radio-button value="">全部</el-radio-button>
        <el-radio-button value="image">图片</el-radio-button
        ><el-radio-button value="camera">摄像头</el-radio-button
        ><el-radio-button value="video">视频帧</el-radio-button>
      </el-radio-group>
    </div>
    <div class="vl-table">
      <table>
        <thead>
          <tr>
            <th>来源</th>
            <th>算法</th>
            <th>分析时间</th>
            <th>结果</th>
            <th>复核进度</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="r in rows" :key="r.id">
            <td>
              {{ r.name }}<small>{{ r.model }}</small>
            </td>
            <td>{{ r.checks.map((c) => c.name).join('、') }}</td>
            <td>{{ r.created.replace('T', ' ') }}</td>
            <td>{{ r.status }}</td>
            <td>{{ r.reviewed }} / {{ r.total }}</td>
            <td><el-button link type="primary" @click="open(r.id)">查看复核</el-button></td>
          </tr>
        </tbody>
      </table>
    </div>
    <el-empty v-if="!total" description="当前组织暂无个人分析记录" />
    <el-pagination
      v-else
      v-model:current-page="page"
      :total="total"
      :page-size="15"
      layout="prev,pager,next,total"
      @current-change="load"
    />
  </section>
  <el-dialog v-model="show" title="识别详情" width="790px" destroy-on-close top="6vh"
    ><Review
      v-if="row"
      :row="row"
      @saved="($event) => { row = $event; load() }"
  /></el-dialog>
</template>
<script setup>
import { ref } from 'vue'
import Review from './Review.vue'
import { api } from './api'
const page = ref(1),
  source = ref(''),
  rows = ref([]),
  total = ref(0),
  show = ref(false),
  row = ref()
let serial = 0
async function load() {
  const id = ++serial
  const { data } = await api.records({ page: page.value, source: source.value })
  if (id !== serial) return
  rows.value = data.rows
  total.value = data.total
}
async function open(id) {
  row.value = (await api.record(id)).data
  show.value = true
}
load()
</script>
