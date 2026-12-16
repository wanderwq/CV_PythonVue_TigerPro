// Build quick links from the same permission-filtered routes as the sidebar.
export function menuLinks(items, parent = '') {
  return items.flatMap(item => {
    const path = item.path?.startsWith('/') ? item.path : (parent + '/' + item.path).replace(/\/+/g, '/')
    return item.children?.length ? menuLinks(item.children, path) : [{ path, name: item.name }]
  })
}

export const shortcuts = [
  { path: '/ai/image', name: '模型测试', icon: 'Aim' },
  { path: '/ai/training', query: { tab: 'annotate' }, name: '数据标注', icon: 'EditPen' },
  { path: '/ai/training', query: { tab: 'job' }, name: '训练任务', icon: 'TrendCharts' },
  { path: '/camera/wall', name: '实时监控', icon: 'VideoCamera' },
]
