export function drawComparison(ctx, width, height, data, mode) {
  const departures = mode === 'exits'
  const left = 30, right = width - 12, top = 8, bottom = height - 18
  const x = t => left + t / data.baseline.sim_time_s * (right - left)
  const max = departures ? 100 : Math.ceil(Math.max(...[data.baseline, data.guided].flatMap(r => r.series.map(v => v[2]))))
  const y = v => bottom - v / max * (bottom - top)
  ctx.font = '10px system-ui'
  ctx.fillStyle = '#9aacbd'
  for (const tick of departures ? [0,25,50,75,100] : Array.from({length:max+1},(_,i)=>i)) {
    ctx.strokeStyle = '#253342'
    ctx.beginPath(); ctx.moveTo(left,y(tick)); ctx.lineTo(right,y(tick)); ctx.stroke()
    ctx.fillText(departures ? tick + '%' : tick, 1, y(tick)+3)
  }
  for (let t=0; t<=data.baseline.sim_time_s; t+=600) ctx.fillText(t/60+'m', x(t)-9, height-3)
  ctx.strokeStyle='#ffb347'; ctx.setLineDash([4,4])
  const threshold=departures?90:2.2
  ctx.beginPath();ctx.moveTo(left,y(threshold));ctx.lineTo(right,y(threshold));ctx.stroke();ctx.setLineDash([])
  for (const [run,color] of [[data.baseline,'#5ad1ff'],[data.guided,'#4ade9a']]) {
    ctx.beginPath();ctx.strokeStyle=color;ctx.lineWidth=1.7
    ctx.moveTo(x(0),y(0))
    for(const [t,count,density] of run.series) ctx.lineTo(x(t),y(departures ? 100*count/run.people : density))
    ctx.stroke()
  }
}

