import { ref, watch } from 'vue'
import { useUserStore } from '../../../store/user'

// Avoid the HTTP/1.1 connection cap for large layouts. Each part is an independent JPEG.
export function useGrid(signature) {
  const frames = ref({}),
    failure = ref(false)
  const user = useUserStore()
  watch(
    signature,
    (key, _, cleanup) => {
      frames.value = {}
      failure.value = false
      if (!key) return
      const controller = new AbortController()
      const signal = controller.signal
      let timer
      cleanup(() => {
        controller.abort()
        clearTimeout(timer)
      })
      async function start() {
        try {
          const headers = { Authorization: 'Bearer ' + user.token, 'Content-Type': 'application/json' }
          if (user.contextOrgId) headers['X-Org-Id'] = String(user.contextOrgId)
          const response = await fetch('/api/camera/wall/grid', {
            method: 'POST',
            headers,
            signal,
            body: key,
          })
          if (!response.ok) throw Error('监控连接失败')
          const reader = response.body.getReader()
          const decoder = new TextDecoder()
          let buffer = ''
          while (!signal.aborted) {
            const { done, value } = await reader.read()
            if (done) break
            failure.value = false
            const parts = (buffer + decoder.decode(value, { stream: true })).split('\n')
            buffer = parts.pop()
            for (const line of parts) {
              const i = line.indexOf(':')
              if (i > 0)
                frames.value[line.slice(0, i)] = {
                  url: 'data:image/jpeg;base64,' + line.slice(i + 1),
                  at: Date.now(),
                }
            }
          }
        } catch {
          /* 单格状态显示故障，退出或切页不重连 */
        }
        if (!signal.aborted) {
          failure.value = true
          if (JSON.parse(key).reconnect) timer = setTimeout(start, 4000)
        }
      }
      start()
    },
    { immediate: true },
  )
  return { frames, failure }
}
