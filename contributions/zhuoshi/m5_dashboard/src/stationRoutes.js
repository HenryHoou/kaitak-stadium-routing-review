import {upperWalk, walkPlayback, spectatorMarker} from './upperWalk.js'

export function stationRoutes(view, manifest, aisles) {
  const $ = id => document.getElementById(id)
  const panel = $('station-planner'), origin = $('route-origin')
  const gate = $('route-gate'), end = $('route-end'), info = $('route-info')
  const T = view.THREE, group = new T.Group()
  view.scene.add(group)
  const playback = walkPlayback(view,spectatorMarker(view),{
    box:$('route-playback'), button:$('walk-play'), slider:$('walk-distance'),
    status:$('walk-phase'), overview:$('walk-overview')
  })
  let pending, upperPending, revision = 0
  const initialMax = view.controls.maxDistance
  function clear() {
    playback.reset()
    for (const child of [...group.children]) {
      group.remove(child)
      child.geometry?.dispose()
      child.material.map?.dispose()
      child.material.dispose()
    }
  }
  function label(text, point, width=104) {
    const canvas=document.createElement('canvas')
    canvas.width=384; canvas.height=64
    const ctx=canvas.getContext('2d')
    ctx.fillStyle='#122331';ctx.fillRect(0,0,384,64)
    ctx.fillStyle='#d3f9ff';ctx.font='26px sans-serif';ctx.textAlign='center'
    ctx.fillText(text,192,42)
    const sprite=new T.Sprite(new T.SpriteMaterial({map:new T.CanvasTexture(canvas),depthTest:false,depthWrite:false, sizeAttenuation:false}))
    sprite.position.copy(view.toScene(...point))
    sprite.center.set(.5,-.2);const labelWidth = width > 20 ? .15 : .085
    sprite.scale.set(labelWidth,labelWidth/6,1);sprite.renderOrder=112
    group.add(sprite)
  }
  function line(points, color, dashed = false) {
    const geom = new T.BufferGeometry().setFromPoints(points.map(([x,y,z]) => view.toScene(x,y,z+1)))
    const settings = {color, depthTest:false, depthWrite:false}
    const mat = dashed ? new T.LineDashedMaterial({...settings,dashSize:3,gapSize:2}) : new T.LineBasicMaterial(settings)
    const path = new T.Line(geom,mat)
    path.renderOrder = 110
    path.computeLineDistances()
    group.add(path)
  }
  async function load() {
    const res = await fetch(manifest.layout === 'south_end' ? '/station-routes-south.json' : '/station-routes.json')
    if (!res.ok) throw Error('Route data unavailable.')
    const data = await res.json()
    if (data.layout !== manifest.layout || data.source_blend !== manifest.source?.source_sha256) throw Error('These routes use a different venue model.')
    for (const name of Object.keys(data.indoor)) {
      const [level,,code]=name.split('-')
      const [x,y]=data.indoor[name].A[0], [cx,cy]=manifest.frame.bowl_centre
      const compass=['E','NE','N','NW','W','SW','S','SE'][(Math.round(Math.atan2(y-cy,x-cx)*4/Math.PI)+8)%8]
      origin.add(new Option(level+' · '+(level==='L0'?'Floor ':'Lower stand ')+code.slice(1)+' · '+compass,name))
    }
    for (const name of Object.keys(data.routes).sort()) gate.add(new Option('Gate '+name,name))
    for (const name of Object.keys(data.feeders)) origin.add(new Option(name+' · partial aisle',name))
    const upper = document.createElement('optgroup')
    upper.label = 'Level 5 · numbered aisles'
    for (const id of Object.keys(aisles.aisles)) upper.append(new Option('L5 · aisle '+id,'L5-'+id))
    origin.append(upper)
    const selected = new URLSearchParams(location.search).get('aisle')
    if (selected && aisles.aisles[selected]) origin.value = 'L5-'+selected
    const query = new URLSearchParams(location.search)
    if (data.routes[query.get('gate')]) gate.value = query.get('gate')
    if ([...end.options].some(opt => opt.value === query.get('station'))) end.value = query.get('station')
    return data
  }
  async function draw() {
    const current = ++revision
    if (!panel.open) {clear();view.inspectBowl(false);view.controls.maxDistance=initialMax;return}
    try {
      const data = await (pending ??= load().catch(error => {pending=undefined; throw error}))
      if (!panel.open || current !== revision) return
      clear()
      const id = origin.value.startsWith('L5-') ? origin.value.slice(3) : null
      const partial = data.feeders[origin.value]
      let upper
      if (id) {
        upperPending ??= fetch('/m1/upper_transfers.json').then(res => {
          if (!res.ok) throw Error('Upper concourse data unavailable.')
          return res.json()
        }).catch(error => {upperPending = undefined; throw error})
        upper = await upperPending
        if (!panel.open || current !== revision) return
        if (upper.venue_hash !== aisles.venue_hash) throw Error('Upper concourse data uses a different model.')
      }
      gate.disabled = end.disabled = Boolean(partial)
      view.inspectBowl(Boolean(id || partial))
      if (partial) {
        line(partial,0xffbe67,true)
        label(origin.value, partial[0], 12)
        const c = view.toScene(...partial[0])
        view.flyTo([c.x*.75,c.y+65,c.z*.75],[c.x,c.y,c.z])
        info.textContent = 'Model seat-row aisle. The onward connection to the concourse is unverified.'
        return
      }
      const legs = data.indoor[origin.value]
      for (const opt of gate.options) opt.disabled = upper ? !upper.transfers[opt.value] : Boolean(legs && !legs[opt.value])
      if (gate.selectedOptions[0].disabled) {
        gate.value = upper ? Object.keys(upper.transfers).sort((a,b) =>
          Math.abs(+id-upper.transfers[a].between[0]-.5) - Math.abs(+id-upper.transfers[b].between[0]-.5))[0]
          : Object.keys(legs)[0]
      }
      const r=data.routes[gate.value][end.value], p=r.points
      if (legs) line(legs[gate.value],0xffbe67,true)
      const walk = upper && upperWalk(aisles.aisles, upper, id, gate.value, r)
      if (walk) {
        for (const leg of walk.slice(0,4)) line(leg.points,leg.color,true)
      }
      line(p.slice(1,-1),0x40e5eb)
      line(p.slice(0,2),0xffbe67,true)
      line(p.slice(-2),0xffbe67,true)
      for (const mark of [p[0],p[p.length-1]]) {
        const mesh=new T.Mesh(new T.SphereGeometry(4,12,8),new T.MeshBasicMaterial({color:0x8ffcf4,depthTest:false}))
        mesh.position.copy(view.toScene(...mark))
        mesh.renderOrder=111
        group.add(mesh)
      }
      label('Gate '+gate.value,p[0])
      label(end.value+' · Exit D',p[p.length-1])
      const distance=Math.round(r.network_m+r.end_gaps_m[0]+r.end_gaps_m[1])
      info.textContent=`Gate ${gate.value} → ${end.value} D · ${distance.toLocaleString()} m outdoors. Teal follows mapped paths. Dashed sections are modelled connections.`+
        (data.auxiliary_gates.includes(gate.value)?' Event-map gate position is approximate.':'')
      if (walk) {
        info.textContent = 'Aisle '+id+' → Gate '+gate.value+' → '+end.value+' D · '+distance.toLocaleString()+
          ' m outdoors. Visitor directories locate the escalators. Pink shows the estimated descent. This example assumes the gate is open.'
        const url = new URL(location.href)
        for (const [key,value] of Object.entries({aisle:id,gate:gate.value,station:end.value})) url.searchParams.set(key,value)
        history.replaceState(null,'',url)
      } else {
        const url = new URL(location.href)
        for (const key of ['aisle','gate','station']) url.searchParams.delete(key)
        history.replaceState(null,'',url)
      }
      const box=new T.Box3().setFromObject(group), c=box.getCenter(new T.Vector3()), size=box.getSize(new T.Vector3())
      const screenWidth = view.renderer.domElement.clientWidth
      const panelWidth = Math.min(screenWidth*.45,panel.closest('aside').getBoundingClientRect().right)
      const usable = Math.max(.26,1-panelWidth/screenWidth-.17)
      const span = 2*Math.tan(T.MathUtils.degToRad(view.camera.fov)/2)
      const height = Math.max(300,size.x/(span*view.camera.aspect*usable),size.z/(span*.75))
      const focusX = c.x - height*span*view.camera.aspect*panelWidth/(2*screenWidth)
      view.controls.maxDistance=Math.max(initialMax,height*1.2)
      const overview = () => view.flyTo([focusX,height,c.z+height*.18],[focusX,0,c.z])
      if (walk) playback.set(walk,end.value,overview)
      else overview()
    } catch(e) { if (current === revision) info.textContent=e.message }
  }
  panel.addEventListener('toggle',draw)
  for (const select of [origin,gate,end]) select.addEventListener('change',draw)
  if (new URLSearchParams(location.search).get('view')==='stations') panel.open=true
}
