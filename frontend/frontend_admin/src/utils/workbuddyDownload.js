import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import request from '../api/request'

export const skillVersion = '2.3'
export const downloading = ref(false)

export async function downloadSkill() {
  if (downloading.value) return
  downloading.value = true
  try {
    const blob = await request.get(`/auth/downloads/workbuddy/${skillVersion}`, { responseType: 'blob' })
    if (blob.type !== 'application/zip' || !blob.size) {
      ElMessage.error('平台未返回有效的接入包，请联系管理员')
      return
    }
    const link = document.createElement('a')
    const url = URL.createObjectURL(blob)
    link.href = url
    link.download = `ai-platform-workbuddy-${skillVersion}.zip`
    document.body.appendChild(link)
    link.click()
    link.remove()
    setTimeout(() => URL.revokeObjectURL(url), 30000)
  } catch {
    // The shared request interceptor displays the server error.
  } finally {
    downloading.value = false
  }
}
