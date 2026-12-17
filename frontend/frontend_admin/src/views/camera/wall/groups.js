import { ElMessageBox, ElMessage } from 'element-plus'
import { cameraApi } from '../../../api/camera'

export async function moveGroup(ids, path = '') {
  const choice = await ElMessageBox.prompt(
    '用 / 分隔层级，留空移回未分组。修改将对全部用户生效。',
    '移动 ' + ids.length + ' 个机位',
    {
      inputValue: path,
      inputPlaceholder: '例如 码头/东侧',
      confirmButtonText: '确定',
      cancelButtonText: '取消',
    },
  ).catch(() => null)
  if (!choice) return false
  await cameraApi.group(ids, choice.value || '')
  ElMessage.success('分组已更新')
  return true
}

export function groupPaths(paths) {
  return [...new Set(paths.flatMap((path) => path.split('/').map((_, i, a) => a.slice(0, i + 1).join('/'))))]
}

export function treeOf(cameras, search) {
  const root = []
  const folders = new Map()
  for (const c of cameras) {
    const group = c.group || '未分组'
    if (!(group + '/' + c.name).toLowerCase().includes(search.trim().toLowerCase())) continue
    let children = root,
      path = ''
    for (const part of group.split('/')) {
      path += '/' + part
      if (!folders.has(path)) {
        const folder = { key: path, label: part, children: [], count: 0 }
        folders.set(path, folder)
        children.push(folder)
      }
      const folder = folders.get(path)
      folder.count++
      children = folder.children
    }
    children.push({ key: c.id, label: c.name, camera: c })
  }
  return root
}
