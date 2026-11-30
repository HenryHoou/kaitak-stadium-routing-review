// Stable spectator order, little-endian x/y metres, route status and gate index.
export function decodeTrackFrame(raw) {
  const binary = atob(raw.rows)
  const bytes = new Uint8Array(binary.length)
  for (let i = 0; i < bytes.length; i++) bytes[i] = binary.charCodeAt(i)
  return { t: raw.t, gates: raw.gates, count: bytes.length / 10, data: new DataView(bytes.buffer) }
}

export const routeColours = ['#758994', '#9bd8fd', '#57eab0', '#ffbc69']
export const routeNames = ['Waiting to move', 'Original route', 'Followed approved guidance', 'Closure detour', 'Exited']
