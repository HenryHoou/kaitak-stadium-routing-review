// Numbered public aisles form an open chain around the L3 south terrace.
export function upperWalk(aisles, network, id, gate, outdoor) {
  const transfer = network.transfers[gate]
  const [left, right] = transfer.between
  const start = Number(id), last = start <= left ? left : right
  const step = start <= last ? 1 : -1
  const ring = []
  for (let i = start; ; i += step) {
    ring.push(network.ring[i])
    if (i === last) break
  }
  const rows = []
  const aisle = network.portal_bays?.[id]?.walk ?? aisles[id]
  // Match the tops and risers of the exported treads before the landing.
  for (let k=aisle.length-1; k>0; k--) {
    const a=aisle[k-1], b=aisle[k]
    const n=Math.max(1,Math.ceil(Math.round((b[2]-a[2])*1000)/200))
    if (!rows.length) rows.push(b)
    for (let j=n; j>0; j--) {
      const p = a.map((value,i) => value+(b[i]-value)*(j-1)/n)
      rows.push([p[0],p[1],a[2]+(b[2]-a[2])*j/n],p)
    }
  }
  const road = outdoor.points
  return [
    {name:'Upper rows to landing '+id, points:rows, color:0xffc36d},
    {name:'Level 5 concourse', points:[...network.access[id].slice(0,-1), ...ring, transfer.upper], color:0xffc36d},
    {name:'Escalator to Level 2 · schematic descent', points:transfer.descent, color:0xfc93c0},
    {name:'Level 2 concourse to Gate '+gate, points:[transfer.lower, transfer.approach, road[0]], color:0xffc36d},
    {name:'Gate to mapped walkway', points:road.slice(0,2), color:0xffc36d},
    {name:'Outdoor walkway', points:road.slice(1,-1), color:0x40e5eb, mapped:true},
    {name:'Station entrance', points:road.slice(-2), color:0xffc36d},
  ]
}

// Distance along the entire polyline drives both the marker and the scrubber.
// Route playback has its own clock, independent of the live JuPedSim run.
export function walkPlayback(view, marker, controls) {
  const {button, slider, status, box, overview} = controls
  let segments = [], total = 0, distance = 0, playing = false, destination = ''
  let lastPhase = '', onOverview
  function show(follow) {
    if (!segments.length) return
    const leg = segments.find(s => s.end >= distance) ?? segments.at(-1)
    marker.position.lerpVectors(leg.a, leg.b, 1-(leg.end-distance)/leg.length)
    marker.position.y += .05
    const arrived = distance >= total
    slider.value = String(Math.round(1000*distance/total))
    const phase = arrived ? 'Arrived at '+destination+' · Exit D' : leg.name
    if (phase !== lastPhase) {
      status.textContent = phase
      lastPhase = phase
    }
    if (arrived) playing = false
    button.textContent = playing ? 'Pause walk' : arrived ? 'Replay walk' : distance > 0 ? 'Resume walk' : 'Play walk'
    if (follow) {
      const p = marker.position
      view.frameAt([p.x-28,p.y+38,p.z+34],[p.x,p.y,p.z])
    }
  }
  function reset() {
    segments = []
    lastPhase = ''
    total = distance = 0
    playing = marker.visible = false
    box.hidden = true
  }
  function set(legs, station, fit) {
    reset()
    destination = station
    onOverview = fit
    for (const {points, name} of legs) {
      for (let i=1; i<points.length; i++) {
        const a = view.toScene(...points[i-1]), b = view.toScene(...points[i])
        const length = a.distanceTo(b)
        if (!length) continue
        total += length
        segments.push({a,b,length,end:total,name})
      }
    }
    if (!segments.length) return
    marker.visible = true
    box.hidden = false
    show(true)
  }
  slider.oninput = () => {
    playing = false
    distance = +slider.value/1000*total
    show(true)
  }
  button.onclick = () => {
    if (distance >= total) distance = 0
    playing = !playing
    show(playing)
  }
  overview.onclick = () => { playing = false; show(false); onOverview?.() }
  // 25 model metres per second is a presentation speed, not a walking speed.
  view.onFrame(dt => {
    if (!playing) return
    distance = Math.min(total, distance+dt*25)
    show(true)
  })
  return {reset,set}
}

export function spectatorMarker(view) {
  const T = view.THREE, group = new T.Group()
  const orange = new T.MeshBasicMaterial({color:0xffb358,depthTest:false,depthWrite:false})
  const face = new T.MeshBasicMaterial({color:0xffe4c5,depthTest:false,depthWrite:false})
  const body = new T.Mesh(new T.CapsuleGeometry(.36,.85,4,10),orange)
  const head = new T.Mesh(new T.SphereGeometry(.32,12,8),face)
  body.position.y = .83
  head.position.y = 1.9
  for (const part of [body,head]) { part.renderOrder = 120; group.add(part) }
  group.visible = false
  view.scene.add(group)
  return group
}
