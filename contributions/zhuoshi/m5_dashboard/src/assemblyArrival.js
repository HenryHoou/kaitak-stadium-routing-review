import * as THREE from 'three'
import { LineSegments2 } from 'three/addons/lines/LineSegments2.js'
import { LineSegmentsGeometry } from 'three/addons/lines/LineSegmentsGeometry.js'
import { crowdNoticeStatus, walkingSegments } from './replayTrail.js'
import { LineMaterial } from 'three/addons/lines/LineMaterial.js'

// Complete recorded and live microscopic movement in the same architectural
// scene. Full-assembly approvals use their own source-matched M2 session.
export async function assemblyArrival(view, root, manifest) {
  const $=id=>document.getElementById(id), panel=$('assembly-arrival')
  const group=new THREE.Group();group.name='Recorded transport-to-seat audience';root.add(group)
  let runs=[],run,mesh,trace,playing=false,visible=false,time=0,previous=0,busy=false,lastFrame=-1,selection=0,request=0
  let fullPoints=[],followTarget=null,personHistory=null
  let overview=false,overviewSaved=null
  let live=null,liveBusy=false,liveProposal=null,liveTimer=0,rerouted=new Map(),lastHistoryWall=0,rerouteSelection=-1
  const cutPlane=new THREE.Plane(new THREE.Vector3(0,-1,0),0)
  let savedClipping=null
  const matrix=new THREE.Matrix4().set(...manifest.model_to_scene.flat()), point=new THREE.Vector3(), transform=new THREE.Matrix4()
  const colors=[new THREE.Color('#8598a7'),new THREE.Color('#66d7cf'),new THREE.Color('#e9b76c'),new THREE.Color('#94b9e0'),new THREE.Color('#bd95a5')]
  const selectedColor=new THREE.Color('#fff0b4'),reroutedColor=new THREE.Color('#e779bb')
  const info=text=>{$('arrival-replay-status').textContent=text}
  const clock=seconds=>`${Math.floor(seconds/60)}:${String(Math.floor(seconds%60)).padStart(2,'0')}`
  const get=async url=>{const r=await fetch(url);if(!r.ok)throw new Error(`Recording unavailable (${r.status})`);return r.json()}
  const position=(x,y,z)=>point.set(x*run.model_units_per_metre,y*run.model_units_per_metre,(z-run.vertical_datum_m)*run.model_units_per_metre).applyMatrix4(matrix)
  function audienceBand() {
    const id=$('building-level').value
    const stadium=Object.keys(manifest.levels).filter(k=>manifest.levels[k].title.startsWith('Kai Tak Stadium'))
    const level=id==='ground'?stadium.find(k=>manifest.levels[k].name==='GF'):id
    const h=manifest.heights[level]?.elevation_m
    if(h==null)return null
    const heights=Object.keys(manifest.levels).filter(k=>manifest.levels[k].owner===manifest.levels[level]?.owner)
      .map(k=>manifest.heights[k]?.elevation_m).filter(Number.isFinite)
    const below=Math.max(-Infinity,...heights.filter(v=>v<h)),above=Math.min(Infinity,...heights.filter(v=>v>h))
    return [(h+below)/2,(h+above)/2]
  }
  async function unpack(encoded) {
    const bytes=Uint8Array.from(atob(encoded),c=>c.charCodeAt(0))
    return new Response(new Blob([bytes]).stream().pipeThrough(new DecompressionStream('deflate'))).arrayBuffer()
  }
  function acceptanceLabel(item){
    const report=item.replay_acceptance
    if(report?.requirements){
      const replay=report.replay_passed?'Replay complete':'Replay incomplete'
      const statuses=Object.values(report.requirements).map(check=>check.status)
      const movement=statuses.includes('fail')?'movement checks failed':statuses.includes('unverified')?'movement checks pending':'movement checks passed'
      return replay+' · '+movement
    }
    if(report)return report.passed?'Replay verified':'Verification failed'
    return item.result?.all_arrived?'Verification pending':'Diagnostic recording'
  }
  async function showFrame() {
    if(!run||busy||!visible)return
    busy=true;const serial=request,current=run,requestedTime=time
    try {
      const frame=await get(`/api/assembly-arrivals/${run.key}/frame?time_s=${requestedTime}`)
      const [xyz,states]=await Promise.all([unpack(frame.positions),unpack(frame.states)])
      if(serial!==request||current!==run||(!playing&&time!==requestedTime))return
      const positions=new Float32Array(xyz),state=new Uint8Array(states);lastFrame=frame.t
      let visibleCount=0
      const band=audienceBand()
      if(trace)trace.visible=!band
      for(let i=0;i<run.people;i++) {
        position(...positions.subarray(i*3,i*3+3));point.y+=.85
        // Completed people have left the simulated space. Keep only the
        // selected endpoint marker, rather than stacking retired bodies.
        const elevation=positions[i*3+2]
        const shown=(!band||(elevation>=band[0]&&elevation<band[1]))&&(state[i]===1||state[i]===2||(state[i]>=3&&i===selection))
        const changed=rerouted.get(i)
        const color=i===selection?selectedColor:changed&&changed.t<=frame.t?reroutedColor:colors[state[i]]
        if(mesh.isPoints){
          if(shown){
            mesh.geometry.attributes.position.setXYZ(visibleCount,point.x,point.y,point.z)
            mesh.geometry.attributes.color.setXYZ(visibleCount,color.r,color.g,color.b)
            visibleCount++
          }
        }else{
          transform.makeScale(shown?1:0,shown?1:0,shown?1:0);transform.setPosition(point)
          mesh.setMatrixAt(i,transform);mesh.setColorAt(i,color)
        }
      }
      if(mesh.isPoints){
        mesh.geometry.setDrawRange(0,visibleCount)
        mesh.geometry.attributes.position.needsUpdate=true;mesh.geometry.attributes.color.needsUpdate=true
      }else{
        mesh.instanceMatrix.needsUpdate=true;mesh.instanceColor.needsUpdate=true;mesh.computeBoundingSphere()
      }
      followTarget=position(...positions.subarray(selection*3,selection*3+3)).clone()
      $('arrival-replay-time').value=String(time)
      const seated=state.reduce((n,s)=>n+(s===3),0),moving=state.reduce((n,s)=>n+(s===1||s===2),0)
      const verification=acceptanceLabel(run)
      const unreachable=state.reduce((n,s)=>n+(s===4),0)
      const unavailable=unreachable ? ` ${unreachable.toLocaleString()} assigned journeys have no model route.` : ''
      const assistance=run.relocation_enabled===false?' Assisted relocation off.':run.assisted_scenario?` Assisted mode · ${run.result?.assisted_recoveries??live?.recoveries??0} recorded recoveries in the recording.`:''
      info(`${clock(frame.t)} · ${moving.toLocaleString()} walking or queuing · ${seated.toLocaleString()} / ${run.people.toLocaleString()} ${run.terminal_label||'at seats'}.${unavailable} ${band?'Markers filtered by floor elevation. Counts cover all levels. ':''}${verification}.${assistance} Inferred, uncalibrated scenario.`)
      if(personHistory){
        const arrival=personHistory.samples.find(s=>s[4]===3),released=personHistory.samples.find(s=>s[4]!==0)
        const facility=personHistory.events.findLast(e=>e.t<=frame.t&&e.kind==='facility_queue')?.kind_of_facility
        const crossing={door:'Passing through a doorway',elevator:'Using a lift',escalator:'Using an escalator',stairs:'Using stairs',steps:'Using steps',bowl_step:'Using the stepped aisle',bowl_incline:'Using the inclined aisle',ramp:'Using a ramp'}[facility]||'Using a connecting passage'
        const status=state[selection]===0?'Waiting to leave':state[selection]===2?crossing:state[selection]===3?'Arrived':state[selection]===4?'No model route to the assigned destination':'Moving or waiting'
        const moves = personHistory.events.filter(e => e.kind === 'relocation' && e.t < frame.t)
        const latest = moves.at(-1)
        const historyLabel = personHistory.relocation_history_complete
          ? ` Assisted moves so far: ${moves.length}.${latest ? ` Last at ${clock(latest.t)} (${latest.distance_m.toFixed(1)} m).` : ''}`
          : (run.relocation_enabled ?? run.assisted_scenario) ? ' Assistance history unavailable. Walking trail hidden.' : ''
        $('arrival-person-info').textContent=`Spectator ${selection+1} · ${personHistory.origin_label||personHistory.origin} → ${personHistory.destination_label||personHistory.seat_id}. ${status}. ${arrival?`Arrival ${clock(arrival[0])}${released?` · journey ${clock(arrival[0]-released[0])}`:''}.`:'This recording has not reached the destination.'}${historyLabel}${crowdNoticeStatus(personHistory.events,frame.t)}`
      }
    } catch(error) {playing=false;$('arrival-replay-play').textContent='Play';info(error.message)} finally {
      busy=false
      // A paused seek can arrive while the preceding frame is loading.
      // Render that requested time instead of leaving the old endpoint on screen.
      if(visible&&run&&!playing&&(current!==run||time!==requestedTime))void showFrame()
    }
  }
  async function showPerson(focus=false) {
    if(!run)return
    const appLabel = {on:'A · Pitch spectators can accept a nearby exit suggested by the app. ',off:'B · Spectators receive no remote crowd notices. '}
    $('arrival-operating-note').textContent=(appLabel[run.crowd_app]||'') + (run.operating_note||'Facility access and operating directions have not been field-verified.')
    selection=Math.max(0,Math.min(run.people-1,Number($('arrival-person').value)-1));$('arrival-person').value=String(selection+1)
    const serial=request,current=run,person=selection,data=await get(`/api/assembly-arrivals/${run.key}/people/${person}`)
    if(serial!==request||current!==run||person!==selection)return
    personHistory=data
    if(trace){group.remove(trace);trace.geometry.dispose();trace.material.dispose()}
    const points=data.samples.filter(s=>s[4]!==0).map(s=>position(s[1],s[2],s[3]).clone().add(new THREE.Vector3(0,.12,0)))
    fullPoints=points
    trace=null
    const endpoints = walkingSegments(data, run)
    if(endpoints.length){
      const vertices=endpoints.flatMap(s=>{const p=position(s[1],s[2],s[3]);return [p.x,p.y+.12,p.z]})
      const lineGeometry=new LineSegmentsGeometry().setPositions(vertices)
      trace=new LineSegments2(lineGeometry,new LineMaterial({color:'#ffdb8f',linewidth:3,fog:false,depthTest:true,depthWrite:false}));trace.renderOrder=20;group.add(trace)
    }
    if(focus&&points.length){
      $('arrival-live-follow').checked=false
      overview=false
      time=data.samples.find(s=>s[4]!==0)?.[0]||0
      playing=false;$('arrival-replay-play').textContent='Play';$('arrival-person-follow').checked=true
      const p=points[0];view.flyTo([p.x-7,p.y+8,p.z+9],p.toArray(),.7)
    }
    lastFrame=-1;await showFrame()
  }
  async function choose() {
    request++;playing=false;$('arrival-replay-play').textContent='Play'
    run=runs.find(r=>r.key===$('arrival-replay-run').value);time=0;lastFrame=-1;personHistory=null;overview=false
    live=null;liveProposal=null;rerouted=new Map();$('arrival-live-control').hidden=true
    document.dispatchEvent(new CustomEvent('assembly-twin-state',{detail:null}))
    const milestones=run?.boundary_milestones || []
    $('arrival-boundary').hidden=!milestones.length
    $('arrival-boundary-counts').replaceChildren(...milestones.map(milestone=>{
      const item=document.createElement('li')
      const share=(100*milestone.outside_now/run.people).toFixed(1)
      const jump=document.createElement('button')
      jump.type='button';jump.textContent=clock(milestone.t_s)
      jump.setAttribute('aria-label',`Show replay at ${clock(milestone.t_s)}`)
      jump.onclick=()=>{
        playing=false;$('arrival-replay-play').textContent='Play'
        $('arrival-live-follow').checked=false
        time=milestone.t_s;$('arrival-replay-time').value=String(time)
        lastFrame=-1;showFrame()
      }
      item.append(jump, ` ${milestone.label} · ${milestone.outside_now.toLocaleString()} of ${run.people.toLocaleString()} outside (${share}%). ${milestone.observed_first_exits.toLocaleString()} observed crossing at least once.`)
      return item
    }))
    if(!run)return
    const checks=Object.values(run.replay_acceptance?.requirements||{})
    $('arrival-acceptance').hidden=checks.length===0
    $('arrival-acceptance-list').replaceChildren(...checks.map(check=>{
      const row=document.createElement('li')
      row.textContent=check.status.toUpperCase()+' · '+check.label
      return row
    }))
    if(mesh){group.remove(mesh);mesh.geometry.dispose();mesh.material.dispose()}
    const radius=run.result?.scenario?.body_radius_m ?? (run.step_free ? .35 : .2)
    if(run.people>=20000){
      const geometry=new THREE.BufferGeometry()
      for(const name of ['position','color'])geometry.setAttribute(name,new THREE.BufferAttribute(new Float32Array(run.people*3),3).setUsage(THREE.DynamicDrawUsage))
      geometry.setDrawRange(0,0)
      const markerSize=$('arrival-marker-size')
      mesh=new THREE.Points(geometry,new THREE.PointsMaterial({size:Number(markerSize.value),sizeAttenuation:false,vertexColors:true,depthTest:true,depthWrite:false,fog:false}))
      markerSize.oninput=()=>{if(mesh?.isPoints)mesh.material.size=Number(markerSize.value)}
      mesh.renderOrder=19;mesh.frustumCulled=false
    }else{
      mesh=new THREE.InstancedMesh(new THREE.CapsuleGeometry(radius,1.7-2*radius,4,8),new THREE.MeshBasicMaterial(),run.people)
      mesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage)
    }
    group.add(mesh)
    $('arrival-marker-size').parentElement.hidden=!mesh.isPoints
    $('arrival-replay-time').max=String(run.last_t);$('arrival-person').max=String(run.people)
    await showFrame();await showPerson()
  }
  try {
    const available=await get('/api/assembly-arrivals')
    const layout=new URLSearchParams(location.search).get('layout') ?? 'north_end'
    const accepted=new Set([manifest.arrival_atlas_sha256,manifest.stepfree_arrival_atlas_sha256,manifest.event_arrival_atlas_sha256?.[layout]].filter(Boolean))
    runs=available.filter(r=>accepted.has(r.atlas_sha256)&&(!r.layout||r.layout===layout))
      .sort((a,b)=>Number(Boolean(b.replay_acceptance?.passed))-Number(Boolean(a.replay_acceptance?.passed))||Number(Boolean(b.result?.all_arrived))-Number(Boolean(a.result?.all_arrived)))
    if(!runs.length) {
      info(available.length?'Archived recordings use another model revision. A matching run is required before overlaying movement.':'No audience recording for this model yet.')
      for(const id of ['arrival-replay-run','arrival-replay-play','arrival-replay-time','arrival-person-show'])$(id).disabled=true
      return {setVisible(value){group.visible=false;panel.hidden=!value}}
    }
  } catch {panel.hidden=true;return {setVisible(){}}}
  panel.hidden=false
  $('arrival-replay-run').replaceChildren(...runs.map(r=>new Option(`${r.display_name||r.name} · ${r.people.toLocaleString()} people · ${acceptanceLabel(r)}`,r.key)))
  const requested=new URLSearchParams(location.search).get('replay'),selected=runs.find(r=>r.name===requested)
  if(selected){$('arrival-replay-run').value=selected.key;panel.open=true}
  const person=Number(new URLSearchParams(location.search).get('person'))
  if(Number.isInteger(person)&&person>0)$('arrival-person').value=String(person)
  $('arrival-replay-run').onchange=choose
  $('arrival-replay-time').oninput=()=>{$('arrival-live-follow').checked=false;time=Number($('arrival-replay-time').value);lastFrame=-1;showFrame()}
  $('arrival-replay-play').onclick=()=>{$('arrival-live-follow').checked=false;if(!playing&&time>=run.last_t){time=0;lastFrame=-1}playing=!playing;$('arrival-replay-play').textContent=playing?'Pause':'Play'}
  $('arrival-person-show').onclick=()=>showPerson(true).catch(error=>info(error.message))
  $('arrival-person-overview').onclick=()=>{
    if(!fullPoints.length)return
    overview=true
    $('arrival-person-follow').checked=false
    const box=new THREE.Box3().setFromPoints(fullPoints),centre=box.getCenter(new THREE.Vector3()),size=box.getSize(new THREE.Vector3())
    const span=Math.max(size.x,size.z,30),distance=span/(2*Math.tan(THREE.MathUtils.degToRad(view.camera.fov/2)))*Math.max(1,1/view.camera.aspect)*1.25
    view.flyTo([centre.x-distance*.35,box.max.y+distance*.85,centre.z+distance*.6],centre.toArray(),.7)
  }
  $('arrival-person-end').onclick=()=>{if(fullPoints.length){overview=false;const p=fullPoints.at(-1);$('arrival-person-follow').checked=false;view.flyTo([p.x-16,p.y+22,p.z+20],p.toArray(),.7)}}
  view.controls.addEventListener('start',()=>{$('arrival-person-follow').checked=false})
  function tick(now) {
    const dt=previous?Math.min(.1,(now-previous)/1000):0;previous=now

    if(visible&&overview){
      if(overviewSaved===null)overviewSaved={fog:view.scene.fog,maxDistance:view.controls.maxDistance}
      view.scene.fog=null;view.controls.maxDistance=Math.max(5000,overviewSaved.maxDistance)
    }else if(overviewSaved!==null){view.scene.fog=overviewSaved.fog;view.controls.maxDistance=overviewSaved.maxDistance;overviewSaved=null}
    if(playing&&visible&&run) {
      time=Math.min(run.last_t,time+dt*Number($('arrival-replay-speed').value))
      if(time>=run.last_t){playing=false;$('arrival-replay-play').textContent='Play';showFrame()}
      if(time>=lastFrame+(run.frame_interval_s||5)||lastFrame<0)showFrame()
    }
    if(visible&&$('arrival-person-follow').checked&&followTarget){
      const target=view.controls.target.clone().lerp(followTarget,Math.min(1,dt*5)),delta=target.clone().sub(view.controls.target)
      view.camera.position.add(delta);view.controls.target.copy(target)
    }
    const clipping=visible&&$('arrival-person-follow').checked&&$('arrival-person-cut').checked&&followTarget
    if(clipping){
      if(savedClipping===null)savedClipping=view.renderer.clippingPlanes
      cutPlane.constant=followTarget.y+2.2;view.renderer.clippingPlanes=[...savedClipping,cutPlane]
    }else if(savedClipping!==null){view.renderer.clippingPlanes=savedClipping;savedClipping=null}
    requestAnimationFrame(tick)
  }
  requestAnimationFrame(tick);await choose()
  const at=Number(new URLSearchParams(location.search).get('at'))
  if(selected && Number.isFinite(at))time=Math.min(run.last_t,Math.max(0,at))
  if(selected&&new URLSearchParams(location.search).get('play')==='1')$('arrival-replay-play').click()
  function frameCrowd(){
    const bounds=run?.result?.overview_bounds_m??run?.result?.summary?.overview_bounds_m
    if(!bounds)return
    overview=true
    $('arrival-person-follow').checked=false
    const box=new THREE.Box3()
    for(const [x,y,z] of bounds)box.expandByPoint(position(x,y,z))
    const centre=box.getCenter(new THREE.Vector3()),size=box.getSize(new THREE.Vector3())
    const distance=Math.max(size.z,size.x/view.camera.aspect)*.65/Math.tan(THREE.MathUtils.degToRad(view.camera.fov/2))
    view.flyTo([centre.x,centre.y+distance,centre.z+distance*.17],centre.toArray(),.6)
  }
  return {frameCrowd,setVisible(value){visible=value;group.visible=value;panel.hidden=!value;if(value){showFrame()}else document.dispatchEvent(new CustomEvent('assembly-twin-state',{detail:null}))}}
}
