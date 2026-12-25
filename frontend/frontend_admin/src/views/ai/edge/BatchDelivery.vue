<template>
  <el-dialog model-value title="批量下发应用" width="min(820px,95vw)" :show-close="!busy"
             :close-on-click-modal="false" @close="!busy && emit('close')">
    <p>{{ context }} · 在线模拟下发，每批最多 16 台。离线交付请使用单台下发。</p>
    <template v-if="!preview">
      <div class="choices">
        <el-select v-model="version" placeholder="选择应用版本" :disabled="busy" @change="reset">
          <el-option v-for="a in state.Apps" :key="key(a)" :value="key(a)"
                     :label="(a.Sample?'[示例] ':a.Policy?'[定向] ':'')+a.Name+' · V'+a.Version"/>
        </el-select>
        <el-select v-model="group" clearable placeholder="全部分组" :disabled="busy" @change="reset">
          <el-option v-for="g in groups" :key="g" :value="g" :label="g"/>
        </el-select>
      </div>
      <p v-if="selected">模型依赖 · {{selected.Models.join('、')}}</p>
      <div class="controls">
        <el-checkbox :disabled="busy||!selected" :model-value="all" :indeterminate="!!count&&!all" @change="toggleAll">
          选择当前分组（{{count}} / {{devices.length}}）
        </el-checkbox>
        <div>统一分配 <el-input-number size="small" v-model="streams" :min="1" :max="16" :precision="0" :disabled="busy"/>
          <el-button link type="primary" :disabled="busy||!count||!streams" @click="applyAll">应用到所选</el-button>
        </div>
      </div>
      <el-table :data="devices" max-height="340">
        <el-table-column label="设备 / 分组" min-width="185"><template #default="{row}">
          <el-checkbox v-model="choice[row.ID]" :disabled="busy||!selected||(!choice[row.ID]&&count>=16)">{{row.Name}} · {{row.Group}}</el-checkbox>
        </template></el-table-column>
        <el-table-column label="芯片" prop="Chip" width="116"/>
        <el-table-column label="已分配" min-width="120"><template #default="{row}">
          {{ current(row)?'V'+current(row).Version+' · '+current(row).Streams+' 路':'未安装' }}
        </template></el-table-column>
        <el-table-column label="目标路数" min-width="154"><template #default="{row}">
          <el-input-number v-if="choice[row.ID]" v-model="requested[row.ID]" :min="current(row)?.Streams||1" :max="row.Capacity"
                           :precision="0" size="small" :disabled="busy"/>
          <span v-else class="hint">勾选设备后设置</span>
        </template></el-table-column>
      </el-table>
      <p>按表格顺序核对。额度不足或版本不符的设备会跳过。切换应用或分组会重置选择。</p>
    </template>
    <template v-else>
      <h3>{{ selected.Name }} · V{{selected.Version}}</h3>
      <div class="summary">
        <b>可下发 {{preview.Count}} 台，跳过 {{preview.Rows.length-preview.Count}} 台</b>
        <span>预留后剩余 {{remaining('Streams')}} 路，{{remaining('Models')}} 个模型</span>
      </div>
      <p>新增 {{preview.Delta.Streams}} 路应用授权，{{preview.Delta.Models}} 个模型授权。确认后只下发通过核对的设备。</p>
      <el-table :data="preview.Rows" max-height="355">
        <el-table-column label="设备" prop="Name" min-width="110"/>
        <el-table-column label="路数变化" width="96"><template #default="{row}">{{row.Current}} → {{row.Streams}}</template></el-table-column>
        <el-table-column label="模型授权" min-width="180"><template #default="{row}">
          <template v-if="row.Accepted">
            <div v-if="row.Added.length">新增 · {{row.Added.join('、')}}</div>
            <div v-if="row.Covered.length">复用 · {{row.Covered.join('、')}}</div>
          </template><span v-else>—</span>
        </template></el-table-column>
        <el-table-column label="核对结果" min-width="170"><template #default="{row}">
          <el-tag v-if="row.Accepted" type="success">可下发</el-tag>
          <span v-else class="skip">跳过 · {{row.Reason}}</span>
        </template></el-table-column>
      </el-table>
    </template>
    <template #footer>
      <el-button :disabled="busy" @click="preview?emit('back'):emit('close')">{{preview?'返回调整':'取消'}}</el-button>
      <el-button v-if="preview" type="primary" :loading="busy" :disabled="!preview.Count"
                 @click="submit(true)">确认下发 {{preview.Count}} 台</el-button>
      <el-button v-else type="primary" :loading="busy" :disabled="!ready" @click="submit(false)">核对额度</el-button>
    </template>
  </el-dialog>
</template>
<script setup>
import {computed,ref} from 'vue'
import {key,makeRequest} from './catalog.js'
const props=defineProps({state:Object,preview:Object,busy:Boolean,context:String})
const emit=defineEmits(['send','close','back'])
const version=ref(''),group=ref(''),choice=ref({}),requested=ref({}),streams=ref(1)
const groups=computed(()=>[...new Set(props.state.Boxes.map(b=>b.Group))])
const devices=computed(()=>props.state.Boxes.filter(b=>!group.value||group.value===b.Group))
const selected=computed(()=>props.state.Apps.find(a=>key(a)===version.value))
const current=d=>d.Apps[selected.value?.ID]
const checked=computed(()=>devices.value.filter(d=>choice.value[d.ID]))
const count=computed(()=>checked.value.length)
const all=computed(()=>count.value>0 && count.value===Math.min(16,devices.value.length))
const ready=computed(()=>selected.value&&count.value>0&&checked.value.every(d=>requested.value[d.ID]>0))
function reset(){
  choice.value={}
  requested.value=Object.fromEntries(devices.value.map(d=>[d.ID,current(d)?.Streams||1]))
}
function toggleAll(flag){choice.value=Object.fromEntries(devices.value.slice(0,16).map(d=>[d.ID,flag]))}
function applyAll(){
  for(const d of checked.value)requested.value[d.ID]=Math.max(current(d)?.Streams||1,streams.value)
}
function remaining(k){return props.state.Limits[k]<0?'无限制':props.state.Limits[k]-props.preview.Held[k]}
function submit(commit){
  if(!ready.value||props.busy)return
  emit('send',{Action:commit?'batch':'batchEstimate',Revision:props.state.Revision,Request:makeRequest(),
    App:{ID:selected.value.ID,Version:selected.value.Version},
    Targets:checked.value.map(d=>({Device:d.ID,Streams:requested.value[d.ID]}))})
}
</script>
<style scoped>
.choices{display:grid;grid-template-columns:3fr 2fr;gap:12px}
.controls,.summary{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin:16px 0}
.summary{padding:14px;border-radius:8px;background:var(--el-color-primary-light-9);color:var(--el-color-primary)}
p{line-height:1.6;color:var(--el-text-color-secondary);font-size:13px}
.hint{color:var(--el-text-color-secondary);font-size:12px}
.skip{color:var(--el-color-warning-dark-2)}
.el-input-number{width:114px}
</style>
