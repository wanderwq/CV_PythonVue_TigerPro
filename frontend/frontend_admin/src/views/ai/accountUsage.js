// Display only. Authorization, refunds and reservations are decided by the ledger.
export function quantity(value) {
  if (!Number.isFinite(value)) return '—'
  if (value > 0 && value < 0.001) return '<0.001'
  return Number(value.toFixed(3))
}
export function describeMetric(state, [key, name, unit, icon]) {
  const used = ['Hours','GB','Trained'].includes(key) ? state[key] : state.Used?.[key]
  const limit = state.Limits?.[key]
  const held = ['Hours','GB','Trained'].includes(key) ? 0 : state.Reserved?.[key]
  const stat = key === 'Trained'
  const invalid = !Number.isFinite(used) || used < 0 || !Number.isFinite(held) || held < 0 ||
    (!stat && (!Number.isFinite(limit) || (limit < 0 && limit !== -1)))
  const left = invalid || stat || limit === -1 ? null : limit - used - held
  const percent = invalid || stat || limit <= 0 ? null : (used + held) * 100 / limit
  const status = invalid ? '计量异常，请刷新或联系管理员核对流水'
    : stat ? '仅作统计，不限制训练次数'
    : limit === -1 ? '无限制'
    : left < 0 ? '超出额度 ' + quantity(-left) + ' ' + unit + '，请核对明细'
    : '可用 ' + quantity(left) + ' ' + unit
  return {key,name,unit,icon,used,held,limit,stat,left,percent,status,invalid}
}
export function matchingOrders(key, orders) {
  if (key === 'Devices') return orders.filter(row => ['bind','unbind'].includes(row.op))
  return orders.filter(row => row.op !== 'bind')
}
