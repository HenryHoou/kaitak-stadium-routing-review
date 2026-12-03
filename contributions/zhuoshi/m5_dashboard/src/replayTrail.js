// Frames at an event timestamp are captured before the relocation takes effect.
export function walkingSegments(history, run) {
  if ((run.relocation_enabled ?? run.assisted_scenario) && !history.relocation_history_complete) return []
  const { samples, events } = history
  const moves = events.filter(event => event.kind === 'relocation')
  let next = 0
  const pairs = []
  for (let i = 1; i < samples.length; i++) {
    const a = samples[i - 1], b = samples[i]
    while (next < moves.length && moves[next].t < a[0]) next++
    if (next < moves.length && moves[next].t < b[0]) continue
    if ((a[4] === 1 || a[4] === 2) && (b[4] === 1 || b[4] === 2 || b[4] === 3)) pairs.push(a, b)
  }
  return pairs
}

export function crowdNoticeStatus(events, time) {
  const notice = events.find(e => e.kind === 'crowd_notice' && e.t <= time)
  if (!notice) return ''
  if (!notice.accepted) return ' App suggested a quieter pitch exit. Spectator kept their route.'
  const passed = events.some(e => e.kind === 'pitch_exit' && e.t >= notice.t && e.t <= time && e.passage === notice.suggested)
  return passed ? ' Spectator walked through the pitch exit suggested by the app.' : ' Spectator accepted a nearby pitch exit suggested by the app.'
}
