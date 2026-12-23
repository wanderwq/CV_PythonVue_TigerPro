// Intervals are inclusive. Earliest-ending match keeps later events available.
export function gradeReplay(replay, truth, duration) {
  if (replay.truncated) throw Error('事件明细已截断，请用较短片段复测')
  const intervals = truth.map(({ label, start, end }) => {
    if (!replay.targets.includes(label) || !Number.isFinite(start) || !Number.isFinite(end)
      || start < 0 || end < start || end > duration + 0.001) throw Error('请核对类别、起止时间和视频时长')
    return { label, start, end }
  }).sort((a, b) => a.end - b.end)
  const matched = new Set()
  const events = [...replay.events].sort((a, b) => a.sec - b.sec).map(event => {
    const target = intervals.find(row => !matched.has(row) && event.label === row.label &&
      row.start <= event.sec && event.sec <= row.end)
    if (target) matched.add(target)
    return { ...event, matched: !!target }
  })
  const hits = matched.size
  return {
    hits, extra: events.length - hits, missing: truth.length - hits,
    precision: events.length ? hits / events.length : null,
    recall: truth.length ? hits / truth.length : null,
    events, missed: intervals.filter(row => !matched.has(row)),
  }
}
