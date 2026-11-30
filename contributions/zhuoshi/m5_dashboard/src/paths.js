import { decodeTrackFrame as decode, routeColours as palette, routeNames as names } from './trackFrame.js'

const $ = id => document.getElementById(id)
const canvas = $('map'), ctx = canvas.getContext('2d')
const get = async path => {
  const r = await fetch(path)
  if (!r.ok) throw Error(path + ' ' + r.status)
  return r.json()
}

export async function startPaths(manifest, zones, session) {
  if (manifest.layout !== 'north_end') {
    $('mode').querySelector('[value="demo"]').disabled = true
    $('mode').value = 'live'
  }
  const demo = await get('/track-demo.json')
  const features = zones.features.map(f => ({type: f.properties.type, ring: f.geometry.coordinates[0]}))
  const all = features.flatMap(f => f.ring)
  const xs = all.map(p => p[0]), ys = all.map(p => p[1])
  const bounds = [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)]
  const gateName = id => manifest.gates[id]?.ref ?? '—'
  const replay = demo.frames.map(decode)
  let frames, events, decisions, closeAt, closeGate, who = 0, t = 0, playing = true
  let zoom = false, followLive = false, exampleIndex = -1, run, pending
  let liveMode = false, shownPositions = [], lastTick = performance.now()
  let archivePerson = null, archiveCount = 0, request = 0
  const archiveMode = () => $('mode').value === 'archive'
  const xy = (f, i) => [f.data.getFloat32(10*i, true), f.data.getFloat32(10*i+4, true)]
  const status = (f, i) => f.data.getUint8(10*i+8)
  function select(i) {
    who = i
    $('who').value = archivePerson ?? i+1
  }
  function jumpExample() {
    const examples = events.filter(e => e.type === 'display' && e.followed && e.t_s >= frames[0]?.t)
    if (!examples.length) { $('message').textContent = 'No guided reroute in this time window.'; return }
    exampleIndex = (exampleIndex + 1) % examples.length
    const e = examples[exampleIndex]
    select(e.person)
    t = Math.max(frames[0].t, e.t_s - 12)
    playing = true; followLive = false
    $('message').textContent = 'Showing the path before and after the reroute.'
  }
  function resetLive() {
    frames = []; events = []; decisions = []; pending = null; shownPositions = []
    t = 0; select(0); exampleIndex = -1; followLive = true; playing = true
    $('approve').hidden = true
  }
  function guidance(g) {
    if (g.status === 'approved' && !decisions.some(a => a.id === g.id)) decisions.push(g)
    if (g.status === 'proposed') pending = g
    else if (pending?.id === g.id) pending = null
    $('approve').hidden = !(pending && run?.status === 'running')
  }
  function updateRun(r) {
    if (r?.run_id !== run?.run_id || !r) resetLive()
    run = r
    closeAt = r?.config.close_at_s
    closeGate = r?.config.close_gate
    $('note').textContent = !r ? 'No active run. Start a JuPedSim scenario to see live paths.' :
      r.config.backend !== 'jupedsim' ? 'This run uses zone flow. Choose JuPedSim for individual paths.' :
      r.status === 'running' ? 'Waiting for a position batch. Earlier runs without tracks can be explored using the recorded example.' : 'Run ended. Received paths are available for replay.'
    if (r?.status !== 'running') { pending = null; $('approve').hidden = true }
  }
  function receive({type, data}) {
      if (!liveMode) return
      if (type === 'hello') {
        updateRun(data.run)
        for (const g of data.guidance ?? []) if (g.run_id === run?.run_id) guidance(g)
      } else if (type === 'run') updateRun(data)
      else if (type === 'guidance' && data.run_id === run?.run_id) guidance(data)
      else if (type === 'evaluation' && data.run_id === run?.run_id && data.tracks) {
        const f = decode(data.tracks)
        if (frames.length && f.t <= frames.at(-1).t) return
        if (frames.length && f.t - frames.at(-1).t > 5.01) resetLive()
        frames.push(f)
        events.push(...data.events.filter(e => e.type === 'display' || e.type === 'closure_reroute' || e.type === 'exit'))
        if (frames.length > 60) {
          frames.shift()
          events = events.filter(e => e.t_s >= frames[0].t)
        }
        if (frames.length === 1) t = f.t
        if (followLive) t = Math.max(t, f.t-5)
        $('note').textContent = 'Live run · ' + f.count.toLocaleString() + ' spectators · last five minutes'
      }
    }
  async function loadPerson(person) {
    const key = $('archive-run').value, version = ++request
    if (!key || !Number.isInteger(person) || person < 1) return
    frames = []; events = []; decisions = []; shownPositions = []
    $('note').textContent = 'Loading spectator path…'
    try {
      const data = await get('/api/replays/'+key+'/people/'+person)
      if (request !== version) return
      archivePerson = person; archiveCount = data.people
      frames = data.samples.map(([time,x,y,state,gate]) => {
        const row = new DataView(new ArrayBuffer(10))
        row.setFloat32(0,x,true); row.setFloat32(4,y,true); row.setUint8(8,state); row.setUint8(9,gate)
        return {t:time,gates:data.gates,count:1,data:row}
      })
      events = data.events.map(e => ({...e,person:0}))
      select(0); t = frames[0]?.t ?? 0; playing = false; zoom = false
      closeAt = data.config.close_at_s; closeGate = data.config.close_gate
      const release = events.find(e => e.type === 'release'), exit = events.find(e => e.type === 'exit')
      $('note').textContent = 'Spectator #'+person+' of '+archiveCount.toLocaleString()+
        (release ? ' · Started at '+release.t_s+' s' : ' · Waiting at last sample')+
        (exit ? ' · Exited at '+exit.t_s+' s' : ' · Recording ends at '+(frames.at(-1)?.t ?? 0)+' s')
      $('message').textContent = ''
    } catch (error) {
      if (version === request) $('note').textContent = 'Could not load this spectator. Check the ID and recorded run.'
    }
  }
  async function mode() {
    const version = ++request
    archivePerson = null; archiveCount = 0
    $('archive-label').hidden = !archiveMode()
    $('approval').hidden = archiveMode()
    liveMode = $('mode').value === 'live'
    zoom = false; run = null; resetLive(); $('message').textContent = ''
    if (liveMode) { $('note').textContent = 'Connecting to live run…'; receive({type:'hello',data:session()}); return }
    if (archiveMode()) {
      $('archive-run').replaceChildren()
      $('note').textContent = 'Loading recorded runs…'
      try {
        const list = await get('/api/replays')
        if (version !== request) return
        for (const r of list.filter(r => r.venue_hash === manifest.source.source_sha256 && (r.config?.layout ?? 'north_end') === manifest.layout)) {
          $('archive-run').add(new Option(r.run_id+' · '+r.people.toLocaleString()+' people · '+r.last_t+' s'+
            (r.origin ? ' · '+r.origin : ''),r.key))
        }
        if ($('archive-run').value) await loadPerson(1)
        else $('note').textContent = 'No recorded paths for this venue yet.'
      } catch {
        if (version === request) $('note').textContent = 'Run archive unavailable.'
      }
      return
    }
    frames = replay; events = demo.events; decisions = demo.approvals
    closeAt = demo.closeAt; closeGate = demo.closeGate
    $('note').textContent = 'Recorded example · automatic approval'
    jumpExample()
  }
  $('mode').onchange = mode
  $('archive-run').onchange = () => loadPerson(1)
  $('example').onclick = jumpExample
  $('zoom').onclick = () => { zoom = !zoom }
  $('pick').onclick = () => {
    const i = Number($('who').value)-1
    if (archiveMode()) { loadPerson(i+1); return }
    if (Number.isInteger(i) && i >= 0 && i < (frames[0]?.count ?? 0)) { select(i); zoom = true }
  }
  $('play').onclick = () => {
    if (!frames.length) return
    if (t >= frames.at(-1).t && !liveMode) t = frames[0].t
    playing = !playing
    followLive = liveMode && playing && t >= frames.at(-1).t-5
  }
  $('seek').oninput = e => { t = +e.target.value; followLive = false; playing = false }
  $('approve').onclick = async () => {
    if (!pending) return
    const r = await fetch('/api/guidance/'+encodeURIComponent(pending.id)+'/decision', {method:'POST',
      headers:{'content-type':'application/json'}, body:JSON.stringify({action:'approve',by:'duty manager'})})
    $('message').textContent = r.ok ? 'Approved. Spectators who follow the display turn green.' : 'The proposal changed. Review the latest proposal.'
  }
  canvas.onclick = e => {
    const rect = canvas.getBoundingClientRect()
    let best = 15**2, candidate = -1
    for (const [i,x,y] of shownPositions) {
      const d = (x-(e.clientX-rect.left))**2 + (y-(e.clientY-rect.top))**2
      if (d < best) { best = d; candidate = i }
    }
    if (candidate >= 0) select(candidate)
  }
  function draw(now) {
    if ($('paths').hidden) { lastTick = now; requestAnimationFrame(draw); return }
    const dt = Math.min(.25,(now-lastTick)/1000)
    lastTick = now
    const rect = canvas.getBoundingClientRect(), w = rect.width, h = rect.height, dpr = Math.min(devicePixelRatio,2)
    if (canvas.width !== Math.round(w*dpr) || canvas.height !== Math.round(h*dpr)) {
      canvas.width = Math.round(w*dpr); canvas.height = Math.round(h*dpr)
    }
    ctx.setTransform(dpr,0,0,dpr,0,0)
    ctx.clearRect(0,0,w,h)
    const last = frames.at(-1)
    if (last) {
      if (playing) t += dt * (followLive && liveMode ? (run?.config.speed ?? 3) : +$('speed').value)
      t = Math.max(frames[0].t,Math.min(t,last.t))
      if (!liveMode && t === last.t) playing = false
    }
    let k = frames.findIndex(f => f.t > t)
    if (k < 0) k = frames.length
    const a = frames[Math.max(0,k-1)], b = frames[k] ?? a
    const frac = a && b.t>a.t ? (t-a.t)/(b.t-a.t) : 0
    const exitEvent = events.find(e => e.person===who && e.type==='exit')
    function position(i) {
      const p = xy(a,i)
      if (status(a,i)===4) return i===who && exitEvent?.xy ? exitEvent.xy : p
      const q = status(b,i)===4 ? (i===who && exitEvent?.xy ? exitEvent.xy : p) : xy(b,i)
      return [p[0]+(q[0]-p[0])*frac,p[1]+(q[1]-p[1])*frac]
    }
    const [xmin,ymin,xmax,ymax] = bounds
    const focus = zoom && a ? position(who) : [(xmin+xmax)/2,(ymin+ymax)/2]
    const scale = zoom && a ? Math.min(w/85,h/85) : Math.min((w-90)/(xmax-xmin),(h-42)/(ymax-ymin))
    const screen = ([x,y]) => [w/2+(x-focus[0])*scale,h/2-(y-focus[1])*scale]
    for (const f of features) {
      ctx.beginPath()
      f.ring.forEach((p,j) => { const [x,y]=screen(p); if(j)ctx.lineTo(x,y);else ctx.moveTo(x,y) })
      ctx.closePath();ctx.fillStyle=f.type==='floor'?'#18384a':'#1d414f';ctx.fill()
      ctx.strokeStyle='#406574';ctx.lineWidth=.75;ctx.stroke()
    }
    shownPositions = []
    if (a) {
      const radius = Math.max(1.25,Math.min(3,scale*.25))
      for (let i=0;i<a.count;i++) {
        const s = status(a,i)
        if (s===4) continue
        const [x,y] = screen(position(i))
        ctx.fillStyle=palette[s];ctx.fillRect(x-radius,y-radius,radius*2,radius*2)
        shownPositions.push([i,x,y])
      }
      let prev
      for (const f of frames) {
        if (f.t > t || status(f,who)===4) break
        const pt=screen(xy(f,who))
        if(prev) line(prev,pt,palette[status(f,who)])
        prev=pt
      }
      const pt=screen(position(who))
      if(prev)line(prev,pt,palette[status(a,who)] ?? '#57eab0')
      ctx.beginPath();ctx.arc(...pt,6,0,Math.PI*2);ctx.strokeStyle='#fff';ctx.lineWidth=2;ctx.stroke()
      ctx.font='bold 13px system-ui';ctx.fillStyle='#fff';ctx.fillText('#'+(archivePerson ?? who+1),pt[0]+9,pt[1]-7)
      const changed = events.filter(e=>e.person===who && e.t_s<=t && (e.type==='closure_reroute'||(e.type==='display'&&e.followed))).at(-1)
      const betweenSamples = changed && changed.t_s > a.t
      const gate=betweenSamples ? changed.gate : a.gates[a.data.getUint8(who*10+9)]
      const reason=betweenSamples ? (changed.type==='display'?2:3) : status(a,who)
      $('detail').textContent=names[reason]+' · Gate '+gateName(gate)+(changed?'. At '+changed.t_s+' s: '+gateName(changed.previous_gate)+' → '+gateName(changed.gate)+'.':'.')
      $('who').max=archiveCount || a.count
    } else $('detail').textContent='Waiting for positions.'
    for(const [id,g] of Object.entries(manifest.gates)) {
      const [x,y]=screen(manifest.zones[id].centroid)
      ctx.font='bold 13px system-ui';ctx.fillStyle=closeGate===id && t>=closeAt?'#ffaf83':'#dcf6ff'
      ctx.fillText(g.ref + '' +(closeGate===id && t>=closeAt?' ×':''),x+4,y-5)
    }
    const approved=decisions.filter(g=>g.decided_t_s<=t).at(-1)
    $('approval').textContent=approved?'Last approval: '+approved.decided_t_s+' s · proposal '+approved.version: pending?'Proposal awaiting approval.':'No guidance approved at this time.'
    $('play').textContent=playing?'Pause':'Play'
    $('time').textContent=t.toFixed(1)+' s'
    $('seek').min=frames[0]?.t ?? 0;$('seek').max=last?.t ?? 0;$('seek').value=t
    $('zoom').textContent=zoom?'Fit stadium':'Zoom in'
    requestAnimationFrame(draw)
  }
  function line(p,q,color) {
    ctx.beginPath();ctx.moveTo(...p);ctx.lineTo(...q);ctx.strokeStyle=color;ctx.lineWidth=2.6;ctx.stroke()
  }
  const source = new URLSearchParams(location.search).get('source')
  if (['live','archive'].includes(source)) $('mode').value=source
  mode()
  requestAnimationFrame(draw)
  return receive
}
