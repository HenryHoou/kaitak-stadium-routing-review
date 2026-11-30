import * as THREE from 'three'

// Original team chair mesh, instance IDs and colours. Event placement and
// unadjusted source placement remain separate, selectable model versions.
export async function eventFloor(root, manifest, layout, get) {
  const entry=manifest.event_floor?.layouts.find(r=>r.layout===layout)
  if(!entry)return undefined
  const data=await get(entry.file), group=new THREE.Group()
  group.name='Temporary concert seating';root.add(group)
  const colours=['#3d485c','#7a3b2e','#b0602b','#8d887b','#4d1d24']
  const material=new THREE.MeshStandardMaterial({roughness:.8})
  const orientations=new Map()
  for(const record of data.seats) {
    const key=record.source_yaw
    if(!orientations.has(key))orientations.set(key,[])
    orientations.get(key).push(record)
  }
  const mirror=layout==='south_end'
  for(const [yaw,records] of orientations) {
    const c=Math.cos(yaw),s=Math.sin(yaw)
    const vertices=data.source_chair_mould.vertices.flatMap(([x,y,z])=>[c*x-s*y,z,(mirror?1:-1)*(s*x+c*y)])
    const faces=data.source_chair_mould.faces.flatMap(face=>mirror?[face[0],face[2],face[1]]:face)
    const geometry=new THREE.BufferGeometry().setAttribute('position',new THREE.Float32BufferAttribute(vertices,3))
    geometry.setIndex(faces);geometry.computeVertexNormals()
    for(const version of ['source','inferred']) {
      const displayed=records.map(r=>({...r,scene_xyz:version==='source'?(r.source_display_scene_xyz??r.source_layout_scene_xyz):r.scene_xyz,display_version:version}))
      const mesh=new THREE.InstancedMesh(geometry,material,displayed.length)
      mesh.userData={modelVersion:version,seatRecords:displayed,level_id:entry.level_id}
      displayed.forEach((record,i)=>{
        mesh.setMatrixAt(i,new THREE.Matrix4().makeTranslation(...record.scene_xyz))
        mesh.setColorAt(i,new THREE.Color(colours[record.source_colour_index]))
      })
      mesh.computeBoundingSphere();mesh.receiveShadow=true;group.add(mesh)
    }
  }
  return {group,data,entry,
    apply(version,level,showSeats) {
      group.visible=showSeats&&version!=='original'&&['stadium','all',entry.level_id].includes(level)
      for(const mesh of group.children)mesh.visible=mesh.userData.modelVersion===version
    },
    meshes(){return group.visible?group.children.filter(m=>m.visible):[]},
    find(id,version){return group.children.find(m=>m.userData.modelVersion===version)?.userData.seatRecords.find(r=>r.id===id)},
    frame(view) {
      const box=new THREE.Box3().setFromPoints(data.seats.map(s=>new THREE.Vector3(...s.scene_xyz)))
      const centre=box.getCenter(new THREE.Vector3()),span=Math.max(box.max.x-box.min.x,box.max.z-box.min.z)
      view.flyTo(centre.clone().add(new THREE.Vector3(-span*.75,span,span*.95)).toArray(),centre.toArray(),.8)
    }
  }
}
