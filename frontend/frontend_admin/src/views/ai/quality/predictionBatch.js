// Selection snapshots contain no image data. Revalidate each snapshot before sending a claim.
export const limit = 5
export const validThreshold = value => Number.isFinite(value) && value >= .01 && value <= 1
export const eligible = row => row?.status === 'open' && Number.isInteger(row.boxCount) &&
  row.boxCount >= 0 && row.boxCount <= 500 && row.size <= 12 * 1024 * 1024

export function suggestedSettings(task) {
  const source = task?.source
  if (!source) return { model: undefined, threshold: .5 }
  return { model: source.build, threshold: source.threshold }
}

export function pinSelection(row, detail, actor) {
  if (!eligible(row) || !detail || !actor || detail.actor !== actor || detail.locked !== false ||
      detail.task?.status !== 'open' || detail.task.generation !== 0 || detail.task.source ||
      detail.task.boxes != null || !detail.revision || detail.preview?.total !== row.boxCount) {
    throw new Error('样本已变化、已被领取或已有建议，请刷新后再选')
  }
  return Object.freeze({ stem: row.stem, name: row.name, revision: detail.revision,
    generation: detail.task.generation, boxCount: row.boxCount, size: row.size, status: row.status })
}

export function planFor({ selected, visible, actor, model, threshold, url }) {
  const stems = new Set(selected.map(row => row.stem))
  if (!selected.length || selected.length > limit || stems.size !== selected.length ||
      selected.some(row => !eligible(row) || row.generation !== 0 || !row.revision ||
        visible.filter(v => v.stem === row.stem && eligible(v)).length !== 1)) {
    throw new Error('当前可见的未领取样本已变化，请重新选择')
  }
  if (!actor || !url || !model?.id || !model.release || !validThreshold(threshold)) {
    throw new Error('请选择可用的构建和置信度')
  }
  return Object.freeze({ url, actor, model: model.id, release: model.release, threshold,
    rows: Object.freeze(selected.map(row => Object.freeze({...row}))) })
}

function matches(value, row, plan, step) {
  return value?.stem === row.stem && value.revision === row.revision &&
    value.author === plan.actor && value.generation === row.generation + step
}

export async function runBatch(plan, { read, post, stopped, progress }) {
  const results = []
  let halt = ''
  for (const row of plan.rows) {
    const report = (status, note) => progress({stem:row.stem, status, note})
    const finish = (status, note) => {
      report(status, note)
      results.push({stem:row.stem, status, note})
    }
    if (halt || stopped()) {
      finish('stopped', '已停止，未领取')
      continue
    }
    let phase = 'read'
    try {
      report('running', '正在核对图片与标注版本')
      const detail = await read(plan.url, row.stem)
      if (stopped()) {
        finish('stopped', '已停止，未领取')
        continue
      }
      if (detail?.actor !== plan.actor) {
        halt = '用户身份已变更'
        finish('skipped', halt+'，未领取')
        continue
      }
      try {
        if (pinSelection(row, detail, plan.actor).revision !== row.revision) throw new Error()
      } catch {
        finish('skipped', '图片、标注或领取状态已变化，未覆盖')
        continue
      }
      const base = { stem:row.stem, revision:row.revision }
      phase = 'claim'
      report('running', '正在领取')
      const claim = await post(plan.url, {...base, action:'claim', generation:row.generation})
      if (!matches(claim,row,plan,1) || claim.status !== 'claimed' || claim.source || claim.boxes != null) {
        halt = '领取结果异常，请重新核对'
        finish('unknown', halt)
        continue
      }
      if (stopped()) {
        finish('claimed', '已领取，未发起预测，可在单图中继续')
        continue
      }
      phase = 'predict'
      report('running', '已领取，正在生成建议')
      const saved = await post(plan.url, {...base, action:'predict', generation:claim.generation,
        model:plan.model, threshold:plan.threshold})
      if (!matches(saved,row,plan,2) || saved.status !== 'proposed' || !Array.isArray(saved.boxes) ||
          saved.source?.build !== plan.model || saved.source.release !== plan.release ||
          saved.source.threshold !== plan.threshold) {
        halt = '返回的建议或模型来源不匹配，请核对'
        finish('unknown', halt)
        continue
      }
      finish('done', saved.boxes.length ? '已保存 '+saved.boxes.length+' 个建议框，待复核' : '未检测到目标，须人工核对')
    } catch (err) {
      const code = err?.response?.status
      if (code === 409) {
        finish('skipped', '版本冲突或推理繁忙，未覆盖。请查看最新状态')
      } else if (code === 401 || code === 403) {
        halt = '身份或权限变化，已停止'
        finish('failed', (phase==='predict'?'已领取，':'')+halt)
      } else if (code >= 400 && code < 500 && code !== 408) {
        const reason = err.response.data?.message || '请检查图片与模型'
        finish('failed', (phase==='predict'?'已领取，生成失败。':'未处理。')+reason)
      } else {
        halt = '请求超时或连接异常，已停止。请重新检查后再操作'
        finish(phase==='read'?'failed':'unknown', phase==='read'?'读取失败，未领取':'服务端结果待核实，未自动重试')
      }
    }
  }
  return {results, halt}
}
