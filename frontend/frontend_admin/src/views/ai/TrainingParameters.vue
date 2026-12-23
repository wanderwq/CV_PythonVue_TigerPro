<template>
  <div class="parameter-groups">
    <section v-for="group in groups" :key="group.title">
      <h4>{{ group.title }}</h4>
      <dl>
        <div v-for="[key, label] in group.items" :key="key">
          <dt :title="key">{{ label }}</dt>
          <dd>{{ display(key, values[key]) }}</dd>
        </div>
      </dl>
    </section>
    <p v-if="!groups.length">未记录训练参数</p>
  </div>
</template>

<script setup>
import { computed } from 'vue'

const props = defineProps({ values: Object })
const fields = [
  ['训练配置', { imgsz:'输入宽度 / 尺寸', height:'输入高度', batch:'Batch', device:'设备', workers:'加载进程',
    patience:'早停耐心值', freeze:'冻结层数', resumeEpoch:'续训起点', seed:'随机种子', amp:'混合精度' }],
  ['优化策略', { optimizer:'优化器', lr0:'初始学习率', box_lr:'框回归学习率', lrf:'末轮学习率系数',
    weight_decay:'权重衰减', warmup_epochs:'预热轮数', cos_lr:'余弦退火' }],
  ['数据增强', { mosaic:'Mosaic', close_mosaic:'最后停用 Mosaic 轮数', mixup:'MixUp', copy_paste:'复制粘贴',
    scale:'缩放幅度', translate:'平移幅度', fliplr:'水平翻转', flipud:'垂直翻转', degrees:'旋转角度',
    hsv_h:'色调', hsv_s:'饱和度', hsv_v:'亮度', perspective:'透视', shear:'错切', erasing:'随机擦除' }]
]
const groups = computed(() => fields.map(([title, labels]) => ({
  title, items: Object.entries(labels).filter(([key]) => props.values?.[key] != null)
})).filter(group => group.items.length))
function display(key, value) {
  if (typeof value === 'boolean') return value ? '开启' : '关闭'
  if (key === 'device' && /^\d+$/.test(value)) return 'GPU ' + value
  return value
}
</script>

<style scoped>
.parameter-groups { color:#213c59; font-size:13px; margin:12px 0 }
h4 { margin:12px 0 6px; font-size:14px }
dl { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(190px,100%),1fr)); gap:1px;
  border:1px solid #e3eaf3; border-radius:8px; overflow:hidden; background:#e3eaf3; margin:0 }
dl div { display:flex; flex-wrap:wrap; justify-content:space-between; gap:5px; padding:9px 11px; background:#f7faff }
dt { color:#516782 }
dd { margin:0; font-weight:600; font-variant-numeric:tabular-nums; overflow-wrap:anywhere }
</style>
