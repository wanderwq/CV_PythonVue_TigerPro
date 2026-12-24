// Run like tests/template-preview.mjs. All requests are isolated fixtures.
import assert from 'node:assert/strict'
import test from 'node:test'
import { chromium } from 'playwright'
import { createServer } from 'vite'

test('应用批量测试：选择固定验证集、恢复结果、同图对照和漏检筛选', async (t) => {
  const server = await createServer({ server: { host: '127.0.0.1', port: 0 } })
  t.after(() => server.close())
  await server.listen()
  const browser = await chromium.launch({ executablePath: process.env.BROWSER_PATH })
  t.after(() => browser.close())
  const page = await browser.newPage()
  page.setDefaultTimeout(7000)
  const errors = []
  page.on('pageerror', (e) => errors.push(e.message))
  let started = false,
    polls = 0,
    payload
  const specs = [3, 2].map((v) => ({
    version: v,
    id: v + 4,
    versionId: v + 4,
    output: 'output',
    outputs: ['output', 'aux'],
    dataId: 5,
  }))
  const ok = { tp: 1, fp: 0, fn: 0, missed: [] },
    miss = { tp: 0, fp: 1, fn: 1, missed: [0] }
  const result = {
    tp: 1,
    fp: 1,
    fn: 1,
    precision: 0.5,
    recall: 0.5,
    negative: 0,
    falseImages: 0,
    fpImages: 1,
    fnImages: 1,
  }
  const job = {
    id: 'a1234567',
    state: 'done',
    versions: specs,
    count: 2,
    classes: ['ship'],
    project: 2,
    dataset: '船舶',
    dataId: 5,
    started: '2026-12-24T15:55:00Z',
    results: [result, result],
    rows: [
      { position: 1, 7: miss, 6: ok },
      { position: 2, 7: ok, 6: miss },
    ],
  }
  await page.route(
    (url) => url.pathname.startsWith('/api/'),
    (route) => {
      const req = route.request(),
        path = new URL(req.url()).pathname
      const reply = (data) => route.fulfill({ json: { code: 0, data } })
      if (path.endsWith('/applications/4/batches')) {
        if (req.method() === 'POST') {
          started = true
          payload = req.postDataJSON()
          return reply({ ...job, state: 'running' })
        }
        return reply({
          jobs: started ? [job] : [],
          datasets: [{ id: 5, name: '船舶', count: 2 }],
          versions: specs,
        })
      }
      if (path.endsWith('/a1234567'))
        return reply(polls++ ? job : { ...job, state: 'running', position: 1, total: 4, done: 0 })
      if (path.includes('/validation/'))
        return route.fulfill({
          contentType: 'image/png',
          body: Buffer.from(
            'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=',
            'base64',
          ),
        })
      if (path.includes('/images/')) {
        const position = Number(path.at(-1))
        const box = { bbox: [1, 1, 4, 4], classId: 0 }
        return reply(
          specs.map((s) => {
            const row = job.rows[position - 1][s.id]
            return {
              ...row,
              position,
              width: 6,
              height: 6,
              name: 'sample' + position + '.png',
              targets: [box],
              boxes: [{ ...box, confidence: 0.6, match: row.tp ? 0 : undefined }],
            }
          }),
        )
      }
      return route.abort()
    },
  )
  await page.goto(server.resolvedUrls.local[0] + 'tests/batch-test.html')
  const click = (name) => page.getByRole('button', { name, exact: true }).click()
  await page.getByText('同时对比另一个版本').click()
  await click('开始批量测试')
  await page.getByText(/关闭窗口后继续运行/).waitFor()
  await page.getByText('sample1.png').waitFor()
  assert.deepEqual(payload, {
    dataId: 5,
    versions: [
      { id: 6, output: 'output' },
      { id: 7, output: 'output' },
    ],
  })
  assert.equal(await page.locator('article svg rect').count(), 3)
  await click('新增漏检 1 个')
  await page.getByText('sample2.png').waitFor()
  assert.equal(await page.getByRole('button', { name: '下一张' }).isDisabled(), true)
  await click('刷新')
  await page.getByText('sample1.png').waitFor()
  await click('下一张')
  await page.getByText('sample2.png').waitFor()
  await click('上一张')
  await page.getByText('sample1.png').waitFor()
  assert.deepEqual(errors, [])
})
