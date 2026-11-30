// Inspect the same model-space triangle surfaces that are exported to Blender.
const colours = {L0:0xab92d9,L2:0x5cb6c4,L3:0xe5b069,L5:0x78bea3,
  portal:0xaab4bb,front_steps:0xb0aba1,aisle:0xb0aba1,stairs:0xf1c478,escalator:0xfb947f,lift:0x8eacff,ramp:0xb49ad5}
export function buildingInspection(view, manifest, model, hall) {
  const $ = id => document.getElementById(id)
  const T=view.THREE, root=new T.Group(), saved=new Map()
  const level=$('building-level'), facility=$('building-facility'), info=$('building-info')
  const button=$('building-open'), box=$('building-tools')
  const angle=$('building-angle')
  const query=new URLSearchParams(location.search)
  const originalScope=$('scope').textContent
  const trace=new T.Line(new T.BufferGeometry(),new T.LineBasicMaterial({color:0xffc14d}))
  root.add(trace)
  const row=$('building-row'), walkButton=$('building-walk'), walkState=$('building-walk-state')
  const progress=$('row-walk-progress')
  const walker=new T.Mesh(new T.SphereGeometry(.33,14,10),new T.MeshBasicMaterial({color:0xffbb34}))
  root.add(walker)
  let playing=false, distance=0, route=[], length=0
  const [cx,cy]=manifest.frame.bowl_centre
  const hallPoint=([x,y,z])=>new T.Vector3(x-cx,z,cy-y)
  const hallFrames=hall.samples.map(s=>({
    foot:hallPoint(s.foot), eye:hallPoint(s.eye),
    gaze:new T.Vector3(s.look[0],s.look[2],-s.look[1]), phase:s.phase
  }))
  let eyeView=false, previousLens
  function spectatorCamera(on) {
    if(on===eyeView) return
    eyeView=on
    const {camera,controls}=view
    if(on){
      previousLens=[camera.near,camera.fov,controls.minDistance,controls.maxPolarAngle,controls.enabled]
      camera.near=.035;camera.fov=66
      controls.minDistance=.1;controls.maxPolarAngle=Math.PI;controls.enabled=false
    } else {
      ;[camera.near,camera.fov,controls.minDistance,controls.maxPolarAngle,controls.enabled]=previousLens
    }
    camera.updateProjectionMatrix()
  }
  function positionWalker() {
    const leg=route.find(s=>distance<=s.end)??route.at(-1)
    if(leg) walker.position.lerpVectors(leg.a,leg.b,Math.min(1,(distance-leg.start)/(leg.end-leg.start)))
    if(leg && eyeView) {
      const current=hallFrames[leg.index],next=hallFrames[leg.index+1]
      const mix=T.MathUtils.clamp((distance-leg.start)/(leg.end-leg.start),0,1)
      const eye=current.eye.clone().lerp(next.eye,mix)
      const gaze=current.gaze.clone().lerp(next.gaze,mix).normalize()
      view.frameAt(eye.toArray(),eye.clone().addScaledVector(gaze,3).toArray())
      walkState.textContent=distance>=length?'At north concourse':current.phase
    }
    progress.value=length?Math.round(1000*distance/length):0
  }
  function setRoute(points) {
    route=[];distance=0;length=0;playing=false
    for(let i=1;i<points.length;i++){
      const a=points[i-1],b=points[i],d=a.distanceTo(b)
      if(d>.0001){route.push({a,b,index:i-1,start:length,end:length+d});length+=d}
    }
    walkState.textContent='';walkButton.textContent='Walk to concourse'
    positionWalker()
  }
  walkButton.onclick=()=>{
    if(!route.length) return
    if(distance>=length) distance=0
    playing=!playing
    walkButton.textContent=playing?'Pause walk':'Resume walk'
    if(!eyeView) walkState.textContent=playing?'Walking':'Paused'
  }
  progress.oninput=()=>{
    playing=false;distance=length*Number(progress.value)/1000
    positionWalker()
    walkButton.textContent=distance>=length?'Replay walk':distance?'Resume walk':'Walk to concourse'
    if(!eyeView) walkState.textContent=distance>=length?'At concourse':distance?'Paused':'At row'
  }
  view.onFrame(dt=>{
    if(!active||!playing) return
    distance=Math.min(length,distance+dt*(eyeView?1.65:2.5))
    positionWalker()
    if(distance===length){playing=false;walkButton.textContent='Replay walk';walkState.textContent=eyeView?'At north concourse':'At concourse'}
  })
  let data, active=false, pos, target, restorePlanner=false
  root.visible=false
  view.scene.add(root)
  function fit(objects, near=false) {
    const bounds=new T.Box3()
    for (const object of objects) bounds.expandByObject(object)
    if (bounds.isEmpty()) return
    const c=bounds.getCenter(new T.Vector3()), size=bounds.getSize(new T.Vector3())
    const d=Math.max(near?26:90,size.x/view.camera.aspect,size.z,size.y*1.5)
    const overhead=angle.value==='plan'
    let direction=overhead ? new T.Vector3(0,1,.0001) : new T.Vector3(1.05,.98,.45).normalize()
    const portal=objects.find(o=>o.userData.part?.kind==='portal')
    if (near && portal && !overhead) {
      // Stand on the pitch side of the selected opening.
      direction=new T.Vector3(-c.x,0,-c.z).normalize()
      direction.y=.34
      direction.normalize()
    }
    const distance=overhead ? Math.max(near?34:80,size.z*1.7,size.x*2.25/view.camera.aspect) : (near && portal ? Math.max(26,size.length()*1.65) : d*1.65)
    // Leave the building centred in the canvas area beside the inspector.
    const left=box.closest('aside').getBoundingClientRect().right
    const shift=distance*Math.tan(T.MathUtils.degToRad(view.camera.fov)/2)*view.camera.aspect*left/view.renderer.domElement.clientWidth
    c.addScaledVector(new T.Vector3(direction.z,0,-direction.x).normalize(),-shift)
    view.frameAt(c.clone().addScaledVector(direction,distance).toArray(),c.toArray())
  }
  function refresh() {
    if (!data) return
    const selected=facility.value, floor=level.value, visible=[], focus=[]
    const inHall=selected===hall.id
    spectatorCamera(inHall)
    const link=data.links.find(l=>l.id===selected)
    const walks=link?.row_walks??[]
    $('row-walk-tools').hidden=!walks.length && !inHall
    row.parentElement.hidden=inHall
    angle.parentElement.hidden=inHall
    if(row.dataset.facility!==selected){
      row.replaceChildren(...walks.map((w,i)=>new Option(w.z.toFixed(2)+' m · '+w.side+' facing uphill',i)))
      row.dataset.facility=selected
    }
    const walk=walks[row.selectedIndex]
    view.sliceBuilding(inHall ? "all" : floor,walk ? walk.z+1.5 : 0)
    view.hallEnclosure(inHall)
    for (const obj of root.children) {
      if(obj===trace || obj===walker) continue
      const m=obj.userData.part
      obj.visible=(!inHall || m.structural || ['floor','front_steps','portal'].includes(m.kind)) && (floor==='all' || m.levels.includes(floor)) && !(floor==='all' && m.kind==='floor' && m.levels[0]==='L0')
      if (!obj.visible) continue
      const pick = selected && (m.facility??m.id)===selected
      const solid=['portal','front_steps','aisle'].includes(m.kind)
      obj.material.opacity=solid || pick ? 1 : m.kind==='floor' ? (selected ? .14 : floor==='all' ? .40 : .83) :
        selected && !pick ? .18 : m.kind==='lift' ? .75 : 1
      obj.material.depthTest=!pick || ['aisle','front_steps','portal'].includes(m.kind)
      if (m.id==='L5') {
        const entrance=selected.startsWith('Aisle ')
        obj.material.color.setHex(entrance?0x606971:colours.L5)
        obj.material.transparent=!entrance
        obj.material.opacity=entrance?1:obj.material.opacity
        obj.material.depthWrite=entrance
        // Keep the gallery floor just below the stair slab at their shared seam.
        obj.position.y=entrance?-.04:0
        obj.renderOrder=entrance?0:10
      }
      if (pick) focus.push(obj)
      visible.push(obj)
    }
    const path=walk?.points??link?.walk
    walker.visible=Boolean(walk)
    trace.visible=Boolean(path)
    setRoute(inHall?hallFrames.map(s=>s.foot):walk?path.map(([x,y,z])=>view.toScene(x,y,z+.38)):[])
    if(trace.visible) {
      trace.geometry.dispose()
      trace.geometry=new T.BufferGeometry().setFromPoints(path.map(([x,y,z])=>view.toScene(x,y,z+.13)))
      focus.push(trace)
    }
    if(!inHall) fit(focus.length?focus:visible,Boolean(focus.length))
    info.textContent=inHall ? 'Original Blender north passage · front row to the food and beverage hall. Illustrative interior.' : link ? link.id+' · '+link.stops.map(s=>s[0]).join(' ↔ ')+' · '+link.status :
      floor==='all' ? 'Lower bowl fitted to the seating plan. Select a floor to inspect its circulation.' :
      floor==='L3' ? 'South Terrace and its five modelled stair connections to L2.' :
      floor==='L5' ? 'Upper gallery, numbered aisles and approaches to the lifts and escalators.' :
      floor==='L0' ? 'Concert floor and four modelled pitch connections for the selected stage.' :
      'Main concourse and 50 aisles, including the eight directory-based west entrances.'
    const url=new URL(location.href)
    url.searchParams.set('view','building');url.searchParams.set('level',floor)
    url.searchParams.set('angle',angle.value)
    if(selected) url.searchParams.set('facility',selected); else url.searchParams.delete('facility')
    history.replaceState(null,'',url)
  }
  function options(preselect='') {
    facility.replaceChildren(new Option('All facilities',''))
    if(level.value==='all'||level.value===hall.floor_level) facility.add(new Option(hall.id,hall.id))
    for(const link of data.links.filter(l=>level.value==='all'||l.stops.some(s=>s[0]===level.value))) {
      facility.add(new Option(link.id,link.id))
    }
    if ([...facility.options].some(o=>o.value===preselect)) facility.value=preselect
    refresh()
  }
  async function open() {
    if(active) return
    button.disabled=true
    try {
      if(!data){
        for(const m of model.meshes.filter(m=>!m.preset||m.preset===manifest.layout)){
          const geom=new T.BufferGeometry(), coords=[]
          for(const tri of m.building_triangles??m.triangles) for(const p of tri) coords.push(...view.toScene(...p).toArray())
          geom.setAttribute('position',new T.Float32BufferAttribute(coords,3))
          geom.computeVertexNormals()
          const solid=['portal','front_steps','aisle'].includes(m.kind)
          const Material=solid ? T.MeshStandardMaterial : T.MeshBasicMaterial
          const material=new Material({color:colours[m.kind]??colours[m.levels[0]],side:T.DoubleSide,transparent:!solid,depthWrite:solid,polygonOffset:true,polygonOffsetFactor:-2,polygonOffsetUnits:-3})
          const object=new T.Mesh(geom,material)
          object.receiveShadow=solid;object.castShadow=m.kind==='portal'
          object.userData.part=m;object.renderOrder=solid ? 0 : m.kind==='floor'?10:15
          root.add(object)
        }
        data=model
      }
      restorePlanner=$('station-planner').open
      if(restorePlanner) $('station-planner').open=false
      pos=view.camera.position.clone();target=view.controls.target.clone()
      for(const obj of view.scene.children) {
        if(obj===root || obj.isLight || view.buildingContext.has(obj)) continue
        saved.set(obj,obj.visible);obj.visible=false
      }
      for(const obj of view.contextDetails) {saved.set(obj,obj.visible);obj.visible=false}
      view.buildingMode(true)
      active=root.visible=true
      document.body.classList.add('building-view')
      box.hidden=false;button.textContent='Back to stadium'
      $('scope').textContent='public circulation model · '+(manifest.layout==='south_end'?'south':'north')+' stage'
      level.value=data.levels.includes(query.get('level'))?query.get('level'):'all'
      angle.value=query.get('angle')==='plan'?'plan':'oblique'
      options(query.get('facility')??'')
    }catch(error){button.textContent=error.message}
    finally{button.disabled=false}
  }
  function close() {
    playing=false;spectatorCamera(false)
    active=root.visible=false;box.hidden=true
    view.hallEnclosure(false)
    view.buildingMode(false)
    for(const [obj,visible] of saved)obj.visible=visible
    saved.clear();button.textContent='Building circulation'
    document.body.classList.remove('building-view')
    $('scope').textContent=originalScope
    view.frameAt(pos.toArray(),target.toArray())
    const url=new URL(location.href)
    if(restorePlanner) { $('station-planner').open=true; url.searchParams.set('view','stations') }
    else url.searchParams.delete('view')
    url.searchParams.delete('angle');url.searchParams.delete('level');url.searchParams.delete('facility')
    history.replaceState(null,'',url)
  }
  button.onclick=()=>active?close():open()
  level.onchange=()=>options(facility.value)
  facility.onchange=refresh
  angle.onchange=refresh
  row.onchange=refresh
  if(query.get('view')==='building') open()
}
