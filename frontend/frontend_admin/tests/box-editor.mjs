// With Playwright available: node --test tests/box-editor.mjs
import test from 'node:test'
import assert from 'node:assert/strict'
import { chromium } from 'playwright'
import { createServer } from 'vite'

test('edit and review boxes with isolated, in-memory annotation requests', async t => {
  const server = await createServer({ server: { host: '127.0.0.1', port: 0 } })
  t.after(() => server.close())
  await server.listen()
  const browser = await chromium.launch({ executablePath: process.env.BROWSER_PATH })
  t.after(() => browser.close())
  const page = await browser.newPage({ viewport: { width: 1320, height: 860 } })
  const errors = []
  page.on('pageerror', e => errors.push(e.message))
  page.setDefaultTimeout(8000)
  const classNames = ['未戴安全帽', '佩戴安全帽']
  const boxes = [
    { classId: 0, cx: .3, cy: .34, w: .19, h: .17 },
    { classId: 1, cx: .65, cy: .55, w: .25, h: .25 },
  ]
  const samples = Array.from({ length: 55 }, (_, i) => ({
    stem: 'train:h' + i, name: '训练/h' + i + '.jpg', boxCount: 2, annotated: true, split: 'train',
    review: [1,5,51].includes(i) ? { priority: i === 1, resolved: i === 5, reason: '检查头部', version: 1 } : null,
  }))
  const writes = []
  await page.route(url => url.pathname.startsWith('/api/'), route => {
    const req = route.request()
    const path = new URL(req.url()).pathname
    const reply = data => route.fulfill({ json: { code: 0, data } })
    if (path.endsWith('/samples')) return reply({ samples, dataset: { classNames } })
    if (path.includes('/image/')) return route.fulfill({
      contentType: 'image/svg+xml',
      body: '<svg xmlns="http://www.w3.org/2000/svg" width="800" height="600"><rect width="800" height="600" fill="lightblue"/></svg>',
    })
    if (path.includes('/labels/') && req.method() === 'GET') return reply({ boxes })
    if (path.includes('/labels/') && req.method() === 'PUT') {
      writes.push(req.postDataJSON().boxes)
      return reply({ boxCount: writes.at(-1).length })
    }
    if (path.includes('/reviews/') && req.method() === 'PUT') return reply(req.postDataJSON())
    errors.push(req.method() + ' ' + path)
    return route.abort()
  })
  await page.goto(server.resolvedUrls.local[0] + 'tests/box-editor.html')
  const button = name => page.getByRole('button', { name, exact: true })
  const click = name => button(name).click()
  const drag = async (x, y, dx, dy) => {
    await page.mouse.move(x, y)
    await page.mouse.down()
    await page.mouse.move(x + dx, y + dy, { steps: 5 })
    await page.mouse.up()
  }
  const all = page.locator('.bbox')
  const first = all.first()
  await first.waitFor()
  const origin = await first.boundingBox()
  const x = origin.x + origin.width/2, y = origin.y + origin.height/2
  await drag(x, y, 24, 15)
  assert.ok(Math.abs((await first.boundingBox()).x - origin.x - 24) < .2)
  assert.equal(await page.locator('[data-handle]').count(), 8)
  for (const side of ['nw', 'n', 'ne', 'e', 'se', 's', 'sw', 'w']) {
    const handle = await page.locator('[data-handle=' + side + ']').boundingBox()
    const before = await first.boundingBox()
    await drag(handle.x + 4, handle.y + 4, 6, 7)
    assert.notDeepEqual(await first.boundingBox(), before)
    await page.keyboard.press('Control+z')
    assert.deepEqual(await first.boundingBox(), before)
  }
  await click('撤销')
  assert.deepEqual(await first.boundingBox(), origin)
  await click('重做')
  // Draw inside another box, then select the obscured object via the side list.
  await page.keyboard.down('Shift')
  await drag(x + 16, y + 5, 18, 15)
  await page.keyboard.up('Shift')
  assert.equal(await all.count(), 3)
  await page.locator('.objects button').first().click()
  assert.ok(await first.evaluate(el => el.classList.contains('selected')))
  await click('撤销')
  assert.equal(await all.count(), 2)
  await first.click({ button: 'right' })
  await page.locator('.popup').getByText('佩戴安全帽').click()
  await page.locator('.objects button').last().click()
  await page.locator('.change .el-select').click()
  await page.getByRole('option', { name: '未戴安全帽' }).click()
  await all.last().click({ button: 'right' })
  await page.locator('.popup .danger').click()
  assert.equal(await all.count(), 1)
  await click('撤销')
  await click('清空本图')
  await click('取消')
  assert.equal(await all.count(), 2)
  await click('清空本图')
  await click('确认清空')
  assert.equal(await all.count(), 0)
  assert.equal(writes.length, 0)
  await click('撤销')
  await page.mouse.move(x, y)
  await page.mouse.wheel(0, -140)
  await page.locator('.zoom').getByText(/132%/).waitFor()
  const sheet = page.locator('.sheet')
  const prior = await sheet.boundingBox()
  await page.keyboard.down('Space')
  await drag(x, y, -20, -22)
  await page.keyboard.up('Space')
  const r = await sheet.boundingBox()
  assert.ok(r.y < prior.y)
  await drag(r.x + r.width*.58, r.y + r.height*.25, -40, 26)
  assert.equal(await all.count(), 3)
  await page.keyboard.press('Backspace')
  assert.equal(await all.count(), 2)
  await page.keyboard.press('Control+z')
  assert.equal(await button('下一张存疑').isDisabled(), true)
  await click('保存标注')
  await page.getByText('有未保存的修改').waitFor({ state: 'hidden' })
  assert.equal(writes.length, 1)
  assert.deepEqual(writes[0].map(b => b.classId), [1,0,0])
  assert.ok(Math.abs(writes[0][2].w * r.width - 40) < 1)
  await click('下一张存疑')
  await page.locator('.review-detail').getByText('训练/h1.jpg').waitFor()
  assert.equal(await button('撤销').isDisabled(), true)
  await click('下一张存疑')
  await page.locator('.review-detail').getByText('训练/h51.jpg').waitFor()
  await click('处理复核')
  await page.getByRole('dialog').getByText('已复核').click()
  await click('保存复核')
  await page.locator('.review-detail').getByText('训练/h1.jpg').waitFor()
  assert.equal(await button('下一张存疑').isDisabled(), true)
  assert.equal(writes.length, 1)
  assert.deepEqual(errors, [])
})

test('belt reference is adjustable without saving labels or filtering foreign objects', async t => {
  const server = await createServer({ server: { host: '127.0.0.1', port: 0 } })
  t.after(() => server.close())
  await server.listen()
  const browser = await chromium.launch({ executablePath: process.env.BROWSER_PATH })
  t.after(() => browser.close())
  const page = await browser.newPage()
  page.setDefaultTimeout(7000)
  const writes = []
  const boxes = [0, 1].map(classId => ({ classId, cx: .5, cy: .5, w: .21, h: .1 }))
  const sample = { stem: 'train:c1', name: 'c1.jpg', split: 'train', belt: [0,.3,.7,1,.1,.9],
    review: { version: 1, reason: '核查', priority: true, resolved: false } }
  let beltRule = { percent: 30, version: 0 }
  await page.route(url => url.pathname.startsWith('/api/'), route => {
    const req = route.request()
    const path = new URL(req.url()).pathname
    const reply = data => route.fulfill({ json: { code: 0, data } })
    if (req.method() !== 'GET') writes.push([path,req.postDataJSON()])
    if (path.endsWith('/samples')) return reply({ samples: [sample], beltRule,
      reviewOnly: true, dataset: { classNames: ['煤块候选', '外来物'] } })
    if (path.includes('/image/')) return route.fulfill({ contentType: 'image/svg+xml',
      body: '<svg xmlns="http://www.w3.org/2000/svg" width="416" height="416"/>' })
    if (path.includes('/labels/')) return reply({ boxes })
    if (path.endsWith('/belt-rule')) {
      beltRule = { version: 1, percent: req.postDataJSON().percent }
      return reply(beltRule)
    }
    return route.abort()
  })
  await page.goto(server.resolvedUrls.local[0] + 'tests/box-editor.html')
  await page.getByText(/35.00% · 达到参考值/).waitFor()
  await page.getByText(/外来物 · 不限占比/).waitFor()
  assert.equal(await page.locator('.belt-overlay line').count(), 3)
  await page.getByRole('spinbutton').fill('40')
  await page.getByRole('spinbutton').press('Enter')
  await page.getByText(/35.00% · 低于参考值/).waitFor()
  await page.getByRole('button', { name: '保存比例' }).click()
  await page.getByText('本草稿的参考占比已保存').waitFor()
  await page.reload()
  await page.getByText(/35.00% · 低于参考值/).waitFor()
  assert.equal(writes.length, 1)
  assert.match(writes[0][0], /annotate\/belt-rule$/)
  assert.deepEqual(writes[0][1], { percent: 40, version: 0 })
})
