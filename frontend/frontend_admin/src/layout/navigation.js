import { sopMenu } from './customerLinks.js'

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
  if (path === '/ai/projects' && ['3','4'].includes(String(query?.tab))) return path + '?tab=' + query.tab
  if (path === '/ai/training') {
    const tab = training.find(m => m.query.tab === query?.tab)?.query.tab || 'dataset'
    return path + '?tab=' + tab
  }
  if (path.startsWith('/ai/scenarios/')) return '/ai/scenarios'
  return path
}

export function buildNavigation(routers, canListModels, canManageApps = true, canListEdge = false, canListResources = false, customer = false, v5 = null) {
  const available = new Map(leaves(routers).map(m => [m.path, m]))
  // The workshop is a client route. The scenarios page also supports older menu seeds.
  available.delete('/index')
  available.delete(sopMenu.path)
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
  if (vision) for (const suffix of ['algorithms','prompts','history','settings'])
    available.delete('/ai/vl/' + suffix)
  const train = take('/ai/training')
  if (available.has('/ai/pipeline')) {
    if (canManageApps) available.set('/ai/publications', {path:'/ai/publications',name:'应用发布',icon:'Promotion'})
    if (canManageApps) available.set('/ai/applications', { path: '/ai/applications', name: '应用中心', alias: '应用管理', icon: 'Grid' })
    available.set('/ai/pipeline', { ...available.get('/ai/pipeline'), name: '应用编排', alias: '视频分析流水线' })
  }
  const submenu = (key, name, icon, items) => {
    const children = items.filter(Boolean)
    return children.length ? { key, name, icon, children } : null
  }
  const cloud = vision && submenu('vl', '大模型识别', 'Aim', [
    { ...vision, name: '智能分析' },
    ...[['algorithms','算法管理'],['prompts','提示词管理'],['history','分析记录'],['settings','大模型配置']]
      .map(([key,name]) => ({path:'/ai/vl/' + key, name, icon:'Document'}))
  ])
  const trains = train ? training.map(m => ({ ...m, alias: train.name })) : []
  const project = take('/ai/projects') || (train && { path: '/ai/projects', name: '项目中心', icon: 'FolderOpened' })
  const sections = [
    { name: '工作空间', items: [
      { path: '/index', name: '工作台', icon: 'House' },
      project,
      canListResources && {path:'/ai/resources',name:'资源中心',icon:'Files'},
      submenu('data', '数据中心', 'Coin', [trains[1], trains[2]]),
      submenu('models', '模型中心', 'Box', [
        train && {path:'/ai/builds',name:'模型训练与构建',icon:'TrendCharts'},
        take('/ai/model'), take('/ai/model/convert'), take('/ai/image', shortcuts[0]), trains[0], trains[3],
      ]),
      submenu('apps', '应用中心', 'Grid', [
        take('/ai/applications'), take('/ai/pipeline'), take('/ai/publications'), take('/ai/pipeline/metrics'),
      ]),
    ] },
    { name: '交付与运维', items: [
      submenu('devices', '设备中心', 'Monitor', [
        canListEdge && { path:'/ai/edge-devices', name:'边缘设备', icon:'Monitor' },
        canListEdge && {path:'/ai/edge-tasks', name:'边缘任务', icon:'Cpu'}, take('/camera'), take('/camera/wall', shortcuts[3]), take('/ai/alert')]),
      canListEdge ? submenu('licenses', '授权中心', 'Key', [
        { path:'/ai/edge-licenses', name:'账户授权', icon:'Key' },
        project && { ...project, query:{tab:'4'}, name:'资产共享授权', icon:'Share' },
      ]) : project && { ...project, query:{tab:'4'}, name:'授权中心', alias:'项目资产共享授权', icon:'Key' },
      canListEdge ? submenu('edgeDelivery','部署中心','Promotion',[
        {path:'/ai/edge-deploy',name:'应用下发',icon:'Promotion'},
        project && canManageApps && {...project,query:{tab:'3'},name:'项目应用部署',icon:'Monitor'},
      ]) : project && canManageApps && { ...project, query:{tab:'3'}, name:'部署中心', alias:'项目应用部署', icon:'Promotion' },
    ] },
  ]
  const extensions = [
      canListModels && { path: '/ai/workshop', name: '算法工坊', icon: 'Grid' },
      cloud,
      group('vision', '图像与视频', 'Picture', [
        '/ai/video', '/ai/camera', '/ai/imgcls', '/ai/livecls', '/ai/segment', '/ai/inpaint',
      ]),
      group('tracking', '目标与行为', 'View', [
        '/ai/track', '/ai/face', '/ai/reid', '/ai/mtmc', '/ai/pose', '/ai/handpose', '/ai/fall', '/ai/absence', '/ai/vehicle',
      ]),
      group('documents', '文本与文档', 'Document', [
        '/ai/ocr', '/ai/paddleocr', '/ai/table', '/ai/text', '/ai/generate', '/ai/ner', '/ai/qa',
      ]),
      group('speech', '语音与数字人', 'Microphone', ['/ai/asr', '/ai/tts', '/ai/talker', '/ai/moss-live']),
      group('scenes', '行业场景', 'Collection', [
        '/ai/scenarios', '/ai/defect', '/ai/offshore-fire', '/ai/water', '/ai/badminton', '/ai/radar',
      ]),
  ]
  const system = group('system', '系统管理', 'Setting', [...available.keys()].filter(p => p.startsWith('/system/')))
  sections.push({name:'更多', items:[
    submenu('extensions', '扩展中心', 'Connection', [...extensions, ...available.values()]), system
  ]})
  if (canListEdge && customer) {
    // Reuse only role-filtered items. Cloud-only cameras remain separate from box status.
    const workspace = sections[0].items
    const [devices, licenses, delivery] = sections[1].items
    const [boxes, status, ...monitoring] = devices.children
    const [account, grants] = licenses.children
    const [install, compute] = delivery.children
    const apps = workspace.find(item => item?.key === 'apps')
    const data = workspace.find(item => item?.key === 'data')
    const models = workspace.find(item => item?.key === 'models')
    const resources = workspace.find(item => item?.path === '/ai/resources')
    const cloudOnly = submenu('cloud', '云端算力与监控', 'Monitor', [
      compute && { ...compute, name:'云端算力部署', alias:compute.name },
      ...monitoring.map(item => ({ ...item, name:'云端' + item.name }))
    ])
    const more = sections[2]
    if (cloudOnly) {
      const extras = more.items.find(item => item?.key === 'extensions')
      if (extras) extras.children.unshift(cloudOnly)
      else more.items.unshift(submenu('extensions', '扩展中心', 'Connection', [cloudOnly]))
    }
    sections.splice(0, 2, {name:'工作空间', items:[
      { ...workspace[0], name:'首页', alias:'工作台' },
      submenu('apps', '应用', 'Grid', [
        { ...install, name:'下发到盒子', alias:'应用下发 现成应用' }, ...(apps?.children || [])
      ]),
      submenu('training', '训练与数据', 'Coin', [
        resources, ...(data?.children || []), ...(models?.children || []), project, grants
      ]),
      submenu('devices', '盒子', 'Monitor', [
        { ...boxes, name:'盒子管理', alias:'设备激活 边缘设备' },
        { ...status, name:'任务状态', alias:'边缘任务 摄像头' }
      ]),
      { ...account, name:'套餐与用量', alias:'账户授权 激活套餐 续费' }
    ]})
  }
  if (v5 && canListEdge) {
    const first = sections[0].items
    const market = {path:'/ai/market',name:'应用商城与质量',icon:'Shop',alias:'智能标注 评测 上架'}
    const health = {path:'/ai/fleet-health',name:'设备健康与安装',icon:'FirstAidKit',alias:'设备自检 兼容性 升级'}
    if (customer) {
      first.find(s=>s?.key==='apps').children.unshift(market)
      first.find(s=>s?.key==='devices').children.push(health)
    } else {
      first.splice(1,0,market)
      sections[1].items[0].children.push(health)
    }
    if (v5.events) first.splice(1,0,{path:'/ai/events',name:'事件中心',icon:'Bell',alias:'告警 站内消息 样本回流'})
  }
  if (v5?.sop) sections[0].items.splice(1, 0, sopMenu)
  if (v5?.quality && !canListEdge) sections[0].items.push({path:'/ai/market',name:'应用与质量',icon:'Shop'})
  if (v5?.contracts) sections[0].items.push({path:'/ai/contracts',name:'合同与对账',icon:'Tickets'})
  return sections.map(s => ({ ...s, items: s.items.filter(Boolean) })).filter(s => s.items.length)
}

export function navigationEntries(sections) {
  function flatten(items, group, parents = []) {
    return items.flatMap(m => m.children
      ? flatten(m.children, m.name, [...parents, m.key])
      : [{ ...m, parents, parent: parents.at(-1), group }])
  }
  return sections.flatMap(section => flatten(section.items, section.name))
}

export function searchNavigation(entries, input) {
  const term = input.trim().toLowerCase()
  return entries.filter(entry => [entry.name, entry.alias, entry.group].some(
    value => value?.toLowerCase().includes(term)
  ))
}
