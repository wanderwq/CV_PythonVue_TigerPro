// Always start with the server's role-filtered tree. Children can use relative paths.
function leaves(items, parent = '') {
  return items.flatMap(item => {
    const path = item.path?.startsWith('/') ? item.path : (parent + '/' + (item.path || '')).replace(/\/+/g, '/')
    return item.children?.length ? leaves(item.children, path) : [{ path, name: item.name, icon: item.icon }]
  })
}

export function menuLinks(items, parent = '') {
  return leaves(items, parent).map(({ path, name }) => ({ path, name }))
}

export const shortcuts = [
  { path: '/ai/image', name: '模型测试', icon: 'Aim' },
  { path: '/ai/training', query: { tab: 'annotate' }, name: '数据标注', icon: 'EditPen' },
  { path: '/ai/training', query: { tab: 'job' }, name: '训练任务', icon: 'TrendCharts' },
  { path: '/camera/wall', name: '实时监控', icon: 'VideoCamera' },
]

const training = [
  { path: '/ai/training', query: { tab: 'guide' }, name: '训练向导', icon: 'Guide' },
  { path: '/ai/training', query: { tab: 'dataset' }, name: '数据集管理', icon: 'FolderOpened' },
  shortcuts[1], shortcuts[2],
]

export function activeMenuKey({ path, query }) {
  if (path === '/ai/training') {
    const tab = training.find(m => m.query.tab === query?.tab)?.query.tab || 'dataset'
    return path + '?tab=' + tab
  }
  if (path.startsWith('/ai/scenarios/')) return '/ai/scenarios'
  return path
}

export function buildNavigation(routers, canListModels, canManageApps = true) {
  const available = new Map(leaves(routers).map(m => [m.path, m]))
  // The workshop is a client route. The scenarios page also supports older menu seeds.
  available.delete('/index')
  available.delete('/ai/workshop')
  if (canListModels && !available.has('/ai/scenarios')) {
    available.set('/ai/scenarios', { name: '生产模型场景', icon: 'Grid', path: '/ai/scenarios' })
  }
  function take(path, shortcut) {
    const item = available.get(path)
    if (!item) return
    available.delete(path)
    return shortcut ? { ...shortcut, alias: item.name } : item
  }
  function group(id, name, icon, paths) {
    const children = paths.map(path => take(path)).filter(Boolean)
    if (children.length) return { key: id, name, icon, children }
  }
  const vision = take('/ai/vl')
  const train = take('/ai/training')
  if (available.has('/ai/pipeline')) {
    if (canManageApps) available.set('/ai/applications', { path: '/ai/applications', name: '应用管理', icon: 'Grid' })
    available.set('/ai/pipeline', { ...available.get('/ai/pipeline'), name: '应用编排', alias: '视频分析流水线' })
  }
  const sections = [
    { name: '常用功能', items: [
      { path: '/index', name: '工作台', icon: 'House' },
      take('/camera/wall', shortcuts[3]),
    ] },
    { name: '小模型识别', items: [
      canListModels && { path: '/ai/workshop', name: '算法工坊', icon: 'Grid' },
      take('/ai/image', shortcuts[0]),
      train && { path: '/ai/projects', name: '项目中心', icon: 'FolderOpened' },
      group('models', '模型管理', 'Files', ['/ai/model', '/ai/model/convert']),
      ...(train ? training.map(m => ({ ...m, alias: train.name })) : []),
    ] },
    { name: '大模型识别', items: vision ? [
      { ...vision, name: '智能分析', icon: 'Aim' },
      { path: '/ai/vl/algorithms', name: '算法管理', icon: 'Grid' },
      { path: '/ai/vl/prompts', name: '提示词管理', icon: 'EditPen' },
      { path: '/ai/vl/history', name: '分析记录', icon: 'Timer' },
      { path: '/ai/vl/settings', name: '大模型配置', icon: 'Setting' },
    ] : [] },
    { name: '智能应用', items: [
      take('/ai/applications'),
      group('vision', '图像与视频', 'Picture', [
        '/ai/video', '/ai/camera', '/ai/imgcls', '/ai/livecls', '/ai/segment', '/ai/inpaint',
      ]),
      group('tracking', '目标与行为', 'View', [
        '/ai/track', '/ai/face', '/ai/reid', '/ai/mtmc', '/ai/pose', '/ai/handpose', '/ai/fall',
      ]),
      group('documents', '文本与文档', 'Document', [
        '/ai/ocr', '/ai/paddleocr', '/ai/table', '/ai/text', '/ai/generate', '/ai/ner', '/ai/qa',
      ]),
      group('speech', '语音与数字人', 'Microphone', ['/ai/asr', '/ai/tts', '/ai/talker', '/ai/moss-live']),
      group('scenes', '行业场景', 'Collection', [
        '/ai/scenarios', '/ai/defect', '/ai/offshore-fire', '/ai/water', '/ai/badminton', '/ai/radar',
      ]),
      group('pipeline', 'EVA 流水编排', 'Share', ['/ai/pipeline', '/ai/pipeline/metrics']),
    ] },
    { name: '运行管理', items: [
      take('/camera'), take('/ai/alert'),
      group('system', '系统管理', 'Setting', [...available.keys()].filter(p => p.startsWith('/system/'))),
    ] },
  ]
  // Retain newly configured or custom destinations without duplicating known links.
  if (available.size) sections.push({ name: '其他功能', items: [...available.values()] })
  return sections.map(s => ({ ...s, items: s.items.filter(Boolean) })).filter(s => s.items.length)
}

export function navigationEntries(sections) {
  return sections.flatMap(section => section.items.flatMap(m =>
    m.children
      ? m.children.map(child => ({ ...child, parent: m.key, group: m.name }))
      : [{ ...m, group: section.name }]
  ))
}

export function searchNavigation(entries, input) {
  const term = input.trim().toLowerCase()
  return entries.filter(entry => [entry.name, entry.alias, entry.group].some(
    value => value?.toLowerCase().includes(term)
  ))
}
