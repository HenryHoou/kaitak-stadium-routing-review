import * as THREE from 'three'
import { decodeTrackFrame, routeColours, routeNames } from './trackFrame.js'
import { sprite } from './overlay.js'

const colours = routeColours.map(c => new THREE.Color(c))
const $ = id => document.getElementById(id)

function geometry(capacity, withSize = false) {
  const result = new THREE.BufferGeometry()
  for (const [name, size] of [['position', 3], ['color', 3], ...(withSize ? [['size', 1]] : [])]) {
    result.setAttribute(name, new THREE.Float32BufferAttribute(capacity * size, size).setUsage(THREE.DynamicDrawUsage))
  }
  result.setDrawRange(0, 0)
  return result
}

export function createStadiumTracks(view, overlay, manifest) {
  const root = new THREE.Group(), capacity = manifest.scope.capacity
  view.scene.add(root)
  const pointGeo = geometry(capacity, true), streakGeo = geometry(capacity * 2)
  const points = new THREE.Points(pointGeo, new THREE.ShaderMaterial({
    vertexColors: true, transparent: true, depthWrite: false,
    vertexShader: `attribute float size; varying vec3 tint;
      void main() { tint = color; vec4 eye = modelViewMatrix * vec4(position,1.);
        gl_Position = projectionMatrix * eye; gl_PointSize = clamp(340. / -eye.z, .8, 3.) * size; }`,
    fragmentShader: `varying vec3 tint; void main() {
      if (length(gl_PointCoord - .5) > .5) discard;
      gl_FragColor = vec4(tint, 1.);
      #include <tonemapping_fragment>
      #include <colorspace_fragment>
    }`,
  }))
  const trailMaterial = new THREE.LineBasicMaterial({vertexColors: true, transparent: true, depthWrite: false})
  const streaks = new THREE.LineSegments(streakGeo, trailMaterial)
  const historySize = 13 // One minute of five-second samples, including both ends.
  const traceGeo = geometry(historySize * 2)
  const trace = new THREE.LineSegments(traceGeo, trailMaterial)
  const ring = new THREE.Mesh(new THREE.RingGeometry(1.3, 1.7, 32),
    new THREE.MeshBasicMaterial({color: 0xffffff, side: THREE.DoubleSide, depthTest: false}))
  const gateRing = new THREE.Mesh(new THREE.RingGeometry(4, 4.7, 48),
    new THREE.MeshBasicMaterial({color: 0x8ee9ff, side: THREE.DoubleSide, depthTest: false}))
  gateRing.rotation.x = -Math.PI/2
  for (const [i, object] of [streaks, points, trace, gateRing, ring].entries()) {
    object.frustumCulled = false
    object.renderOrder = 11+i
    root.add(object)
  }

  let history = [], run = null, current = null, selected = null, approved = false
  let receivedAt = 0, duration = 1, guided = [], onlyReroutes = false
  let personLabel = null
  const changes = new Map(), exits = new Map(), ids = new Int32Array(capacity)
  const v = new THREE.Vector3()
  const gateRef = id => manifest.gates[id]?.ref ?? '—'
  const active = () => $('stadium-tracks').checked && run?.config.backend === 'jupedsim'

  function refresh() {
    root.visible = Boolean(active() && current)
    overlay.showEstimates(!active())
    $('estimated-key').hidden = active()
    $('track-inspector').hidden = !active()
    $('next-guided').disabled = !guided.length
    $('track-counts').textContent = current ? current.counts : 'Waiting for live positions…'
    if (!current || selected === null) {
      $('track-person').textContent = approved ? 'Guidance approved. Watching for spectators who follow a display.' :
        'Select a spectator in the stadium to see their trail and destination.'
      ring.visible = gateRing.visible = false
      if (personLabel) personLabel.visible = false
      return
    }
    const state = current.states[selected], gate = current.gates[current.targets[selected]]
    const change = changes.get(selected)
    const details = change ? ' · '+gateRef(change.previous_gate)+' → '+gateRef(change.gate)+' at '+change.t_s+' s' : ''
    $('track-person').textContent = 'Spectator #'+(selected+1)+' · '+routeNames[state]+details+
      (state === 4 ? ' · Exited at Gate ' : ' · Heading to Gate ')+gateRef(gate)
    ring.visible = state !== 4 && Number.isFinite(current.xyz[selected*3])
    const label = '#'+(selected+1)+' → Gate '+gateRef(gate)
    if (personLabel?.name !== label) {
      if (personLabel) {
        root.remove(personLabel)
        personLabel.material.map.dispose()
        personLabel.material.dispose()
      }
      personLabel = sprite(label, 2.8, {colour:'#fff', border:'#dbe6f5'})
      personLabel.name = label
      personLabel.renderOrder = 22
      root.add(personLabel)
    }
    personLabel.visible = ring.visible
    gateRing.visible = Boolean(manifest.zones[gate])
    if (gateRing.visible) {
      const [x,y,z] = manifest.zones[gate].centroid
      view.toScene(x,y,z+1.4,gateRing.position)
    }
  }

  function clear() {
    history = []; current = null; selected = null; guided = []; approved = false
    changes.clear(); exits.clear()
    for (const geo of [pointGeo, streakGeo, traceGeo]) geo.setDrawRange(0, 0)
    refresh()
  }
  function setRun(next) {
    const fresh = next?.run_id !== run?.run_id
    run = next
    if (fresh || !next) clear()
    else refresh()
  }

  function sample(raw, events) {
    if (run?.config.backend !== 'jupedsim' || raw.t <= (current?.t ?? -1)) return
    const frame = decodeTrackFrame(raw)
    if (!Number.isInteger(frame.count) || frame.count > capacity) return
    const continuous = current && frame.count === current.count &&
      frame.t-current.t <= manifest.constants.report_interval_s
    if (!continuous) history = []
    for (const e of events) {
      if (e.type === 'exit') exits.set(e.person,e)
      if (e.type === 'closure_reroute' || (e.type === 'display' && e.followed)) changes.set(e.person,e)
    }
    const xyz = new Float32Array(frame.count*3), states = new Uint8Array(frame.count), targets = new Uint8Array(frame.count)
    const counts = new Map()
    guided = []
    for (let i = 0; i < frame.count; i++) {
      const offset = 10*i, state = frame.data.getUint8(offset+8)
      states[i] = state; targets[i] = frame.data.getUint8(offset+9)
      if (state === 2) {
        guided.push(i)
        const ref = gateRef(frame.gates[targets[i]])
        counts.set(ref,(counts.get(ref) ?? 0)+1)
      }
      // An exited spectator's packed x/y reverts to the seat. Keep only the actual exit event.
      if (state === 4 && !exits.has(i)) { xyz[i*3] = NaN; continue }
      const x = state === 4 ? exits.get(i).xy[0] : frame.data.getFloat32(offset,true)
      const y = state === 4 ? exits.get(i).xy[1] : frame.data.getFloat32(offset+4,true)
      const h = overlay.heightAt(x,y)
      if (h === null) { xyz[i*3] = NaN; continue }
      view.toScene(x,y,h+1.55,v).toArray(xyz,3*i)
    }
    if (selected === null && guided.length) selected = guided[0]
    const summary = [...counts].sort().map(([ref,n]) => 'Gate '+ref+' · '+n).join('   /   ')
    current = {t:frame.t, gates:frame.gates, count:frame.count, xyz, states, targets,
      counts: frame.t+' s · Following guidance: '+guided.length+(summary ? '   /   '+summary : '')}
    duration = continuous ? 1000*(frame.t-history.at(-1).t)/run.config.speed : 1
    receivedAt = performance.now()
    history.push(current)
    if (history.length > historySize) history.shift()
    refresh()
  }

  function segment(geo, index, a, ai, b, bi, colour) {
    const pos = geo.attributes.position.array, rgb = geo.attributes.color.array
    for (let j = 0; j < 3; j++) {
      pos[6*index+j] = a[ai+j]; pos[6*index+3+j] = b[bi+j]
    }
    colour.toArray(rgb,6*index); colour.toArray(rgb,6*index+3)
  }
  function upload(geo, count) {
    geo.setDrawRange(0,count)
    for (const attr of Object.values(geo.attributes)) attr.needsUpdate = true
  }
  let lastDraw = -1
  function draw() {
    if (!root.visible || document.body.classList.contains('path-view')) return
    ring.quaternion.copy(view.camera.quaternion)
    const fraction = Math.min(1,(performance.now()-receivedAt)/duration)
    if (lastDraw === fraction) return
    lastDraw = fraction
    const previous = history.at(-2) ?? current
    const pos = pointGeo.attributes.position.array
    let n = 0, segments = 0
    for (let i = 0; i < current.count; i++) {
      const state = current.states[i], off = 3*i
      if (state === 4 || !Number.isFinite(current.xyz[off])) continue
      if (onlyReroutes && state < 2 && selected !== i) continue
      const start = Number.isFinite(previous.xyz[off]) ? previous.xyz : current.xyz
      const dest = n*3
      for (let j = 0; j < 3; j++) pos[dest+j] = start[off+j]+(current.xyz[off+j]-start[off+j])*fraction
      const colour = colours[state]
      colour.toArray(pointGeo.attributes.color.array,dest)
      pointGeo.attributes.size.array[n] = state >= 2 ? 4.8 : 2.3
      ids[n++] = i
      if (state >= 2) segment(streakGeo,segments++,start,off,pos,dest,colour)
      if (selected === i) {
        ring.position.fromArray(pos,dest)
        personLabel.position.copy(ring.position).y += 3.6
      }
    }
    let traced = 0
    if (selected !== null) {
      const off = 3*selected
      for (let j = 1; j < history.length; j++) {
        const a = history[j-1], b = history[j]
        if (a.states[selected] === 4 || !Number.isFinite(a.xyz[off]) || !Number.isFinite(b.xyz[off])) continue
        const movingEnd = b === current && ring.visible
        const end = movingEnd ? ring.position.toArray() : b.xyz
        segment(traceGeo,traced++,a.xyz,off,end,movingEnd ? 0 : off,colours[b.states[selected]] ?? colours[a.states[selected]])
      }
    }
    upload(pointGeo,n); upload(streakGeo,segments*2); upload(traceGeo,traced*2)
  }
  view.onFrame(draw)
  const select = (i, focus) => {
    selected = i; lastDraw = -1; refresh(); draw()
    if (focus && ring.visible) {
      const mid = ring.position.clone()
      if (gateRing.visible) mid.lerp(gateRing.position,.45)
      const d = Math.max(45,mid.distanceTo(ring.position)*2.5)
      view.flyTo([mid.x-d,mid.y+d*1.35,mid.z+d*.65],mid.toArray(),1.2)
    }
  }
  $('next-guided').onclick = () => {
    if (guided.length) select(guided[(guided.indexOf(selected)+1)%guided.length],true)
  }
  $('stadium-tracks').onchange = () => { lastDraw = -1; refresh() }
  $('reroutes-only').onchange = e => { onlyReroutes = e.target.checked; lastDraw = -1 }
  const pointer = new THREE.Vector2(), ray = new THREE.Raycaster()
  let down
  const canvas = view.renderer.domElement
  canvas.addEventListener('pointerdown', e => { down = [e.clientX,e.clientY] })
  canvas.addEventListener('pointerup', e => {
    if (!root.visible || !down || Math.hypot(e.clientX-down[0],e.clientY-down[1]) > 4) return
    const rect = canvas.getBoundingClientRect()
    pointer.set(2*(e.clientX-rect.left)/rect.width-1,1-2*(e.clientY-rect.top)/rect.height)
    ray.setFromCamera(pointer,view.camera)
    ray.params.Points.threshold = Math.max(.6,view.controls.getDistance()/250)
    pointGeo.computeBoundingSphere()
    const hits = ray.intersectObject(points).sort((a,b) => a.distanceToRay-b.distanceToRay)
    if (hits.length) select(ids[hits[0].index],false)
  })
  clear()
  return {setRun, inspecting: () => root.visible && selected !== null,
    sample: (raw, events) => { lastDraw = -1; sample(raw, events) },
    onApproval: () => { approved = true; refresh() }}
}
