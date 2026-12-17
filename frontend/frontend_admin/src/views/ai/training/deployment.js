// Store the scene as the existing model category so all category filters see it.
export const scenes = [
  { category: '通用目标检测', prefix: 'custom' },
  { category: '安全帽检测', prefix: 'helmet', match: /安全帽|工地头盔|hard[-_ ]?hat|helmet/i },
  { category: '船舶检测', prefix: 'ship', match: /船舶|轮船|货轮|船只|货船|渔船|舰船|(?:^|[^a-z])(ships?|boats?|vessels?)(?:[^a-z]|$)/i },
  { category: '烟火检测', prefix: 'fire-smoke', match: /烟火|烟雾|火焰|火灾|火情|(?:^|[^a-z])(fire|smoke|flames?)(?:[^a-z]|$)/i },
  { category: '人员检测', prefix: 'person', match: /人员检测|人体检测|行人检测|行人识别|pedestrian|person[-_ ]?detect/i },
  { category: '车辆检测', prefix: 'vehicle', match: /车辆|机动车|汽车检测|vehicle|car[-_ ]?detect/i },
  { category: '缺陷检测', prefix: 'defect', match: /缺陷|瑕疵|裂纹|defect|crack/i },
  { category: '羽毛球检测', prefix: 'badminton', match: /羽毛球|badminton|shuttlecock/i },
]
export const customScene = '自定义场景'

function suggestedKey(category, id) {
  const prefix = scenes.find(s => s.category === category)?.prefix || 'custom'
  return prefix + '-' + id
}

export function deploymentForm(job) {
  // Prefer the task's explicit name. Ambiguous names need a manual choice.
  let scene = scenes[0].category
  for (const text of [job.jobName, job.datasetName]) {
    const matches = scenes.filter(s => s.match?.test(text || ''))
    if (matches.length === 1) scene = matches[0].category
    if (matches.length) break
  }
  return { scene, custom: '', modelName: job.jobName || '', modelKey: suggestedKey(scene, job.id) }
}

export function changeScene(form, scene, id) {
  const auto = form.modelKey === suggestedKey(form.scene, id)
  return { ...form, scene, modelKey: auto ? suggestedKey(scene, id) : form.modelKey }
}

export function registrationPayload(form) {
  return {
    category: (form.scene === customScene ? form.custom : form.scene)?.trim(),
    modelName: form.modelName?.trim(),
    modelKey: form.modelKey?.trim(),
  }
}

export function registrationError({ category, modelName, modelKey }) {
  if (!category || category === customScene) return '请填写应用场景名称'
  if (!modelName || !modelKey) return '请填写模型名称和标识'
  if (!/^[a-z0-9][a-z0-9_.-]{0,63}$/i.test(modelKey)) return '模型标识请以字母或数字开头，仅使用英文字母、数字、点、横线和下划线'
  return ''
}
