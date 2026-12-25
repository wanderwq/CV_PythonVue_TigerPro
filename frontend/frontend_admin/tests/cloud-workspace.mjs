// Intercept all browser traffic. No HTTP server, accounts, devices or active workers.
import assert from 'node:assert/strict'
import path from 'node:path'
const { chromium } = await import(process.env.PLAYWRIGHT_PATH || 'playwright')
const dist = path.resolve(process.env.ADMIN_DIST || 'dist')
const browser = await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH})
const page = await browser.newPage({viewport:{width:1380,height:900},serviceWorkers:'block'})
page.setDefaultTimeout(5000)
const writes = [], errors = []
let restricted = false
page.on('pageerror', e => errors.push(e.message))
const contexts = ['北方制造','南方装备'].map((orgName,i)=>({orgId:i+1,orgTypeName:'企业',orgName}))
const menus = ['ai/training','ai/model','ai/pipeline','ai/ocr','camera','system/user'].map(
  (p,i) => ({path:'/'+p,name:['模型训练','模型库','应用编排','文字识别','摄像头管理','用户管理'][i]}))
const origin = 'http://workspace.test'
await page.route('**/*', async route => {
  const req = route.request(), url = new URL(req.url()), key = url.pathname
  if (url.origin !== origin) return route.abort()
  if (key.startsWith('/api/')) {
    if (req.method() !== 'GET') writes.push(key)
    const org = Number(req.headers()['x-org-id'] || 1)
    const project = {org,id:org,name:org === 1 ? '指示灯状态检测' : '焊接质量复核',manage:true,members:[]}
    const data = {
      '/api/auth/contexts':{contexts},
      '/api/auth/info':{user:{id:3,nickname:'项目经理'},roles:restricted ? ['viewer'] : ['admin'],permissions:restricted ? [] : ['*:*:*'],contextOrgId:org},
      '/api/auth/routers':restricted ? [] : menus,
      '/api/ai/model':{total:2,rows:[
        {category:'工业检测',task:'object-detection',status:'0',filePath:'sample'},
        {category:'质量复核',task:'image-classification',status:'0',filePath:'sample'},
      ]},
      '/api/ai/training/datasets':{total:1,rows:[{id:org,name:'样本复核'}]},
      '/api/ai/training/jobs':{total:1,rows:[{id:org,jobName:'目标检测训练',datasetName:'样本复核',
        totalEpochs:60,currentEpoch:36,status:'running'}]},
      '/api/ai/projects':[project],
      ['/api/ai/projects/'+org]:{project,assets:[],jobs:[],activity:[],grants:[]},
      ['/api/ai/projects/'+org+'/member-options']:[{id:4,name:'本组织测试成员'}],
      ['/api/ai/projects/'+org+'/applications']:{versions:[],bindings:[],applications:[],cameras:[]}
    }[key] ?? {rows:[],total:0}
    return route.fulfill({json:{code:0,data}})
  }
  if (req.isNavigationRequest()) return route.fulfill({path:path.join(dist,'index.html')})
  if (/^\/assets\/[\w.-]+$/.test(key)) return route.fulfill({path:path.join(dist,key)})
  return route.abort()
})
const shot = async name => {
  if (process.env.P01_SCREENSHOTS)
    await page.screenshot({path:path.join(process.env.P01_SCREENSHOTS,'p1-'+name+'.png'),animations:'disabled'})
}
try {
  await page.goto(origin+'/login')
  await page.locator('.login-root').waitFor()
  await shot('login')
  await page.evaluate(()=>localStorage.setItem('token','fixture'))
  await page.goto(origin+'/index')
  await page.getByText('指示灯状态检测',{exact:true}).waitFor()
  await shot('desk')
  await page.getByLabel('切换到暗色').click()
  await page.locator('html.dark').waitFor()
  await page.getByRole('link',{name:'新建项目'}).click()
  await page.locator('.el-message-box input').fill('取消后不应写入')
  await page.locator('.el-message-box button').filter({hasText:/取\s*消/}).click()
  assert.equal(await page.locator('.steps button').count(),3)
  for (const i of [1,2,0]) {
    const step = page.locator('.steps button').nth(i)
    await step.click()
    assert.equal(await step.getAttribute('aria-current'),'step')
  }
  await shot('project')
  await page.locator('.projects nav button').filter({hasText:'共享授权'}).click()
  await page.getByRole('button',{name:'设置项目成员'}).click()
  await page.locator('.el-dialog .el-select').click()
  await page.getByRole('option',{name:/本组织测试成员/}).click()
  await page.keyboard.press('Escape')
  await page.locator('.el-dialog__headerbtn').first().click()
  await page.locator('.context-field').click()
  await page.getByRole('option',{name:/南方装备/}).click()
  await page.getByText('焊接质量复核',{exact:true}).waitFor()
  assert.equal(await page.getByText('指示灯状态检测').count(),0)
  await page.locator('.el-sub-menu__title').filter({hasText:'扩展中心'}).click()
  await page.getByText('文本与文档',{exact:true}).first().waitFor()
  await page.setViewportSize({width:390,height:844})
  await shot('phone')
  await page.goto(origin+'/ai/projects?project=1')
  await page.locator('.projects .el-empty').waitFor()
  assert.equal(await page.locator('.projects .steps').count(),0)
  assert.equal(await page.getByText('指示灯状态检测').count(),0)
  restricted = true
  await page.goto(origin+'/ai/projects?project=2')
  await page.locator('.desk').waitFor()
  assert.equal(new URL(page.url()).pathname,'/index')
  assert.equal(await page.locator('.projects-home').count(),0)
  assert.deepEqual(writes,[])
  assert.deepEqual(errors,[])
  console.log('Cloud workspace OK')
} catch (err) {
  console.error(page.url(),errors,(await page.locator('body').innerText()).slice(0,480))
  throw err
} finally { await browser.close() }
