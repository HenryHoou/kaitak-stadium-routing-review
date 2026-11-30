import * as THREE from 'three'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'
import { assemblyArrival } from './assemblyArrival.js'
import { eventFloor } from './eventFloor.js'
import { unifiedScene } from './unifiedScene.js'

// The architectural assembly owns geometry and provenance only. Live runs and
// the existing M2 routing / guidance contracts continue to use their adapters.
export async function sourceAssembly(view, teamManifest) {
  const $ = id => document.getElementById(id)
  const base = '/assembly/direct-pitch/'
  const get = async name => {
    const response = await fetch(base + name)
    if (!response.ok) throw new Error(`${name}: ${response.status}`)
    return response.json()
  }
  const manifestFile = 'Manifest.json'
  const manifest = await get(manifestFile)
  const root = new THREE.Group(); root.name = 'Complete architectural assembly'; root.visible = false
  view.scene.add(root)
  const versions = new Map(), loader = new GLTFLoader(), savedVisibility = new Map()
  const matrix = new THREE.Matrix4().set(...manifest.model_to_scene.flat())
  const levels = Object.entries(manifest.levels).sort((a,b) => a[1].title.localeCompare(b[1].title, 'en', {numeric:true}))
  const sourceHeight = id => manifest.heights[id]?.elevation_m ?? 6
  let current = 'inferred', active = false, loading = 0, annotations, seats, reviews, shafts, picked
  let arrivalReplay, entranceRecords, floorSeating
  let simulationSurfaces
  let previousScope=''
  const stage = new THREE.Group(); stage.name = 'Team stage layout'; root.add(stage)
  // Keep Haoran's actual north/south stage transform in the shared frame.
  view.scene.updateMatrixWorld(true)
  const stageSources=[]
  for(const child of view.scene.children.filter(child=>child!==root)) child.traverse(object => {
    if (!object.isMesh || !['stage','stage_screens'].includes(object.name)) return
    stageSources.push(object)
  })
  const stageModel=await loader.loadAsync(base+(manifest.team_stage_file??'Team-stage.glb'))
  if(!stageSources.length) throw new Error('Team stage transform unavailable')
  stageModel.scene.matrixAutoUpdate=false;stageModel.scene.matrix.copy(stageSources[0].matrixWorld)
  stageModel.scene.traverse(object=>{
    if(!object.isMesh)return
    const screen=object.userData.stage_material==='screen'
    object.material=new THREE.MeshStandardMaterial(screen
      ? {color:'#05070b',emissive:'#6a5cff',emissiveIntensity:2.4}
      : {color:'#1b212e',roughness:.6,metalness:.3})
    object.castShadow=true;object.receiveShadow=!screen
  })
  stage.add(stageModel.scene)
  const focusMarker = new THREE.Mesh(new THREE.SphereGeometry(.25,12,8), new THREE.MeshBasicMaterial({color:'#ffc779'}))
  focusMarker.visible = false; root.add(focusMarker)
  $('building-open').hidden = false
  $('building-open').textContent = 'Inspect building model'
  $('building-angle').innerHTML = '<option value="oblique">Building cutaway</option><option value="plan">Plan · north up</option>'
  $('building-level').replaceChildren(new Option('Stadium · all levels','stadium'),new Option('Precinct · all areas','all'))
  $('building-level').add(new Option('Pitch and ground access','ground'))
  for (const [id,level] of levels) $('building-level').add(new Option(level.title,id))
  const info = message => { $('building-info').textContent = message }
  const note = () => {
    const text = current === 'original'
      ? 'Original online seating model, unchanged. Procedural geometry from the published seating plan; not a BIM model.'
      : current === 'source' ? manifest.source_note : manifest.inference_note
    info(`${text} ${manifest.preserved.seat_ids.toLocaleString()} original seat IDs retained.`)
  }
  function wantedLevel(id) {
    const selected = $('building-level').value
    return selected === 'all' || selected === 'ground' && manifest.levels[id]?.name === 'GF' || selected === 'stadium' && manifest.levels[id]?.title.startsWith('Kai Tak Stadium') || selected === id
  }
  function wantedNode(data) {
    if(data.layout&&data.layout!==teamManifest.layout)return false
    if (data.component === 'external') return $('assembly-approaches').checked && ['all','ground'].includes($('building-level').value)
    if (data.level_ids) return data.level_ids.some(wantedLevel)
    if (data.level_id) return wantedLevel(data.level_id)
    if (data.component === 'bowl') {
      const selected = $('building-level').value, title = manifest.levels[selected]?.title ?? ''
      if(!data.tier) return ['all','stadium'].includes(selected) || title.startsWith('Kai Tak Stadium')
      return ['all','stadium'].includes(selected) || title.startsWith('Kai Tak Stadium') && (data.tier === 'upper' ? title.endsWith('5F') : !title.endsWith('5F'))
    }
    return true
  }
  function applyFilters() {
    simulationSurfaces?.apply(current==='inferred',$('building-level').value)
    arrivalReplay?.setVisible(active && current === 'inferred')
    for (const [version,group] of versions) {
      group.visible = version === current
      group.traverse(object => {
        if (object.userData.assetRoot) object.visible = wantedNode(object.userData)
        else if (object.isMesh && !object.isInstancedMesh && version !== 'original') object.visible = wantedNode(object.userData)
      })
    }
    if (annotations) {
      annotations.visible = current !== 'original' && $('assembly-annotations').checked
      for (const child of annotations.children) child.visible = child.userData.modelVersion === current && wantedLevel(child.userData.level_id)
    }
    if (reviews) {
      reviews.visible = current === 'inferred' && $('assembly-markers').checked
      for (const child of reviews.children) child.visible = child.userData.level_ids.some(wantedLevel) || (!child.userData.level_ids.length && $('building-level').value === 'all')
    }
    if (shafts) {
      shafts.visible=current==='inferred'
      for(const child of shafts.children) child.visible=child.userData.level_ids.some(wantedLevel)
    }
    if (seats) {
      seats.visible = current === 'inferred' && $('assembly-seats').checked && $('building-level').value !== 'ground'
      const title = manifest.levels[$('building-level').value]?.title ?? ''
      for (const child of seats.children) child.visible = !title || title.startsWith('Kai Tak Stadium') && (title.endsWith('5F') ? child.userData.tier === 'upper' : child.userData.tier !== 'upper')
    }
    floorSeating?.apply(current,$('building-level').value === 'ground' ? floorSeating.entry.level_id : $('building-level').value,$('assembly-seats').checked)
    stage.visible = current === 'inferred' && (['stadium','all','ground'].includes($('building-level').value)||$('building-level').value===floorSeating?.entry.level_id)
    stage.traverse(object=>{
      if(object.userData.stage_part==='overhead_rigging')object.visible=$('assembly-rigging').checked
    })
    if (picked) focusMarker.visible = true
  }
  async function loadVersion(version) {
    if (versions.has(version)) return versions.get(version)
    const group = new THREE.Group(); group.name = version; root.add(group); versions.set(version,group)
    try {
      if (version === 'original') {
        const model = await loader.loadAsync(base + manifest.original_file)
        model.scene.applyMatrix4(new THREE.Matrix4().set(...manifest.original_to_scene.flat()))
        group.add(model.scene)
      } else {
        const files = manifest.files.filter(f => f.version === version&&(!f.layout||f.layout===teamManifest.layout))
        const graded = new Set(files.filter(f => f.component === 'grading').map(f => f.level_id))
        // A graded full-area file replaces the flat inspection placement of
        // the same floor, while the original file stays in the source version.
        const assets = files.filter(f => !(version === 'inferred' && graded.has(f.level_id) && !f.component))
        const jobs = assets.map(async file => {
          const model = await loader.loadAsync(base + file.file)
          model.scene.position.set(-teamManifest.frame.bowl_centre[0],0,teamManifest.frame.bowl_centre[1])
          model.scene.userData = {...model.scene.userData,...file,assetRoot:true}
          model.scene.traverse(object => {
            if (!object.isMesh) return
            if (!object.geometry.getAttribute('normal')) object.geometry.computeVertexNormals()
            object.receiveShadow = true
            object.material.side = THREE.DoubleSide
            object.material.roughness = .9
            object.userData = {...file,...object.userData}
            if (object.userData.assumption_id === 'EVENT-EXTERNAL-ACCESS') {
              object.material = new THREE.MeshBasicMaterial({color:'#397d83',side:THREE.DoubleSide})
            }
          })
          group.add(model.scene)
        })
        await Promise.all(jobs)
      }
      return group
    } catch (error) {
      root.remove(group); versions.delete(version); throw error
    }
  }
  async function loadAnnotations() {
    if (annotations) return
    const data = await get('Annotations.json'); annotations = new THREE.Group(); root.add(annotations)
    const groups = new Map()
    for (const record of data) {
      const category = record.layer === 'mapxus_gate' ? 'gate' : record.layer === 'mapxus_wall' ? 'wall' : 'fixture'
      for(const modelVersion of ['source','inferred']) {
        const key = `${modelVersion}|${record.level_id}|${category}`
        if (!groups.has(key)) groups.set(key,{points:[],level_id:record.level_id,category,modelVersion})
        const lines=modelVersion === 'inferred' ? (record.inferred_lines ?? record.lines) : record.lines
        for (const line of lines) for (let i=1;i<line.length;i++) groups.get(key).points.push(...line[i-1],...line[i])
      }
    }
    for (const group of groups.values()) {
      const geometry = new THREE.BufferGeometry().setAttribute('position',new THREE.Float32BufferAttribute(group.points,3))
      const lines = new THREE.LineSegments(geometry,new THREE.LineBasicMaterial({color:{gate:'#f2ca85',wall:'#a8b4c0',fixture:'#8ba2af'}[group.category],transparent:true,opacity:.75}))
      lines.userData.level_id = group.level_id;lines.userData.modelVersion=group.modelVersion;annotations.add(lines)
    }
  }
  async function loadSeats() {
    if (seats) return
    const records = await get('Seats.json'); seats = new THREE.Group(); seats.name = 'Original seat identities, inferred heights'; root.add(seats)
    const parts = [new THREE.BoxGeometry(.19,.05,.15).translate(0,.055,.175),new THREE.BoxGeometry(.19,.035,.17).translate(0,.065,.18)]
    const material = new THREE.MeshStandardMaterial({roughness:.8})
    const point = new THREE.Vector3(), rotation = new THREE.Quaternion(), up = new THREE.Vector3(0,0,1), unit = new THREE.Vector3(1,1,1)
    for (const tier of ['lower','upper']) {
      const selected = records.filter(r => !r.accessible && (r.section>=500 ? 'upper':'lower') === tier)
      for (const part of parts) {
        const mesh = new THREE.InstancedMesh(part,material,selected.length); mesh.userData = {tier,seatRecords:selected}
        for (let i=0;i<selected.length;i++) {
          const seat=selected[i], local=new THREE.Matrix4().compose(point.fromArray(seat.model_xyz),rotation.setFromAxisAngle(up,seat.yaw),unit)
          mesh.setMatrixAt(i,new THREE.Matrix4().multiplyMatrices(matrix,local));mesh.setColorAt(i,new THREE.Color(seat.color))
        }
        mesh.computeBoundingSphere();mesh.receiveShadow=true;seats.add(mesh)
      }
      const accessible = records.filter(r=>r.accessible && (r.section>=500?'upper':'lower')===tier)
      const geometry = new THREE.RingGeometry(.30,.34,4).rotateX(-Math.PI/2)
      const mesh = new THREE.InstancedMesh(geometry,new THREE.MeshBasicMaterial({side:THREE.DoubleSide}),accessible.length)
      mesh.userData={tier,seatRecords:accessible}
      accessible.forEach((seat,i)=>{
        mesh.setMatrixAt(i,new THREE.Matrix4().makeTranslation(...seat.scene_xyz.map((x,j)=>x+(j===1?.04:0))))
        mesh.setColorAt(i,new THREE.Color(seat.alt?'#cfbd98':'#72cce4'))
      });mesh.computeBoundingSphere();seats.add(mesh)
    }
    seats.userData.records = records
  }
  async function loadReviews() {
    if (reviews) return
    const data = await get('Review-points.json'); reviews = new THREE.Group(); root.add(reviews)
    const geometry = new THREE.OctahedronGeometry(.65), material = new THREE.MeshBasicMaterial({color:'#ffbd71',wireframe:true})
    for (const record of data) {
      const marker = new THREE.Mesh(geometry,material);marker.position.fromArray(record.position);marker.position.y+=1
      marker.userData = record; reviews.add(marker)
    }
  }
  async function loadLiftShafts() {
    if(shafts)return
    const data=await get('Lift-shafts.json');shafts=new THREE.Group();shafts.name='Lift shafts and mapped stops';root.add(shafts)
    for(const record of data) {
      const points=[]
      for(const line of record.lines)for(let i=1;i<line.length;i++)points.push(...line[i-1],...line[i])
      const geometry=new THREE.BufferGeometry().setAttribute('position',new THREE.Float32BufferAttribute(points,3))
      const lines=new THREE.LineSegments(geometry,new THREE.LineBasicMaterial({color:'#8ebee1',transparent:true,opacity:.8}))
      lines.userData=record;shafts.add(lines)
    }
  }
  function frameSelection() {
    let centre=new THREE.Vector3(0,12,0), span=155
    const selected=$('building-level').value
    if(selected==='all') {centre.set(0,7,-150);span=420}
    else if(!['stadium','all','ground'].includes(selected)) {
      const group=versions.get(current), box=new THREE.Box3()
      group?.traverse(object=>{if(object.userData.assetRoot && object.userData.level_id===selected && object.visible) box.expandByObject(object)})
      if(!box.isEmpty()) {box.getCenter(centre);span=Math.max(box.max.x-box.min.x,box.max.z-box.min.z)*.65}
    }
    const plan=$('building-angle').value==='plan'
    view.flyTo(centre.clone().add(plan?new THREE.Vector3(0,span*2.5,.2):new THREE.Vector3(-span*1.4,span*1.1,span*1.4)).toArray(),centre.toArray(),1)
  }
  async function changeVersion() {
    const serial=++loading;current=$('assembly-version').value;info('Loading complete model areas…')
    try {
      await loadVersion(current)
      if(current!=='original') await loadAnnotations()
      if(current==='inferred') await Promise.all([loadSeats(),loadReviews(),loadLiftShafts()])
      if(current!=='original'&&!floorSeating)floorSeating=await eventFloor(root,manifest,teamManifest.layout,get)
      if(current==='inferred'&&!simulationSurfaces)simulationSurfaces=await unifiedScene(view,root,manifest,teamManifest.layout,base)
      if(serial!==loading)return
      applyFilters();note();frameSelection()
    } catch(error) {info('Model load failed: '+error.message);console.error(error)}
  }
  function leave() {
    arrivalReplay?.setVisible(false)
    active=false;root.visible=false;document.body.classList.remove('building-view');$('building-tools').hidden=true
    for(const [object,visible] of savedVisibility) object.visible=visible
    savedVisibility.clear();view.buildingMode(false);$('building-open').textContent='Inspect building model'
    $('scope').textContent=previousScope
    view.controls.minDistance=25;view.camera.near=2;view.camera.updateProjectionMatrix()
    focusMarker.visible=false
    const url=new URL(location.href);url.searchParams.delete('view');history.replaceState(null,'',url)
  }
  async function enter() {
    active=true
    const url=new URL(location.href);url.searchParams.set('view','building');history.replaceState(null,'',url)
    previousScope=$('scope').textContent
    $('scope').textContent=`${manifest.review_label ?? 'Complete area model'} · ${manifest.preserved.floors} map levels · ${manifest.preserved.seat_ids.toLocaleString()} bowl IDs${manifest.event_floor?` · ${manifest.event_floor.source_temporary_seats.toLocaleString()} temporary chairs`:''}`
    for(const object of view.scene.children) {
      if(object===root || object.isLight || object.isCamera || object.geometry?.type==='SphereGeometry')continue
      savedVisibility.set(object,object.visible);object.visible=false
    }
    root.visible=true;document.body.classList.add('building-view');$('building-tools').hidden=false
    view.buildingMode(true);$('building-open').textContent='Back to live twin';view.controls.minDistance=.7;view.camera.near=.08;view.camera.updateProjectionMatrix()
    const precinct=new URLSearchParams(location.search).get('scope')==='precinct'
    if(precinct){$('building-level').value='all';$('assembly-approaches').checked=true}
    await changeVersion()
    if(precinct)arrivalReplay?.frameCrowd?.()
    if(!entranceRecords) {
      entranceRecords=await get(manifest.entrances_file ?? 'Entrances.json')
      for(const r of entranceRecords) $('assembly-entrance').add(new Option(r.label,r.id))
    }
    const entrance=new URLSearchParams(location.search).get('entrance')
    if(entranceRecords.some(r=>r.id===entrance)) {
      $('assembly-entrance').value=entrance
      await inspectEntrance('approach')
    }
    if(new URLSearchParams(location.search).get('area')==='concert-floor')inspectEventFloor()
  }
  // Keep useful depth precision when moving between seats and the precinct.
  // Adapt only the inspection camera: geometry and source layers stay intact.
  view.onFrame(() => {
    if (!active) return
    const distance=view.camera.position.distanceTo(view.controls.target)
    const near=Math.max(.03,Math.min(2,distance/80))
    if (Math.abs(view.camera.near-near)>1e-4) {
      view.camera.near=near;view.camera.updateProjectionMatrix()
    }
  })
  function inspectSeat(record) {
    picked=record;focusMarker.position.fromArray(record.scene_xyz);focusMarker.position.y+=.7
    focusMarker.visible=true
    const p=focusMarker.position;view.flyTo([p.x-3,p.y+3,p.z+4],p.toArray(),.7)
    $('assembly-selection').textContent=record.seat_role==='temporary_concert_floor'
      ? `${record.id} · Team source instance ${record.source_instance_index}. Temporary row labels are inferred. ${record.display_version==='source'?'Unadjusted team layout. Inspection height matches the displayed App GF; original source height is retained in the download.':'Chair feet registered to the App GF floor.'} ${record.layout==='south_end'&&record.display_version!=='source'?'The complete chair grid has a recorded +1.30 / −1.30 m plan translation to clear the pitch boundary.':''}`
      : `Section ${record.section} · Row ${record.row} · Seat ${record.seat}. Original identity and plan position retained. ${record.accessible?'Accessible-space source symbol.':'Folded empty pan; inferred row height.'}`
  }
  function inspectEventFloor() {
    if(!floorSeating)return
    $('building-level').value=floorSeating.entry.level_id;applyFilters();floorSeating.frame(view)
    picked=undefined;focusMarker.visible=false
    $('assembly-selection').textContent=`Concert floor · ${floorSeating.data.seats.length.toLocaleString()} retained temporary chairs. Complete row spaces, main aisles and perimeter areas are modeled. Event permission, temporary row labels and south layout adjustment are inferred. ${floorSeating.entry.acceptance_note}`
    const url=new URL(location.href);url.searchParams.set('area','concert-floor');url.searchParams.delete('entrance');history.replaceState(null,'',url)
  }
  async function inspectEntrance(side='approach') {
    const record=entranceRecords?.find(r=>r.id===$('assembly-entrance').value)
    if(!record)return
    arrivalReplay?.setVisible(false)
    if(current!=='inferred') {$('assembly-version').value='inferred';await changeVersion()}
    $('building-level').value=record.inspection_scope ?? record.level_id;applyFilters()
    picked=undefined;focusMarker.visible=false
    view.flyTo(record[side+'_camera'],record[side+'_target'],.8)
    $('assembly-selection').textContent=record.label+'. '+record.description
    if(record.reference_url && /^https:\/\//.test(record.reference_url)) {
      const reference=document.createElement('a')
      reference.href=record.reference_url;reference.target='_blank';reference.rel='noopener noreferrer'
      reference.textContent=record.reference_label ?? 'Reference photograph'
      $('assembly-selection').append(document.createTextNode(' '),reference)
    }
    $('assembly-entrance-rear').textContent=record.rear_label ?? 'Concourse side'
    const url=new URL(location.href);url.searchParams.set('entrance',record.id);url.searchParams.delete('area');url.searchParams.delete('replay');url.searchParams.delete('person');history.replaceState(null,'',url)
  }
  $('building-open').onclick=()=>active?leave():enter()
  $('assembly-version').onchange=changeVersion
  $('building-level').onchange=()=>{applyFilters();frameSelection()}
  $('building-angle').onchange=frameSelection
  for(const id of ['assembly-annotations','assembly-markers','assembly-seats','assembly-approaches','assembly-rigging']) $(id).onchange=applyFilters
  $('assembly-find-seat').onclick=async()=>{
    await loadSeats();const query=$('assembly-seat-id').value.trim().toUpperCase(), record=seats.userData.records.find(r=>r.id===query)??floorSeating?.find(query,current)
    if(record)inspectSeat(record);else $('assembly-selection').textContent='Use a printed bowl ID such as 520-AA-1, or a temporary floor ID such as FLOOR-R001-C001.'
  }
  $('assembly-event-floor').onclick=inspectEventFloor
  $('assembly-entrance').onchange=()=>inspectEntrance('approach')
  $('assembly-entrance-front').onclick=()=>inspectEntrance('approach')
  $('assembly-entrance-rear').onclick=()=>inspectEntrance('concourse')
  const ray=new THREE.Raycaster(),cursor=new THREE.Vector2();let down
  view.renderer.domElement.addEventListener('pointerdown',e=>{down=[e.clientX,e.clientY]})
  view.renderer.domElement.addEventListener('pointerup',e=>{
    if(!active || !down || Math.hypot(e.clientX-down[0],e.clientY-down[1])>4)return
    const box=view.renderer.domElement.getBoundingClientRect();cursor.set((e.clientX-box.left)/box.width*2-1,-(e.clientY-box.top)/box.height*2+1)
    ray.setFromCamera(cursor,view.camera)
    const targets=[...(seats?.visible?seats.children.filter(c=>c.visible):[]),...(floorSeating?.meshes()??[]),...(reviews?.visible?reviews.children.filter(c=>c.visible):[])]
    const hit=ray.intersectObjects(targets,false)[0]
    if(hit?.object.userData.seatRecords)inspectSeat(hit.object.userData.seatRecords[hit.instanceId])
    else if(hit) $('assembly-selection').textContent=`${hit.object.userData.type}: ${hit.object.userData.id}. ${hit.object.userData.reason}`
  })
  const links=$('assembly-downloads')
  for(const [name,file] of [['Manifest',manifestFile],['Assumptions','Assumptions.json'],['Source inventory','Source-inventory.json'],['Original seats','Original-seating.glb'],['Team stage provenance','Team-stage-provenance.json'],...(manifest.review_file?[['Portal evidence',manifest.review_file]]:[])]) {
    const a=document.createElement('a');a.href=base+file;a.textContent=name;a.download=file;links.append(a)
  }
  const floorFile=manifest.event_floor?.layouts.find(r=>r.layout===teamManifest.layout)?.file
  if(floorFile){const a=document.createElement('a');a.href=base+floorFile;a.textContent='Concert floor seats';a.download=floorFile;links.append(a)}
  // A geometry review must not show a recording from a different frozen bowl.
  if(manifest.arrival_preview_enabled!==false) arrivalReplay=await assemblyArrival(view,root,manifest)
  else $('assembly-arrival').hidden=true
  if(new URLSearchParams(location.search).get('view')==='building') await enter()
  return {enter,leave,root,manifest,get current(){return current},get seats(){return seats},versions,applyFilters}
}
