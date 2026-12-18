import test from 'node:test'
import assert from 'node:assert/strict'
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
  assert.deepEqual(sections.map(s => s.name), ['常用功能', '运行管理'])
  assert.deepEqual(navigationEntries(sections).map(m => m.path), ['/index', '/system/role'])
})

test('preserve absolute, relative, custom and duplicate server destinations exactly once', () => {
  const entries = links([...tree, tree[1], { name: '场景', path: '/ai/scenarios' }], true)
  assert.deepEqual(new Set(entries.map(m => m.path)),
    new Set(['/index', '/ai/workshop', '/ai/scenarios', '/ai/projects', ...menuLinks(tree).map(m => m.path)]))
  assert.equal(entries.length, new Set(entries.map(activeMenuKey)).size)
  assert.equal(entries.find(x => x.path === '/local/report').name, '自定义统计')
  assert.equal(entries.find(x => x.path === '/ai/scenarios').name, '场景')
  assert.equal(activeMenuKey({ path: '/ai/scenarios/demo' }), '/ai/scenarios')
})

test('training links share a permission and keep their tab active across deep links', () => {
  const entries = links(tree).filter(e => e.path === '/ai/training')
  assert.deepEqual(entries.map(e => e.query.tab), ['guide', 'dataset', 'annotate', 'job'])
  assert.equal(activeMenuKey({ path: '/ai/training' }), activeMenuKey(entries[1]))
  assert.equal(activeMenuKey({ path: '/ai/training', query: { tab: 'job', jobId: 42 } }), activeMenuKey(entries[3]))
  assert.equal(links([tree[1]], true).some(m => m.path === '/ai/training'), false)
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
  assert.equal(entries.find(e=>e.path==='/ai/image').group,'小模型识别')
})
