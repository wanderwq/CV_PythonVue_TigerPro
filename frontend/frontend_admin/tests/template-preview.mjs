// In frontend_admin: npm install --no-save --package-lock=false playwright
// npx playwright install chromium && node tests/template-preview.mjs
// Set BROWSER_PATH to use an existing Chromium executable instead.
import assert from 'node:assert/strict'
import test from 'node:test'
import { chromium } from 'playwright'
import { createServer } from 'vite'

const png = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII='
const model = { id: 7, modelName: '示例模型', modelKey: 'demo', filePath: 'demo.pt', task: 'object-detection' }

test('单图推理仅补测最后选择的节点，停止时静默，服务错误可见', async (t) => {
  const server = await createServer({ server: { host: '127.0.0.1', port: 0 } })
  t.after(() => server.close())
  await server.listen()
  const browser = await chromium.launch({ executablePath: process.env.BROWSER_PATH })
  t.after(() => browser.close())
  const page = await browser.newPage()
  page.setDefaultTimeout(8000)
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  const reply = (route, data) => route.fulfill({ json: { code: 0, data } })
  await page.route((url) => url.pathname.startsWith('/api/'), (route) => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/node-types')) {
      return reply(route, {
        rows: [
          { type: 'source.image', label: '输入' },
          { type: 'detect.yolo', label: '检测', model: true },
          { type: 'logic.confidence_bands', label: '分级判断', branchLabels: { high: '高分' } },
          { type: 'output.image', label: '输出' },
        ],
      })
    }
    if (path.endsWith('/projects/2')) return reply(route, { assets: [
      { id: 6, project: 2, kind: 'model', info: { snapshotId: 5 } },
      ...[9, 8, 7, 5].map(id => ({
        id, kind: 'data', project: id === 9 ? 3 : 2, version: id, family: '项目验证',
        rights: id === 8 ? ['use'] : ['use', 'download'], info: { counts: { val: 2, test: 10 } },
      })),
    ] })
    if (path.endsWith('/projects/2/data/5/validation/1')) {
      return route.fulfill({ contentType: 'image/png', body: Buffer.from(png, 'base64') })
    }
    if (path.endsWith('/model/options')) return reply(route, [model])
    return route.abort()
  })
  await page.goto(server.resolvedUrls.local[0] + 'tests/template-preview.html')
  await page.locator('.setting', { hasText: '临时模型' }).locator('.el-select').click()
  await page.getByRole('option', { name: /示例模型/ }).click()
  await page.locator('input[type=file]').setInputFiles({
    name: 'test.png', mimeType: 'image/png', buffer: Buffer.from(png, 'base64'),
  })
  const button = (name) => page.getByRole('button', { name, exact: true })
  const state = (text) => page.locator('.preview-header [role=status]', { hasText: text }).waitFor()
  const nextFrame = async (action) => {
    let resolve
    const frame = new Promise((done) => { resolve = done })
    await page.route('**/pipeline/preview', resolve, { times: 1 })
    const sent = page.waitForRequest('**/pipeline/preview')
    await action()
    await sent
    return frame
  }
  const success = { image: png, mime: 'image/png', frame: 1, ready: true, boxes: [], nodes: { detect: { ready: true, count: 0, ms: 1, angle: 90, width: 160, height: 240 } } }
  const first = await nextFrame(() => button('开始测试').click())
  await page.locator('.nodes button').first().click()
  await page.locator('.setting', { hasText: '预览节点' }).locator('.el-select').click()
  await page.getByRole('option', { name: /检测 · detect/ }).click()
  const latest = await nextFrame(() => reply(first, success))
  assert.match(latest.request().postData(), /name="node"\r\n\r\ndetect\r\n/)
  await reply(latest, success)
  await state('已完成')
  await page.getByAltText('测试结果').waitFor()
  await page.locator('.geo-summary', { hasText: '逆时针 90°' }).waitFor()
  await page.locator('.nodes button[aria-pressed="true"]').click()
  assert.equal(await page.locator('.preview-header [role=status]').innerText(), '已完成')

  const pending = await nextFrame(() => button('重新测试').click())
  const canceled = page.waitForEvent('requestfailed', (request) => request === pending.request())
  await button('停止测试').click()
  await canceled
  await state('已停止')
  assert.equal(await page.locator('.el-message--error').count(), 0)
  const failed = await nextFrame(() => button('开始测试').click())
  await failed.fulfill({ status: 400, json: { message: '模型不可用' } })
  await state('测试失败')
  await page.locator('.el-alert', { hasText: '模型不可用' }).waitFor()
  await page.goto(server.resolvedUrls.local[0] + 'tests/template-preview.html?grading')
  await page.locator('.setting', { hasText: '临时模型' }).locator('.el-select').click()
  await page.getByRole('option', { name: /示例模型/ }).click()
  await page.locator('input[type=file]').setInputFiles({
    name: 'graded.png', mimeType: 'image/png', buffer: Buffer.from(png, 'base64'),
  })
  const grade = await nextFrame(() => button('开始测试').click())
  assert.match(grade.request().postData(), /name="node"\r\n\r\ngrade\r\n/)
  const review = {
    counts: { review: 1, high: 0, medium: 0, low: 0 },
    rows: [{ index: 1, route: 'review', score: 0.93, label: '目标', reason: '嵌套复核优先' }],
  }
  await reply(grade, { ...success, nodes: { grade: { ready: true, count: 1, review } } })
  await page.locator('.review-summary', { hasText: '嵌套复核优先' }).waitFor()
  await page.locator('.nodes button', { hasText: '输出 · 高分 · output' }).waitFor()
  await page.goto(server.resolvedUrls.local[0] + 'tests/template-preview.html?project')
  await page.locator('.samples .el-select').click()
  await page.getByRole('option', { name: /项目验证 v5/ }).waitFor()
  assert.equal(await page.getByRole('option', { name: /项目验证/ }).count(), 2)
  await page.keyboard.press('Escape')
  await button('载入验证图').click()
  await page.getByText(/验证集 #5 · 第 1 张.png/).waitFor()
  await page.getByAltText('测试原图').waitFor()
  const fromProject = await nextFrame(() => button('开始测试').click())
  assert.match(fromProject.request().postData(), /name="file"/)
  await reply(fromProject, success)
  await state('已完成')
  assert.deepEqual(errors, [])
})
