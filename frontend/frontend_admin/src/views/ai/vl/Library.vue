<template>
  <section v-if="!prompts" class="sheet">
    <div class="vl-row between">
      <div class="vl-row">
        <select aria-label="分类" v-model="group">
          <option value="">全部分类</option>
          <option v-for="g in catalog.groups" :key="g">{{ g }}</option>
        </select>
        <input v-model.trim="filter" placeholder="搜索算法名称或编码" type="search" />
      </div>
      <el-button v-if="catalog.canEdit" type="primary" icon="Plus" @click="openNew">新增算法</el-button>
    </div>
    <div class="vl-table">
      <table>
        <thead>
          <tr>
            <th>算法名称</th>
            <th>分类</th>
            <th>基座模型</th>
            <th>参数</th>
            <th>提示词版本</th>
            <th>状态</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in filtered" :key="item.code">
            <td>
              <b>{{ title(item).name }}</b
              ><small>{{ item.code }}</small>
            </td>
            <td>{{ title(item).group }}</td>
            <td>{{ catalog.model || 'Qwen-VL' }}</td>
            <td>{{ Object.keys(title(item).fields).length }} 项</td>
            <td>
              {{ item.active?.version || '未发布' }} <el-tag v-if="item.draft" type="warning">有草稿</el-tag>
            </td>
            <td>{{ item.active ? (item.enabled ? '已启用' : '已停用') : '草稿' }}</td>
            <td>
              <div class="vl-row">
                <el-button v-if="item.active && item.enabled" link type="primary" @click="test(item)"
                  >测试</el-button
                >
                <el-button link type="primary" @click="edit(item)">提示词</el-button>
                <el-button link type="primary" @click="compare(item)">版本</el-button>
                <el-button v-if="catalog.canEdit && item.active" link @click="update(item, 'toggle')">{{
                  item.enabled ? '停用' : '启用'
                }}</el-button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <small>共 {{ filtered.length }} 项 · 当前组织</small>
  </section>
  <div v-else class="library">
    <aside class="sheet">
      <input placeholder="搜索算法名称或编码" type="search" v-model.trim="filter" />
      <div class="stack entries">
        <button
          class="vl-btn"
          v-for="item in filtered"
          :key="item.code"
          :class="{ active: item.code === current?.code }"
          @click="select(item)"
        >
          <b>{{ title(item).name }}</b
          ><small>{{ item.code }}</small>
        </button>
      </div>
    </aside>
    <section v-if="form" class="sheet">
      <div class="vl-row between">
        <div class="vl-row">
          <h2>{{ isNew ? '新增算法' : title(current).name }}</h2>
          <el-tag v-if="current?.active">{{ current.active.version }} 使用中</el-tag>
          <el-tag v-if="current?.draft" type="warning">{{ current.draft.version }} 草稿</el-tag>
        </div>
        <el-button v-if="current" icon="Document" @click="compare(current)">版本对比</el-button>
      </div>
      <fieldset :disabled="!catalog.canEdit" class="stack">
        <div class="vl-pair">
          <label>算法名称<input v-model.trim="form.name" maxlength="40" /></label>
          <label
            >分类<select v-model="form.group">
              <option v-for="g in catalog.groups" :key="g">{{ g }}</option>
            </select></label
          >
        </div>
        <label v-if="isNew"
          >算法编码<input placeholder="如 VL_LIFE_VEST_001" maxlength="40" v-model.trim="form.code"
        /></label>
        <h3>系统提示词</h3>
        <p class="hint">{{ catalog.system }}</p>
        <div class="vl-row between">
          <h3>场景提示词</h3>
          <small>保存草稿不会直接替换当前版本</small>
        </div>
        <textarea
          rows="5"
          maxlength="3000"
          v-model="form.prompt"
          placeholder="描述检查对象、判断依据、遮挡处理和期望的输出"
        ></textarea>
        <div class="vl-row between">
          <h3>场景参数</h3>
          <el-button
            v-if="catalog.canEdit"
            link
            type="primary"
            :disabled="form.params.length >= 12"
            @click="form.params.push(['', ''])"
            >新增参数</el-button
          >
        </div>
        <small>每行定义一个参数。选项用 | 分隔，第一项为默认值。</small>
        <div class="vl-row" v-for="(p, i) in form.params" :key="i">
          <input v-model.trim="p[0]" maxlength="24" placeholder="参数名" style="max-width: 175px" />
          <input v-model="p[1]" placeholder="选项一|选项二" />
          <el-button v-if="catalog.canEdit" link type="danger" @click="form.params.splice(i, 1)"
            >移除</el-button
          >
        </div>
        <label
          >变更说明<input v-model.trim="form.change" maxlength="160" placeholder="本次调整的判断规则"
        /></label>
      </fieldset>
      <div class="vl-row between rule">
        <el-button v-if="current?.active && current.enabled" @click="test(current)">测试当前版本</el-button>
        <div class="vl-row" v-if="catalog.canEdit">
          <el-button v-if="current?.draft" :disabled="dirty" @click="test(current, 'draft')"
            >测试草稿</el-button
          >
          <el-button v-if="current?.draft" :disabled="dirty" @click="update(current, 'publish')"
            >发布草稿</el-button
          >
          <el-button type="primary" :loading="saving" @click="save">保存草稿</el-button>
        </div>
      </div>
    </section>
  </div>
  <el-dialog v-model="visible" width="990px" title="提示词版本对比" top="6vh">
    <div v-if="history" class="stack">
      <div class="vl-pair">
        <div v-for="(idx, j) in indices" :key="j" class="stack hint">
          <select v-model="indices[j]" :aria-label="j ? '对比版本' : '基准版本'">
            <option v-for="(v, n) in versions" :value="n" :key="n">{{ v.version }} · {{ status(v) }}</option>
          </select>
          <h3>{{ versions[idx].name }}</h3>
          <div class="wrap" :class="{ changed: j && versions[idx].prompt !== versions[indices[0]].prompt }">
            {{ versions[idx].prompt }}
          </div>
          <div
            class="rule"
            v-for="(values, k) in versions[idx].fields"
            :key="k"
            :class="{ changed: j && String(values) !== String(versions[indices[0]].fields[k]) }"
          >
            <b>{{ k }}</b
            >　{{ values.join(' / ') }}
          </div>
        </div>
      </div>
      <div class="vl-row between">
        <h3>版本历史</h3>
        <el-button v-if="catalog.canEdit && history.enabled && indices[0] !== indices[1]" @click="compareTest"
          >同图测试两个版本</el-button
        >
      </div>
      <div v-for="v in versions" :key="v.version" class="vl-row between rule">
        <span>{{ v.version }} · {{ status(v) }}　{{ v.change || '无变更说明' }}</span
        ><small>{{ v.at }}</small>
        <el-button link v-if="catalog.canEdit && v !== history.draft" type="primary" @click="restore(v)"
          >复制为草稿</el-button
        >
      </div>
    </div>
  </el-dialog>
</template>
<script setup>
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter, onBeforeRouteLeave } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api, clone } from './api'
const props = defineProps({ catalog: Object, prompts: Boolean })
const emit = defineEmits(['reload'])
const route = useRoute(),
  router = useRouter()
const filter = ref(''),
  group = ref(''),
  current = ref(),
  form = ref(),
  baseline = ref(''),
  saving = ref(false)
const history = ref(),
  visible = ref(false),
  indices = ref([0, 0])
const versions = computed(() =>
  history.value ? [...history.value.versions, history.value.draft].filter(Boolean) : [],
)
const isNew = computed(() => !current.value)
const title = (item) => item.active || item.draft
const dirty = computed(() => form.value && JSON.stringify(form.value) !== baseline.value)
const filtered = computed(() =>
  props.catalog.items.filter(
    (i) =>
      (!group.value || title(i).group === group.value) &&
      (title(i).name + i.code).toLowerCase().includes(filter.value.toLowerCase()),
  ),
)
function fill(item, v) {
  current.value = item
  const s = v ||
    item?.draft ||
    item?.active || { code: '', name: '', prompt: '', group: props.catalog.groups[0], fields: {} }
  form.value = {
    code: s.code,
    name: s.name,
    prompt: s.prompt,
    group: s.group,
    change: s === item?.draft ? s.change : '',
    params: Object.entries(s.fields).map(([k, vs]) => [k, vs.join('|')]),
  }
  baseline.value = JSON.stringify(form.value)
}
function discard() {
  return !dirty.value || window.confirm('放弃尚未保存的草稿修改？')
}
onBeforeRouteLeave(discard)
watch(
  () => props.catalog,
  () => {
    if (!props.prompts) return
    const code = current.value?.code || route.query.code
    fill(
      props.catalog.items.find((i) => i.code === code) ||
        (route.query.create && props.catalog.canEdit ? null : props.catalog.items[0]),
    )
  },
  { immediate: true },
)
function select(item) {
  if (discard()) fill(item)
}
function openNew() {
  router.push({ path: '/ai/vl/prompts', query: { create: 1 } })
}
function edit(item) {
  router.push({ path: '/ai/vl/prompts', query: { code: item.code } })
}
function test(item, v, other) {
  router.push({ path: '/ai/vl', query: { code: item.code, version: v, compare: other } })
}
function status(v) {
  return v === history.value.draft
    ? '草稿'
    : v.version === history.value.active?.version
      ? '当前版本'
      : '历史版本'
}
function compareTest() {
  const [a, b] = indices.value.map((i) =>
    versions.value[i] === history.value.draft ? 'draft' : versions.value[i].version,
  )
  test(history.value, a, b)
}
async function compare(item) {
  const { data } = await api.versions(item.code)
  history.value = data
  const last = versions.value.length - 1
  indices.value = [Math.max(0, last - 1), last]
  visible.value = true
}
async function update(item, action, extra = {}) {
  if (
    action !== 'draft' &&
    !(await ElMessageBox.confirm(
      action === 'publish' ? '将此草稿发布为当前版本？历史记录保留原配置。' : '确认更改算法启用状态？',
      '确认操作',
    ).catch(() => false))
  )
    return
  saving.value = true
  try {
    const { data } = await api.edit(item.code, { ...extra, action, revision: item.revision || 0 })
    baseline.value = JSON.stringify(form.value)
    current.value = data
    ElMessage.success('已保存')
    visible.value = false
    emit('reload')
  } finally {
    saving.value = false
  }
}
async function restore(v) {
  if (
    !(await ElMessageBox.confirm(
      '复制 ' + v.version + ' 为新草稿，将覆盖现有草稿，当前版本保持不变。',
      '恢复历史版本',
    ).catch(() => false))
  )
    return
  await update(history.value, 'draft', { ...clone(v), change: '从 ' + v.version + ' 恢复' })
}
function save() {
  const { params, ...data } = form.value
  if (!/^[A-Z][A-Z0-9_]{2,39}$/.test(data.code))
    return ElMessage.warning('编码须以大写字母开头，使用 3–40 位大写字母、数字或下划线')
  const fields = Object.fromEntries(params.map(([k, v]) => [k, v.split('|').map((s) => s.trim())]))
  if (Object.keys(fields).length !== params.length) return ElMessage.warning('参数名重复')
  return update(current.value || data, 'draft', { ...data, fields, create: isNew.value })
}
</script>
<style scoped>
.library {
  display: grid;
  grid-template-columns: 250px minmax(0, 1fr);
  gap: 16px;
  align-items: start;
}
.entries {
  max-height: 70vh;
  overflow: auto;
  gap: 4px;
}
.entries button {
  text-align: left;
  white-space: normal;
  overflow-wrap: anywhere;
  border-color: transparent;
  padding: 10px;
}
.entries small {
  display: block;
}
.changed {
  background: #ddf6ea;
  color: #00684d;
}
@media (max-width: 950px) {
  .library {
    grid-template-columns: 1fr;
  }
  .entries {
    max-height: 155px;
  }
}
</style>
