<template>
  <div class="q-metrics">
    <span v-for="k in keys" :key="k"><strong>{{ format(k, data[k]) }}</strong>{{ metricNames[k] }}</span>
  </div>
</template>
<script setup>
import {computed} from 'vue'
import {format,metricNames} from './metrics'
const props=defineProps({data:Object})
const keys=computed(()=>['events','missed','recall','false','falsePerDay','p95','hours','cameras','offlineSeconds',
  ...(props.data.segments?['segments','emptySegments','mae','wrongDirection']:[])])
</script>
