import test from 'node:test'
import assert from 'node:assert/strict'
import {describeMetric, matchingOrders, formatExpiry} from './accountUsage.js'

test('subscription expiry follows Beijing time across winter and summer', () => {
  assert.equal(formatExpiry(Date.UTC(2026,11,29,11,9) / 1000), '2026/12/29 19:09:00（北京时间）')
  assert.equal(formatExpiry(Date.UTC(2027,5,29,11,9) / 1000), '2027/06/29 19:09:00（北京时间）')
})

test('subscription expiry crosses the year at Beijing midnight', () => {
  assert.equal(formatExpiry(Date.UTC(2026,11,31,16) / 1000), '2027/01/01 00:00:00（北京时间）')
})

test('missing or invalid expiry never displays the Unix epoch or a timezone', () => {
  for (const value of [undefined, null, 0, -1, '', NaN, Infinity, 1e14]) {
    assert.equal(formatExpiry(value), '')
  }
})

test('quotas distinguish no limit, zero allowance, pending, invalid and overage', () => {
  const streams = (limit,used,held) => describeMetric({Limits:{Streams:limit},Used:{Streams:used},Reserved:{Streams:held}},['Streams','应用授权','路'])
  assert.equal(streams(-1,5,2).status,'无限制')
  assert.equal(streams(0,0,0).percent,null)
  assert.equal(streams(10,5,2).left,3)
  assert.match(streams(0,1,0).status,/超出额度/)
  assert.match(streams(1,2,0).status,/核对/)
  assert.match(streams(1,-5,0).status,/计量异常/)
  assert.match(streams(1,0,undefined).status,/计量异常/)
  assert.equal(describeMetric({Trained:99},['Trained']).stat,true)
})
test('pending orders are grouped by the affected category', () => {
  const rows = ['bind','deploy','unbind','uninstall'].map(op=>({op}))
  assert.deepEqual(matchingOrders('Devices', rows), [rows[0], rows[2]])
  assert.deepEqual(matchingOrders('Models', rows), rows.slice(1))
})
