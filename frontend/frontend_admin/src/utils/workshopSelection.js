import { useRoute } from 'vue-router'
import { watch, onMounted, nextTick } from 'vue'
import { ElMessage } from 'element-plus'

// Only an explicit click transfers a sample. A copied URL cannot trigger inference.
let pending
export function stageSample(id, data) {
  const token = crypto.getRandomValues(new Uint32Array(2)).join('-')
  pending = { id, token, data }
  setTimeout(() => { if (pending?.token === token) pending = undefined }, 60000)
  return token
}
function consume(route) {
  if (!pending || pending.id !== Number(route.query.modelId) || pending.token !== route.query.sample) return
  const { data } = pending
  pending = undefined
  return data
}

// For single-model pages without a model selector.
export function useWorkshopSample(apply) {
  const route = useRoute()
  onMounted(() => {
    const data = consume(route)
    if (data) apply(data)
  })
}

// Apply a workshop deep link once, after the task-specific options have loaded.
// Keep subsequent manual selections and the original default for normal navigation.
export function useWorkshopSelection(rows, selected, onChange, apply) {
  const route = useRoute()
  const requested = Number(route.query.modelId)
  if (!Number.isSafeInteger(requested) || requested < 1) return
  const stop = watch(rows, async list => {
    if (!list.length) return
    stop()
    const row = list.find(m => Number(m.id) === requested)
    selected.value = row?.id ?? null
    if (!row) return ElMessage.warning('当前测试页不支持所选模型，请重新选择')
    onChange?.(row.id)
    const data = consume(route)
    if (data && apply) {
      await nextTick()
      if (selected.value === row.id) await apply(data)
    }
  }, { flush:'post' })
}
