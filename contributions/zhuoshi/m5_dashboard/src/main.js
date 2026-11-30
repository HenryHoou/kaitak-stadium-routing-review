// M5 dashboard: reads the venue from M2 (/api/venue, /m1/*), follows the live state over /ws,
// and sends the duty manager's decisions back. It holds no model of its own.
import { createScene } from './scene.js'
import { stationRoutes } from './stationRoutes.js'
import { createOverlay } from './overlay.js'
import { createStadiumTracks } from './stadiumTracks.js'
import { startPaths } from './paths.js'
import { drawComparison } from './comparison.js'
import { sourceAssembly } from './sourceAssembly.js'

const $ = (id) => document.getElementById(id)
const json = async (url, options) => {
  const r = await fetch(url, options)
  if (!r.ok) throw new Error(`${url}: ${r.status} ${(await r.text()).slice(0, 200)}`)
  return r.json()
}
const post = (url, body) => json(url, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body ?? {}) })
const clock = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`
const short = (id) => id.split('-').slice(2).join('-')
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c])

const params = new URLSearchParams(location.search)
const selected = params.get('layout')
const venueData = await json(selected ? '/api/venue?layout='+encodeURIComponent(selected) : '/api/venue')
const manifest = {asset_base:'/m1', layout:'north_end', ...venueData}
const layouts = venueData.layout ? await json('/api/layouts') : [{label_en:'North-end stage', preset_id:'north_end'}]
function switchLayout(layout) {
  const url = new URL(location.href)
  url.searchParams.set('layout', layout)
  location.assign(url)
}
for (const layout of layouts) $('f-layout').add(new Option(layout.label_en, layout.preset_id))
$('f-layout').value = manifest.layout
$('f-layout').onchange = e => switchLayout(e.target.value)
const LIMIT = manifest.constants.fruin_f
const [zonesGeo, linesGeo, spawn] = await Promise.all(['zones', 'lines'].map((n) => json(`${manifest.asset_base}/${manifest.files[n]}`)).concat(json(`${manifest.asset_base}/${manifest.files.spawn}`)))
const aisles = await json('/m1/upper_aisles.json')
if (aisles.venue_hash !== manifest.source.source_sha256) throw Error('Upper aisles use a different venue model.')
const view = createScene($('scene'), manifest)
const overlay = createOverlay(view, manifest, zonesGeo, linesGeo, spawn)
const stadiumTracks = createStadiumTracks(view, overlay, manifest)
window.twin = { view, overlay, manifest }

$('scope').textContent = `${manifest.scope.side === 'W' ? 'west' : 'east'} half, ${Object.keys(manifest.zones).length} zones, ${manifest.scope.capacity.toLocaleString()} people · IDs ${manifest.status}`
$('loading-text').textContent = 'Loading venue model'
await Promise.all([view.loadVenue(`${manifest.asset_base}/${manifest.files.mesh}`), view.loadSeats(`${manifest.asset_base}/${manifest.files.seats}`)])
$('loading').classList.add('done')
sourceAssembly(view,manifest).then(assembly => { window.twin.assembly=assembly }).catch(error => console.warn('Architectural assembly unavailable:',error))

// ------------------------------------------------------------------ views
const VIEWS = {
  Overview: [[-330, 215, 265], [-45, 6, 5]],
  Concourse: [[-205, 78, 150], [-88, 10, 30]],
  Floor: [[-150, 120, -10], [-25, 2, 15]],
  Plan: [[-75, 600, 36], [-75, 0, 30]],
}
for (const [name, [p, t]] of Object.entries(VIEWS)) {
  const b = document.createElement('button')
  b.textContent = name
  b.onclick = () => view.flyTo(p, t)
  $('views').append(b)
}
view.flyTo(...VIEWS.Overview, 3.2)
stationRoutes(view,manifest,aisles)
$('f-shell').onchange = (e) => view.setCutaway(!e.target.checked)
$('f-fx').onchange = (e) => view.setFx(e.target.checked)
view.setFx(true)

const focusZone = (id) => {
  const [x, y, z] = overlay.centre(id)
  const out = Math.hypot(x, z) || 1
  view.flyTo([x + (x / out) * 120, y + 150, z + (z / out) * 120 + 60], [x * 0.8, y, z * 0.8], 1.5)
  overlay.setFocus(id)
}

// ------------------------------------------------------------------ scenario form
for (const [id, g] of [['', { ref: 'None' }], ...Object.entries(manifest.gates)]) {
  const o = new Option(id ? `Gate ${g.ref} closes at 2:00` : 'No closure', id)
  o.selected = id === (manifest.stage?.recommended_close_gate ?? 'L2-W-G-D')
  $('f-gate').append(o)
}
$('f-speed').value = '10'
const showP = () => { $('o-p').textContent = `${Math.round($('f-p').value * 100)}%` }
$('f-p').oninput = showP
showP()

let run = null, state = null, truth = null, series = [], guidance = new Map(), logged = new Set()
let assemblyLive=null, assemblySeries=[], assemblySeriesKey=null, legacyLog=''
document.addEventListener('assembly-twin-state',event=>{
  if(!assemblyLive&&event.detail)legacyLog=$('log').innerHTML
  if(assemblyLive&&!event.detail)$('log').innerHTML=legacyLog
  assemblyLive=event.detail
  document.body.classList.toggle('assembly-live',Boolean(assemblyLive))
  if(assemblyLive){
    $('scope').textContent=`complete building · ${assemblyLive.meta.people.toLocaleString()} spectators · experimental microscopic simulation`
    $('f-backend').value='cuda_assembly'
    if(assemblySeriesKey!==assemblyLive.key){assemblySeries=[];assemblySeriesKey=assemblyLive.key}
    const s=assemblyLive.state
    for(const sample of assemblyLive.series??[])if(!assemblySeries.length||sample.t>assemblySeries.at(-1).t)assemblySeries.push(sample)
    if(assemblyLive.series===null&&s&&assemblySeries.at(-1)?.t!==s.t_s)assemblySeries.push({t:s.t_s,now:s.kpis.max_density,fc:s.kpis.max_forecast_density,truth:s.assembly?.maximum_true_density})
    $('log').innerHTML=[...assemblyLive.guidance].sort((a,b)=>(b.decided_t_s??b.created_t_s)-(a.decided_t_s??a.created_t_s)).slice(0,60).map(g=>
      `<li><time>${clock(g.decided_t_s??g.created_t_s??0)}</time><span class="${esc(g.status)}">${esc(g.status)} · ${esc(g.reason??g.id)}</span></li>`).join('')||'<li><span class="empty">No guidance event recorded for this full-venue run.</span></li>'
    $('chart-mode').value='live'
  }
  $('chart-mode').disabled=Boolean(assemblyLive)
  $('evaluation-mode').disabled=Boolean(assemblyLive)
  renderKpis();renderPending();renderGates();renderEval();drawChart();setStatus()
})
let pathSession, receivePaths, comparison
async function showPaths(show) {
  document.body.classList.toggle('path-view', show)
  $('paths').hidden = !show
  $('stadium-view').setAttribute('aria-pressed', String(!show))
  $('path-view').setAttribute('aria-pressed', String(show))
  if (show) {
    pathSession ??= startPaths(manifest, zonesGeo, () => ({run, state, guidance:[...guidance.values()]}))
    try { receivePaths = await pathSession } catch (error) { $('note').textContent = 'Could not load paths: ' + error.message; pathSession = null }
  }
}
$('stadium-view').onclick = $('leave-paths').onclick = () => showPaths(false)
$('path-view').onclick = () => showPaths(true)
if (new URLSearchParams(location.search).get('view') === 'paths') showPaths(true)
json('/run-comparison.json').then(data => {
  comparison=data
  if (data.sweep) $('evaluation-mode').add(new Option('North stage · west compliance sweep','sweep'))
  drawChart(); renderEval()
}).catch(() => {
  $('pair-note').textContent = 'Recorded comparison unavailable.'
})
$('chart-mode').onchange = drawChart
$('evaluation-mode').onchange = renderEval

$('b-start').onclick = async () => {
  if ($('f-backend').value === 'recorded_assembly') {
    location.assign('/?layout=north_end&view=building&scope=precinct&replay=course-north-60min&at=0&play=1')
    return
  }
  const drop = $('f-drop').checked
  await post('/api/runs', {
    layout: manifest.layout, backend: $('f-backend').value, p_follow: +$('f-p').value, speed: +$('f-speed').value, close_gate: $('f-gate').value || null, approval: $('f-approval').value,
    drop_zones: drop ? ['L2-W-C08', 'L2-W-C10'] : [], drop_from_s: drop ? 200 : 0, drop_to_s: drop ? 320 : 0,
  })
}
$('b-stop').onclick = () => assemblyLive?post(`/api/assembly-live/${assemblyLive.key}/stop`):run&&post(`/api/runs/${run.run_id}/stop`)

// ------------------------------------------------------------------ live channel
function connect() {
  const ws = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws`)
  ws.onopen = () => setStatus()
  ws.onclose = () => { $('status').className = 'off'; $('status-text').textContent = 'M2 offline, retrying'; setTimeout(connect, 1500) }
  ws.onmessage = (e) => {
    const { type, data } = JSON.parse(e.data)
    if(type.startsWith('assembly_')){
      document.dispatchEvent(new CustomEvent('assembly-runtime-update',{detail:data}))
      return
    }
    const incoming = type === 'hello' ? data.run : type === 'run' ? data : null
    if (incoming && (incoming.layout ?? 'north_end') !== manifest.layout) {
      if (incoming.status === 'running') switchLayout(incoming.layout ?? 'north_end')
      return
    }
    if (type === 'facility' && !run) return
    receivePaths?.({type,data})
    if (type === 'hello') {
      if (!data.run) stadiumTracks.setRun(null)
      if (data.run) onRun(data.run, true)
      for (const g of data.guidance) onGuidance(g)
      if (data.state) onState(data.state)
    } else if (type === 'run') onRun(data)
    else if (type === 'state') onState(data)
    else if (type === 'guidance') onGuidance(data)
    else if (type === 'facility') log(data.t_s, `Gate ${manifest.zones[data.zone_id].gate_ref} ${data.status} <small>${esc(data.by)}</small>`, data.status)
    else if (type === 'evaluation' && data.run_id === run?.run_id) {
      if (data.tracks) stadiumTracks.sample(data.tracks, data.events ?? [])
      truth = data; if (series.length) series.at(-1).truth = data.true_max_density; renderEval()
    }
  }
}

function setStatus() {
  if(assemblyLive){
    const active=assemblyLive.meta.status==='running'
    $('status').className=active?'live':'';$('status-text').textContent=active?'Live · full venue':`${assemblyLive.meta.status} · verification pending`
    $('f-layout').disabled=active;$('b-start').disabled=active;$('b-stop').disabled=!active;return
  }
  const live = run?.status === 'running'
  $('status').className = live ? 'live' : ''
  $('status-text').textContent = live ? `Live · ${run.run_id}` : run ? `Run ${run.status}` : 'Ready'
  $('f-layout').disabled = live
  $('b-start').disabled = live
  $('b-stop').disabled = !live
}

async function onRun(r, resumed = false) {
  const fresh = !run || run.run_id !== r.run_id
  run = r
  stadiumTracks.setRun(r)
  if (fresh) {
    series = []; guidance = new Map(); logged = new Set(); truth = null; state = null
    $('log').innerHTML = ''
    overlay.reset()
    if (resumed) {
      series = (await json(`/api/runs/${r.run_id}/series`)).map((s) => ({ t: s.t_s, now: s.max_density, fc: s.max_forecast_density }))
    } else {
      log(0, `Egress started · ${r.config.approval === 'none' ? 'no guidance' : r.config.approval === 'auto' ? 'batch approval' : 'manual approval'}`)
      view.flyTo(...VIEWS.Overview, 1.6)
    }
  }
  if (r.status !== 'running' && r.result) {
    const t90 = r.result.t90_s == null ? '90% still to be reached' : `90% out at ${clock(r.result.t90_s)}`
    log(r.result.sim_time_s, `Run ${r.status} · ${t90} · ${r.result.over_threshold_zone_seconds} zone-seconds above ${LIMIT}`)
  }
  setStatus(); renderPending(); renderEval(); renderKpis()
}

function onState(s) {
  if (!run || s.run_id !== run.run_id) return
  state = window.twinState = s
  overlay.apply(s)
  series.push({ t: s.t_s, now: s.kpis.max_density, fc: s.kpis.max_forecast_density })
  renderKpis(); renderGates(); renderPending(); drawChart()
}

function onGuidance(g) {
  if (g.run_id !== run?.run_id) return
  if (g.status === 'approved') stadiumTracks.onApproval()
  const before = guidance.get(g.id)
  guidance.set(g.id, g)
  const key = `${g.id}:${g.status}`
  if (!logged.has(key)) {
    logged.add(key)
    const what = g.messages.map((m) => m.gate_ref).filter((x, i, a) => a.indexOf(x) === i).join(', ')
    const text = { proposed: `Proposal ${g.version}: ${g.messages.length} displays to Gate ${what}`, approved: `Proposal ${g.version} approved, ${g.messages.length} displays changed`,
      rejected: `Proposal ${g.version} rejected`, superseded: `Proposal ${g.version} expired undecided` }[g.status]
    log(g.status === 'proposed' ? g.created_t_s : g.decided_t_s, `${text} <small>${esc(g.status === 'proposed' ? 'M4' : g.decided_by)}</small>`, g.status)
  }
  if (g.status === 'proposed' && !before && !stadiumTracks.inspecting() && manifest.zones[g.trigger_zone]) focusZone(g.trigger_zone)
  renderPending()
}

function log(t, html, cls = '') {
  if(assemblyLive)return
  const li = document.createElement('li')
  li.innerHTML = `<time>${clock(t ?? 0)}</time><span class="${cls}">${html}</span>`
  $('log').prepend(li)
}

// ------------------------------------------------------------------ panels
function renderKpis() {
  const k = state?.kpis
  const cell = (label, value, cls = '') => `<div class="kpi ${cls}"><b>${value}</b><span>${label}</span></div>`
  if(assemblyLive?.state){
    const s=assemblyLive.state,a=s.assembly
    $('kpis').innerHTML=cell('Simulation clock',clock(s.t_s))+cell('Total spectators',assemblyLive.meta.people.toLocaleString())+
      cell('Active / queuing',(a?.moving??0).toLocaleString())+cell('At destination',(a?.arrived??0).toLocaleString())+
      cell('Actual reroutes',assemblyLive.reroutes.length.toLocaleString())+cell('Forecast +2 min',s.kpis.max_forecast_density.toFixed(1))
    return
  }
  if (!k) { $('kpis').innerHTML = cell('Egress clock', '0:00') + cell('People inside', manifest.scope.capacity.toLocaleString()); return }
  $('kpis').innerHTML = [
    cell('Egress clock', clock(state.t_s)),
    cell('People inside', Math.round(k.people_inside).toLocaleString()),
    cell('Out', `${Math.round(k.exited_share * 100)}%`),
    cell('Peak density', k.max_density.toFixed(1), k.max_density > LIMIT ? 'alert' : ''),
    cell('Forecast +2 min', k.max_forecast_density.toFixed(1), k.max_forecast_density > LIMIT ? 'warn' : ''),
    cell(`Zones over ${LIMIT}`, k.zones_over_now, k.zones_over_now ? 'alert' : 'ok'),
    cell('Stale cameras', k.stale_zones, k.stale_zones ? 'warn' : ''),
    cell('Latency', state.latency_ms == null ? 'n/a' : `${Math.round(state.latency_ms)} ms`),
  ].join('')
}

function renderGates() {
  const displayedState=assemblyLive?.state??state, displayedManifest=assemblyLive?.manifest??manifest
  if(!displayedState){$('gates').innerHTML='';return}
  const total = Math.max(1, ...Object.values(displayedState.gate_arrivals))
  const gates=assemblyLive?Object.fromEntries(Object.entries(displayedManifest.zones).filter(([,z])=>z.type==='gate')):displayedManifest.gates
  $('gates').innerHTML = Object.entries(gates).map(([id, g]) => {
    const n = displayedState.gate_arrivals[id] ?? 0, closed = displayedState.facilities[id] === 'closed'
    return `<div class="g ${closed ? 'closed' : ''}"><b>Gate ${esc(g.gate_ref??g.ref)}</b><div class="bar"><i style="width:${(n / total) * 100}%"></i></div><span>${closed ? 'closed' : Math.round(n).toLocaleString()}</span></div>`
  }).join('')
}

function renderPending() {
  if(assemblyLive){
    const box=$('pending'),g=assemblyLive.guidance.find(x=>x.status==='proposed'&&x.id===assemblyLive.state?.pending_guidance)
    box.dataset.id='assembly:'+(g?.id??'')
    if(!g){box.innerHTML='<div class="empty">No full-venue proposal awaiting approval. Source gate controls and actual route changes are shown in Audience movement.</div>';return}
    box.innerHTML=`<div class="card proposed"><div class="why">${esc(g.reason)}</div><div class="sub">${g.messages.length} virtual displays · the complete building remains unchanged</div><div class="row"><button class="approve">Approve</button><button class="reject">Reject</button></div></div>`
    box.querySelector('.approve').onclick=()=>$('arrival-live-approve').click();box.querySelector('.reject').onclick=()=>$('arrival-live-reject').click();return
  }
  const g = [...guidance.values()].find((x) => x.status === 'proposed' && x.id === state?.pending_guidance)
  const box = $('pending')
  if (!g) {
    if (box.dataset.id !== '') {
      box.dataset.id = ''
      box.innerHTML = `<div class="empty">${run?.config.approval === 'none' ? 'Guidance is switched off for this run.' : 'No proposal waiting. M4 proposes when a 2-minute forecast passes the limit or a gate closes.'}</div>`
    }
    return
  }
  const left = Math.max(0, 1 - (state.t_s - g.created_t_s) / 120)
  if (box.dataset.id === g.id) { box.querySelector('.ttl i').style.width = `${left * 100}%`; return }
  box.dataset.id = g.id
  const [why, plan] = g.reason.split('; ')
  const rows = g.messages.map((m) => {
    const d = manifest.displays[m.display_id], zonesServed = d.serves.map(short).join(', ')
    const people = g.assignments.filter((a) => d.serves.includes(a.zone_id) && a.to_gate === m.gate_id).reduce((s, a) => s + a.people, 0)
    const from = g.assignments.find((a) => d.serves.includes(a.zone_id))?.from_gate
    return `<tr><td class="drop"><input type="checkbox" checked data-zones="${d.serves.join(',')}" title="Untick to leave this display unchanged" /></td>
      <td>${short(m.display_id)} <small>${zonesServed}</small></td>
      <td><span class="gate">${manifest.zones[from]?.gate_ref ?? '?'}</span> → <span class="gate to">${m.gate_ref}</span></td><td>${people}</td></tr>`
  }).join('')
  box.innerHTML = `<div class="card proposed"><div class="why">${esc(why)}</div><div class="sub">${esc(plan ?? '')}</div>
    <div class="ttl"><i style="width:${left * 100}%"></i></div><table>${rows}</table>
    <div class="row"><button class="approve">Approve</button><button class="reject">Reject</button><button class="show">Show</button></div></div>`
  const decide = (action) => {
    const drop = [...box.querySelectorAll('input:not(:checked)')].flatMap((i) => i.dataset.zones.split(','))
    post(`/api/guidance/${g.id}/decision`, { action, by: 'duty manager', drop_zones: drop }).catch((e) => log(state.t_s, esc(e.message), 'rejected'))
  }
  box.querySelector('.approve').onclick = () => decide('approve')
  box.querySelector('.reject').onclick = () => decide('reject')
  box.querySelector('.show').onclick = () => manifest.zones[g.trigger_zone] && focusZone(g.trigger_zone)
}

function renderEval() {
  if(assemblyLive){
    const a=assemblyLive.state?.assembly
    $('eval').innerHTML=`<dl><dt>Model</dt><dd>Complete source assembly · experimental</dd><dt>Population</dt><dd>${assemblyLive.meta.people.toLocaleString()} identities retained</dd><dt>Density error now, max</dt><dd>${a?.maximum_density_error?.toFixed(3)??'Pending'} persons/m²</dd><dt>Full-event acceptance</dt><dd>Pending independent validation</dd></dl><p class="note">Virtual sensors use this run's actual microscopic positions. Broad monitoring areas can hide local queues. Source geometry and inferred additions retain their provenance.</p>`
    return
  }
  if ($('evaluation-mode').value === 'sweep' && comparison?.sweep) {
    const sweep = comparison.sweep
    const delta = values => {
      if (values.some(v => v == null)) return '—'
      const mean = Math.round(values.reduce((a,b) => a+b,0)/values.length)
      return (mean > 0 ? '+' : '')+mean.toLocaleString()
    }
    const rows = Object.entries(sweep.arms).map(([p,arm]) => {
      const pairs = arm.pairs
      return `<tr><td>${Math.round(+p*100)}%</td><td>${delta(pairs.map(s => s.t90_change_s))}</td>
        <td>${delta(pairs.map(s => s.over_limit_change_zone_s))}</td><td>${pairs.filter(s => s.passed).length}/${pairs.length}</td></tr>`
    })
    $('eval').innerHTML = '<table class="sweep"><thead><tr><th>Follow</th><th>Δ T90 (s)</th><th>Δ zone-s</th><th>Both better</th></tr></thead><tbody>'+
      rows.join('')+'</tbody></table><p class="note">Mean change from the same-seed closure baseline. Lower is better. A dash means the three-hour window ended before a final value could be established for every seed.</p>'
    return
  }
  if ($('evaluation-mode').value === 'checks') {
    if (!comparison) { $('eval').textContent = 'Verification records unavailable.'; return }
    const [speed, allocation, closure] = comparison.verification.checks
    const pair = [[speed, 'Corridor traversal', speed.measured_s+' / '+speed.expected_s+' s'],
      [allocation,'Assigned exit',allocation.correct_exits+' / '+allocation.people+' correct'],
      [closure,'Dynamic closure','Used '+closure.observed+' exit']]
    $('eval').innerHTML = '<dl>'+pair.map(([test,label,value])=>`<dt>${label}</dt><dd>${value} · ${test.passed?'Pass':'Fail'}</dd>`).join('')+'</dl><p class="note">JuPedSim '+comparison.verification.engine+' · NIST TN 1822 cases 2.1, 3.1 and 4.1.</p>'
    return
  }
  const r = run?.result, row = (k, v) => `<dt>${k}</dt><dd>${v}</dd>`
  let html = ''
  if (truth) {
    html += row('Density error now, mean / max', `${truth.mean_abs_error.toFixed(2)} / ${truth.max_abs_error.toFixed(2)}`)
    const blind = Object.entries(truth.blind).sort((a, b) => b[1].true - a[1].true)[0]
    if (blind) html += row(`No camera: ${short(blind[0])} est. / true`, `${blind[1].estimated.toFixed(2)} / ${blind[1].true.toFixed(2)}`)
  }
  if (state?.compliance != null) html += row('Compliance estimated by the twin', `${Math.round(state.compliance * 100)}%`)
  if (r) {
    if (r.true_compliance != null) html += row('Compliance in the testbed', `${Math.round(r.true_compliance * 100)}%`)
    html += row('Run density error, mean / max', `${r.density_mae.toFixed(3)} / ${r.density_max_error.toFixed(2)}`)
    html += row('90% out', r.t90_s == null ? 'Not reached' : clock(r.t90_s)) + row(`Zone-seconds above ${LIMIT}`, r.over_threshold_zone_seconds)
  }
  $('eval').innerHTML = html ? `<dl>${html}</dl><p class="note">Truth comes from the testbed and is shown for evaluation. M3 and M4 do not read it. Target: error ≤ 0.5 persons/m².</p>`
    : '<p class="note">Start a run. The testbed reports its true densities here so the twin’s estimate can be checked.</p>'
}

const windowSeries=()=>series
function drawChart() {
  const c = $('chart'), dpr = Math.min(window.devicePixelRatio, 2), w = c.clientWidth, h = c.clientHeight
  if (c.width !== w * dpr || c.height !== h * dpr) { c.width = w * dpr; c.height = h * dpr }
  const g = c.getContext('2d')
  g.setTransform(dpr, 0, 0, dpr, 0, 0)
  g.clearRect(0, 0, w, h)
  const series=assemblyLive?assemblySeries:windowSeries()
  const mode = $('chart-mode').value
  $('pair-key').hidden = mode === 'live'
  $('live-key').hidden = mode !== 'live'
  if (mode !== 'live') {
    if (!comparison) return
    const {baseline, guided} = comparison
    drawComparison(g,w,h,comparison,mode)
    const metric = mode === 'exits' ? `T90: ${clock(baseline.t90_s)} vs ${clock(guided.t90_s)}` :
      `Above 2.2 p/m²: ${baseline.over_threshold_zone_seconds.toLocaleString()} vs ${guided.over_threshold_zone_seconds} zone-seconds`
    $('pair-note').textContent = `${baseline.people.toLocaleString()} people · seed ${baseline.seed} · first ${baseline.sim_time_s/60} min · ${metric}.`
    return
  }
  const L = 26, B = 16, T = 4, R = 6, tMax = Math.max(600, (series.at(-1)?.t ?? 0) * 1.05), yMax = 4.4
  const X = (t) => L + ((w - L - R) * t) / tMax, Y = (v) => T + (h - T - B) * (1 - Math.min(v, yMax) / yMax)
  g.font = '10px system-ui'; g.fillStyle = '#7f90a8'; g.strokeStyle = 'rgba(140,170,210,0.13)'; g.lineWidth = 1; g.setLineDash([])
  for (const v of [0, 1, 2, 3, 4]) { g.beginPath(); g.moveTo(L, Y(v)); g.lineTo(w - R, Y(v)); g.stroke(); g.fillText(v, 8, Y(v) + 3) }
  const step = tMax > 1500 ? 300 : 120
  for (let t = 0; t <= tMax; t += step) g.fillText(clock(t), X(t) - 8, h - 3)
  g.strokeStyle = '#ff4d5e'; g.beginPath(); g.moveTo(L, Y(LIMIT)); g.lineTo(w - R, Y(LIMIT)); g.stroke()
  const mark = (t, colour) => { g.strokeStyle = colour; g.setLineDash([2, 3]); g.beginPath(); g.moveTo(X(t), T); g.lineTo(X(t), h - B); g.stroke(); g.setLineDash([]) }
  if (!assemblyLive && run?.config.close_gate && (series.at(-1)?.t ?? 0) >= run.config.close_at_s) mark(run.config.close_at_s, '#ff4d5e')
  for (const x of assemblyLive?.guidance??guidance.values()) if (x.status === 'approved') mark(x.decided_t_s, '#4ade9a')
  const path = (key, colour, dash, shift = 0) => {
    g.strokeStyle = colour; g.setLineDash(dash); g.lineWidth = 1.6; g.beginPath()
    let started = false
    for (const p of series) {
      if (p[key] == null) continue
      const x = X(p.t + shift), y = Y(p[key])
      started ? g.lineTo(x, y) : g.moveTo(x, y)
      started = true
    }
    g.stroke(); g.setLineDash([])
  }
  path('fc', '#ffb347', [5, 4], assemblyLive?.manifest?.constants?.forecast_horizon_s??manifest.constants.forecast_horizon_s)   // drawn at the time it refers to
  path('now', '#5ad1ff', [])
  path('truth', '#ffffff', [1.5, 4])
}

// ------------------------------------------------------------------ hover
const tip = $('tip')
$('scene').addEventListener('pointermove', (e) => {
  const id = overlay.pick(e.clientX, e.clientY)
  if (!id) { tip.style.display = 'none'; return }
  const z = manifest.zones[id], s = state?.zones[id]
  let html = `<b>${id}</b> · ${z.type}<br>${z.area_m2} m²${z.capacity ? ` · ${z.capacity} seats` : ''}${z.closed_for_concert ? ' · not sold (behind stage)' : ''}`
  if (s) {
    html += `<br>${Math.round(s.count)} people · ${s.density.toFixed(2)} p/m²<br>in 2 min: ${s.forecast_density.toFixed(2)} p/m²<br>`
    html += s.stale ? `<span class="stale">camera data ${s.age_s.toFixed(0)} s old, estimated</span>` : z.monitored ? 'measured' : 'no camera, estimated from counting lines'
  } else html += `<br>${z.monitored ? 'camera' : 'no camera'}`
  tip.innerHTML = html
  tip.style.display = 'block'
  tip.style.left = `${Math.min(e.clientX + 14, window.innerWidth - 240)}px`
  tip.style.top = `${e.clientY + 14}px`
})
window.addEventListener('resize', drawChart)

renderKpis(); renderEval(); renderPending(); drawChart()
connect()
