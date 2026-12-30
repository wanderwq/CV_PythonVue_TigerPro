<template>
  <div class="packing">
    <header>
      <h3>包装齐套 SOP</h3>
      <el-tag :type="locked ? 'info' : 'primary'" effect="plain">{{locked ? '只读' : '工序配置'}}</el-tag>
    </header>
    <p>单相机、单工位，每轮处理一件。槽位和出件区在盒端标定。补做保留原异常，无法确认时交班组长复核。</p>
    <RecipeSteps :model-value="modelValue" :sources="sources" :locked="locked" @update:model-value="emit('update:modelValue',$event)"/>
    <template v-if="!modelValue.parts">
    <ol aria-label="工序预览">
      <li v-for="step in flow" :key="step">{{step}}</li>
    </ol>
    <div class="choices">
      <label>配件与说明书
        <el-select aria-label="配件与说明书顺序" :model-value="modelValue.order" :disabled="locked" @change="set('order', $event)">
          <el-option value="either" label="两项可交换顺序"/>
          <el-option value="kit-first" label="先放配件，再放说明书"/>
          <el-option value="manual-first" label="先放说明书，再放配件"/>
        </el-select>
      </label>
      <el-checkbox :model-value="modelValue.optionalManual" :disabled="locked" @change="set('optionalManual', $event)">说明书可选</el-checkbox>
    </div>
    <h4>绑定模型类别</h4>
    <p>请逐项核对模型标签。空槽须有可见的独立类别，画面遮挡或未检出目标不能直接认定缺件。</p>
    <div class="mapping">
      <label v-for="[key,title] in roles" :key="key">
        {{title}}
        <span v-if="locked" class="fixed">{{modelValue.labels[key] || '未选择'}}</span>
        <el-select v-else :aria-label="title+'类别'" filterable clearable :model-value="modelValue.labels[key]"
          :class="{missing: !labels.includes(modelValue.labels[key])}" placeholder="选择类别"
          @change="assign(key, $event || '')">
          <el-option v-for="label in labels" :key="label" :value="label" :label="label"
            :disabled="modelValue.labels[key] !== label && assigned.has(label)"/>
        </el-select>
      </label>
    </div>
    <p v-if="mappingError" role="alert" class="fault">{{mappingError}} 可先保存草稿，映射完整后再预检。</p>
    </template>
    <h4>采样与提醒</h4>
    <div class="timing">
      <label>最低帧率（帧/秒）
        <el-select aria-label="最低采样频率" :model-value="modelValue.minFps" :disabled="locked" @change="set('minFps',$event)">
          <el-option v-for="n in [5,2,1]" :key="n" :value="n" :label="String(n)"/>
        </el-select>
      </label>
      <label v-for="[k,title,low,high] in timeFields" :key="k">
        {{title}}
        <el-input-number :aria-label="title" :model-value="modelValue[k]" :min="low" :max="high" :precision="0"
          :disabled="locked" controls-position="right" @update:model-value="set(k,$event)"/>
      </label>
    </div>
    <p>盒端须满足最低帧率。请根据最短可见动作调整稳定时长，单步或整轮超时均会提醒。</p>
    <TraceReview :project="project" :spec="modelValue"/>
    <details v-if="!modelValue.parts">
      <summary>核对现场处理方式</summary>
      <ul>
        <li>{{modelValue.order==='either' ? '主件放好后，配件和说明书可任意先后放入。' :
          modelValue.order==='kit-first' ? '主件放好后，配件应先于说明书放入。' : '主件放好后，说明书应先于配件放入。'}}</li>
        <li>合盖前核对主件、配件包{{modelValue.optionalManual ? '。不放说明书也允许合盖。' : '和说明书。'}}若必需槽位明确为空，现场提示补做。</li>
        <li>同一箱重开后需重新检查、合盖、贴标。只有出件并恢复空台才结算，不重复计产。</li>
      </ul>
    </details>
  </div>
</template>

<script setup>
import RecipeSteps from './RecipeSteps.vue'
import TraceReview from './TraceReview.vue'
import {computed} from 'vue'
import {mapIssue, roles, sequence, timeFields} from './packingSop.js'
const props = defineProps({
  modelValue: {type: Object, required: true},
  labels: {type: Array, required: true},
  project: [String,Number], sources: Array,
  locked: Boolean
})
const emit = defineEmits(['update:modelValue'])
const flow = computed(() => sequence(props.modelValue))
const assigned = computed(() => new Set(Object.values(props.modelValue.labels)))
const mappingError = computed(() => mapIssue(props.modelValue,props.labels))
function set(key, value) {
  if (!props.locked) emit('update:modelValue', {...props.modelValue, [key]:value})
}
function assign(key, value) {
  set('labels', {...props.modelValue.labels, [key]:value})
}
</script>

<style scoped>
.packing{color:var(--el-text-color-primary);padding:0 0 17px;border-bottom:1px solid var(--el-border-color-light);margin-bottom:18px}
header,.choices,ol{display:flex;flex-wrap:wrap;gap:12px;align-items:center}
h3,h4{margin:0;font-size:17px}h4{font-size:14px;margin-top:18px}
ol{list-style:none;padding:12px 15px;gap:8px;background:var(--el-fill-color-light);border-radius:8px}
ol li{display:flex;align-items:center;gap:8px;font-size:13px;line-height:1.65;font-weight:600}
ol li:not(:last-child):after{content:'›';font-size:16px;color:var(--el-color-primary)}
p,ul{font-size:13px;color:var(--el-text-color-secondary);line-height:1.7;margin:7px 0}
summary{cursor:pointer;color:var(--el-color-primary);font-size:13px}
.choices{gap:10px 22px;align-items:flex-end}.choices label:not(.el-checkbox){flex:0 1 255px}
.mapping,.timing{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(max(150px,22%),100%),1fr));gap:12px;margin-top:10px}
label:not(.el-checkbox){display:grid;gap:5px;min-width:0;font-size:13px;line-height:1.55;color:var(--el-text-color-regular)}
label .el-input-number,label .el-select{width:100%;min-width:0}
.fixed{font-weight:600;color:var(--el-text-color-primary);overflow-wrap:anywhere}
.missing :deep(.el-select__wrapper){box-shadow:0 0 0 1px var(--el-color-warning) inset}
p.fault{color:var(--el-color-warning-dark-2)}
</style>
