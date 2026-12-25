// Run from frontend_admin. Compare old route declarations and resolve every menu target.
import { execFileSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import assert from 'node:assert/strict'
import { activeMenuKey, buildNavigation, navigationEntries } from '../src/layout/navigation.js'
import { createScenarioRouteRecords, createLegacyScenarioRedirectRecords } from '../src/views/ai/scenarios/scenarioState.js'

const baseline = '73a9f0f'
const previous = file => execFileSync('git',['show',baseline+':frontend/frontend_admin/src/'+file],{encoding:'utf8'})
const router = previous('router/index.js')
const declarations = code => code.split('router.beforeEach')[0]
assert.equal(declarations(router),declarations(readFileSync('src/router/index.js','utf8')))
assert.equal(previous('views/ai/scenarios/scenarioState.js'),readFileSync('src/views/ai/scenarios/scenarioState.js','utf8'))
const old = [...router.matchAll(/path: '((?:ai|camera|system|index)[^']*)',\s*name:\s*'[^']+'[\s\S]*?meta:\s*\{\s*title:\s*'([^']+)'/g)]
  .map(([,key,name]) => ({path:'/'+key,name}))
old.push({path:'/ai/vl',name:'大模型识别'})
const sections = buildNavigation(old,true,true)
const entries = navigationEntries(sections)
const destinations = new Set(entries.map(activeMenuKey))
assert.equal(destinations.size,entries.length)
const paths = [...router.matchAll(/path: '((?:ai|camera|system|index)[^']*)'/g)].map(m => '/'+m[1])
assert.deepEqual(new Set(old.map(row => row.path)),new Set(paths))
for (const {path} of old) assert.ok(entries.some(e => e.path === path),path)
const centers = new Map(sections.flatMap(s => s.items.map(m => [m.key || activeMenuKey(m),m.name])))
const groups = createScenarioRouteRecords(null)
const redirects = createLegacyScenarioRedirectRecords()
const groupPaths = new Set(groups.map(g => '/' + g.path))
console.log('# 旧入口与新导航对照\n')
console.log('基于 73a9f0f。使用完整模拟菜单核对路由、跳转和查询参数。实际入口仍按后台权限过滤。场景子页通过扩展中心访问。此表不代表已运行每种算法。\n')
console.log('|原功能|链接|新入口|\n|---|---|---|')
for (const item of entries) {
  const target = activeMenuKey(item)
  const label = old.find(o => o.path === item.path)?.name || item.name
  const center = centers.get(item.parents[0] || target)
  assert.ok(center,target)
  console.log('|'+label+'|'+target+'|'+[...new Set([center,item.name])].join(' / ')+'|')
}
console.log('\n训练页无参数时打开数据集。车辆追踪和人员离岗保留原跳转。登录、注册和根目录跳转保留。\n')
console.log('|场景|入口|\n|---|---|')
for (const g of groups) console.log('|'+g.meta.title+'|/'+g.path+'|')
console.log('\n|旧场景链接|兼容跳转|\n|---|---|')
for (const r of redirects) {
  const next = r.redirect({query:{source:'test'}})
  assert.ok(groupPaths.has(next.path))
  assert.equal(next.query.source,'test')
  console.log('|/'+r.path+'|'+next.path+'?model='+next.query.model+'|')
}
console.error({menus:entries.length,groups:groups.length,redirects:redirects.length})
