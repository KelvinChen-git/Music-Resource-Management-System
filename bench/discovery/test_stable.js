// Run with k6 run --no-usage-report --address= bench/discovery/test_stable.js
import { stable } from './stable.js'

export default function () {
  const a = [{ id:'1', segments:[{ at:0, score:0.25 }, { at:10, score:0.5 }] }, { id:'2' }]
  const b = [{ segments:[{ score:0.25, at:0 }, { score:0.5, at:10 }], id:'1' }, { id:'2' }]
  if (stable(a) !== stable(b)) throw Error('Property order changed comparison')
  if (stable(a) === stable([a[1], a[0]])) throw Error('Ignored rank')
  b[0].segments.reverse()
  if (stable(a) === stable(b)) throw Error('Ignored segment order')
  b[0].segments.reverse()
  b[0].segments[0].score += 1e-12
  if (stable(a) === stable(b)) throw Error('Ignored score difference')
}
