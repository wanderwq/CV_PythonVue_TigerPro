// Serve the built UI entirely from disk. The browser cannot contact any real service.
import assert from 'node:assert/strict'
import path from 'node:path'
import {presetFields} from '../src/views/ai/pipeline/authoring.js'
const {chromium}=await import(process.env.PLAYWRIGHT_PATH||'playwright')
const dist=path.resolve(process.env.ADMIN_DIST||'dist')
const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH})
const page=await browser.newPage({viewport:{width:1366,height:768},serviceWorkers:'block'})
page.setDefaultTimeout(5500)
const origin='http://wizard.test', errors=[]
const project={org:8,id:7,name:'入口值守',manage:true,members:[]}
const model={id:4,build:13,version:1,labels:['人员'],input:[640,640]}
const fields={Confidence:{Min:1,Max:100,Default:50,Editable:true},Interval:{Min:0,Max:86400,Default:30,Editable:true},
  Region:{Default:'full',Options:['full','left','polygon'],Editable:true}}
const data={id:9,name:'入口样本',version:1,classes:['人员'],counts:{train:24,val:6}}
const run={id:13,created:new Date().toISOString(),plan:{data,device:'cpu',epochs:3,target:'BM1684X'},
  state:'ready',epoch:3,evidence:{release:4,version:1,family:'入口',bmodel:'checked',images:6,map50:0.64,input:[640,640],output:[1,5,8400],maxAbsDiff:0.001,bytes:10}}
const dag={projectId:7,nodes:['source.rtsp','detect.yolo','logic.alert','sink.db','sink.overlay']
  .map((type,index)=>({id:'n'+index,type,config:index===1?{releaseId:4,conf:.5}:index===0?{cameraId:1}:{},position:{x:index*240,y:130},custom:'intact'})),
  edges:[['n0','n1'],['n1','n2'],['n2','n3'],['n2','n4']],custom:'retain'}
const versions=[]
const publication='/api/ai/projects/7/publications'
let checked,advancedDag,trainingRequest,wizard={generation:0,value:null}
page.on('console',msg=>{if(msg.type()==='error') errors.push(msg.text())})
page.on('pageerror',e=>errors.push(e.message))
await page.route('**/*',async route=>{
  const req=route.request(),url=new URL(req.url()),key=url.pathname
  if(url.origin!==origin)return route.abort()
  if(key.startsWith('/api/')){
    let result={
      '/api/auth/contexts':{contexts:[{orgId:8,orgName:'示例租户'}]},
      '/api/auth/info':{user:{id:2,nickname:'客户'},roles:['owner'],permissions:['*:*:*'],contextOrgId:8},
      '/api/auth/routers':[],
      '/api/ai/projects':[project],'/api/ai/projects/7':{project,assets:[]},
      '/api/ai/projects/publication-projects':[project],
      '/api/ai/projects/7/builds/quality/9':{images:30,boxes:30,errors:0,total:0,files:[]},
      '/api/ai/projects/7/builds':{datasets:[data],runs:[run],weights:[],onnx:[]},
      '/api/ai/projects/accounts/8/0':{Limits:{Hours:10},Hours:1},
      '/api/ai/pipeline/12':{dag,name:'聚集提醒',currentVersion:1,versionId:19,chip:'BM1684X'},
      '/api/ai/pipeline/12/versions':versions.map(v=>({...v,dag:advancedDag||dag})),
      '/api/ai/projects/7/builds/quality/9/train/0':{name:'test.png',width:100,height:100,jpeg:'',total:1,
        boxes:[{className:'人员',cx:.5,cy:.5,w:.5,h:.5}]},
      [publication]:{models:[model],versions,direct:false,wizard}
    }[key]??{rows:[],total:0}
    if(key==='/api/ai/projects/7/builds'&&req.method()==='POST'){
      trainingRequest=req.postDataJSON()
      result=run
    }
    if(key===publication+'/wizard'){
      const body=req.postDataJSON()
      assert.equal(body.generation,wizard.generation)
      wizard={generation:wizard.generation+1,value:body.value}
      result=wizard
    }
    if(key===publication+'/indicator'){
      assert.equal(req.postDataJSON().wizardGeneration,wizard.generation)
      wizard={generation:wizard.generation+1,value:null}
      const submitted=req.postDataJSON()
      assert.equal(submitted.model,4)
      assert.equal(submitted.preset,'crowd')
      versions.unshift({id:19,name:submitted.name,active:true,app:12,version:1,generation:1,fields:presetFields(fields,submitted.preset)})
      result=19
    }
    if(key.endsWith('/draft')){
      const payload=req.postDataJSON()
      assert.equal(payload.generation,versions[0].generation)
      versions[0].fields=payload.fields
      result={generation:++versions[0].generation}
    }
    if(key==='/api/ai/pipeline/preview'){
      result={width:100,height:100,boxes:[0,1,2].map(id=>({classId:id,bbox:[10,10,20,20],confidence:.91}))}
    }
    if(key==='/api/ai/pipeline/12'&&req.method()==='PUT'){
      assert.equal(req.postDataJSON().sourceVersion,19)
      advancedDag=req.postDataJSON().dag
      versions.unshift({...versions[0],id:20,version:2})
      result={versionId:20}
    }
    if(key.endsWith('/check')){
      checked=req.postDataJSON().fields
      result={manifest:{dependencies:[model],graph:dag,models:['M'],chip:'BM1684X',app:'p5-12'},issues:[],digest:'frozen'}
    }
    return route.fulfill({json:{code:0,data:result}})
  }
  if(req.isNavigationRequest())return route.fulfill({path:path.join(dist,'index.html')})
  if(/^\/assets\/[\w.-]+$/.test(key))return route.fulfill({path:path.join(dist,key)})
  return route.abort()
})
try{
  await page.addInitScript(()=>localStorage.setItem('token','fixture'))
  await page.goto(origin+'/ai/builds?project=404')
  await page.getByText(/请在上方选择项目/).waitFor()
  await page.goto(origin+'/ai/builds?project=7&dataset=404')
  await page.getByText(/所选数据版本已失效/).waitFor()
  assert.equal(await page.getByRole('button',{name:'核对并开始训练'}).isDisabled(),true)
  await page.goto(origin+'/ai/builds?project=7&run=404')
  await page.getByText(/此训练记录已失效/).waitFor()
  assert.equal(await page.locator('.el-drawer:visible').count(),0)
  await page.goto(origin+'/ai/builds?project=7&run=13')
  await page.locator('.el-drawer .sample-check').waitFor()
  assert.equal(await page.locator('.located[data-run="13"]').count(),1)
  await page.goto(origin+'/ai/builds?project=7&dataset=9')
  await page.getByText('预览图片和标注框').click()
  await page.locator('.samples svg rect').waitFor()
  await page.getByText('预览图片和标注框').click()
  await page.getByText('核对并开始训练').click()
  await page.locator('.el-message-box button.el-button--primary').click()
  await page.locator('.runs:focus').waitFor()
  assert.equal(trainingRequest.dataset,9)
  assert.equal(trainingRequest.device,'cpu')
  const pos=await page.locator('.runs article').boundingBox()
  assert.ok(pos.y>64&&pos.y+pos.height<=768)
  await page.getByText('看效果与详情').click()
  await page.locator('.el-drawer .sample-check').waitFor()
  assert.equal(await page.locator('.el-drawer .sample-check').count(),1)
  await page.keyboard.press('Escape')
  await page.getByText('用这个模型制作应用').click()
  await page.locator('.goals button').filter({hasText:'聚集提醒'}).click()
  await page.getByText('向导已保存到当前项目').waitFor()
  assert.equal(wizard.value.preset,'crowd')
  await page.evaluate(()=>sessionStorage.clear())
  await page.goto(origin+'/ai/publications?project=7')
  const resume=page.getByRole('button',{name:'继续制作'})
  await resume.click()
  await page.getByRole('button',{name:/下一步/}).click()
  await page.getByText('预检通过',{exact:true}).waitFor()
  assert.equal(checked.Advanced.Mode.Default,3)
  assert.equal(checked.Advanced.MinObjects.Default,3)
  await page.locator('.rules summary').click()
  await page.locator('.rules input[type=file]').setInputFiles([1,2].map(i=>({name:i+'.png',mimeType:'image/png',buffer:Buffer.from('mock')})))
  await page.getByText(/已检测 2 帧，1 帧触发告警/).waitFor()
  const timeline=page.locator('.rules .el-table')
  await timeline.getByText('2.png',{exact:true}).click()
  await page.getByText('原始检测框 · 2.png',{exact:true}).waitFor({timeout:1800})
  await timeline.getByText('1.png',{exact:true}).click()
  await page.getByText('原始检测框 · 1.png',{exact:true}).waitFor({timeout:1800})
  await page.getByText('模拟现场多边形').click()
  const canvas=page.locator('.sample svg')
  await canvas.scrollIntoViewIfNeeded()
  const bounds=await canvas.boundingBox()
  for(const [x,y] of [[-.35,.15],[.35,.15],[.35,.8],[-.35,.8]]){
    const side=Math.min(bounds.width,bounds.height)
    await canvas.click({position:{x:bounds.width/2+side*x,y:bounds.height/2+side*(y-.5)}})
  }
  assert.equal(await canvas.locator('circle').count(),4)
  await page.locator('.rules .el-table').waitFor()
  await page.locator('.rules .el-table__expand-icon').first().click()
  await page.getByText(/类别过滤|事件记录 · n3/).first().waitFor()
  const confidence=page.locator('table input[aria-label*="置信度"]').first()
  await confidence.fill('101')
  await confidence.blur()
  await page.getByText('定位错误字段').click()
  assert.ok(await confidence.evaluate(el=>el===document.activeElement))
  await confidence.fill('61')
  await confidence.blur()
  await page.getByText('参数已自动保存到项目').waitFor()
  assert.equal(versions[0].fields.Confidence.Default,61)
  await page.evaluate(()=>sessionStorage.clear())
  await page.reload()
  await page.getByText('预检通过',{exact:true}).waitFor()
  assert.equal(checked.Advanced.Mode.Default,3)
  await page.locator('tr[data-field="Interval"] input').first().focus()
  await page.getByText('高级节点编排',{exact:true}).click()
  await page.locator('.application-name').fill('入口聚集提醒')
  assert.equal(new URL(page.url()).searchParams.get('node'),'n2')
  await page.setViewportSize({width:390,height:780})
  await page.locator('.compact-advice').waitFor()
  await page.waitForFunction(()=>{
    const inspector=document.querySelector('.inspector').getBoundingClientRect()
    const nodes=[...document.querySelectorAll('.vue-flow__node')].map(n=>n.getBoundingClientRect())
    return nodes.length===5&&nodes.every(n=>n.x>=0&&n.right<=390&&n.bottom<=inspector.top)
  },null,{timeout:3000})
  const closeAction=await page.getByTitle('关闭应用配置',{exact:true}).boundingBox()
  assert.ok(closeAction.x+closeAction.width<=390)
  await page.setViewportSize({width:1366,height:768})
  await page.getByText('保存并返回向导',{exact:true}).click()
  await page.getByText('预检通过',{exact:true}).waitFor()
  assert.equal(checked.Advanced.Mode.Default,3)
  assert.equal(advancedDag.custom,'retain')
  assert.equal(checked.Confidence.Default,61)
  assert.equal(advancedDag.nodes[1].custom,'intact')
  assert.equal(new URL(page.url()).searchParams.get('version'),'20')
  await page.setViewportSize({width:390,height:780})
  await page.getByRole('button',{name:'用模板制作'}).click()
  await page.locator('.goals').waitFor()
  assert.equal(await page.evaluate(()=>document.body.scrollWidth<=390),true)
  assert.deepEqual(errors,[])
  console.log('Wizard, draft restoration, advanced round-trip, version scoping and mobile width passed')
}catch(err){
  console.error(page.url(),errors,(await page.locator('body').innerText()).slice(-1000))
  throw err
}finally{await browser.close()}
