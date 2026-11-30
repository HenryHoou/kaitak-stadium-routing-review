import * as THREE from 'three'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'
import { modelAdditions } from './modelAdditions.js'

export async function unifiedScene(view,root,manifest,layout,base) {
  const response=await fetch(`${base}Unified-scene-${layout}.json`)
  if(!response.ok||!response.headers.get('content-type')?.includes('application/json'))return null
  const data=await response.json(),$=id=>document.getElementById(id)
  const matrix=new THREE.Matrix4().set(...manifest.model_to_scene.flat())
  const regions=new THREE.Group();regions.name='Transport entrance arrival regions';root.add(regions)
  const scale=data.model_units_per_metre,datum=data.vertical_datum_m
  const records=[]
  for(const r of data.terminal_regions) {
    const group=new THREE.Group();group.userData=r
    const polys=r.geometry.type==='Polygon'?[r.geometry.coordinates]:r.geometry.coordinates
    for(const rings of polys) {
      const points=ring=>ring.map(p=>new THREE.Vector2(p[0]*scale,p[1]*scale))
      const shape=new THREE.Shape(points(rings[0]));for(const hole of rings.slice(1))shape.holes.push(new THREE.Path(points(hole)))
      const geometry=new THREE.ShapeGeometry(shape);geometry.translate(0,0,(r.height_m-datum)*scale+.08);geometry.applyMatrix4(matrix)
      const color=r.status==='source'?'#68e6c1':'#ffc779'
      group.add(new THREE.Mesh(geometry,new THREE.MeshBasicMaterial({color,side:THREE.DoubleSide,transparent:true,opacity:.8,depthTest:false,depthWrite:false})))
      const outline=new THREE.EdgesGeometry(geometry)
      group.add(new THREE.LineSegments(outline,new THREE.LineBasicMaterial({color,depthTest:false})))
    }
    regions.add(group);records.push(group)
  }
  $('assembly-simulation-settings').hidden=false
  const select=$('assembly-terminal');select.replaceChildren(new Option('Focus an arrival region',''))
  for(const r of data.terminal_regions)select.add(new Option(r.id+(r.status==='source'?'':' · inferred receiving area'),r.id))
  select.onchange=()=>{
    const group=records.find(g=>g.userData.id===select.value);if(!group)return
    const box=new THREE.Box3().setFromObject(group),centre=box.getCenter(new THREE.Vector3()),size=box.getSize(new THREE.Vector3())
    const distance=Math.max(12,size.length()*1.4)
    view.flyTo(centre.clone().add(new THREE.Vector3(-distance,distance,distance)).toArray(),centre.toArray(),.7)
    $('assembly-simulation-note').textContent=group.userData.assumption||'Complete source entrance/passenger area. Pedestrians leave the simulation only when their full body enters this region.'
  }
  let surface=null
  $('assembly-walking-surface').onchange=async()=>{
    if($('assembly-walking-surface').checked&&!surface){
      const glb=await new GLTFLoader().loadAsync(base+data.surface_file);surface=glb.scene;surface.applyMatrix4(matrix)
      surface.traverse(o=>{if(o.isMesh)o.material=new THREE.MeshBasicMaterial({color:'#62cdd5',side:THREE.DoubleSide,transparent:true,opacity:.5,depthWrite:false,polygonOffset:true,polygonOffsetFactor:-2})})
      root.add(surface)
    }
    if(surface)surface.visible=$('assembly-walking-surface').checked
    $('assembly-simulation-note').textContent=`${data.surfaces.source_domains} runtime patches → ${data.surfaces.walking_domains} connected walking domains. Original contours and holes retained. Stacked floors remain separate. Overlay covers the ${data.runtime_population.toLocaleString()}-person runtime; complete building remains visible.`
  }
  $('assembly-arrival-regions').onchange=()=>{regions.visible=$('assembly-arrival-regions').checked}
  $('assembly-simulation-note').textContent='Stairs: continuous ramps. Escalators: 0.5 m/s, 1 person/s. Lifts: shared 20-person batches. Operating values are scenario assumptions.'
  const additions=await modelAdditions(view,root,manifest,layout,base).catch(error=>{console.warn('Model additions unavailable:',error);return null})
  return {apply(active,level){regions.visible=active&&$('assembly-arrival-regions').checked;for(const g of records)g.visible=['all','ground'].includes(level)||g.userData.level_id===level;if(surface)surface.visible=active&&$('assembly-walking-surface').checked;additions?.apply(active)}}
}
