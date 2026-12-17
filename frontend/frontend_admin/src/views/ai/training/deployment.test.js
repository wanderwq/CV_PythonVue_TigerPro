import test from 'node:test'
import assert from 'node:assert/strict'
import { changeScene, customScene, deploymentForm, registrationError, registrationPayload } from './deployment.js'

test('deployment suggests the task scene first, then the dataset, with a neutral fallback', () => {
  for (const [jobName, datasetName, scene, key] of [
    ['安全帽检测 V4 · YOLO11s', '工地', '安全帽检测', 'helmet-4'],
    ['轮船识别V1', '烟火', '船舶检测', 'ship-4'],
    ['微调', '海上平台烟火安防', '烟火检测', 'fire-smoke-4'],
    ['badminton run', '', '羽毛球检测', 'badminton-4'],
    ['安全帽和车辆', '', '通用目标检测', 'custom-4'],
    ['自训模型', '', '通用目标检测', 'custom-4'],
  ]) {
    const form = deploymentForm({ id: 4, jobName, datasetName })
    assert.deepEqual(registrationPayload(form), { modelName: jobName, category: scene, modelKey: key })
  }
})

test('switching scenes keeps manual edits and custom input never leaks to a preset', () => {
  const form = deploymentForm({ id: 7, jobName: '羽毛球' })
  const boat = changeScene(form, '船舶检测', 7)
  assert.equal(boat.modelKey, 'ship-7')
  const custom = changeScene({ ...boat, modelName: '人工名称', modelKey: 'my-boat' }, customScene, 7)
  assert.ok(registrationError(registrationPayload(custom)))
  custom.custom = '  码头巡检  '
  assert.deepEqual(registrationPayload(custom), { category: '码头巡检', modelName: '人工名称', modelKey: 'my-boat' })
  const payload = registrationPayload(changeScene(custom, '烟火检测', 7))
  assert.equal(payload.category, '烟火检测')
  assert.equal(registrationError(payload), '')
  assert.ok(registrationError({ ...payload, modelKey: '../x' }))
})
