// Built UI on intercepted request fixtures. Does not contact the deployment.
import assert from 'node:assert/strict'
import path from 'node:path'
const {chromium}=await import(process.env.PLAYWRIGHT_PATH||'playwright')
const dist=path.resolve(process.env.ADMIN_DIST||'dist')
const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH})
const page=await browser.newPage({viewport:{width:1366,height:820},serviceWorkers:'block'})
page.setDefaultTimeout(5000)
const origin='http://sop-cloud.test', errors=[], requests=[]
const station={task:'a'.repeat(32),taskName:'包装 01',device:'d'.repeat(32)}
const task={...station,cycle:'f'.repeat(32),status:'corrected',elapsedMs:25900,created:1700000000,verdict:'confirmed',gapMs:200,mode:'trial',
  reworks:1,version:3,app:'p5-7',caseId:11,eventId:'event',calibration:'1'.repeat(16),
  steps:['box','main','kit','manual','closed','label'].map((key,i)=>({key,state:'done',atMs:1000*i})),
  timeline:[{atMs:9000,message:'配件槽为空'},{atMs:16000,message:'已补装配件包'}],
  issues:[{type:'missing',step:'kit',atMs:9000}]}
const report={rows:[task],stations:[station],stats:{corrected:1},window:1,closed:1,first:0,p50:25900,p95:25900,pending:0,byType:{missing:1}}
const base='/api/ai/projects/7/operations'
const item={id:11,label:'包装齐套 · 漏步',test:true,time:task.created,device:station.device,state:'pending',revision:1}
page.on('pageerror',e=>errors.push(e.message))
await page.route('**/*',async route=>{
  const req=route.request(),url=new URL(req.url()),key=url.pathname
  if(url.origin!==origin)return route.abort()
  if(key.startsWith('/api/')){
    if(req.method()!=='GET')errors.push('unexpected write '+key)
    const data={
      '/api/auth/contexts':{contexts:[{orgId:8,orgTypeName:'企业',orgName:'示例租户'}]},
      '/api/auth/info':{user:{id:2,nickname:'验收'},roles:['owner'],permissions:['*:*:*'],contextOrgId:8},
      '/api/auth/routers':[],
      '/api/ai/projects/accounts':{customers:[{id:8,name:'示例租户',projects:[{id:7,name:'包装作业'}]}]},
      [base+'/events']:{rows:[],supervisor:true,totals:{}},
      [base+'/events/11']:{case:item,history:[]}
    }
    if(key===base+'/sop'){
      requests.push(Object.fromEntries(url.searchParams))
      data[key]=url.searchParams.get('mode')==='test'?report:{window:0,rows:[]}
    }
    return route.fulfill({json:{code:0,data:data[key]}})
  }
  if(req.isNavigationRequest())return route.fulfill({path:path.join(dist,'index.html')})
  if(/^\/assets\/[\w.-]+$/.test(key))return route.fulfill({path:path.join(dist,key)})
  return route.abort()
})
async function shot(name){
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),true)
  if(process.env.SOP_SCREEN_DIR)await page.screenshot({path:path.join(process.env.SOP_SCREEN_DIR,name+'.png'),fullPage:true,animations:'disabled'})
}
try{
  await page.addInitScript(()=>localStorage.setItem('token','fixture'))
  await page.goto(origin+'/ai/events?project=7')
  await page.getByRole('tab',{name:'包装 SOP'}).click()
  await page.getByText('暂无正式包装作业记录。').waitFor()
  await page.getByRole('button',{name:'查看试跑与验收'}).click()
  await page.getByText('0.0%',{exact:true}).waitFor()
  await page.locator('.packing .station').click()
  await page.getByRole('option',{name:'包装 01 · dddddd'}).click()
  await page.locator('.packing .item').waitFor()
  assert.equal(requests.at(-1).station,station.task)
  await page.getByText('补做完成',{exact:true}).first().waitFor()
  await shot('cloud-station')
  await page.locator('.item').getByText('确认异常').waitFor()
  await page.getByRole('button',{name:'时间线'}).click()
  await page.getByText('已补装配件包').waitFor()
  await page.waitForFunction(()=>document.querySelector('.packing .el-drawer')?.getBoundingClientRect().right<=innerWidth+1)
  await shot('cloud-detail')
  await page.getByRole('button',{name:'查看关联告警'}).click()
  await page.locator('.el-drawer:visible').getByText(/包装齐套 · 漏步/).waitFor()
  await page.setViewportSize({width:390,height:830})
  await page.goto(origin+'/ai/events?project=7&tab=sop&mode=test')
  await page.locator('.packing .item').waitFor()
  await shot('cloud-mobile')
  await page.getByRole('button',{name:'时间线'}).scrollIntoViewIfNeeded()
  await shot('cloud-mobile-list')
  assert.equal(requests.at(-1).mode,'test')
  assert.deepEqual(errors,[])
  console.log('SOP cycles passed: empty, trial, station, rate, timeline, linked alert, mobile entry')
}finally{await browser.close()}
