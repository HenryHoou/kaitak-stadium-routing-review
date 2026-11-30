// Reuse the display mesh triangles to lift JuPedSim's planar samples onto the M1 decks.
// The spatial index is built once. At export seams use the closest triangle edge.
export function createVenueHeights() {
  const cells = new Map(), cellSize = 8, seam = 0.35
  const cell = value => Math.floor(value / cellSize)
  const key = (i, j) => i + ',' + j
  function add(ring, triangles) {
    for (const indices of triangles) {
      const points = indices.map(i => ring[i])
      const [a, b, c] = points
      const ux = b[0]-a[0], uy = b[1]-a[1], vx = c[0]-a[0], vy = c[1]-a[1]
      const det = ux*vy - uy*vx
      if (Math.abs(det) < 1e-8) continue
      const triangle = {points, ux, uy, vx, vy, det}
      const xs = points.map(p => p[0]), ys = points.map(p => p[1])
      for (let i = cell(Math.min(...xs)-seam); i <= cell(Math.max(...xs)+seam); i++) {
        for (let j = cell(Math.min(...ys)-seam); j <= cell(Math.max(...ys)+seam); j++) {
          const id = key(i,j)
          if (!cells.has(id)) cells.set(id, [])
          cells.get(id).push(triangle)
        }
      }
    }
  }
  function at(x, y) {
    const nearby = cells.get(key(cell(x), cell(y))) ?? []
    for (const {points:[a,b,c], ux, uy, vx, vy, det} of nearby) {
      const u = ((x-a[0])*vy - (y-a[1])*vx)/det
      const v = (ux*(y-a[1]) - uy*(x-a[0]))/det
      if (u >= 0 && v >= 0 && u+v <= 1) return a[2] + u*(b[2]-a[2]) + v*(c[2]-a[2])
    }
    let best = Infinity, height = null
    for (const {points} of nearby) {
      for (let j = 0; j < 3; j++) {
        const a = points[j], b = points[(j+1)%3], dx = b[0]-a[0], dy = b[1]-a[1]
        const t = Math.max(0, Math.min(1, ((x-a[0])*dx + (y-a[1])*dy)/(dx*dx + dy*dy)))
        const d = (x-a[0]-t*dx)**2 + (y-a[1]-t*dy)**2
        if (d < best && d <= seam*seam) { best = d; height = a[2]+t*(b[2]-a[2]) }
      }
    }
    return height
  }
  return {add, at}
}
