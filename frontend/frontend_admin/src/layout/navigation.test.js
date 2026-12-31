import test from 'node:test'
import assert from 'node:assert/strict'
import { customerLinks } from './customerLinks.js'
import { activeMenuKey, buildNavigation, menuLinks, navigationEntries, searchNavigation } from './navigation.js'

const tree = [
  { path: '/ai', children: [
    { path: 'vision', children: [
      { path: '/ai/image', name: '图片检测' },
      { path: '/ai/ocr', name: '文字识别 OCR' },
      { path: '/ai/handpose', name: '手势识别' },
    ] },
    { path: 'training', name: '模型训练' },
  ] },
  { path: '/camera/wall', name: '监控墙' },
  { path: 'system', children: [{ path: 'role', name: '角色管理' }] },
  { path: '/local', children: [{ path: 'report', name: '自定义统计' }] },
]
const links = (items, permission = false) => navigationEntries(buildNavigation(items, permission))

test('application management follows the editor menu and stays independently searchable', () => {
  const entries = links([{ path: '/ai/pipeline', name: '视频分析流水线' }])
  assert.equal(searchNavigation(entries, '应用发布')[0].path, '/ai/publications')
  assert.equal(searchNavigation(entries, '应用管理')[0].path, '/ai/applications')
  assert.equal(searchNavigation(entries, '应用编排')[0].path, '/ai/pipeline')
  assert.equal(links(tree).some(e => e.path === '/ai/applications'), false)
  assert.equal(navigationEntries(buildNavigation([{path:'/ai/pipeline'}], false, false))
    .some(e => e.path === '/ai/applications'), false)
})

test('only permitted links and nonempty sections remain for restricted roles', () => {
  assert.deepEqual(links([]).map(x => x.path), ['/index'])
  assert.deepEqual(links([], true).map(x => x.path), ['/index', '/ai/workshop', '/ai/scenarios'])
  const sections = buildNavigation([tree[2]], false)
  assert.deepEqual(sections.map(s => s.name), ['工作空间', '更多'])
  assert.deepEqual(navigationEntries(sections).map(m => m.path), ['/index', '/system/role'])
})

test('preserve absolute, relative, custom and duplicate server destinations exactly once', () => {
  const entries = links([...tree, tree[1], { name: '场景', path: '/ai/scenarios' }], true)
  assert.deepEqual(new Set(entries.map(m => m.path)),
    new Set(['/index', '/ai/workshop', '/ai/scenarios', '/ai/projects', '/ai/builds', ...menuLinks(tree).map(m => m.path)]))
  assert.equal(entries.length, new Set(entries.map(activeMenuKey)).size)
  assert.equal(entries.find(x => x.path === '/local/report').name, '自定义统计')
  assert.equal(entries.find(x => x.path === '/ai/scenarios').name, '场景')
  assert.equal(activeMenuKey({ path: '/ai/scenarios/demo' }), '/ai/scenarios')
})

test('training links share a permission and keep their tab active across deep links', () => {
  const entries = links(tree).filter(e => e.path === '/ai/training')
  assert.deepEqual(entries.map(e => e.query.tab), ['dataset', 'annotate', 'guide', 'job'])
  assert.equal(activeMenuKey({ path: '/ai/training' }), activeMenuKey(entries[0]))
  assert.equal(activeMenuKey({ path: '/ai/training', query: { tab: 'job', jobId: 42 } }), activeMenuKey(entries[3]))
  assert.equal(links([tree[1]], true).some(m => ['/ai/training','/ai/builds'].includes(m.path)), false)
})

test('search accepts familiar names, category and lowercase acronyms', () => {
  const matches = term => searchNavigation(links(tree), term).map(m => m.name)
  assert.deepEqual(matches('图片检测'), ['模型测试'])
  assert.deepEqual(matches('监控墙'), ['实时监控'])
  assert.deepEqual(matches('目标与行为'), ['手势识别'])
  assert.deepEqual(matches(' ocr '), ['文字识别 OCR'])
  assert.deepEqual(matches('用户管理'), [])
})

test('cloud analysis stays separate and follows its own permission', () => {
  const local = links(tree)
  assert.ok(!local.some(e => e.path.startsWith('/ai/vl')))
  const entries = links([...tree,{path:'/ai/vl',name:'大模型识别'}])
  assert.equal(entries.filter(e => e.group==='大模型识别').length,5)
  assert.equal(entries.find(e=>e.path==='/ai/image').group,'模型中心')
})

test('the ten centers preserve permission-filtered destinations and project shortcuts', () => {
  const sections = buildNavigation([...tree, { path:'/ai/pipeline' }], true)
  assert.deepEqual(sections.flatMap(s => s.items.map(m => m.name)), [
    '工作台', '项目中心', '数据中心', '模型中心', '应用中心',
    '设备中心', '授权中心', '部署中心', '扩展中心', '系统管理'
  ])
  const entries = navigationEntries(sections)
  for (const [name, tab] of [['部署中心', '3'], ['授权中心', '4']]) {
    assert.equal(activeMenuKey(entries.find(m => m.name === name)), '/ai/projects?tab=' + tab)
  }
  assert.deepEqual(entries.find(m => m.path === '/ai/ocr').parents, ['extensions','documents'])
  assert.equal(links([tree[2]]).some(m => m.path === '/ai/projects'), false)
})

test('edge permission adds device licensing separately from asset sharing', () => {
  const paths = allowed => navigationEntries(buildNavigation(tree, true, true, allowed)).map(activeMenuKey)
  for (const path of ['/ai/edge-devices', '/ai/edge-licenses']) {
    assert.equal(paths(false).includes(path), false)
    assert.equal(paths(true).includes(path), true)
  }
  assert.ok(paths(true).includes('/ai/projects?tab=4'))
})

test('customer workspace simplifies navigation and preserves cloud-only extensions and search', () => {
  const routers = [...tree, { path:'/ai/pipeline' }, {path:'/camera', name:'摄像头管理'}]
  const oldEntries = navigationEntries(buildNavigation(routers, true, true, true, true))
  const sections = buildNavigation(routers, true, true, true, true, true)
  assert.deepEqual(sections[0].items.map(item => item.name), ['首页','应用','训练与数据','盒子','套餐与用量'])
  const items = navigationEntries(sections)
  assert.deepEqual(items.map(activeMenuKey).sort(), oldEntries.map(activeMenuKey).sort())
  assert.equal(searchNavigation(items, '账户授权')[0].path, '/ai/edge-licenses')
  assert.equal(items.find(item => item.path === '/camera').group, '云端算力与监控')
  assert.equal(items.find(item => item.path === '/ai/edge-tasks').name, '任务状态')
  const limited = navigationEntries(buildNavigation([], false, false, true, false, true))
  assert.deepEqual(limited.map(i => i.path), ['/index','/ai/edge-deploy','/ai/edge-devices','/ai/edge-tasks','/ai/edge-licenses'])
})

test('SOP has a single top-level link regardless of legacy menu seeds', () => {
  const legacy = [...tree, {path:'/ai/sop', name:'旧工位报表'}]
  for (const customer of [false, true]) {
    for (const events of [false, true]) {
      const entries = navigationEntries(buildNavigation(legacy,true,true,true,true,customer,{sop:true,events}))
      const matches = entries.filter(m => m.path === '/ai/sop')
      assert.equal(matches.length, 1)
      assert.equal(matches[0].name, 'SOP')
      assert.deepEqual(matches[0].parents, [])
      assert.equal(searchNavigation(entries,'工位')[0], matches[0])
      assert.equal(activeMenuKey(matches[0]), activeMenuKey({path:'/ai/sop',query:{project:'1', mode:'test'}}))
    }
  }
  assert.equal(links(legacy).some(m => m.path === '/ai/sop'), false)
})

test('the SOP customer menu follows its own feature, activation and reset checks', () => {
  const names = (features, more={}) => customerLinks({features, ...more}).filter(m=>m.path==='/ai/sop').map(m=>m.name)
  assert.deepEqual(names(['events']), [])
  assert.deepEqual(names(['sop']), ['SOP'])
  assert.deepEqual(names(['sop','events'], {manager:true}), ['SOP'])
  assert.deepEqual(names(['sop'], {enabled:false}), [])
  assert.deepEqual(names(['sop'], {reset:true}), [])
})
