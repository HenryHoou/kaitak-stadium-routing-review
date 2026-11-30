// Derived crossings and the transport access points, drawn into the existing
// three.js scene. Geometry comes from Model-additions-<layout>.json; nothing here
// changes the architectural meshes or the manifest transform.
import * as THREE from 'three'

const CROSS = '#e2574c'
const MEASURED = '#2f9e5f'
const INFERRED = '#f0a020'

function labelSprite(text, color) {
  const pad = 12, font = 600, size = 64
  const c = document.createElement('canvas')
  const g = c.getContext('2d')
  g.font = `${font} ${size}px "Segoe UI", system-ui, sans-serif`
  const w = Math.ceil(g.measureText(text).width) + pad * 2
  c.width = w; c.height = size + pad * 2
  const ctx = c.getContext('2d')
  ctx.fillStyle = 'rgba(255,255,255,.95)'
  ctx.strokeStyle = color
  ctx.lineWidth = 6
  ctx.beginPath(); ctx.roundRect(3, 3, c.width - 6, c.height - 6, 14); ctx.fill(); ctx.stroke()
  ctx.font = `${font} ${size}px "Segoe UI", system-ui, sans-serif`
  ctx.fillStyle = '#16202b'
  ctx.textBaseline = 'middle'
  ctx.fillText(text, pad, c.height / 2 + 2)
  const tex = new THREE.CanvasTexture(c)
  tex.anisotropy = 4
  const sprite = new THREE.Sprite(new THREE.SpriteMaterial({
    map: tex, transparent: true, depthTest: false, sizeAttenuation: false,
  }))
  sprite.userData.aspect = c.width / c.height
  return sprite
}

export async function modelAdditions(view, root, manifest, layout, base) {
  let data = null
  try {
    const res = await fetch(`${base}Model-additions-${layout}.json`)
    if (!res.ok) return null
    data = await res.json()
  } catch { return null }

  const matrix = new THREE.Matrix4().set(...manifest.model_to_scene.flat())
  const scale = data.model_units_per_metre, datum = data.vertical_datum_m
  const u = v => v * scale

  const group = new THREE.Group()
  group.name = 'Model additions · crossings and access points'
  root.add(group)

  // a very quiet ground reference so the distant crossings are not read as floating
  const ground = new THREE.Mesh(
    new THREE.CircleGeometry(u(1400), 64),
    new THREE.MeshBasicMaterial({ color: '#0f2233', transparent: true, opacity: .75, depthWrite: false }))
  ground.rotation.x = -Math.PI / 2
  ground.position.set(0, 0, u(5.0 - datum))
  ground.applyMatrix4(matrix)
  ground.renderOrder = -2
  group.add(ground)

  // ---- crossings: 3.2 m wide ribbons lying on the footway level
  const crossGroup = new THREE.Group(); group.add(crossGroup)
  const crossMat = new THREE.MeshBasicMaterial({
    color: CROSS, side: THREE.DoubleSide, transparent: true, opacity: .95, depthWrite: false, depthTest: false,
  })
  for (const c of data.crossings) {
    const [a, b] = c.segment_m
    const dx = b[0] - a[0], dy = b[1] - a[1]
    const len = Math.hypot(dx, dy)
    if (!len) continue
    const geom = new THREE.PlaneGeometry(u(len), u(4.5))
    geom.rotateZ(Math.atan2(dy, dx))
    geom.translate(u((a[0] + b[0]) / 2), u((a[1] + b[1]) / 2), u(((c.height_m ?? 6) - datum)) + u(0.35))
    geom.applyMatrix4(matrix)
    const mesh = new THREE.Mesh(geom, crossMat); mesh.renderOrder = 6; crossGroup.add(mesh)
    const edge = new THREE.LineSegments(
      new THREE.EdgesGeometry(geom),
      new THREE.LineBasicMaterial({ color: '#8f2f27', depthTest: false }))
    crossGroup.add(edge)
  }

  // ---- access points: pins plus labels
  const epGroup = new THREE.Group(); group.add(epGroup)
  const records = []
  data.endpoints.forEach((e, i) => {
    const color = e.confidence === 'inferred' ? INFERRED : MEASURED
    const z0 = u((e.height_m ?? 6) - datum)
    const pin = new THREE.Mesh(
      new THREE.CylinderGeometry(u(0.4), u(0.4), u(18), 10),
      new THREE.MeshBasicMaterial({ color, depthTest: false, transparent: true, opacity: .95 }))
    pin.rotation.x = Math.PI / 2
    pin.position.set(u(e.x_m), u(e.y_m), z0 + u(9))
    pin.applyMatrix4(matrix)
    epGroup.add(pin)

    const head = new THREE.Mesh(new THREE.SphereGeometry(u(1.4), 14, 10),
      new THREE.MeshBasicMaterial({ color, depthTest: false }))
    head.position.set(u(e.x_m), u(e.y_m), z0 + u(18.5))
    head.applyMatrix4(matrix)
    epGroup.add(head)

    const sprite = labelSprite(`${i + 1}  ${e.id}`, color)
    sprite.position.set(u(e.x_m), u(e.y_m), z0 + u(22))
    sprite.scale.set(0.013 * sprite.userData.aspect, 0.0075, 1)
    sprite.applyMatrix4(matrix)
    epGroup.add(sprite)
    records.push({ ...e, index: i + 1, sprite })
  })

  // ---- controls
  const stage = document.getElementById('scene')?.parentElement
  let panel = document.getElementById('model-additions-panel')
  if (!panel && stage) {
    panel = document.createElement('div')
    panel.id = 'model-additions-panel'
    panel.style.cssText = 'position:absolute;left:12px;bottom:12px;z-index:20;background:rgba(16,22,30,.86);' +
      'color:#e8eef5;border:1px solid rgba(255,255,255,.18);border-radius:8px;padding:9px 11px;' +
      'font:12px/1.5 "Segoe UI",system-ui,sans-serif;max-width:320px;backdrop-filter:blur(6px)'
    panel.innerHTML =
      `<label style="display:flex;gap:7px;align-items:center;cursor:pointer">
         <input type="checkbox" id="model-additions-toggle" checked>
         <span>Crossings (${data.crossings.length}) and access points (${data.endpoints.length})</span>
       </label>
       <select id="model-additions-focus" style="margin-top:6px;width:100%;background:#1b2430;color:#e8eef5;
         border:1px solid rgba(255,255,255,.2);border-radius:5px;padding:3px">
         <option value="">Focus an access point…</option>
         ${data.endpoints.map((e, i) => `<option value="${i}">${i + 1} · ${e.id}</option>`).join('')}
       </select>
       <div id="model-additions-note" style="margin-top:6px;color:#9fb0c2">
         Green = App-route measured · amber = inferred. Red ribbons are crossings derived at road junctions.
       </div>`
    stage.appendChild(panel)
    panel.querySelector('#model-additions-toggle').onchange = ev => { group.visible = ev.target.checked }
    panel.querySelector('#model-additions-focus').onchange = ev => {
      const r = records[Number(ev.target.value)]
      const lvl = document.getElementById('building-level')
      if (lvl && lvl.value === 'stadium') { lvl.value = 'all'; lvl.dispatchEvent(new Event('change')) }
      if (!r) return
      const centre = new THREE.Vector3(u(r.x_m), u(r.y_m), u((r.height_m ?? 6) - datum)).applyMatrix4(matrix)
      view.flyTo(centre.clone().add(new THREE.Vector3(-90, 110, 90)).toArray(), centre.toArray(), .8)
      panel.querySelector('#model-additions-note').textContent =
        `${r.id} · ${r.confidence} · ${r.evidence} · ${r.x_m} m, ${r.y_m} m`
    }
  }

  return {
    data,
    apply(active) { group.visible = active && (document.getElementById('model-additions-toggle')?.checked ?? true) },
    crossings: data.crossings.length,
    endpoints: data.endpoints.length,
  }
}



