// Interpolate concentric control contours from the seating-plan registration.
// The pitch deck and points beyond the middle seating tier stay in M1 metres.
export function bowlScale(registration) {
  const {centre, bands} = registration
  const limit = Math.max(...bands.map(b => b[4]))
  return function scaleAt(x, y) {
    const dx=x-centre[0], dy=y-centre[1], r=Math.hypot(dx,dy)
    if (r < 40 || r >= limit) return 1
    const angle=(Math.atan2(dy,dx)*180/Math.PI + 360)%360
    let lo=0, hi=bands.length-1
    while (hi-lo>1) {
      const mid=(lo+hi)>>1
      if (bands[mid][0]<=angle) lo=mid
      else hi=mid
    }
    const a=bands[lo], b=bands[hi], t=(angle-a[0])/(b[0]-a[0])
    const at=i=>a[i]+(b[i]-a[i])*t
    const core=at(1), end=at(4)
    if (r<=core || r>=end) return 1
    const front=at(2), delta=at(3)-front
    const weight=r<front?(r-core)/(front-core):(end-r)/(end-front)
    return 1+delta*weight/r
  }
}
