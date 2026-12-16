import { useRoute } from 'vue-router'
import { watch } from 'vue'
import { ElMessage } from 'element-plus'

// Apply a workshop deep link once, after the task-specific options have loaded.
// Keep subsequent manual selections and the original default for normal navigation.
export function useWorkshopSelection(rows, selected, onChange) {
  const route = useRoute()
  const requested = Number(route.query.modelId)
  if (!Number.isSafeInteger(requested) || requested < 1) return
  const stop = watch(rows, list => {
    if (!list.length) return
    stop()
    const row = list.find(m => Number(m.id) === requested)
    selected.value = row?.id ?? null
    if (row) onChange?.(row.id)
    else ElMessage.warning('当前测试页不支持所选模型，请重新选择')
  }, { flush:'post' })
}
