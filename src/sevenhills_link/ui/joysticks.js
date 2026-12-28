/* 7Hills Link: the joysticks, drawn (0.48.0). Used by bindings.html, and by tests/test_joysticks_js.py through node.

   These are our own schematic views: every control in its place with its number, no maker's marks and nothing traced.
   A drawing is { w, h, body, parts, left, hand }. body is still SVG. left: the page turns it over, for the other hand.
   hand: 'left' is a left hand that is drawn as it is, for a joystick whose two hands are not each other's mirror image.
   parts are the named controls:
     { name, side, at, via, rows, art, lit, back, short, arm, hand, mode }
       side   0 or 1: its words stand on the left or the right        at, via  where the line to the words starts, and bends
       rows   [place, glyph, words]                                   lit      [place, path that lights, kind, larger path to click]
       back   drawn behind the body                                   short    the tag printed on the device itself
       arm    the pointer of a dial, turned by the mode
       hand   the pointer of a dial that is an axis, turned by what the axis gives (0.53.0)
   A place is the number of a button. What is no button has a name instead:
     X Y Z RX RY RZ S1 S2   axes, as the game's x y z rotx roty rotz slider1 slider2
     PU PR PD PL            the hat (hat1_up ...)          K1-K6  keys that count anew in each mode of the dial M1-M5

   The numbers are the ones the maker's own default profile sends. Virpil has two such numberings: the drawings carry the one
   from the VPC Software, NEWER holds what its newer configurator makes of them, and a SOL-R whose hat is set to send buttons.
   A member whose profile counts another way shows Link one button at a time ("Wrong button lights up?"), and it is kept per
   joystick. */
'use strict'
const JOY = (() => {
  // helpers: rounded polygon and smooth closed curve
  function rpoly(pts, r = 10, close = true) {
    const n = pts.length
    let d = ''
    const R = (i) => pts[i][2] ?? r
    for (let i = 0; i < n; i++) {
      const p0 = pts[(i - 1 + n) % n], p1 = pts[i], p2 = pts[(i + 1) % n]
      if (!close && (i === 0 || i === n - 1)) {
        d += (i ? 'L' : 'M') + f(p1[0]) + ' ' + f(p1[1])
        continue
      }
      const v1 = [p0[0] - p1[0], p0[1] - p1[1]], v2 = [p2[0] - p1[0], p2[1] - p1[1]]
      const l1 = Math.hypot(...v1), l2 = Math.hypot(...v2), k = Math.min(R(i), l1 / 2, l2 / 2)
      const a = [p1[0] + v1[0] / l1 * k, p1[1] + v1[1] / l1 * k], b = [p1[0] + v2[0] / l2 * k, p1[1] + v2[1] / l2 * k]
      d += (i ? 'L' : 'M') + f(a[0]) + ' ' + f(a[1]) + 'Q' + f(p1[0]) + ' ' + f(p1[1]) + ' ' + f(b[0]) + ' ' + f(b[1])
    }
    return d + (close ? 'Z' : '')
  }
  function smooth(pts, close = true, t = 0.5) {
    const n = pts.length, g = (i) => close ? pts[(i + n) % n] : pts[Math.max(0, Math.min(n - 1, i))]
    let d = 'M' + f(pts[0][0]) + ' ' + f(pts[0][1])
    for (let i = 0; i < (close ? n : n - 1); i++) {
      const p0 = g(i - 1), p1 = g(i), p2 = g(i + 1), p3 = g(i + 2), k = t / 3 * 1
      d += 'C'
        + [p1[0] + (p2[0] - p0[0]) * k, p1[1] + (p2[1] - p0[1]) * k, p2[0] - (p3[0] - p1[0]) * k, p2[1] - (p3[1] - p1[1]) * k, p2[0], p2[1]].map(f).join(' ')
    }
    return d + (close ? 'Z' : '')
  }

  // House style for the joystick drawings: own schematic views, one light from the upper left, no maker's marks.
  const f = (x) => String(Math.round(x * 10) / 10)
  const R = Math.PI / 180
  const pt = (cx, cy, r, a) => [cx + r * Math.cos(a * R), cy + r * Math.sin(a * R)]
  const circ = (cx, cy, r) => `M${f(cx - r)} ${f(cy)}a${f(r)} ${f(r)} 0 1 0 ${f(2 * r)} 0a${f(r)} ${f(r)} 0 1 0 ${f(-2 * r)} 0Z`
  const arc = (cx, cy, r0, r1, a0, a1) => {
    const p = pt(cx, cy, r1, a0), q = pt(cx, cy, r1, a1), s = pt(cx, cy, r0, a1), t = pt(cx, cy, r0, a0), big = a1 - a0 > 180 ? 1 : 0
    return `M${f(p[0])} ${f(p[1])}A${f(r1)} ${f(r1)} 0 ${big} 1 ${f(q[0])} ${f(q[1])}L${f(s[0])} ${f(s[1])}A${f(r0)} ${f(r0)} 0 ${big} 0 ${f(t[0])} ${f(t[1])}Z`
  }
  const ring = (cx, cy, r0, r1) => circ(cx, cy, r1) + circ(cx, cy, r0)
  const box = (x, y, w, h, r = 3) => rpoly([[x, y], [x + w, y], [x + w, y + h], [x, y + h]], r)
  // an open run of points down one side and up the other, closed
  const tube = (a, b, t = .5) => smooth(a, false, t) + smooth(b.slice().reverse(), false, t).replace('M', 'L') + 'Z'
  const st = (id, stops, attrs = '') =>
    `<linearGradient id="${id}" ${attrs}>${
      stops.map(([o, c, a]) => `<stop offset="${o}" stop-color="${c}"${a != null ? ` stop-opacity="${a}"` : ''}/>`).join('')
    }</linearGradient>`
  const ra = (id, stops, attrs = '') =>
    `<radialGradient id="${id}" ${attrs}>${
      stops.map(([o, c, a]) => `<stop offset="${o}" stop-color="${c}"${a != null ? ` stop-opacity="${a}"` : ''}/>`).join('')
    }</radialGradient>`
  const DEFS = `<defs>
${st('gBody', [[0, '#1B1C1F'], [.16, '#303237'], [.42, '#44474D'], [.68, '#2C2E32'], [1, '#17181A']])}
${st('gHead', [[0, '#54575E'], [.4, '#383A40'], [1, '#1C1D20']], 'x1=".1" y1="0" x2=".8" y2="1"')}
${st('gPod', [[0, '#484B51'], [.5, '#2E3034'], [1, '#17181A']], 'x1=".1" y1="0" x2=".7" y2="1"')}
${st('gFace', [[0, '#26282C'], [1, '#141517']], 'x1=".2" y1="0" x2=".6" y2="1"')}
${st('gMetal', [[0, '#41444A'], [.2, '#9BA0A7'], [.4, '#D5D9DE'], [.62, '#8A8F96'], [1, '#34373B']])}
${st('gBrake', [[0, '#3A3D42'], [.35, '#8A8F96'], [.6, '#686C73'], [1, '#26282C']])}
${st('gWheel', [[0, '#17181A'], [.3, '#5B5F66'], [.5, '#7C8088'], [.72, '#41444A'], [1, '#111214']], 'x1="0" y1="0" x2="0" y2="1"')}
${st('gMetalV', [[0, '#D5D9DE'], [.35, '#9BA0A7'], [1, '#3A3D42']], 'x1="0" y1="0" x2="0" y2="1"')}
${st('gCollar', [[0, '#0F1011'], [.18, '#3A3D42'], [.4, '#6A6E75'], [.62, '#303237'], [1, '#0D0E0F']])}
${st('gBase', [[0, '#3E4146'], [.18, '#2C2E32'], [1, '#17181A']], 'x1="0" y1="0" x2="0" y2="1"')}
${st('gPanel', [[0, '#303237'], [.5, '#232528'], [1, '#1A1B1D']], 'x1=".1" y1="0" x2=".7" y2="1"')}
${st('gRim', [[0, '#7C8088'], [.45, '#383A40'], [1, '#141517']], 'x1=".2" y1="0" x2=".8" y2="1"')}
${st('gWell', [[0, '#050606'], [1, '#1B1C1F']], 'x1=".2" y1="0" x2=".7" y2="1"')}
${st('gEdge', [[0, '#A3A7AE'], [.35, '#6A6E75'], [1, '#34363B']], 'x1=".15" y1="0" x2=".85" y2="1"')}
${ra('gCap', [[0, '#70747C'], [.42, '#41444A'], [1, '#1B1C1F']], 'cx=".36" cy=".28" r=".85"')}
${ra('gConc', [[0, '#121315'], [.55, '#2C2E32'], [1, '#575A61']], 'cx=".58" cy=".62" r=".64"')}
${ra('gRed', [[0, '#F58A7F'], [.4, '#C03A31'], [1, '#5E1512']], 'cx=".36" cy=".28" r=".85"')}
${ra('gShade', [[0, '#000', .6], [.6, '#000', .28], [1, '#000', 0]])}
${st('gGuard', [[0, '#D8544B'], [.4, '#B5352C'], [1, '#7A1D18']])}
${st('gKey', [[0, '#4A4D53'], [1, '#26282C']], 'x1=".1" y1="0" x2=".4" y2="1"')}
${st('gGloss', [[0, '#FFF', .34], [.5, '#FFF', .05], [1, '#000', .22]], 'x1=".2" y1="0" x2=".6" y2="1"')}
<filter id="b3" x="-30%" y="-30%" width="160%" height="160%"><feGaussianBlur stdDeviation="3"/></filter>
<filter id="b6" x="-30%" y="-30%" width="160%" height="160%"><feGaussianBlur stdDeviation="6.500"/></filter>
<filter id="b9" x="-40%" y="-40%" width="180%" height="180%"><feGaussianBlur stdDeviation="9"/></filter>
<pattern id="pGrip" width="5.600" height="5.600" patternUnits="userSpaceOnUse" patternTransform="rotate(38)"><circle cx="1.400" cy="1.400" r="1.300" fill="#000" fill-opacity=".5"/><circle cx="4.200" cy="4.200" r="1.300" fill="#000" fill-opacity=".5"/><circle cx="1.100" cy="1" r=".6" fill="#FFF" fill-opacity=".12"/></pattern>
<pattern id="pKnurl" width="5" height="5" patternUnits="userSpaceOnUse"><path d="M0 5L5 0M-1 1L1 -1M4 6L6 4" stroke="#000" stroke-opacity=".55" stroke-width="1.200"/><path d="M0 0L5 5M-1 4L1 6M4 -1L6 1" stroke="#000" stroke-opacity=".55" stroke-width="1.200"/></pattern>
<pattern id="pStripe" width="14" height="14" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect width="7" height="14" fill="#8A8F96" fill-opacity=".32"/></pattern>
</defs>`
  let pre = 'x', uid = 0
  const ns = (p) => {
    pre = p
    uid = 0
  }
  const P = (d, fill, stroke = 'none', w = 0, more = '') =>
    `<path d="${d}" fill="${fill}"${stroke !== 'none' ? ` stroke="${stroke}" stroke-width="${w}"` : ''}${more ? ' ' + more : ''}/>`
  // A volume: base tone, light rolled in from the upper left, shade from the lower right, a bright edge
  const vol = (d, o = {}) => {
    const { base = 'url(#gBody)', hi = .3, lo = .75, hw = 9, lw = 20, dx = 6, dy = 8, edge = 'url(#gEdge)', ew = 1.3, tex, inside = '' } = o,
      id = pre + 'c' + (++uid)
    return `<clipPath id="${id}"><path d="${d}"/></clipPath><g clip-path="url(#${id})">${P(d, base)}${tex || ''}${
      lo
        ? `<path d="${d}" fill="none" stroke="#000" stroke-opacity="${lo}" stroke-width="${lw}" filter="url(#b6)" transform="translate(${f(-dx * .7)} ${
          f(-dy * .7)
        })"/>`
        : ''
    }${
      hi
        ? `<path d="${d}" fill="none" stroke="#FFF" stroke-opacity="${hi}" stroke-width="${hw}" filter="url(#b3)" transform="translate(${f(dx * .55)} ${
          f(dy * .55)
        })"/>`
        : ''
    }${inside}</g>${ew ? P(d, 'none', edge, ew, 'stroke-linejoin="round"') : ''}`
  }
  const cast = (d, o = {}) => `<path d="${d}" fill="#000" fill-opacity="${o.a ?? .6}" filter="url(#b6)" transform="translate(${o.x ?? 6} ${o.y ?? 10})"/>`
  const drop = (x, y, rx, ry, o = 1) => `<ellipse cx="${f(x)}" cy="${f(y)}" rx="${f(rx)}" ry="${f(ry)}" fill="url(#gShade)" opacity="${o}"/>`
  const screw = (x, y, r = 3.4) =>
    `<circle cx="${f(x)}" cy="${f(y)}" r="${r}" fill="url(#gCap)" stroke="#0A0B0C" stroke-width="1"/><circle cx="${f(x)}" cy="${f(y)}" r="${
      f(r * .42)
    }" fill="#0C0D0E"/>`
  const line = (d, c = '#0A0B0C', w = 1.2, more = '') =>
    `<path d="${d}" fill="none" stroke="${c}" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round"${more ? ' ' + more : ''}/>`
  const seam = (d) => line(d, '#0A0B0C', 1.4) + line(d, '#FFF', .8, 'stroke-opacity=".13" transform="translate(1.200 1.200)"')
  const text = (x, y, s, o = {}) =>
    `<text x="${f(x)}" y="${f(y)}" fill="${o.c || '#A3A7AE'}" font-family="'Barlow Condensed',sans-serif" font-weight="600" font-size="${
      o.z || 11
    }" letter-spacing=".04em" text-anchor="${o.at || 'middle'}">${s}</text>`
  // ---- controls: art = always drawn, lit = shapes that take the colour of what is bound: [number, shape, kind, larger touch shape]
  const TURN = { u: -90, r: 0, d: 90, l: 180 }
  const hat = (x, y, r, k, o = {}) => {
    const g = o.gap ?? 8, lit = [], c = r * .55
    for (const q of ['u', 'r', 'd', 'l']) {
      if (k[q] != null) {
        lit.push([k[q], arc(x, y, r * .7, r * .96, TURN[q] - 45 + g, TURN[q] + 45 - g), 'seg', arc(x, y, r * .42, r + 6, TURN[q] - 45, TURN[q] + 45)])
      }
    }
    if (k.p != null) lit.push([k.p, circ(x, y, r * .23), 'dot', circ(x, y, r * .42)])
    const cap = o.cap === 'sq'
      ? P(rpoly([[x - c, y - c], [x + c, y - c], [x + c, y + c], [x - c, y + c]], c * .45), 'url(#gCap)', 'url(#gEdge)', 1)
        + [.76, .54].map((z) =>
          P(rpoly([[x - c * z, y - c * z], [x + c * z, y - c * z], [x + c * z, y + c * z], [x - c * z, y + c * z]], c * .3), 'none', '#0D0E0F', 1.5)
          + P(rpoly([[x - c * z + 1, y - c * z + 1], [x + c * z + 1, y - c * z + 1], [x + c * z + 1, y + c * z + 1], [x - c * z + 1, y + c * z + 1]], c * .3),
            'none', '#FFF', .7, 'stroke-opacity=".16"')
        ).join('')
      : `<circle cx="${x}" cy="${y}" r="${f(c)}" fill="url(#gCap)" stroke="url(#gEdge)" stroke-width="1"/>`
        + (o.cap === 'rib'
          ? line([-.6, -.3, .3, .6].map((t) => `M${f(x + c * t)} ${f(y - c * Math.sqrt(1 - t * t) * .82)}V${f(y + c * Math.sqrt(1 - t * t) * .82)}`).join(''),
            '#0D0E0F', 1.7)
          : line([45, 135, 225, 315].map((a) => {
            const p = pt(x, y, c * .95, a), q = pt(x, y, c * .55, a)
            return `M${f(p[0])} ${f(p[1])}L${f(q[0])} ${f(q[1])}`
          }).join(''), '#0D0E0F', 2.2))
    return {
      art: drop(x + 3, y + 5, r + 10, r + 10, .8)
        + `<circle cx="${x}" cy="${y}" r="${f(r + 3.4)}" fill="url(#gRim)"/><circle cx="${x}" cy="${y}" r="${f(r + .4)}" fill="url(#gWell)"/>`
        + drop(x + 2, y + 3, c + 5, c + 5) + cap + (k.p != null
          ? `<circle cx="${x}" cy="${y}" r="${f(r * .3)}" fill="#0B0C0D"/>`
          : `<circle cx="${x}" cy="${y}" r="${f(r * .2)}" fill="url(#gCap)" stroke="#0D0E0F" stroke-width="1.400"/>`),
      lit
    }
  }
  const btn = (x, y, r, n, o = {}) => ({
    art: drop(x + 3, y + 4, r + 12, r + 12, .8)
      + `<circle cx="${x}" cy="${y}" r="${f(r + 6)}" fill="url(#gRim)"/><circle cx="${x}" cy="${y}" r="${
        f(r + 3)
      }" fill="#08090A"/><circle cx="${x}" cy="${y}" r="${f(r - .6)}" fill="url(#${o.red ? 'gRed' : 'gCap'})" stroke="#0A0B0C" stroke-width="1"/><ellipse cx="${
        f(x - r * .22)
      }" cy="${f(y - r * .42)}" rx="${f(r * .5)}" ry="${f(r * .28)}" fill="#FFF" fill-opacity="${o.red ? .32 : .14}"/>`,
    lit: n == null ? [] : [[n, arc(x, y, r + .2, r + 3.2, -90, 269.9), 'ring', circ(x, y, r + 6)], [n, circ(x, y, r - .6), o.red ? 'red' : 'cap']]
  })
  const mini = (x, y, r, n, o = {}) => ({
    art: drop(x + 3, y + 5, r + 10, r + 10, .8)
      + `<circle cx="${x}" cy="${y}" r="${f(r + 4)}" fill="url(#gRim)"/><circle cx="${x}" cy="${y}" r="${f(r + .6)}" fill="url(#gWell)"/>`
      + drop(x + 2, y + 3, r * .84, r * .84)
      + `<circle cx="${x}" cy="${y}" r="${f(r * .62)}" fill="url(#gConc)" stroke="url(#gEdge)" stroke-width="1.400"/><circle cx="${x}" cy="${y}" r="${
        f(r * .34)
      }" fill="#0E0F10"/>`,
    lit: [...(o.ax || []).map(([n2, a, a2]) => [n2, arc(x, y, r * .74, r * .95, a, a2), 'axis', arc(x, y, r * .5, r + 5, a - 6, a2 + 6)]),
      ...(n != null ? [[n, circ(x, y, r * .25), 'dot', circ(x, y, r * .5)]] : [])]
  })
  const tri = (x, y, w, h, a) => {
    const p = pt(x, y, h / 2, a), b = pt(x, y, h / 2, a + 180), l = pt(b[0], b[1], w / 2, a + 90), m = pt(b[0], b[1], w / 2, a - 90)
    return rpoly([[p[0], p[1]], [l[0], l[1]], [m[0], m[1]]], 1.6)
  }

  // up / press / down in one slot; rot turns the whole thing
  const slot = (x, y, w, h, k, o = {}) => {
    const t = h / 2, lit = [], q = w * .56
    if (k.u != null) lit.push([k.u, tri(x, y - t + 8, q, 9, -90), 'seg', box(x - w / 2 - 4, y - t - 5, w + 8, t * .72 + 5, 6)])
    if (k.d != null) lit.push([k.d, tri(x, y + t - 8, q, 9, 90), 'seg', box(x - w / 2 - 4, y + t * .28, w + 8, t * .72 + 5, 6)])
    if (k.p != null) lit.push([k.p, circ(x, y, w * .2), 'dot', circ(x, y, w * .5)])
    if (k.p2 != null) lit.push([k.p2, ring(x, y, w * .29, w * .4), 'ring'])
    const ribs = o.ribs === false
      ? ''
      : line([-1, 1].flatMap((sg) => [.36, .5].map((z) => `M${f(x - w * .32)} ${f(y + sg * t * z)}H${f(x + w * .32)}`)).join(''), '#0A0B0C', 1.6)
    return {
      art: drop(x + 3, y + 4, w * .5 + 12, t + 12, .8) + P(box(x - w / 2 - 3.4, y - t - 3.4, w + 6.8, h + 6.8, w * .52), 'url(#gRim)')
        + P(box(x - w / 2, y - t, w, h, w * .44), '#08090A') + P(box(x - w / 2 + 2, y - t + 2, w - 4, h - 4, w * .38), 'url(#gCollar)') + ribs
        + `<circle cx="${x}" cy="${y}" r="${f(w * .44)}" fill="#0B0C0D" opacity="${k.p != null ? 1 : 0}"/>`,
      lit
    }
  }
  const key = (x, y, w, n, o = {}) => {
    const h = o.h ?? w
    return {
      art: drop(x + 3, y + 5, w * .72, h * .72, .9) + P(box(x - w / 2 - 3.5, y - h / 2 - 3.5, w + 7, h + 7, 5), '#0B0C0D', 'url(#gEdge)', 1)
        + P(box(x - w / 2, y - h / 2, w, h, 4), 'url(#gKey)', '#6A6E75', .8),
      lit: n == null ? [] : [[n, box(x - w / 2 + 3, y - h / 2 + 3, w - 6, h - 6, 2.5), 'key', box(x - w / 2 - 5, y - h / 2 - 5, w + 10, h + 10, 5)]]
    }
  }
  const toggle = (x, y, k, o = {}) => {
    const h = o.h ?? 21, hor = o.hor, s = o.s ?? 1, lit = []
    const put = (n, sg) => {
      const X = hor ? x + sg * h : x, Y = hor ? y : y + sg * h
      lit.push([n, tri(X, Y, 14 * s, 9 * s, hor ? (sg < 0 ? 180 : 0) : (sg < 0 ? -90 : 90)), 'seg',
        hor ? box(sg < 0 ? x - h - 8 : x + 2, y - 13, h + 6, 26, 5) : box(x - 13, sg < 0 ? y - h - 8 : y + 2, 26, h + 6, 5)])
    }
    if (k.u != null) put(k.u, -1)
    if (k.d != null) put(k.d, 1)
    if (k.m != null) lit.push([k.m, circ(x + (hor ? 0 : 19 * s), y - (hor ? 19 * s : 0), 3.6), 'dot', circ(x + (hor ? 0 : 19 * s), y - (hor ? 19 * s : 0), 8)])
    const lean = o.lean ?? -1, tx = hor ? x + lean * 10 * s : x - 1, ty = hor ? y - 1 : y + lean * 10 * s
    return {
      art: drop(x + 3, y + 5, 19 * s, 19 * s, .9)
        + `<path d="${
          rpoly(Array.from({ length: 6 }, (_, i) => pt(x, y, 12.4 * s, i * 60 + 12)), 2)
        }" fill="url(#gMetal)" stroke="#0A0B0C" stroke-width="1"/><circle cx="${x}" cy="${y}" r="${
          f(8.4 * s)
        }" fill="#1B1C1F" stroke="#7C8088" stroke-width="1"/>` + (o.guard
          ? P(hor ? box(x - 15 * s, y - 10 * s, 30 * s, 20 * s, 4) : box(x - 11 * s, y - 16 * s, 22 * s, 32 * s, 4), 'url(#gRed)', '#3A0E0C', 1.2) + line(hor
            ? `M${f(x - 7 * s)} ${f(y - 6 * s)}V${f(y + 6 * s)}M${f(x)} ${f(y - 6 * s)}V${f(y + 6 * s)}M${f(x + 7 * s)} ${f(y - 6 * s)}V${f(y + 6 * s)}`
            : `M${f(x - 7 * s)} ${f(y - 8 * s)}H${f(x + 7 * s)}M${f(x - 7 * s)} ${f(y)}H${f(x + 7 * s)}M${f(x - 7 * s)} ${f(y + 8 * s)}H${f(x + 7 * s)}`,
            '#5E1512', 1.8)
          : line(`M${f(x)} ${f(y)}L${f(tx)} ${f(ty)}`, '#0A0B0C', 9.5 * s) + line(`M${f(x)} ${f(y)}L${f(tx)} ${f(ty)}`, o.red ? '#A5322A' : '#8A8F96', 7 * s)
            + `<circle cx="${f(tx)}" cy="${f(ty)}" r="${f(5 * s)}" fill="url(#${o.red ? 'gRed' : 'gMetalV'})" stroke="#0A0B0C" stroke-width=".9"/><circle cx="${
              f(tx - 1.4 * s)
            }" cy="${f(ty - 1.6 * s)}" r="${f(1.5 * s)}" fill="#FFF" fill-opacity=".7"/>`),
      lit
    }
  }
  const knurl = (x, y, r0, r1, n = 28) =>
    line(Array.from({ length: n }, (_, i) => {
      const p = pt(x, y, r1, i * 360 / n), q = pt(x, y, r0, i * 360 / n)
      return `M${f(p[0])} ${f(p[1])}L${f(q[0])} ${f(q[1])}`
    }).join(''), '#0C0D0E', 1.4)

  const knob = (x, y, r, k, o = {}) => {
    const lit = [], R1 = r + 5, R2 = r + 10
    const turn = (n, a0, a1, cw) => {
      const tip = cw ? a1 : a0, e = pt(x, y, (R1 + R2) / 2, tip + (cw ? 10 : -10))
      return [n, arc(x, y, R1, R2, a0, a1) + tri(e[0], e[1], 15, 12, tip + (cw ? 95 : -95)), 'seg', arc(x, y, r * .6, R2 + 6, a0 - 24, a1 + 24)]
    }
    if (k.l != null) lit.push(turn(k.l, 168, 222, false))
    if (k.r != null) lit.push(turn(k.r, -42, 12, true))
    if (k.p != null) lit.push([k.p, circ(x, y, r * .32), 'dot', circ(x, y, r * .6)])
    return {
      art: drop(x + 4, y + 6, r + 10, r + 10, .9)
        + `<circle cx="${x}" cy="${y}" r="${
          f(r + 1.6)
        }" fill="#08090A"/><circle cx="${x}" cy="${y}" r="${r}" fill="url(#gCap)" stroke="url(#gEdge)" stroke-width="1"/>` + knurl(x, y, r * .8, r)
        + `<circle cx="${x}" cy="${y}" r="${f(r * .66)}" fill="url(#gCap)" stroke="#0E0F10" stroke-width="1.200"/><circle cx="${x}" cy="${y}" r="${
          f(r * .42)
        }" fill="#0E0F10" opacity="${k.p != null ? 1 : 0}"/>`,
      lit
    }
  }
  const dial = (x, y, r, n, o = {}) => {
    const v = o.v ?? -40, V = v + 360 > 405 ? v : v + 360
    const t = Array.from({ length: 11 }, (_, i) => {
      const a = 135 + i * 27, p = pt(x, y, r + 12, a), q = pt(x, y, r + 16, a)
      return `M${f(p[0])} ${f(p[1])}L${f(q[0])} ${f(q[1])}`
    }).join('')
    return {
      art: (o.ticks === false ? '' : line(t, '#8A8F96', 1.4)) + drop(x + 4, y + 6, r + 10, r + 10, .9)
        + `<circle cx="${x}" cy="${y}" r="${
          f(r + 1.6)
        }" fill="#08090A"/><circle cx="${x}" cy="${y}" r="${r}" fill="url(#gCap)" stroke="url(#gEdge)" stroke-width="1"/>` + knurl(x, y, r * .84, r, 32)
        + `<circle cx="${x}" cy="${y}" r="${f(r * .72)}" fill="url(#gCap)" stroke="#0E0F10" stroke-width="1.300"/>`,
      hand: { n, x, y, r, at: (V - 135) / 270 },
      lit: n == null ? [] : [[n, sweep({ x, y, r }, (V - 135) / 270), 'axis', circ(x, y, r + 10)]]
    }
  }
  // The pointer of a dial and what lights beside it, for how far it is turned: 0 to 1, from half past seven to half past four.
  const pointer = (h, t) => { const a = 135 + 270 * t, b = pt(h.x, h.y, h.r * .3, a), e = pt(h.x, h.y, h.r * .84, a); return `M${f(b[0])} ${f(b[1])}L${f(e[0])} ${f(e[1])}` }
  const sweep = (h, t) => arc(h.x, h.y, h.r + 4, h.r + 8.5, 135, 135 + 270 * Math.max(t, .004))
  const ell = (x, y, rx, ry) => `M${f(x - rx)} ${f(y)}a${f(rx)} ${f(ry)} 0 1 0 ${f(2 * rx)} 0a${f(rx)} ${f(ry)} 0 1 0 ${f(-2 * rx)} 0Z`
  const mode = (x, y, r, ns_, a0, a1, o = {}) => {
    const lit = [], at = o.at ?? 3, step = (a1 - a0) / ((ns_ ? ns_.length : 5) - 1), a = a0 + (at - 1) * step
    if (ns_) {
      ns_.forEach((n, i) => {
        const p = pt(x, y, r + 13, a0 + i * step)
        lit.push([n, circ(p[0], p[1], 6.4), 'dot', circ(p[0], p[1], 10)])
      })
    }
    const w = r * .3,
      arm = P(rpoly([[r * 1.08, -w * .55], [r * 1.08, w * .55], [-r * .86, w], [-r * .86, -w]], 5), 'url(#gKey)', 'url(#gEdge)', 1.2)
        + line(`M${f(r * .3)} 0H${f(r * .96)}`, '#E8E8E8', 2.4)
    const names = o.names
      ? o.names.map((s, i) => {
        const z = pt(x, y, r + 27, a0 + i * step)
        return text(z[0], z[1] + 4.5, s, { z: 13 })
      }).join('')
      : ''
    return {
      art: names + drop(x + 4, y + 6, r + 12, r + 12, .9)
        + `<circle cx="${x}" cy="${y}" r="${r}" fill="url(#gRim)" stroke="#0A0B0C" stroke-width="1"/><circle cx="${x}" cy="${y}" r="${
          f(r * .86)
        }" fill="url(#gCap)"/>`,
      arm: { svg: arm, x, y, a0, step, at },
      lit
    }
  }
  // a free shape that lights as a whole: triggers and levers. ns = numbers, the first shape is what lights
  const blade = (d, ns_, o = {}) => ({
    art: cast(d, { x: 4, y: 6, a: .7 })
      + vol(d, { base: o.base || 'url(#gMetal)', hi: o.hi ?? .5, lo: o.lo ?? .5, hw: 5, lw: 9, dx: 3, dy: 4, ew: 1.2, ...o.v }),
    lit: ns_.map((n, i) => [n, o.lit ? o.lit[i] : d, 'blade', d])
  })
  const cap = (d, n, o = {}) => ({
    art: cast(d, { x: 2, y: 4, a: .7 }) + vol(d, { base: 'url(#gKey)', hi: .3, lo: .5, hw: 4, lw: 7, dx: 2, dy: 3, ew: 1.1, ...o.v }),
    lit: n == null ? [] : [[n, d, 'cap', d]]
  })
  // one named control on a device
  const part = (name, side, at, rows, ctl, o = {}) => ({ name, side, at, rows, ...ctl, ...o })
  // mirror a device for the other hand: same drawing, left and right swapped in the words by the caller
  // a lever in a straight track, seen from above: arrows either side of the cap light as one axis
  const slider = (x, y, w, h, n, o = {}) => {
    const v = o.v ?? 0, cy = y + v * h * .3, cw = o.cw ?? w * 2.2, ch = o.ch ?? 22
    const ticks = o.ticks === false
      ? ''
      : line(
        [-1, -.5, 0, .5, 1].map((t) => `M${f(x - cw * .72)} ${f(y + t * h * .4)}H${f(x - cw * .58)}M${f(x + cw * .58)} ${f(y + t * h * .4)}H${f(x + cw * .72)}`)
          .join(''),
        '#8A8F96',
        1.6
      )
    return {
      art: P(box(x - w / 2 - 3, y - h / 2 - 3, w + 6, h + 6, w * .5), 'url(#gRim)') + P(box(x - w / 2, y - h / 2, w, h, w * .45), '#070809') + ticks
        + cast(box(x - cw / 2, cy - ch / 2, cw, ch, 5), { x: 3, y: 7 })
        + vol(box(x - cw / 2, cy - ch / 2, cw, ch, 5), { base: 'url(#gKey)', hw: 5, lw: 10, ew: 1.1 })
        + line(`M${f(x - cw * .34)} ${f(cy)}H${f(x + cw * .34)}`, '#0A0B0C', 2)
        + line(`M${f(x - cw * .34)} ${f(cy + 1.4)}H${f(x + cw * .34)}`, '#FFF', .8, 'stroke-opacity=".2"'),
      lit: n == null
        ? []
        : [[n, tri(x, y - h / 2 + 7, 13, 9, -90) + tri(x, y + h / 2 - 7, 13, 9, 90), 'axis', box(x - cw / 2 - 4, y - h / 2 - 6, cw + 8, h + 12, 8)]]
    }
  }
  // a wheel seen edge on, in a slot: ridges, arrows above and below
  const thumbwheel = (x, y, w, h, k, o = {}) => {
    const lit = [], t = h / 2
    if (k.u != null) lit.push([k.u, tri(x, y - t - 11, 14, 9, -90), 'seg', box(x - w / 2 - 5, y - t - 18, w + 10, t + 16, 6)])
    if (k.d != null) lit.push([k.d, tri(x, y + t + 11, 14, 9, 90), 'seg', box(x - w / 2 - 5, y + 2, w + 10, t + 16, 6)])
    if (k.x != null) lit.push([k.x, tri(x, y - t - 11, 14, 9, -90) + tri(x, y + t + 11, 14, 9, 90), 'axis', box(x - w / 2 - 5, y - t - 18, w + 10, h + 36, 6)])
    if (k.p != null) lit.push([k.p, circ(x, y, w * .2), 'dot', circ(x, y, w * .45)])
    const n = o.n ?? 9, ribs = Array.from({ length: n }, (_, i) => {
      const a = -80 + i * 160 / (n - 1), yy = y + Math.sin(a * R) * t * .94
      return `M${f(x - w * .4)} ${f(yy)}H${f(x + w * .4)}`
    }).join('')
    return {
      art: drop(x + 3, y + 5, w * .6 + 10, t + 12, .8) + P(box(x - w / 2 - 4, y - t - 4, w + 8, h + 8, 6), 'url(#gRim)')
        + P(box(x - w / 2 - .5, y - t - .5, w + 1, h + 1, 4), '#070809') + P(box(x - w / 2 + 2, y - t + 1, w - 4, h - 2, 5), 'url(#gWheel)')
        + line(ribs, '#070809', 2) + (k.p != null ? `<circle cx="${x}" cy="${y}" r="${f(w * .34)}" fill="#0B0C0D"/>` : ''),
      lit
    }
  }
  // four corners -> a grid of keys on a slanted face. order = numbers row by row
  const keys = (q, cols, rows, nums, o = {}) => {
    const [a, b, c, d] = q, g = o.gap ?? .1, mix = (p, r, t) => [p[0] + (r[0] - p[0]) * t, p[1] + (r[1] - p[1]) * t],
      at = (u, v) => mix(mix(a, b, u), mix(d, c, u), v), out = {}
    nums.forEach((n, i) => {
      if (n == null) return
      const cx = i % cols, cy = Math.floor(i / cols), u0 = (cx + g) / cols, u1 = (cx + 1 - g) / cols, v0 = (cy + g) / rows, v1 = (cy + 1 - g) / rows, e = .16
      const poly = [at(u0, v0), at(u1, v0), at(u1, v1), at(u0, v1)], m = at((u0 + u1) / 2, (v0 + v1) / 2), inn = poly.map((p) => mix(p, m, e))
      out[n] = {
        art: cast(rpoly(poly, 4), { x: 2, y: 4, a: .7 }) + P(rpoly(poly, 5), '#0B0C0D', 'url(#gEdge)', 1)
          + P(rpoly(poly.map((p) => mix(p, m, .07)), 4), 'url(#gKey)', '#6A6E75', .7),
        lit: [[n, rpoly(inn, 3), 'key', rpoly(poly, 5)]],
        mid: m
      }
    })
    return out
  }
  const merge = (...c) => ({ art: c.map((z) => z.art).join(''), lit: c.flatMap((z) => z.lit), hand: (c.find((z) => z.hand) || {}).hand })
  const hrock = (x, y, l, r, o = {}) => ({
    art: drop(x + 3, y + 5, 34, 28, .8) + P(box(x - 25, y - 19, 50, 38, 4), '#070809', 'url(#gEdge)', 1.1) + cast(box(x - 8, y - 16, 16, 32, 3), { x: 2, y: 3 })
      + P(box(x - 8, y - 16, 16, 32, 3), 'url(#gRed)', '#3A0E0C', 1) + line(`M${x - 3} ${y - 12}V${y + 12}`, '#FFF', 1.4, 'stroke-opacity=".35"'),
    lit: [[l, tri(x - 16.5, y, 14, 9, 180), 'seg', box(x - 29, y - 22, 27, 44, 4)], [r, tri(x + 16.5, y, 14, 9, 0), 'seg', box(x + 2, y - 22, 27, 44, 4)]]
  })
  // a switch under a lifted red cover, arrows above and below
  const guarded = (x, y, u, d, o = {}) => {
    const h = o.h ?? 92, t = h / 2
    return {
      art: drop(x + 4, y + 8, 30, t + 14, .9) + P(box(x - 16, y - t - 4, 32, 20, 5), '#070809', '#3A3D42', 1)
        + cast(box(x - 17, y - t + 8, 34, h - 8, 5), { x: 3, y: 5 })
        + vol(box(x - 17, y - t + 8, 34, h - 8, 5), { base: 'url(#gGuard)', hi: .3, lo: .45, hw: 6, lw: 10, dx: 3, dy: 4, edge: '#F58A7F', ew: .8 })
        + line(`M${x - 11} ${y - t + 34}H${x + 11}`, '#5E1512', 1.6) + P(box(x - 9, y + t - 12, 18, 7, 3), '#5E1512'),
      lit: [[u, tri(x, y - t - 13, 16, 10, -90), 'seg', box(x - 21, y - t - 22, 42, t + 20, 5)], [d, tri(x, y + t + 11, 16, 10, 90), 'seg',
        box(x - 21, y, 42, t + 20, 5)]]
    }
  }

  // the same drawing for the other hand. same = the numbers keep their left and right (so the shapes trade places); otherwise the words do
  const mirror = (d, same, o = {}) => ({
    ...d,
    id: d.id + 'l',
    left: 1,
    ...o,
    parts: d.parts.map((p) => {
      const r = p.rows.find((z) => z[1] === 'r' && z[2] === 'right'), l = p.rows.find((z) => z[1] === 'l' && z[2] === 'left')
      const base = { ...p, side: 1 - p.side, at: [d.w - p.at[0], p.at[1]], via: p.via && [d.w - p.via[0], p.via[1]] }
      if (!r || !l) return base
      return same
        ? { ...base, lit: p.lit.map(([n, ...z]) => [n === r[0] ? l[0] : n === l[0] ? r[0] : n, ...z]) }
        : { ...base, rows: p.rows.map((z) => z === r ? [l[0], 'r', 'right'] : z === l ? [r[0], 'l', 'left'] : z) }
    })
  })

  // ---- Virpil Constellation ALPHA
  const { right: alpha } = (() => {
    ns('al')
    const L = [[146, 214], [154, 258], [165, 304], [158, 350], [136, 392], [130, 434], [150, 466], [176, 492], [178, 532], [188, 590]]
    const Rr = [[290, 208], [300, 262], [322, 320], [340, 384], [344, 446], [336, 520], [320, 590]]
    const handle = tube(L, Rr)
    const head = rpoly([[134, 246, 14], [92, 234, 20], [52, 204, 24], [50, 142, 24], [88, 108, 20], [126, 98, 8], [168, 46, 28], [240, 24, 38], [312, 42, 32], [
      346,
      96,
      28
    ], [346, 168, 24], [314, 226, 20], [296, 258, 16], [152, 264, 16]])
    const pod = rpoly([[126, 98, 4], [88, 108, 20], [50, 142, 24], [52, 204, 24], [92, 234, 20], [134, 246, 6], [118, 174, 16]])
    const plate = rpoly([[154, 222], [142, 174], [152, 110], [182, 68], [240, 50], [300, 64], [322, 102], [320, 170], [290, 228], [240, 252], [196, 246]], 20)
    const flip = 'M132 242C98 246 62 272 54 312C51 330 67 336 75 320C84 296 104 280 146 276Z'
    const main = 'M160 262C130 276 112 308 116 350C118 370 138 372 140 354C141 330 150 312 178 298Z'
    const lever = smooth([[190, 570], [142, 556], [106, 514], [84, 462], [75, 420], [87, 405], [103, 419], [113, 456], [135, 499], [163, 522], [192, 530]],
      true, .5)
    const rest = rpoly([[306, 512, 4], [364, 490, 18], [389, 507, 16], [376, 538, 20], [306, 562, 4]])
    const body = cast(rest) + vol(rest, { base: 'url(#gPod)' }) + seam('M328 518L370 503')
      + P(box(346, 540, 22, 20, 4), 'url(#gCollar)', '#0A0B0C', 1) + P(box(346, 540, 22, 20, 4), 'url(#pKnurl)')
      + cast(handle, { x: 8, y: 8, a: .5 })
      + vol(handle, {
        lw: 34,
        hw: 16,
        dx: 9,
        dy: 5,
        hi: .24,
        tex:
          P(
            tube([[254, 262], [274, 330], [290, 392], [294, 456], [284, 530], [272, 590]], [[330, 262], [346, 330], [360, 392], [360, 456], [350, 530], [334,
              590]]),
            'url(#pGrip)'
          ) + seam(smooth([[254, 262], [274, 330], [290, 392], [294, 456], [284, 530], [272, 590]], false))
      })
      + P(rpoly([[134, 402], [158, 378], [204, 380], [224, 408], [212, 446], [170, 462], [138, 448]], 16), 'url(#gFace)', 'url(#gEdge)', 1)
      + vol(rpoly([[150, 520, 10], [222, 510, 8], [234, 543, 8], [220, 578, 10], [158, 576, 12]]), { base: 'url(#gPod)', ew: 1 }) + screw(206, 550, 6)
      + cast(head, { x: 4, y: 14, a: .75 }) + vol(head, { base: 'url(#gHead)', hi: .34, lw: 26, hw: 10 })
      + vol(pod, { base: 'url(#gPod)', ew: 0, hi: .22, lw: 16 }) + seam(rpoly([[126, 98, 2], [118, 174, 16], [134, 246, 2]], 6, false))
      + P(plate, 'url(#gFace)', '#0A0B0C', 1.6) + line(plate, '#FFF', .9, 'stroke-opacity=".12" transform="translate(1 1.400)"')
      + screw(160, 122) + screw(306, 88) + screw(302, 196) + screw(160, 210)
      + vol(rpoly([[176, 564, 6], [330, 564, 6], [322, 596, 5], [184, 596, 5]]), { base: 'url(#gCollar)', hi: .2, lo: .3, ew: 1 })
      + vol(box(180, 594, 146, 44, 7), { base: 'url(#gCollar)', hi: .12, lo: .4, tex: P(box(180, 594, 146, 44, 7), 'url(#pKnurl)') })
    const right = {
      id: 'alpha',
      w: 392,
      h: 640,
      body,
      parts: [part('Flip trigger', 0, [56, 316], [[1, 'a', 'flipped down'], [2, 'b', 'pulled']], blade(flip, [1, 2]), { back: 1 }),
        part('Trigger', 0, [118, 348], [[3, 'a', 'first stage'], [4, 'b', 'second stage']], blade(main, [3, 4]), { back: 1 }),
        part('Lever', 0, [92, 474], [['S1', 'x', 'squeeze'], [31, 'b', 'all the way']], blade(lever, ['S1', 31], { base: 'url(#gBrake)' }), { back: 1 }),
        part('Mini stick', 0, [57, 172], [[5, 'p', 'press'], ['RX', 'x', 'left / right'], ['RY', 'y', 'up / down']],
          mini(90, 170, 29, 5, { ax: [['RX', -40, 40], ['RX', 140, 220], ['RY', 230, 310], ['RY', 50, 130]] })),
        part('Red button', 1, [204, 86], [[12, 'p', '']], btn(204, 106, 15, 12, { red: 1 }), { via: [256, 62] }),
        part('Top hat', 1, [290, 90], [[13, 'p', 'press'], [14, 'u', 'up'], [15, 'r', 'right'], [16, 'd', 'down'], [17, 'l', 'left']],
          hat(266, 106, 27, { u: 14, r: 15, d: 16, l: 17, p: 13 }, { cap: 'sq' }), { via: [352, 86] }),
        part('Centre hat', 0, [181, 151], [[7, 'p', 'press'], [8, 'u', 'up'], [9, 'r', 'right'], [10, 'd', 'down'], [11, 'l', 'left']],
          hat(202, 172, 27, { u: 8, r: 9, d: 10, l: 11, p: 7 }, { cap: 'rib' }), { via: [100, 94] }),
        part('Push button', 1, [290, 182], [[6, 'p', '']], btn(272, 174, 14, 6), { via: [352, 190] }),
        part('Side rocker', 1, [359, 132], [[18, 'p', 'press'], [19, 'u', 'up'], [20, 'd', 'down']], slot(346, 132, 20, 64, { u: 19, p: 18, d: 20 })),
        part('Wheel', 1, [251, 228], [[24, 'u', 'up'], [21, 'p', 'press'], [22, 'q', 'press, second'], [23, 'd', 'down']],
          slot(238, 222, 19, 46, { u: 24, p: 21, p2: 22, d: 23 }), { via: [322, 238] }),
        part('Thumb hat', 0, [155, 404], [[25, 'p', 'press'], [26, 'u', 'up'], [27, 'r', 'right'], [28, 'd', 'down'], [29, 'l', 'left']],
          hat(176, 420, 24, { u: 26, r: 27, d: 28, l: 29, p: 25 }, { cap: 'rib' }), { via: [100, 390] }),
        part('Pinky button', 1, [190, 497], [[30, 'p', '']], btn(180, 497, 9, 30))]
    }

    return { right }
  })()

  // ---- Virpil Constellation ALPHA Prime
  const { right: prime } = (() => {
    ns('pr')
    const L = [[152, 240], [150, 286], [140, 316], [98, 336], [90, 366], [108, 414], [134, 456], [132, 494], [152, 526], [158, 590]]
    const Rr = [[278, 240], [280, 290], [294, 350], [302, 420], [300, 500], [288, 590]]
    const handle = tube(L, Rr)
    const head = rpoly([[150, 262, 14], [118, 222, 16], [104, 184, 18], [102, 96, 26], [126, 44, 30], [176, 20, 34], [252, 20, 34], [302, 44, 30], [326, 96,
      26], [324, 184, 18], [310, 222, 16], [278, 262, 14]])
    const pod = rpoly([[128, 92, 6], [84, 90, 24], [36, 104, 28], [18, 150, 30], [30, 196, 28], [70, 222, 26], [130, 228, 8]])
    const face = rpoly([[158, 246, 12], [132, 210, 14], [122, 176, 12], [122, 100, 22], [144, 58, 24], [186, 38, 26], [242, 38, 26], [284, 58, 24], [306, 100,
      22], [306, 176, 12], [296, 210, 14], [270, 246, 12]])
    const hood = 'M118 86C126 54 158 30 214 29C270 30 302 54 310 86'
    const flip = 'M126 226C92 228 48 246 34 284C30 302 46 310 56 296C68 276 92 262 136 260Z'
    const main = 'M150 250C116 258 90 280 84 314C82 332 100 338 108 324C116 304 132 294 160 288Z'
    const lever = smooth([[176, 572], [122, 560], [82, 522], [58, 472], [50, 430], [62, 416], [78, 430], [90, 466], [116, 506], [146, 526], [178, 532]], true,
      .5)
    const rest = rpoly([[280, 520, 4], [348, 494, 20], [376, 510, 16], [362, 544, 20], [282, 568, 4]])
    const body = cast(rest) + vol(rest, { base: 'url(#gPod)' }) + seam('M302 526L356 508')
      + P(box(326, 546, 24, 18, 4), 'url(#gCollar)', '#0A0B0C', 1) + P(box(326, 546, 24, 18, 4), 'url(#pKnurl)')
      + cast(pod, { x: 4, y: 12, a: .7 }) + vol(pod, { base: 'url(#gPod)' }) + screw(98, 112) + screw(100, 208)
      + cast(handle, { x: 8, y: 8, a: .5 })
      + vol(handle, {
        lw: 34,
        hw: 14,
        dx: 9,
        dy: 5,
        hi: .26,
        inside:
          P(tube([[262, 268], [270, 350], [276, 430], [272, 500], [262, 590]], [[330, 268], [330, 350], [330, 430], [330, 500], [330, 590]]), 'url(#pGrip)')
          + seam(smooth([[262, 268], [270, 350], [276, 430], [272, 500], [262, 590]], false)) + seam('M214 268V590')
      })
      + P(rpoly([[96, 352], [128, 330], [166, 338], [180, 370], [168, 406], [132, 418], [106, 398]], 16), 'url(#gFace)', 'url(#gEdge)', 1)
      + vol(rpoly([[132, 526, 10], [196, 520, 8], [208, 552, 8], [196, 582, 10], [140, 580, 12]]), { base: 'url(#gPod)', ew: 1 }) + screw(182, 556, 6)
      + cast(head, { x: 4, y: 14, a: .75 }) + vol(head, { base: 'url(#gHead)', hi: .34, lw: 26, hw: 10 })
      + line(hood, '#0A0B0C', 8) + line(hood, '#C9CDD3', 5, 'stroke-opacity=".55"') + line(hood, '#FFF', 1.6, 'stroke-opacity=".5" transform="translate(0 -1)"')
      + P(face, 'url(#gFace)', '#0A0B0C', 1.6) + line(face, '#FFF', .9, 'stroke-opacity=".12" transform="translate(1 1.400)"')
      + seam('M214 40V104L196 122V206M306 134H262L240 154V206M122 134H150') + seam('M196 206L182 224M240 206L254 224')
      + screw(214, 60, 3) + screw(138, 206, 3) + screw(292, 206, 3)
      + vol(rpoly([[146, 562, 6], [300, 562, 6], [292, 594, 5], [154, 594, 5]]), { base: 'url(#gCollar)', hi: .2, lo: .3, ew: 1 })
      + vol(box(148, 592, 150, 46, 7), { base: 'url(#gCollar)', hi: .12, lo: .4, tex: P(box(148, 592, 150, 46, 7), 'url(#pKnurl)') })
    const right = {
      id: 'prime',
      w: 392,
      h: 640,
      body,
      parts: [part('Flip trigger', 0, [40, 296], [[1, 'u', 'up'], [2, 'p', 'middle'], [3, 'd', 'pulled']], blade(flip, [1, 2, 3]), { back: 1 }),
        part('Trigger', 0, [90, 322], [[4, 'a', 'first stage'], [5, 'b', 'second stage']], blade(main, [4, 5]), { back: 1 }),
        part('Lever', 0, [72, 486], [['S1', 'x', 'squeeze'], [32, 'b', 'all the way']], blade(lever, ['S1', 32], { base: 'url(#gBrake)' }), { back: 1 }),
        part('Mini stick', 0, [36, 156], [[6, 'p', 'press'], ['RX', 'x', 'left / right'], ['RY', 'y', 'up / down']],
          mini(70, 156, 30, 6, { ax: [['RX', -40, 40], ['RX', 140, 220], ['RY', 230, 310], ['RY', 50, 130]] })),
        part('Upper button', 0, [152, 78], [[7, 'p', '']], btn(166, 92, 15, 7), { via: [96, 58] }),
        part('Upper hat', 1, [286, 78], [[8, 'p', 'press'], [9, 'u', 'up'], [12, 'r', 'right'], [11, 'd', 'down'], [10, 'l', 'left']],
          hat(262, 94, 26, { u: 9, r: 12, d: 11, l: 10, p: 8 }), { via: [330, 72] }),
        part('Lower hat', 0, [142, 194], [[14, 'p', 'press'], [15, 'u', 'up'], [18, 'r', 'right'], [17, 'd', 'down'], [16, 'l', 'left']],
          hat(160, 172, 26, { u: 15, r: 18, d: 17, l: 16, p: 14 }, { cap: 'sq' }), { via: [84, 232] }),
        part('Lower button', 1, [284, 188], [[13, 'p', '']], btn(268, 176, 15, 13), { via: [340, 202] }),
        part('Side rocker', 1, [340, 138], [[28, 'p', 'press'], [29, 'u', 'up'], [30, 'd', 'down']], slot(326, 140, 20, 60, { u: 29, p: 28, d: 30 })),
        part('Wheel', 1, [227, 238], [[21, 'u', 'up'], [19, 'p', 'press'], [20, 'q', 'press, second'], [22, 'd', 'down']],
          slot(214, 230, 19, 48, { u: 21, p: 19, p2: 20, d: 22 })),
        part('Thumb hat', 0, [111, 368], [[23, 'p', 'press'], [24, 'u', 'up'], [27, 'r', 'right'], [26, 'd', 'down'], [25, 'l', 'left']],
          hat(138, 374, 24, { u: 24, r: 27, d: 26, l: 25, p: 23 }, { cap: 'rib' })), part('Pinky button', 1, [152, 500], [[31, 'p', '']], btn(144, 500, 9, 31))]
    }

    return { right }
  })()

  // ---- Thrustmaster T.16000M and TWCS
  const { t16000, twcs } = (() => {
    // ---- T.16000M: the same stick for either hand, round foot with six keys a side
    ns('t1')
    const L = [[142, 36], [134, 100], [138, 164], [148, 214], [152, 270], [150, 322], [138, 356]],
      Rr = [[250, 36], [258, 100], [254, 164], [244, 214], [240, 270], [242, 322], [254, 356]]
    const grip = tube(L, Rr)
    const wing = smooth([[146, 176], [122, 178], [108, 200], [110, 236], [122, 274], [134, 308], [150, 316]], true, .5)
    const headT = rpoly([[150, 14, 10], [242, 14, 10], [268, 44, 14], [272, 96, 20], [258, 150, 18], [232, 190, 16], [160, 190, 16], [134, 150, 18], [120, 96,
      20], [124, 44, 14]])
    const skirt = rpoly([[134, 340, 20], [258, 340, 20], [298, 366, 18], [308, 390, 12], [292, 404, 12], [100, 404, 12], [84, 390, 12], [94, 366, 18]])
    const foot = rpoly([[74, 432, 30], [140, 414, 30], [252, 414, 30], [318, 432, 30], [372, 480, 34], [388, 546, 30], [364, 600, 26], [286, 632, 40], [106,
      632, 40], [28, 600, 26], [4, 546, 30], [20, 480, 34]])
    const top = rpoly([[82, 436, 26], [142, 420, 26], [250, 420, 26], [310, 436, 26], [358, 480, 30], [372, 538, 26], [348, 578, 24], [280, 602, 40], [112, 602,
      40], [44, 578, 24], [20, 538, 26], [34, 480, 30]])
    const pad3 = smooth([[142, 40], [130, 58], [128, 92], [138, 128], [152, 146], [158, 134], [150, 104], [148, 72], [152, 48]], true, .5)
    const pad4 = smooth([[250, 40], [262, 58], [264, 92], [254, 128], [240, 146], [234, 134], [242, 104], [244, 72], [240, 48]], true, .5)
    const pad2 = rpoly([[170, 132, 8], [222, 132, 8], [236, 158, 10], [220, 180, 12], [172, 180, 12], [156, 158, 10]])
    const trig = 'M242 182C268 190 288 216 288 248C287 264 270 266 267 252C264 236 252 222 234 216Z'
    const KL = keys([[30, 484], [124, 462], [138, 528], [38, 556]], 3, 2, [5, 6, 7, 10, 9, 8]),
      KR = keys([[268, 462], [362, 484], [354, 556], [254, 528]], 3, 2, [13, 12, 11, 14, 15, 16])
    const all = (K, o) => merge(...o.map((n) => merge(K[n], { art: text(K[n].mid[0], K[n].mid[1] + 4, n, { z: 12 }), lit: [] })))
    const t16000 = {
      id: 't16',
      w: 392,
      h: 640,
      body: cast(foot, { x: 4, y: 10 }) + vol(foot, { base: 'url(#gBase)', lw: 24 }) + P(top, 'url(#gPanel)', '#0A0B0C', 1.4)
        + line(top, '#FFF', .9, 'stroke-opacity=".12" transform="translate(1 1.400)"')
        + P(circ(196, 440, 1).replace(/a1 1/g, 'a72 25').replace('M195 440', 'M124 440').replace(/ 2 0/, ' 144 0').replace(/ -2 0/, ' -144 0'), 'url(#gWell)',
          'url(#gEdge)', 1.4)
        + drop(196, 442, 62, 22)
        + P(box(176, 400, 40, 42, 8), 'url(#gCollar)', '#0A0B0C', 1) + line('M176 416H216M176 426H216', '#0A0B0C', 1.6)
        + seam('M150 470L140 596M242 470L252 596')
        + cast(skirt, { x: 4, y: 12 }) + vol(skirt, { base: 'url(#gHead)', lw: 18 })
        + vol(wing, { base: 'url(#gPod)', lw: 14, hw: 7, tex: P(wing, 'url(#pGrip)') })
        + vol(grip, { lw: 26, hw: 12, hi: .26, inside: seam('M196 190V352') })
        + cast(headT, { x: 3, y: 10 }) + vol(headT, { base: 'url(#gHead)', lw: 22, hw: 9 }) + seam('M176 104H216M172 116H220'),
      parts: [part('Trigger', 1, [280, 244], [[1, 'p', '']], blade(trig, [1]), { back: 1 }),
        part('Hat', 1, [220, 58], [['PU', 'u', 'up'], ['PR', 'r', 'right'], ['PD', 'd', 'down'], ['PL', 'l', 'left']],
          hat(196, 62, 26, { u: 'PU', r: 'PR', d: 'PD', l: 'PL' })), part('Left button', 0, [138, 92], [[3, 'p', '']], cap(pad3, 3)),
        part('Right button', 1, [254, 92], [[4, 'p', '']], cap(pad4, 4)), part('Lower button', 1, [222, 158], [[2, 'p', '']], cap(pad2, 2)),
        part('Left keys', 0, [44, 512], [[5, 'p', ''], [6, 'p', ''], [7, 'p', ''], [10, 'p', ''], [9, 'p', ''], [8, 'p', '']], all(KL, [5, 6, 7, 10, 9, 8])),
        part('Right keys', 1, [348, 512], [[13, 'p', ''], [12, 'p', ''], [11, 'p', ''], [14, 'p', ''], [15, 'p', ''], [16, 'p', '']],
          all(KR, [13, 12, 11, 14, 15, 16])),
        part('Throttle slider', 1, [226, 566], [['S1', 'x', 'move']], slider(196, 552, 16, 78, 'S1', { cw: 46, ch: 24, v: .2 }))]
    }
    // ---- TWCS: both sides of the same grip
    ns('tw')
    const railA = rpoly([[6, 246, 8], [386, 246, 8], [392, 292, 10], [0, 292, 10]]), railB = rpoly([[6, 590, 8], [386, 590, 8], [392, 636, 10], [0, 636, 10]])
    const hood = smooth([[22, 158], [30, 106], [64, 58], [122, 30], [196, 22], [270, 30], [330, 60], [364, 108], [374, 160], [364, 206], [330, 220], [196, 224],
      [62, 220], [30, 206]], true, .5)
    const shelf = smooth([[34, 150], [70, 104], [130, 92], [196, 90], [262, 94], [324, 108], [360, 156], [350, 198], [322, 210], [196, 214], [70, 210], [44,
      196]], true, .5)
    const wingA = rpoly([[44, 226, 8], [182, 232, 8], [176, 270, 10], [58, 262, 14]]),
      wingB = rpoly([[210, 232, 8], [348, 226, 8], [334, 262, 14], [216, 270, 10]])
    const ribs = (x0, x1, y0, y1) => line(Array.from({ length: 12 }, (_, i) => `M${x0 + i * (x1 - x0) / 11} ${y0}V${y1}`).join(''), '#0A0B0C', 2.2)
    const bodyB = smooth([[24, 432], [44, 382], [96, 350], [166, 336], [244, 332], [308, 340], [342, 372], [354, 420], [350, 480], [340, 540], [312, 572], [240,
      582], [150, 576], [74, 552], [34, 500]], true, .5)
    const strip = smooth([[238, 360], [262, 344], [308, 350], [334, 380], [342, 424], [338, 484], [328, 536], [302, 562], [250, 566], [222, 546], [218, 500], [
      226,
      440
    ], [230, 396]], true, .5)
    const twcs = {
      id: 'twcs',
      w: 392,
      h: 640,
      body: text(4, 14, 'FINGER SIDE', { at: 'start' }) + text(4, 330, 'THUMB SIDE', { at: 'start' })
        + vol(railA, { base: 'url(#gBase)', lw: 14 }) + vol(railB, { base: 'url(#gBase)', lw: 14 }) + line('M30 272H362M30 616H362', '#0A0B0C', 5)
        + line('M30 275H362M30 619H362', '#FFF', 1, 'stroke-opacity=".14"')
        + P(box(168, 214, 56, 44, 8), 'url(#gCollar)', '#0A0B0C', 1) + P(box(146, 560, 92, 40, 8), 'url(#gCollar)', '#0A0B0C', 1)
        + cast(hood, { x: 4, y: 12 }) + vol(hood, { base: 'url(#gHead)', lw: 26, hw: 11 }) + P(shelf, 'url(#gFace)', '#0A0B0C', 1.6)
        + line(shelf, '#FFF', .9, 'stroke-opacity=".12" transform="translate(1 1.400)"')
        + screw(118, 116, 3) + screw(262, 116, 3)
        + cast(bodyB, { x: 4, y: 10 }) + vol(bodyB, { base: 'url(#gHead)', lw: 34, hw: 13 }) + P(strip, 'url(#gFace)', '#0A0B0C', 1.6)
        + line(strip, '#FFF', .9, 'stroke-opacity=".12" transform="translate(1 1.400)"') + seam(smooth([[60, 520], [120, 540], [200, 546]], false)),
      parts: [
        part('Mini stick', 0, [44, 152], [[6, 'p', 'press'], ['X', 'x', 'left / right'], ['Y', 'y', 'up / down']],
          mini(78, 152, 30, 6, { ax: [['X', -40, 40], ['X', 140, 220], ['Y', 230, 310], ['Y', 50, 130]] })),
        part('Rocker', 0, [146, 118], [[4, 'u', 'up'], [5, 'd', 'down']], slot(150, 152, 22, 62, { u: 4, d: 5 }), { via: [92, 74] }),
        part('Left button', 0, [190, 168], [[3, 'p', '']], btn(198, 154, 12, 3), { via: [160, 206] }),
        part('Right button', 1, [248, 172], [[2, 'p', '']], btn(240, 158, 12, 2), { via: [280, 206] }),
        part('Wheel', 1, [342, 150], [['S1', 'x', 'turn']], dial(306, 154, 28, 'S1', { v: -70 })),
        part('Paddle', 0, [66, 246], [['RZ', 'x', 'left or right']],
          merge(blade(wingA, ['RZ'], { base: 'url(#gKey)', hi: .3 }), blade(wingB, ['RZ'], { base: 'url(#gKey)', hi: .3 }), {
            art: ribs(70, 164, 238, 260) + ribs(228, 322, 238, 260),
            lit: []
          })),
        part('Hat', 1, [312, 384], [['PU', 'u', 'up'], ['PR', 'r', 'right'], ['PD', 'd', 'down'], ['PL', 'l', 'left']],
          hat(288, 384, 22, { u: 'PU', r: 'PR', d: 'PD', l: 'PL' })),
        part('Upper switch', 1, [314, 446], [[7, 'u', 'up'], [8, 'r', 'right'], [9, 'd', 'down'], [10, 'l', 'left']],
          hat(288, 444, 26, { u: 7, r: 8, d: 9, l: 10 }, { cap: 'sq' })),
        part('Lower switch', 1, [306, 508], [[11, 'u', 'up'], [12, 'r', 'right'], [13, 'd', 'down'], [14, 'l', 'left']],
          hat(282, 508, 24, { u: 11, r: 12, d: 13, l: 14 }, { cap: 'rib' })),
        part('Thumb button', 0, [236, 542], [[1, 'p', '']], btn(240, 542, 11, 1))
      ]
    }

    return { t16000, twcs }
  })()

  // ---- VKB Gladiator NXT EVO and Gunfighter with the Space Combat Grip
  const { nxt, nxtForLeft, gunf, gunfForLeft } = (() => {
    const a1 = (pov) => {
      const h = pov
        ? hat(170, 78, 24, { u: 'PU', r: 'PR', d: 'PD', l: 'PL' }, { cap: 'rib' })
        : mini(170, 78, 26, null, { ax: [['PR', -40, 40], ['PL', 140, 220], ['PU', 230, 310], ['PD', 50, 130]] })
      const of = (n) => h.lit.find((z) => z[0] === n).slice(1)
      return { art: h.art, lit: [...h.lit, ['RX', ...of('PR')], ['RX', ...of('PL')], ['RY', ...of('PU')], ['RY', ...of('PD')]] }
    }
    // The space combat grip, right hand. dy moves it, foot = what it stands on, N = its numbers
    const grip = (N, foot, id, o = {}) => {
      ns(id)
      const L = [[140, 176], [148, 222], [144, 258], [128, 286], [128, 318], [142, 346], [150, 372], [154, 408]],
        Rr = [[268, 180], [272, 232], [284, 292], [292, 344], [294, 408]]
      const handle = tube(L, Rr)
      const head = rpoly([[134, 208, 12], [104, 178, 16], [88, 128, 20], [100, 72, 22], [136, 30, 24], [190, 10, 24], [258, 10, 26], [304, 36, 26], [322, 84,
        22], [312, 142, 18], [288, 190, 16], [268, 208, 12]])
      const side = rpoly([[134, 208, 6], [104, 178, 16], [88, 128, 20], [100, 72, 22], [136, 30, 10], [122, 92, 16], [124, 156, 16]])
      const face = rpoly([[150, 190, 12], [134, 150, 14], [132, 92, 18], [150, 48, 20], [196, 28, 22], [252, 28, 24], [288, 50, 22], [302, 88, 18], [294, 138,
        14], [270, 182, 12], [212, 200, 12]])
      const flip = 'M128 190C94 192 56 208 40 242C35 260 50 270 61 257C74 238 98 226 138 226Z'
      const main = 'M150 212C118 218 92 242 88 276C87 294 104 300 111 285C118 266 134 256 160 252Z'
      const rest = rpoly([[272, 372, 6], [328, 360, 14], [346, 376, 12], [336, 398, 14], [272, 404, 6]])
      return {
        id,
        w: 392,
        h: 640,
        body: foot.body
          + cast(rest) + vol(rest, { base: 'url(#gPod)', lw: 12 }) + seam('M290 384L330 375')
          + cast(handle, { x: 8, y: 8, a: .5 })
          + vol(handle, {
            lw: 28,
            hw: 13,
            dx: 8,
            dy: 5,
            hi: .26,
            inside: P(tube([[232, 236], [246, 292], [254, 344], [256, 408]], [[310, 236], [310, 292], [310, 344], [310, 408]]), 'url(#pGrip)')
              + seam(smooth([[232, 236], [246, 292], [254, 344], [256, 408]], false))
          })
          + P(rpoly([[132, 272], [156, 252], [194, 258], [208, 288], [194, 318], [158, 326], [134, 308]], 14), 'url(#gFace)', 'url(#gEdge)', 1)
          + vol(rpoly([[140, 356, 8], [236, 352, 8], [240, 402, 8], [146, 406, 8]]), { base: 'url(#gPod)', ew: 1, lw: 12 }) + screw(154, 392, 3.6)
          + screw(226, 390, 3.6)
          + vol(rpoly([[136, 402, 6], [306, 402, 6], [298, 424, 6], [144, 424, 6]]), { base: 'url(#gCollar)', hi: .2, lo: .3, ew: 1 })
          + cast(head, { x: 4, y: 12, a: .75 }) + vol(head, { base: 'url(#gHead)', hi: .34, lw: 24, hw: 10 })
          + vol(side, { base: 'url(#gPod)', ew: 0, hi: .2, lw: 14 }) + seam(rpoly([[136, 30, 2], [122, 92, 16], [124, 156, 16], [134, 208, 2]], 6, false))
          + P(face, 'url(#gFace)', '#0A0B0C', 1.6) + line(face, '#FFF', .9, 'stroke-opacity=".12" transform="translate(1 1.400)"') + seam('M216 30V52')
          + screw(286, 150, 3) + screw(144, 132, 2.8),
        parts: [part('Flip trigger', 0, [46, 250], [[N.fp, 'a', 'pushed'], [N.fl, 'b', 'pulled']], blade(flip, [N.fp, N.fl]), { back: 1 }),
          part('Trigger', 0, [94, 282], [[1, 'a', 'first stage'], [2, 'b', 'second stage']], blade(main, [1, 2]), { back: 1 }),
          part(N.pov ? 'Hat A1' : 'Mini stick A1', 0, [146, 76], [['PU', 'u', 'up'], ['PR', 'r', 'right'], ['PD', 'd', 'down'], ['PL', 'l', 'left'], ['RX', 'x',
            'left / right'], ['RY', 'y', 'up / down']], a1(N.pov)),
          part('Hat A4', 1, [286, 66], [[N.b[4], 'p', 'press'], [N.b[0], 'u', 'up'], [N.b[1], 'r', 'right'], [N.b[2], 'd', 'down'], [N.b[3], 'l', 'left']],
            hat(262, 78, 25, { u: N.b[0], r: N.b[1], d: N.b[2], l: N.b[3], p: N.b[4] }, { cap: 'sq' })),
          part('Hat A3', 1, [256, 162], [[N.a[4], 'p', 'press'], [N.a[0], 'u', 'up'], [N.a[1], 'r', 'right'], [N.a[2], 'd', 'down'], [N.a[3], 'l', 'left']],
            hat(232, 146, 25, { u: N.a[0], r: N.a[1], d: N.a[2], l: N.a[3], p: N.a[4] }), { via: [304, 186] }),
          part('Red button A2', 0, [153, 150], [[3, 'p', '']], btn(172, 148, 13, 3, { red: 1 })),
          part('Side button B1', 1, [330, 128], [[4, 'p', '']], btn(314, 128, 11, 4)),
          part('Thumb hat C1', 0, [142, 290], [[N.c[4], 'p', 'press'], [N.c[0], 'u', 'up'], [N.c[1], 'r', 'right'], [N.c[2], 'd', 'down'], [N.c[3], 'l',
            'left']], hat(166, 288, 23, { u: N.c[0], r: N.c[1], d: N.c[2], l: N.c[3], p: N.c[4] }, { cap: 'rib' })),
          part('Pinky button D1', 0, [134, 342], [[5, 'p', '']], btn(142, 344, 9, 5)), ...foot.parts],
        ...o
      }
    }
    const foot = (id, left) => {
      ns(id)
      const lr = (a, b) => left ? b : a
      const slab = rpoly([[70, 440, 18], [322, 440, 18], [362, 478, 18], [380, 584, 16], [372, 622, 14], [20, 622, 14], [12, 584, 16], [30, 478, 18]])
      const top = rpoly([[84, 446, 14], [308, 446, 14], [334, 476, 12], [330, 496, 8], [62, 496, 8], [58, 476, 12]])
      const pan = rpoly([[98, 502, 10], [294, 502, 10], [306, 606, 12], [86, 606, 12]])
      const vent = (x0, sg) =>
        line(Array.from({ length: 5 }, (_, i) => `M${x0 + sg * i * 4.5} ${520 + i * 14}H${x0 + sg * (26 + i * 4)}`).join(''), '#070809', 4)
      return {
        body: cast(slab, { x: 4, y: 8 }) + vol(slab, { base: 'url(#gBase)', lw: 22 }) + P(top, 'url(#gPanel)', '#0A0B0C', 1.3)
          + P(circ(196, 468, 1).replace(/a1 1/g, 'a64 20').replace('M195 468', 'M132 468').replace(/ 2 0/, ' 128 0').replace(/ -2 0/, ' -128 0'), 'url(#gWell)',
            'url(#gEdge)', 1.3)
          + P(box(172, 420, 52, 50, 8), 'url(#gCollar)', '#0A0B0C', 1)
          + P(pan, 'url(#gFace)', '#0A0B0C', 1.4) + line(pan, '#FFF', .9, 'stroke-opacity=".12" transform="translate(1 1.400)"') + vent(66, -1) + vent(326, 1)
          + screw(36, 604) + screw(356, 604),
        parts: [part(lr('Key F2', 'Key F3'), 0, [106, 524], [[lr(28, 29), 'p', '']], key(130, 522, 38, lr(28, 29), { h: 20 })),
          part('Key F1', 0, [176, 507], [[27, 'p', '']], key(196, 522, 38, 27, { h: 20 }), { via: [120, 498] }),
          part(lr('Key F3', 'Key F2'), 1, [286, 522], [[lr(29, 28), 'p', '']], key(262, 522, 38, lr(29, 28), { h: 20 })),
          part(lr('Left', 'Right') + ' wheel', 0, [114, 572], [[lr(23, 25), 'u', 'up'], [lr(24, 26), 'd', 'down']],
            thumbwheel(130, 572, 20, 30, { u: lr(23, 25), d: lr(24, 26) })),
          part('Throttle wheel', 1, [214, 586], [['Z', 'x', 'turn']], thumbwheel(196, 572, 30, 34, { x: 'Z' }), { via: [262, 614] }),
          part(lr('Right', 'Left') + ' wheel', 1, [278, 572], [[lr(25, 23), 'u', 'up'], [lr(26, 24), 'd', 'down']],
            thumbwheel(262, 572, 20, 30, { u: lr(25, 23), d: lr(26, 24) }))]
      }
    }
    const G = foot('vg'), GL = foot('vh', 1)
    const K = (() => {
      ns('vk')
      const plate = rpoly([[74, 560, 14], [318, 560, 14], [350, 598, 12], [350, 624, 10], [42, 624, 10], [42, 598, 12]]),
        can = rpoly([[112, 500, 16], [280, 500, 16], [294, 584, 16], [98, 584, 16]])
      const fold = [0, 1, 2, 3].map((i) => {
        const w = 34 + i * 15, y = 424 + i * 20
        return vol(box(196 + 12 - w, y, w * 2 - 24, 24, 11), { base: 'url(#gCollar)', hi: .16, lo: .5, lw: 8, hw: 4, ew: .9 })
      }).reverse().join('')
      return {
        body: cast(plate, { x: 4, y: 8 }) + vol(plate, { base: 'url(#gBase)', lw: 14 }) + screw(66, 610) + screw(326, 610) + screw(92, 574) + screw(300, 574)
          + cast(can) + vol(can, { base: 'url(#gBody)', lw: 20 }) + line('M118 534H274M116 552H276', '#0A0B0C', 1.6) + fold,
        parts: []
      }
    })()
    // the premium grip on the Gladiator foot, and the same grip on a Gunfighter base with its own numbers
    const nxt = { ...grip({ fp: 21, fl: 22, pov: 1, a: [6, 7, 8, 9, 10], b: [11, 12, 13, 14, 15], c: [16, 17, 18, 19, 20] }, G, 'nxt') }
    // the left Gunfighter counts like the Gladiator (its own button map says so; the flip trigger's two are taken from there)
    const gunfForLeft = grip({ fp: 21, fl: 22, pov: 0, a: [6, 7, 8, 9, 10], b: [11, 12, 13, 14, 15], c: [16, 17, 18, 19, 20] }, K, 'gf')
    const nxtForLeft = grip({ fp: 21, fl: 22, pov: 1, a: [6, 7, 8, 9, 10], b: [11, 12, 13, 14, 15], c: [16, 17, 18, 19, 20] }, GL, 'nxt')
    const gunf = { ...grip({ fp: 26, fl: 27, pov: 0, b: [6, 7, 8, 9, 10], a: [11, 12, 13, 14, 15], c: [21, 22, 23, 24, 25] }, K, 'gf') }

    return { nxt, nxtForLeft, gunf, gunfForLeft }
  })()

  // ---- Thrustmaster SOL-R
  // The numbers are those in the maker's manual. The head and the base are the same for both hands: the left hat is 30 to 34 and
  // the right one 40 to 44 on either. What changes sides is the triggers and the rests, and which of the hats is the PoV hat:
  // the one away from the thumb rest, the right one in a right hand and the left one in a left hand.
  const { solr, solrForLeft } = ((make) => ({ solr: make(false), solrForLeft: make(true) }))((left) => {
    ns(left ? 'sl' : 'so')
    const X = (x) => left ? 392 - x : x, M = (pts) => pts.map(([x, ...z]) => [X(x), ...z])
    const over = (d) => left ? d.replace(/(-?\d+(?:\.\d+)?) (-?\d+(?:\.\d+)?)/g, (_, x, y) => f(X(Number(x))) + ' ' + y) : d
    const own = left ? 1 : 0, away = 1 - own
    const HL = { p: 30, u: 32, r: 33, d: 34, l: 31 }, HR = { p: 40, u: 42, r: 43, d: 44, l: 41 }, POV = { u: 'PU', r: 'PR', d: 'PD', l: 'PL' }
    const hl = left ? { ...POV, p: 30 } : HL, hr = left ? HR : { ...POV, p: 40 }
    const four = (h) => [[h.p, 'p', 'press'], [h.u, 'u', 'up'], [h.r, 'r', 'right'], [h.d, 'd', 'down'], [h.l, 'l', 'left']]
    const L = [[150, 170], [156, 214], [154, 262], [148, 300], [140, 330]], Rr = [[242, 170], [240, 214], [244, 262], [250, 300], [258, 330]]
    const head = smooth([[196, 8], [252, 12], [298, 40], [308, 88], [284, 134], [248, 164], [236, 204], [196, 216], [156, 204], [144, 164], [108, 134], [84,
      88], [94, 40], [140, 12]], true, .5)
    const face = smooth([[196, 22], [248, 26], [286, 50], [294, 88], [272, 126], [236, 156], [224, 194], [196, 204], [168, 194], [156, 156], [120, 126], [98,
      88], [106, 50], [144, 26]], true, .5)
    const flip = over('M150 138C98 142 56 162 48 194C45 212 60 220 69 207C80 188 104 178 156 176Z')
    const main = over('M176 172C122 182 94 206 92 234C92 250 108 254 113 240C120 224 140 216 180 210Z')
    const paddle = rpoly(M([[86, 262, 12], [146, 250, 10], [164, 262, 8], [164, 300, 8], [146, 308, 10], [104, 296, 14]]))
    const rest = rpoly(M([[222, 296, 10], [252, 280, 14], [308, 278, 20], [326, 302, 16], [312, 332, 18], [214, 340, 14], [204, 318, 12]]))
    const cuff = rpoly([[134, 318, 14], [258, 318, 14], [286, 338, 12], [270, 354, 10], [122, 354, 10], [106, 338, 12]])
    const base = rpoly([[62, 378, 12], [330, 378, 12], [384, 424, 14], [392, 584, 14], [342, 638, 16], [50, 638, 16], [0, 584, 14], [8, 424, 14]])
    const deck = rpoly([[68, 386, 10], [324, 386, 10], [374, 428, 12], [380, 572, 12], [334, 616, 14], [58, 616, 14], [12, 572, 12], [18, 428, 12]])
    const mid = rpoly([[120, 388, 4], [272, 388, 4], [276, 612, 4], [116, 612, 4]])
    return {
      id: left ? 'solrl' : 'solr',
      ...(left ? { hand: 'left' } : {}),
      w: 392,
      h: 640,
      body: cast(base, { x: 4, y: 8 }) + vol(base, { base: 'url(#gBase)', lw: 20 }) + P(deck, 'url(#gPanel)', '#0A0B0C', 1.4)
        + line(deck, '#FFF', .9, 'stroke-opacity=".12" transform="translate(1 1.400)"')
        + P(mid, 'url(#gFace)', '#0A0B0C', 1.2) + line('M120 388L116 612M272 388L276 612', '#FFF', .9, 'stroke-opacity=".14" transform="translate(1 0)"')
        + P(ell(196, 432, 66, 36), 'url(#gWell)', 'url(#gRim)', 5) + P(ell(196, 430, 46, 24), 'url(#gFace)', '#0A0B0C', 1.2) + screw(150, 414, 3)
        + screw(242, 414, 3) + screw(150, 450, 3) + screw(242, 450, 3)
        + vol(rpoly([[164, 378, 6], [228, 378, 6], [234, 424, 14], [158, 424, 14]]), { base: 'url(#gBody)', lw: 14, ew: 1 })
        + vol(box(140, 352, 112, 32, 7), {
          base: 'url(#gCollar)',
          hi: .14,
          lo: .4,
          tex: line(Array.from({ length: 17 }, (_, i) => `M${146 + i * 6.25} 354V382`).join(''), '#0A0B0C', 2.2)
        })
        + cast(cuff, { x: 2, y: 8 }) + vol(cuff, { base: 'url(#gHead)', lw: 14 })
        + cast(tube(L, Rr), { x: 6, y: 6, a: .5 })
        + vol(tube(L, Rr), {
          lw: 24,
          hw: 11,
          dx: 7,
          dy: 4,
          hi: .26,
          inside: seam('M196 200V330') + P(tube([[140, 216], [140, 262], [130, 310]], [[166, 216], [164, 262], [162, 310]]), 'url(#pGrip)')
            + P(tube([[230, 216], [234, 262], [240, 310]], [[256, 216], [260, 262], [266, 310]]), 'url(#pGrip)')
        })
        + cast(rest) + vol(rest, { base: 'url(#gPod)', lw: 16 }) + seam(over('M226 318L300 306'))
        + cast(paddle) + vol(paddle, { base: 'url(#gKey)', lw: 12, hw: 6 })
        + cast(head, { x: 4, y: 12, a: .75 }) + vol(head, { base: 'url(#gHead)', lw: 22, hw: 9 }) + P(face, 'url(#gFace)', '#0A0B0C', 1.5)
        + line(face, '#FFF', .9, 'stroke-opacity=".12" transform="translate(1 1.400)"')
        + line('M70 398H42L26 412M322 398H350L366 412', '#8A8F96', 1, 'stroke-opacity=".5"'),
      parts: [part('Front trigger', own, [X(54), 204], [[27, 'u', 'pushed'], [26, 'd', 'pulled']], blade(flip, [27, 26], { base: 'url(#gBrake)' }), { back: 1 }),
        part('Trigger', own, [X(98), 240], [[24, 'a', 'first stage'], [25, 'b', 'second stage']], blade(main, [24, 25]), { back: 1 }),
        part('Left hat', 0, [104, 74], four(hl), hat(128, 76, 24, hl)),
        part('Mini stick', away, [X(212), 38], [[29, 'p', 'press'], ['RX', 'x', 'left / right'], ['RY', 'y', 'up / down']],
          mini(196, 60, 27, 29, { ax: [['RX', -40, 40], ['RX', 140, 220], ['RY', 230, 310], ['RY', 50, 130]] })),
        part('Right hat', 1, [288, 74], four(hr), hat(264, 76, 24, hr, { cap: 'rib' })),
        part('Left button', 0, [142, 128], [[35, 'p', '']], btn(154, 126, 12, 35)),
        part('Right button', 1, [250, 128], [[39, 'p', '']], btn(238, 126, 12, 39)),
        part('Scroll wheel', away, [X(208), 172], [[37, 'u', 'up'], [36, 'p', 'press'], [38, 'd', 'down']], slot(196, 170, 20, 48, { u: 37, p: 36, d: 38 })),
        part('Grip button', own, [X(142), 322], [[28, 'p', '']], btn(X(150), 320, 8, 28)),
        part('Left switch 1', 0, [28, 430], [[1, 'u', 'up'], [2, 'd', 'down']], slot(44, 432, 24, 48, { u: 1, d: 2 })),
        part('Left switch 2', 0, [92, 404], [[3, 'u', 'up'], [4, 'd', 'down']], slot(92, 432, 24, 48, { u: 3, d: 4 }), { via: [62, 382] }),
        part('Key 5', 0, [22, 484], [[5, 'p', '']], merge(key(44, 484, 34, 5, { h: 28 }), { art: text(52, 493, '5', { z: 11 }), lit: [] }), { short: '5' }),
        part('Key 6', 0, [70, 484], [[6, 'p', '']], merge(key(92, 484, 34, 6, { h: 28 }), { art: text(100, 493, '6', { z: 11 }), lit: [] }), { short: '6' }),
        part('Key 7', 0, [22, 526], [[7, 'p', '']], merge(key(44, 526, 34, 7, { h: 28 }), { art: text(52, 535, '7', { z: 11 }), lit: [] }), { short: '7' }),
        part('Key 8', 0, [70, 526], [[8, 'p', '']], merge(key(92, 526, 34, 8, { h: 28 }), { art: text(100, 535, '8', { z: 11 }), lit: [] }), { short: '8' }),
        part('Knob', 0, [42, 580], [[9, 'l', 'turn left'], [11, 'p', 'press'], [10, 'r', 'turn right']], knob(70, 580, 17, { l: 9, r: 10, p: 11 })),
        part('Throttle slider', away, [X(226), 554], [['S1', 'x', 'move']], slider(196, 546, 16, 84, 'S1', { cw: 56, ch: 30, v: .05 }), { via: [X(268), 628] }),
        part('Right switch 1', 1, [300, 404], [[14, 'u', 'up'], [15, 'd', 'down']], slot(300, 432, 24, 48, { u: 14, d: 15 }), { via: [330, 382] }),
        part('Right switch 2', 1, [364, 430], [[12, 'u', 'up'], [13, 'd', 'down']], slot(348, 432, 24, 48, { u: 12, d: 13 })),
        part('Key 17', 1, [322, 484], [[17, 'p', '']], merge(key(300, 484, 34, 17, { h: 28 }), { art: text(308, 493, '17', { z: 11 }), lit: [] }), {
          short: '17'
        }),
        part('Key 16', 1, [370, 484], [[16, 'p', '']], merge(key(348, 484, 34, 16, { h: 28 }), { art: text(356, 493, '16', { z: 11 }), lit: [] }), {
          short: '16'
        }),
        part('Key 19', 1, [322, 526], [[19, 'p', '']], merge(key(300, 526, 34, 19, { h: 28 }), { art: text(308, 535, '19', { z: 11 }), lit: [] }), {
          short: '19'
        }),
        part('Key 18', 1, [370, 526], [[18, 'p', '']], merge(key(348, 526, 34, 18, { h: 28 }), { art: text(356, 535, '18', { z: 11 }), lit: [] }), {
          short: '18'
        }),
        part('Rotary', 1, [364, 584], [[20, 'p', 'position 1'], [21, 'p', 'position 2'], [22, 'p', 'position 3'], [23, 'p', 'position 4']],
          mode(322, 574, 17, [20, 21, 22, 23], 150, 30, { at: 2 }))]
    }
  })

  // ---- Virpil Control Panels
  const { one, two, three } = (() => {
    const W = 470, H = 560
    const base = (inside = '') =>
      cast(box(4, 4, W - 8, H - 10, 40), { x: 5, y: 9 }) + vol(box(4, 4, W - 8, H - 10, 40), { base: 'url(#gPanel)', lw: 16, hw: 7, hi: .3, lo: .6 }) + inside
      + [[22, 22], [W - 22, 22], [22, H - 24], [W - 22, H - 24]].map(([x, y]) => screw(x, y, 6)).join('')
    const rule = (d) => line(d, '#9BA0A7', 1.6, 'stroke-opacity=".55"')
    const T = (x, y, s) => text(x, y, s, { z: 13 })
    const stripe = (x, y, w, h) => P(box(x, y, w, h, 12), '#101113') + P(box(x, y, w, h, 12), 'url(#pStripe)', '#8A8F96', 1)
    const UD = (a, b) => [[a, 'u', 'up'], [b, 'd', 'down']], LR = (a, b) => [[a, 'l', 'left'], [b, 'r', 'right']],
      EN = (l, p, r) => [[l, 'l', 'turn left'], [p, 'p', 'press'], [r, 'r', 'turn right']]
    const K = (n, side, x, y, w = 44) => part('B' + n, side, [x + (side ? 1 : -1) * (w / 2 + 5), y], [[n, 'p', '']], key(x, y, w, n), { short: 'B' + n })
    const TG = (id, side, x, y, a, b, z = 1.25) =>
      part(id, side, [x + (side ? 18 : -18), y], UD(a, b), toggle(x, y, { u: a, d: b }, { s: z, h: 21 * z + 2 }), { short: id })
    // ---- Control Panel #1
    ns('p1')
    const one = {
      id: 'p1',
      w: W,
      h: H,
      body: base(stripe(26, 36, 164, 164) + rule('M196 22V538M24 288H196M106 300V536M280 22V166M352 22V166M276 296V462M356 296V462'))
        + T(62, 30, 'T1') + T(153, 30, 'T2') + T(64, 222, 'T3') + T(153, 222, 'T4')
        + [['B1', 64, 366], ['B2', 151, 366], ['B3', 64, 439], ['B4', 151, 439], ['B5', 64, 512], ['B6', 151, 512], ['B7', 242, 30], ['B8', 316, 30], ['B9',
          390, 30], ['B10', 242, 104], ['B11', 316, 104], ['B12', 390, 104], ['A1', 296, 268], ['A2', 412, 268], ['T5', 208, 330], ['T6', 290, 330], ['T7', 370,
          330], ['T8', 208, 418], ['T9', 290, 418], ['T10', 368, 418], ['E1', 236, 540], ['E2', 316, 540], ['E3', 396, 540]].map((t) => T(t[1], t[2], t[0]))
          .join(''),
      parts: [part('T1', 0, [42, 119], UD(14, 13), guarded(62, 119, 14, 13, { h: 100 }), { short: 'T1' }),
        part('T2', 0, [134, 119], UD(16, 15), guarded(153, 119, 16, 15, { h: 100 }), { short: 'T2' }),
        part('T3', 0, [38, 248], LR(17, 18), hrock(64, 250, 17, 18), { short: 'T3' }),
        part('T4', 0, [126, 248], LR(19, 20), hrock(153, 250, 19, 20), { short: 'T4' }), K(1, 0, 64, 328), K(2, 0, 151, 328), K(3, 0, 64, 401),
        K(4, 0, 151, 401), K(5, 0, 64, 474), K(6, 0, 151, 474), K(7, 1, 242, 62), K(8, 1, 316, 62), K(9, 1, 390, 62), K(10, 1, 242, 136), K(11, 1, 316, 136),
        K(12, 1, 390, 136), part('A1', 1, [290, 226], [['S1', 'x', 'turn']], dial(258, 222, 28, 'S1', { v: -100 }), { short: 'A1' }),
        part('A2', 1, [406, 226], [['S2', 'x', 'turn']], dial(374, 222, 28, 'S2', { v: -30 }), { short: 'A2' }), TG('T5', 1, 236, 326, 22, 21),
        TG('T6', 1, 316, 326, 24, 23), TG('T7', 1, 396, 326, 26, 25), TG('T8', 1, 236, 414, 28, 27), TG('T9', 1, 316, 414, 30, 29),
        TG('T10', 1, 396, 414, 32, 31), part('E1', 1, [252, 502], EN(34, 33, 35), knob(236, 500, 17, { l: 34, p: 33, r: 35 }), { short: 'E1' }),
        part('E2', 1, [332, 502], EN(37, 36, 38), knob(316, 500, 17, { l: 37, p: 36, r: 38 }), { short: 'E2' }),
        part('E3', 1, [412, 502], EN(40, 39, 41), knob(396, 500, 17, { l: 40, p: 39, r: 41 }), { short: 'E3' })]
    }
    // ---- Control Panel #2
    ns('p2')
    const gear = (x, y) => ({
      art: drop(x + 6, y + 12, 66, 130, .7) + vol(box(x - 50, y - 108, 100, 216, 14), { base: 'url(#gPod)', lw: 16, hw: 6 }) + screw(x - 38, y - 96, 4)
        + screw(x + 38, y - 96, 4) + screw(x - 38, y + 96, 4) + screw(x + 38, y + 96, 4) + P(box(x - 9, y - 78, 18, 156, 9), '#050606', 'url(#gRim)', 2)
        + T(x + 32, y - 62, 'UP') + T(x + 32, y + 5, 'OFF') + T(x + 32, y + 72, 'DN') + cast(box(x - 8, y - 40, 16, 46, 6), { x: 6, y: 9 })
        + line(`M${x} ${y + 4}V${y - 30}`, '#0A0B0C', 13) + line(`M${x} ${y + 4}V${y - 30}`, '#7C8088', 9)
        + vol(box(x - 17, y - 58, 34, 34, 12), { base: 'url(#gMetal)', hi: .5, lo: .4, hw: 5, lw: 8, dx: 3, dy: 4 }),
      lit: [[41, tri(x - 30, y - 66, 16, 11, -90), 'seg', box(x - 48, y - 104, 96, 66, 8)], [40, circ(x - 30, y, 5.5), 'dot', box(x - 48, y - 36, 96, 72, 8)], [
        42,
        tri(x - 30, y + 66, 16, 11, 90),
        'seg',
        box(x - 48, y + 38, 96, 66, 8)
      ]]
    })
    const two = {
      id: 'p2',
      w: W,
      h: H,
      body: base(stripe(284, 36, 158, 160) + rule('M272 22V538M30 284H272M272 288H444M116 372V528M194 372V528M360 302V536'))
        + [['B1', 174, 32], ['B2', 236, 32], ['B3', 174, 102], ['B4', 236, 102], ['E1', 70, 302], ['E2', 154, 302], ['E3', 236, 302], ['T1', 42, 407], ['T2',
          128, 407], ['T3', 207, 407], ['T4', 42, 493], ['T5', 128, 493], ['T6', 207, 493], ['T7', 318, 30], ['T8', 408, 30], ['T9', 316, 220], ['T10', 404,
          220], ['B5', 318, 366], ['B6', 402, 366], ['B7', 318, 438], ['B8', 402, 438], ['B9', 318, 510], ['B10', 402, 510]].map((t) => T(t[1], t[2], t[0]))
          .join('')
        + line('M140 200C176 200 184 180 204 180S236 200 268 200', '#8A8F96', 2, 'stroke-opacity=".6"')
        + [[160, 232], [204, 232], [248, 232]].map(([x, y]) => `<circle cx="${x}" cy="${y}" r="5" fill="#26282C" stroke="#6A6E75" stroke-width="1"/>`).join('')
        + [[182, 252], [226, 252]].map(([x, y]) => `<circle cx="${x}" cy="${y}" r="5" fill="#26282C" stroke="#6A6E75" stroke-width="1"/>`).join(''),
      parts: [part('Gear lever', 0, [20, 54], [[41, 'u', 'up'], [40, 'p', 'middle'], [42, 'd', 'down']], gear(70, 152)), K(1, 0, 174, 62, 42),
        K(2, 0, 236, 62, 42), K(3, 0, 174, 132, 42), K(4, 0, 236, 132, 42),
        part('E1', 0, [54, 330], EN(32, 31, 33), knob(70, 330, 16, { l: 32, p: 31, r: 33 }), { short: 'E1' }),
        part('E2', 0, [138, 330], EN(35, 34, 36), knob(154, 330, 16, { l: 35, p: 34, r: 36 }), { short: 'E2' }),
        part('E3', 0, [220, 330], EN(38, 37, 39), knob(236, 330, 16, { l: 38, p: 37, r: 39 }), { short: 'E3' }), TG('T1', 0, 70, 402, 11, 12),
        TG('T2', 0, 154, 402, 13, 14), TG('T3', 0, 234, 402, 15, 16), TG('T4', 0, 70, 488, 17, 18), TG('T5', 0, 154, 488, 19, 20),
        TG('T6', 0, 234, 488, 21, 22), part('T7', 1, [338, 117], UD(23, 24), guarded(318, 117, 23, 24, { h: 98 }), { short: 'T7' }),
        part('T8', 1, [428, 117], UD(25, 26), guarded(408, 117, 25, 26, { h: 98 }), { short: 'T8' }),
        part('T9', 1, [342, 246], LR(27, 28), hrock(316, 248, 27, 28), { short: 'T9' }),
        part('T10', 1, [430, 246], LR(29, 30), hrock(404, 248, 29, 30), { short: 'T10' }), K(5, 1, 318, 330, 42), K(6, 1, 402, 330, 42), K(7, 1, 318, 402, 42),
        K(8, 1, 402, 402, 42), K(9, 1, 318, 474, 42), K(10, 1, 402, 474, 42)]
    }
    // ---- Control Panel 3
    ns('p3')
    const lever = (x, n, id, cw, v, side, at, via) => part('Lever ' + id, side, at, [[n, 'x', 'move']], slider(x, 78, 13, 100, n, { cw, ch: 26, v }), { via })
    const three = {
      id: 'p3',
      w: W,
      h: H,
      body:
        base(
          P(box(380, 176, 62, 78, 6), '#101113') + P(box(380, 176, 62, 78, 6), 'url(#pStripe)', '#8A8F96', 1)
            + rule('M24 144H446M156 264H374V160M30 350H150Q164 350 164 364V404H446')
        )
        + [['X', 74, 144 - 128], ['Y', 176, 16], ['RX', 292, 16], ['RY', 394, 16]].map(() => '').join('')
        + [['B1', 58, 162], ['B2', 114, 162], ['B3', 58, 222], ['B4', 114, 222], ['B5', 178, 164], ['B6', 232, 164], ['B7', 286, 164], ['T1', 344, 178], [
          'MASTER',
          411,
          158
        ], ['ARM', 411, 171], ['T2', 50, 288], ['T3', 106, 288], ['T4', 160, 288], ['B8', 226, 282], ['B9', 286, 282], ['B10', 344, 282], ['B11', 402, 282], [
          'E1',
          226,
          397
        ], ['B12', 286, 397], ['B13', 344, 397], ['E2', 402, 397], ['MODE', 104, 506], ['T5', 210, 500], ['T6', 266, 500], ['T7', 350, 500], ['T8', 408, 500], [
          'TH',
          232,
          257
        ]].map((t) => T(t[1], t[2], t[0])).join(''),
      parts: [lever(74, 'X', 1, 50, -.35, 0, [48, 70]), lever(176, 'Y', 2, 30, .1, 0, [170, 24], [130, 15]),
        lever(292, 'RX', 3, 40, -.1, 1, [298, 24], [338, 15]), lever(394, 'RY', 4, 40, .5, 1, [418, 88]), K(1, 0, 58, 188, 34), K(2, 0, 114, 188, 34),
        K(3, 0, 58, 248, 34), K(4, 0, 114, 248, 34), part('B5', 0, [164, 188], [[5, 'p', '']], btn(178, 188, 11, 5), { short: 'B5' }),
        part('B6', 1, [246, 188], [[6, 'p', '']], btn(232, 188, 11, 6, { red: 1 }), { short: 'B6' }),
        part('B7', 1, [300, 188], [[7, 'p', '']], btn(286, 188, 11, 7), { short: 'B7' }),
        part('TH', 1, [262, 231], [[31, 'l', 'left'], [32, 'p', 'middle'], [33, 'r', 'right']], toggle(232, 231, { u: 31, m: 32, d: 33 }, { hor: 1, h: 24 }), {
          short: 'TH'
        }), part('T1', 1, [362, 214], [[14, 'u', 'up'], [15, 'p', 'middle'], [16, 'd', 'down']], toggle(344, 214, { u: 14, m: 15, d: 16 }), { short: 'T1' }),
        part('Master arm', 1, [430, 214], [[34, 'u', 'up'], [35, 'p', 'middle'], [36, 'd', 'down']], toggle(411, 214, { u: 34, m: 35, d: 36 }, { red: 1 }), {
          short: 'ARM'
        }), TG('T2', 0, 50, 318, 17, 18, 1), TG('T3', 0, 106, 318, 19, 20, 1), TG('T4', 0, 160, 318, 21, 22, 1), K(8, 1, 226, 308, 36), K(9, 1, 286, 308, 36),
        K(10, 1, 344, 308, 36), K(11, 1, 402, 308, 36), part('E1', 1, [240, 360], EN(38, 37, 39), knob(226, 362, 13, { l: 38, p: 37, r: 39 }), { short: 'E1' }),
        K(12, 1, 286, 362, 34), K(13, 1, 344, 362, 34), part('E2', 1, [418, 360], EN(41, 40, 42), knob(402, 362, 13, { l: 41, p: 40, r: 42 }), { short: 'E2' }),
        part('Mode dial', 0, [44, 446], [43, 44, 45, 46, 47].map((n, i) => [n, 'p', 'position ' + (i + 1)]),
          mode(104, 448, 32, [43, 44, 45, 46, 47], 238, 122, { at: 2 })), TG('T5', 1, 210, 452, 23, 24, 1.15), TG('T6', 1, 266, 452, 25, 26, 1.15),
        TG('T7', 1, 350, 452, 27, 28, 1.15), TG('T8', 1, 408, 452, 29, 30, 1.15)]
    }

    return { one, two, three }
  })()

  // ---- Virpil throttles
  const { mongoos, vmax } = (() => {
    const T = (x, y, s, o) => text(x, y, s, { z: 13, ...o }), rule = (d) => line(d, '#9BA0A7', 1.6, 'stroke-opacity=".55"')
    const stripe = (x, y, w, h) => P(box(x, y, w, h, 8), '#101113') + P(box(x, y, w, h, 8), 'url(#pStripe)', '#8A8F96', 1)
    const UD = (a, b) => [[a, 'u', 'up'], [b, 'd', 'down']], EN = (l, p, r) => [[l, 'l', 'turn left'], [p, 'p', 'press'], [r, 'r', 'turn right']]
    const TG = (id, side, x, y, a, b, o = {}) =>
      part(id, side, [x + (side ? 18 : -18), y], b == null ? [[a, 'u', '']] : UD(a, b), toggle(x, y, { u: a, d: b }, { s: 1.15, h: 26, ...o }), { short: id })
    const K = (n, id, side, x, y, w = 42) => part(id, side, [x + (side ? 1 : -1) * (w / 2 + 5), y], [[n, 'p', '']], key(x, y, w, n), { short: id })
    // two arms in their arc, each its own axis
    const arms = (x0, x1, y, h, nl, nr) => {
      const w = x1 - x0, m = (x0 + x1) / 2,
        one = (x, n) => ({
          art: P(box(x - 26, y - h / 2, 52, h, 12), 'url(#gWell)', 'url(#gRim)', 2)
            + vol(box(x - 20, y - h / 2 + 5, 40, h - 10, 9), { base: 'url(#gWheel)', hi: .1, lo: .5, ew: .8 })
            + cast(box(x - 11, y - 20, 22, 34, 4), { x: 3, y: 7 })
            + vol(box(x - 11, y - 20, 22, 34, 4), { base: 'url(#gMetal)', hi: .3, lo: .5, hw: 4, lw: 7 }),
          lit: [[n, tri(x, y - h / 2 + 15, 15, 10, -90) + tri(x, y + h / 2 - 15, 15, 10, 90), 'axis', box(x - 30, y - h / 2 - 4, 60, h + 8, 10)]]
        })
      const a = one(m - w * .25, nl), b = one(m + w * .25, nr)
      return {
        art: drop(m + 5, y + 10, w * .6, h * .66, .7) + vol(box(x0, y - h / 2 - 12, w, h + 24, 12), { base: 'url(#gPod)', lw: 14, hw: 6 }) + a.art + b.art,
        lit: [...a.lit, ...b.lit]
      }
    }
    // a hat that sits on a wheel: the hat inside, two arrows around it for the wheel
    const hatdial = (x, y, r, k, n1, n2) => {
      const h = hat(x, y, r, k), R1 = r + 9, R2 = r + 14
      const turn = (n, a0, a1, cw) => {
        const tip = cw ? a1 : a0, e = pt(x, y, (R1 + R2) / 2, tip + (cw ? 9 : -9))
        return [n, arc(x, y, R1, R2, a0, a1) + tri(e[0], e[1], 15, 12, tip + (cw ? 95 : -95)), 'seg', arc(x, y, r + 5, R2 + 6, a0 - 14, a1 + 14)]
      }
      return {
        art: drop(x + 4, y + 6, r + 16, r + 16, .8) + `<circle cx="${x}" cy="${y}" r="${r + 7}" fill="url(#gCap)" stroke="url(#gEdge)" stroke-width="1"/>`
          + knurl(x, y, r + 3, r + 7, 40) + h.art,
        lit: [...h.lit, turn(n1, -128, -70, true), turn(n2, 60, 118, true)]
      }
    }
    const foot = (w, y0, y1) =>
      cast(box(4, y0, w - 8, y1 - y0, 30), { x: 5, y: 8 }) + vol(box(4, y0, w - 8, y1 - y0, 30), { base: 'url(#gPanel)', lw: 16, hw: 7, hi: .3, lo: .6 })
      + [[20, y0 + 16], [w - 20, y0 + 16], [20, y1 - 16], [w - 20, y1 - 16]].map(([x, y]) => screw(x, y, 5)).join('')
    const FWD = [['p', 'p', 'press'], ['u', 'u', 'up'], ['r', 'r', 'forward'], ['d', 'd', 'down'], ['l', 'l', 'back']]
    const rows = (k, w) => w.filter((z) => k[z[0]] != null).map((z) => [k[z[0]], z[1], z[2]])
    // ---- MongoosT-50CM3: fingers see-through from the seat, thumb from the right, foot from above
    ns('mt')
    const gl = smooth([[30, 62], [58, 44], [100, 42], [114, 50], [114, 156], [96, 166], [58, 164], [32, 150], [26, 106]], true, .4),
      gr = smooth([[120, 50], [140, 40], [196, 34], [238, 42], [262, 66], [266, 106], [256, 142], [224, 162], [160, 168], [124, 160]], true, .4)
    const fl = smooth([[42, 88], [70, 74], [102, 76], [106, 140], [84, 152], [50, 146], [40, 118]], true, .4),
      fr = smooth([[128, 78], [170, 64], [226, 64], [250, 88], [252, 120], [232, 144], [168, 152], [130, 144]], true, .4)
    const th = smooth([[298, 72], [330, 38], [388, 28], [440, 44], [464, 88], [460, 142], [430, 184], [372, 198], [316, 180], [292, 128]], true, .5),
      thf = smooth([[308, 80], [336, 50], [388, 40], [432, 54], [452, 92], [448, 138], [422, 172], [372, 184], [324, 168], [304, 126]], true, .5)
    const k3 = { p: 22, u: 25, r: 26, d: 23, l: 24 }, k4 = { p: 27, u: 30, r: 31, d: 28, l: 29 }, k2 = { p: 16, u: 20, r: 17, d: 18, l: 19 }
    const mongoos = {
      id: 'mt',
      w: 470,
      h: 640,
      modes: { K: [38, 56, 62, 68, 74], n: 6, prefix: 'K' },
      body: T(4, 14, 'GRIPS, FINGER SIDE', { at: 'start', z: 11 }) + T(292, 14, 'RIGHT GRIP, THUMB SIDE', { at: 'start', z: 11 })
        + T(4, 230, 'BASE', { at: 'start', z: 11 })
        + vol(box(60, 150, 30, 58, 5), { base: 'url(#gCollar)', ew: 1 }) + vol(box(156, 150, 40, 58, 5), { base: 'url(#gCollar)', ew: 1 })
        + vol(box(352, 184, 44, 28, 5), { base: 'url(#gCollar)', ew: 1 })
        + cast(gl) + vol(gl, { base: 'url(#gHead)', lw: 20, hw: 9 }) + cast(gr) + vol(gr, { base: 'url(#gHead)', lw: 20, hw: 9 })
        + P(fl, 'url(#gFace)', '#0A0B0C', 1.3) + P(fr, 'url(#gFace)', '#0A0B0C', 1.3)
        + cast(th) + vol(th, { base: 'url(#gHead)', lw: 22, hw: 9 }) + P(thf, 'url(#gFace)', '#0A0B0C', 1.4) + screw(318, 150, 3) + screw(338, 60, 3)
        + foot(470, 238, 634) + stripe(20, 430, 56, 124) + stripe(276, 262, 56, 152) + rule('M22 566H282M282 430V616')
        + vol(box(364, 256, 76, 162, 12), { base: 'url(#gPod)', lw: 14, hw: 6 })
        + [['T3', 90, 466], ['T4', 90, 528], ['T1', 347, 306], ['T2', 347, 378], ['B1', 130, 436], ['B2', 192, 436], ['B3', 254, 436], ['B4', 130, 501], ['B5',
          192, 501], ['B6', 254, 501], ['MODE', 374, 546], ['T5', 32, 600], ['T6', 106, 600], ['T7', 180, 600], ['E1', 318, 625], ['E2', 418, 625], ['FLAPS',
          402, 276]].map((t) => T(t[1], t[2], t[0])).join(''),
      parts: [part('Left dial', 0, [2, 106], [[3, 'u', 'forward'], [6, 'p', 'press'], [2, 'd', 'back']], thumbwheel(18, 106, 24, 52, { u: 3, d: 2, p: 6 })),
        part('Left button', 0, [52, 126], [[1, 'p', '']], btn(58, 112, 10, 1), { via: [34, 158] }),
        part('Left switch', 0, [82, 82], [[7, 'u', 'forward'], [4, 'p', 'press'], [5, 'd', 'back']], slot(88, 112, 20, 52, { u: 7, p: 4, d: 5 }), {
          via: [46, 40]
        }),
        part('Finger hat', 0, [146, 133], [[8, 'p', 'press'], [9, 'u', 'forward'], [10, 'r', 'right'], [11, 'd', 'back'], [12, 'l', 'left']],
          hat(160, 108, 24, { u: 9, r: 10, d: 11, l: 12, p: 8 }, { cap: 'rib' }), { via: [116, 180] }),
        part('Mini stick', 0, [208, 132], [[13, 'p', 'press'], ['X', 'x', 'left / right'], ['Y', 'y', 'up / down']],
          mini(220, 104, 26, 13, { ax: [['X', -40, 40], ['X', 140, 220], ['Y', 230, 310], ['Y', 50, 130]] }), { via: [150, 214] }),
        part('Thumb hat 1', 1, [386, 58], rows(k3, FWD), hat(368, 80, 24, k3, { cap: 'rib' }), { via: [420, 36] }),
        part('Dial hat', 1, [456, 90], [...rows(k2, FWD), [14, 'r', 'dial forward'], [15, 'l', 'dial back']], hatdial(424, 94, 19, k2, 14, 15)),
        part('Thumb hat 2', 1, [378, 170], rows(k4, FWD), hat(362, 146, 23, k4, { cap: 'sq' }), { via: [410, 188] }),
        part('Thumb button 1', 1, [434, 156], [[21, 'p', '']], btn(420, 152, 10, 21)),
        part('Thumb button 2', 1, [328, 98], [[32, 'p', '']], btn(322, 112, 10, 32), { via: [336, 26] }),
        part('Lower paddle', 1, [396, 206], [[33, 'p', '']], cap(rpoly([[338, 196, 5], [400, 200, 5], [396, 216, 6], [344, 214, 6]]), 33)),
        part('Throttles', 0, [56, 330], [['RX', 'x', 'left'], ['RY', 'x', 'right']], arms(56, 256, 338, 112, 'RX', 'RY')),
        TG('T1', 1, 304, 306, 34, null, { red: 1 }), TG('T2', 1, 304, 378, 35, null, { red: 1 }), TG('T3', 0, 48, 462, 36, 81, { red: 1, h: 22, s: 1 }),
        TG('T4', 0, 48, 524, 37, 80, { red: 1, h: 22, s: 1 }),
        part('Flaps lever', 1, [430, 348], [['RZ', 'x', 'move']], slider(402, 348, 15, 112, 'RZ', { cw: 40, ch: 26, v: -.3 })), K('K1', 'B1', 0, 130, 463, 40),
        K('K2', 'B2', 0, 192, 463, 40), K('K3', 'B3', 0, 254, 463, 40), K('K4', 'B4', 0, 130, 528, 40), K('K5', 'B5', 0, 192, 528, 40),
        K('K6', 'B6', 0, 254, 528, 40),
        part('Mode dial', 1, [410, 500], [], mode(374, 496, 28, ['M1', 'M2', 'M3', 'M4', 'M5'], -160, -20, { at: 4, names: ['1', '2', '3', '4', '5'] }), {
          mode: 1
        }), TG('T5', 0, 58, 596, 44, 45, { s: 1, h: 20 }), TG('T6', 0, 132, 596, 46, 47, { s: 1, h: 20 }), TG('T7', 0, 206, 596, 48, 49, { s: 1, h: 20 }),
        part('E1', 1, [340, 588], EN(51, 50, 52), knob(318, 588, 16, { l: 51, p: 50, r: 52 }), { short: 'E1' }),
        part('E2', 1, [440, 588], EN(54, 53, 55), knob(418, 588, 16, { l: 54, p: 53, r: 55 }), { short: 'E2' })]
    }
    // ---- VMAX Prime
    ns('vm')
    const vl = smooth([[34, 70], [60, 50], [100, 52], [116, 62], [116, 150], [96, 162], [58, 160], [32, 142], [28, 104]], true, .4),
      vr = smooth([[122, 62], [150, 44], [204, 28], [246, 36], [268, 66], [262, 112], [236, 146], [176, 164], [126, 154]], true, .4)
    const vth = smooth([[298, 96], [322, 54], [372, 30], [432, 34], [464, 72], [462, 126], [428, 176], [372, 192], [318, 176], [292, 138]], true, .5),
      vf = smooth([[322, 90], [344, 60], [382, 42], [426, 46], [452, 76], [450, 122], [420, 164], [374, 180], [334, 164], [316, 130]], true, .5)
    const t18 = { p: 18, u: 19, r: 20, d: 21, l: 22 }, t4 = { p: 4, u: 5, r: 6, d: 7, l: 8 }
    const vmax = {
      id: 'vm',
      w: 470,
      h: 640,
      body: T(4, 14, 'GRIPS, FINGER SIDE', { at: 'start', z: 11 }) + T(316, 14, 'RIGHT GRIP, THUMB SIDE', { at: 'start', z: 11 })
        + T(4, 230, 'BASE', { at: 'start', z: 11 })
        + vol(box(62, 146, 30, 62, 5), { base: 'url(#gCollar)', ew: 1 }) + vol(box(156, 146, 40, 62, 5), { base: 'url(#gCollar)', ew: 1 })
        + vol(box(352, 180, 44, 30, 5), { base: 'url(#gCollar)', ew: 1 })
        + cast(vl) + vol(vl, { base: 'url(#gHead)', lw: 20, hw: 9 }) + cast(vr) + vol(vr, { base: 'url(#gHead)', lw: 20, hw: 9 })
        + seam('M48 128L70 118H104M134 82L156 72H190') + cast(vth) + vol(vth, { base: 'url(#gHead)', lw: 22, hw: 9 }) + P(vf, 'url(#gFace)', '#0A0B0C', 1.4)
        + foot(470, 238, 634) + stripe(238, 422, 72, 60) + rule('M22 398H448M228 398V552M22 552H448M92 552V622M250 552V622')
        + vol(box(372, 256, 76, 134, 12), { base: 'url(#gPod)', lw: 14, hw: 6 })
        + [['B1', 56, 416], ['B2', 122, 416], ['B3', 188, 416], ['B4', 56, 500], ['B5', 122, 500], ['B6', 188, 500], ['B7', 274, 415], ['T1', 332, 456], ['T2',
          396, 456], ['E1', 332, 524], ['E2', 432, 524], ['APU', 56, 570], ['MODE', 120, 572], ['T3', 268, 594], ['T4', 336, 594], ['T5', 402, 594]].map((t) =>
            T(t[1], t[2], t[0])
          ).join(''),
      parts: [part('Left dial', 0, [2, 108], [['S1', 'x', 'turn'], [2, 'p', 'press']], thumbwheel(18, 108, 24, 52, { x: 'S1', p: 2 })),
        part('Little finger button', 0, [51, 78], [[1, 'p', '']], btn(66, 80, 10, 1), { via: [34, 72] }),
        part('Middle finger button', 0, [142, 136], [[3, 'p', '']], btn(152, 122, 11, 3), { via: [114, 182] }),
        part('Index hat', 0, [188, 70], [[4, 'p', 'press'], [5, 'u', 'up'], [6, 'r', 'right'], [7, 'd', 'down'], [8, 'l', 'left']],
          hat(210, 88, 24, t4, { cap: 'rib' }), { via: [128, 50] }),
        part('Top dial', 0, [240, 32], [['S2', 'x', 'turn'], [9, 'p', 'press']],
          merge(dial(256, 38, 15, 'S2', { v: -90, ticks: false }), { art: '', lit: [[9, circ(256, 38, 4.5), 'dot', circ(256, 38, 9)]] }), { via: [130, 24] }),
        part('Thumb switch', 1, [370, 50], [[11, 'u', 'up'], [10, 'p', 'press'], [13, 'd', 'down']], slot(366, 82, 20, 52, { u: 11, p: 10, d: 13 }), {
          via: [410, 26]
        }),
        part('Mini stick', 1, [446, 92], [[15, 'p', 'press'], ['X', 'x', 'left / right'], ['Y', 'y', 'up / down']],
          mini(418, 90, 26, 15, { ax: [['X', -40, 40], ['X', 140, 220], ['Y', 230, 310], ['Y', 50, 130]] })),
        part('Thumb hat', 1, [404, 164], rows(t18, [['p', 'p', 'press'], ['u', 'u', 'up'], ['r', 'r', 'right'], ['d', 'd', 'down'], ['l', 'l', 'left']]),
          hat(386, 146, 22, t18)), part('Round button', 1, [350, 142], [[16, 'p', '']], btn(340, 130, 10, 16), { via: [356, 188] }),
        part('Grey button', 1, [314, 157], [[17, 'p', '']], btn(310, 142, 9, 17), { via: [340, 214] }),
        part('Throttles', 0, [30, 322], [['RX', 'x', 'left'], ['RY', 'x', 'right']], arms(30, 262, 322, 104, 'RX', 'RY')),
        part('Side lever', 1, [434, 322], [['RZ', 'x', 'move']], slider(410, 322, 15, 100, 'RZ', { cw: 44, ch: 24, v: .1 })), K(23, 'B1', 0, 56, 444, 40),
        K(24, 'B2', 0, 122, 444, 40), K(25, 'B3', 0, 188, 444, 40), K(26, 'B4', 0, 56, 526, 40), K(27, 'B5', 0, 122, 526, 40), K(28, 'B6', 0, 188, 526, 40),
        part('B7', 1, [296, 452], [[29, 'p', '']], btn(274, 452, 14, 29, { red: 1 }), { short: 'B7' }), TG('T1', 1, 360, 452, 30, 31, { s: 1.1, h: 23 }),
        TG('T2', 1, 424, 452, 32, 33, { s: 1.1, h: 23 }),
        part('E1', 1, [302, 519], EN(42, 41, 43), knob(282, 519, 14, { l: 42, p: 41, r: 43 }), { short: 'E1' }),
        part('E2', 1, [402, 519], EN(45, 44, 46), knob(382, 519, 14, { l: 45, p: 44, r: 46 }), { short: 'E2' }),
        part('APU', 0, [42, 584], [[40, 'p', '']], btn(56, 596, 11, 40), { short: 'APU' }),
        part('Mode dial', 0, [148, 604], [47, 48, 49, 50, 51].map((n, i) => [n, 'p', 'position ' + (i + 1)]),
          mode(164, 589, 20, [47, 48, 49, 50, 51], 54, -54, { at: 3 }), { via: [106, 627] }), TG('T3', 1, 292, 589, 34, 35, { s: 1, h: 20 }),
        TG('T4', 1, 360, 589, 36, 37, { s: 1, h: 20 }), TG('T5', 1, 426, 589, 38, 39, { s: 1, h: 20 })]
    }

    return { mongoos, vmax }
  })()

  // ---- Rudder pedals
  const { pedals } = (() => {
    ns('pd')
    const plate = (x, sg, n) => {
      const p = rpoly([[x - 52, 40, 14], [x + 52, 40, 14], [x + 46, 232, 12], [x - 46, 232, 12]]),
        top = rpoly([[x - 46, 48, 10], [x + 46, 48, 10], [x + 43.5, 112, 5], [x - 43.5, 112, 5]])
      const ribs = line([0, 1, 2, 3, 4, 5].map((i) => `M${x - 34} ${134 + i * 15}H${x + 34}`).join(''), '#0A0B0C', 4)
        + line([0, 1, 2, 3, 4, 5].map((i) => `M${x - 34} ${136.5 + i * 15}H${x + 34}`).join(''), '#FFF', 1, 'stroke-opacity=".13"')
      return {
        art: vol(box(x - 12, 226, 24, 52, 5), { base: 'url(#gCollar)', ew: 1 }) + cast(p, { x: 5, y: 12 }) + vol(p, { base: 'url(#gHead)', lw: 20, hw: 9 })
          + ribs + vol(top, { base: 'url(#gKey)', lw: 10, hw: 5, ew: 1 }),
        lit: [[n, tri(x, 80, 34, 24, -90), 'axis', top]]
      }
    }
    const pedals = {
      id: 'pd',
      w: 470,
      h: 330,
      body: cast(box(20, 262, 430, 54, 12), { x: 4, y: 8 }) + vol(box(20, 262, 430, 54, 12), { base: 'url(#gBase)', lw: 14 })
        + P(box(46, 282, 378, 14, 7), '#070809', 'url(#gRim)', 1.6)
        + vol(rpoly([[206, 226, 10], [264, 226, 10], [276, 268, 8], [194, 268, 8]]), { base: 'url(#gPod)', lw: 12 }) + screw(34, 276, 4) + screw(436, 276, 4)
        + screw(34, 302, 4) + screw(436, 302, 4),
      parts: [part('Left toe brake', 0, [74, 80], [['S2', 'u', 'press']], plate(126, -1, 'S2')),
        part('Right toe brake', 1, [396, 80], [['S1', 'u', 'press']], plate(344, 1, 'S1')),
        part('Rudder', 0, [48, 289], [['Z', 'x', 'left or right']], {
          art: '',
          lit: [['Z', tri(70, 289, 16, 20, 180) + box(82, 286.5, 306, 5, 2.5) + tri(400, 289, 16, 20, 0), 'axis', box(42, 274, 386, 30, 10)]]
        })]
    }

    return { pedals }
  })()

  // ---- all of them, by name. An L at the end is the left hand
  const DEV = {
    alpha,
    alphaL: mirror(alpha, true),
    prime,
    primeL: mirror(prime, false),
    t16000,
    twcs,
    nxt,
    nxtL: mirror(nxtForLeft, true),
    gunf,
    gunfL: mirror(gunfForLeft, true),
    solr,
    solrL: solrForLeft,
    one,
    two,
    three,
    mongoos,
    vmax,
    pedals
  }
  const base = (key) => key.replace(/L$/, '')
  const NAMES = {
    alpha: 'Virpil Constellation ALPHA',
    prime: 'Virpil Constellation ALPHA Prime',
    t16000: 'Thrustmaster T.16000M',
    twcs: 'Thrustmaster TWCS throttle',
    nxt: 'VKB Gladiator NXT EVO',
    gunf: 'VKB Gunfighter, Space Combat Grip',
    solr: 'Thrustmaster SOL-R',
    one: 'Virpil Control Panel #1',
    two: 'Virpil Control Panel #2',
    three: 'Virpil Control Panel 3',
    mongoos: 'Virpil MongoosT-50CM3 throttle',
    vmax: 'Virpil VMAX Prime throttle',
    pedals: 'Rudder pedals'
  }
  const HANDED = ['alpha', 'prime', 'nxt', 'gunf', 'solr']
  // What moves as a whole and so has no place on the drawing: [words, axis]
  const stick = (twist) => [['Left / right', 'X'], ['Forward / back', 'Y'], ['Twist', twist]]
  const WHOLE = { alpha: stick('Z'), prime: stick('Z'), t16000: stick('RZ'), nxt: stick('RZ'), gunf: stick('RZ'), solr: stick('RZ'), twcs: [['Throttle', 'Z']] }

  // USB vendor:product -> drawing. 43E8 and 83E8 have been seen on more than one Virpil grip: there the number of buttons tells
  // (31 on an ALPHA, 32 on an ALPHA Prime), and without it Prime is taken, the one these ids are known from.
  const USB = {
    '3344:40CC': 'alpha',
    '3344:0388': 'alpha',
    '3344:80CC': 'alphaL',
    '3344:00CC': 'alphaL',
    '3344:40D4': 'prime',
    '3344:C0D4': 'prime',
    '3344:00D4': 'prime',
    '3344:43F5': 'prime',
    '3344:00D3': 'primeL',
    '3344:83F4': 'primeL',
    '3344:43E8': 'prime',
    '3344:83E8': 'primeL',
    '3344:0194': 'mongoos',
    '3344:0198': 'mongoos',
    '3344:0196': 'vmax',
    '3344:8196': 'vmax',
    '3344:0259': 'one',
    '3344:025A': 'two',
    '3344:025C': 'three',
    '3344:425C': 'three',
    '3344:01F8': 'pedals',
    '044F:B10A': 't16000',
    '044F:B687': 'twcs',
    '044F:0422': 'solr',
    '044F:042A': 'solrL',
    '044F:B678': 'pedals',
    '231D:0200': 'nxt',
    '231D:3200': 'nxt',
    '231D:0201': 'nxtL',
    '231D:3201': 'nxtL',
    '231D:0126': 'gunf',
    '231D:0127': 'gunfL',
    '231D:011F': 'pedals',
    '4098:BEF0': 'pedals'
  }
  const BY_BUTTONS = { '3344:43E8': 'alpha', '3344:83E8': 'alphaL' }
  // Pedals Link has no axis list for: the picture is shown, and what is bound stands under it by the axis' own name.
  const LOOSE = ['044F:B678', '231D:011F', '4098:BEF0']

  // Virpil's newer numbering: old number -> new number, the same for both hands; null: not known. Some are what was left over when
  // the known ones had their place: ALPHA 12, the toggles T3 and T4 on the MongoosT (80, 81), the gear lever on Panel #2 (40-42) and the
  // mode dial on the VMAX (47-51).
  const run = (a, b, by) => Object.fromEntries(Array.from({ length: b - a + 1 }, (_, i) => [a + i, a + i + by]))
  const pairs = (s) => Object.fromEntries(s.split(' ').map((z) => z.split(':').map(Number)))
  const NEWER = {
    alpha: { n: { ...pairs('6:17 7:12 8:13 9:14 10:15 11:16 12:6 13:7 14:8 15:9 16:10 17:11 18:22 19:23 20:24 21:18 22:19 23:20 24:21') }, ax: { Z: 'RZ' } },
    prime: { n: { ...pairs('10:12 12:10 13:18 14:13 15:14 16:17 17:16 18:15 21:22 22:21 23:26 24:27 25:30 26:29 27:28 28:23 29:24 30:25') }, ax: { Z: 'RZ' } },
    one: {
      n: { ...run(1, 12, 8), ...pairs('13:2 14:1 15:4 16:3 17:5 18:6 19:7 20:8 21:22 22:21 23:24 24:23 25:26 26:25 27:28 28:27 29:30 30:29 31:32 32:31') },
      ax: {}
    },
    two: {
      n: {
        ...run(1, 4, 3),
        ...run(5, 10, 32),
        ...pairs('11:18 12:17 13:20 14:19 15:22 16:21'),
        ...run(17, 22, 6),
        ...pairs('23:30 24:29 25:32 26:31'),
        ...run(27, 30, 6),
        ...pairs('31:8 32:10 33:9 34:11 35:13 36:12 37:14 38:16 39:15 40:2 41:1 42:3')
      },
      ax: {}
    },
    mongoos: {
      n: { ...pairs('14:15 15:14 23:24 24:25 25:26 26:23 28:29 29:30 30:31 31:28 35:36 36:38 37:40'), ...run(38, 79, 4), 80: 41, 81: 39 },
      ax: { RZ: 'Z', RY: 'Y', RX: 'X', X: 'RX', Y: 'RY', Z: 'RZ' }
    },
    vmax: {
      n: {
        10: null,
        11: null,
        13: null,
        ...pairs('1:2 2:1 5:7 6:8 7:5 8:6 14:11 15:13 16:14 17:15 18:16 19:18 20:19 21:20 22:17'),
        ...run(23, 33, -2),
        ...run(34, 39, 10),
        ...pairs('40:38 41:32 42:34 43:33 44:35 45:37 46:36'),
        ...run(47, 51, -8)
      },
      ax: { Y: 'RY', X: 'RX', RX: 'X', RY: 'Y', RZ: 'Z' }
    },
    // Not newer but a setting: Thrustmaster's control panel can turn the PoV hat off, and then its four ways are buttons.
    solr: { n: { PU: 42, PR: 43, PD: 44, PL: 41 }, ax: {}, hat: 1 },
    solrL: { n: { PU: 32, PR: 33, PD: 34, PL: 31 }, ax: {}, hat: 1 }
  }

  // Where a left hand is not the right one mirrored: place -> the number it sends. On an ALPHA the red and the black button have traded
  // numbers (seen on a real one), and so have the two hats on the head and the wheel's two presses. That is how three maps made by
  // owners have it; the one Link went by before had the two buttons wrong as well. Virpil's newer numbering has both hands alike.
  const LEFT = { alphaL: pairs('6:12 12:6 7:13 8:14 9:15 10:16 11:17 13:7 14:8 15:9 16:10 17:11 21:22 22:21') }
  /** The other numbering of a drawing, when there is one. */
  const other = (key) => NEWER[key] || NEWER[base(key)]

  const HAT = { PU: 'hat1_up', PR: 'hat1_right', PD: 'hat1_down', PL: 'hat1_left' }
  const GAME = { X: 'x', Y: 'y', Z: 'z', RX: 'rotx', RY: 'roty', RZ: 'rotz', S1: 'slider1', S2: 'slider2', ...HAT }
  const AXES = ['X', 'Y', 'Z', 'RX', 'RY', 'RZ', 'S1', 'S2']

  /** Which drawing a joystick gets, "" when there is none. { usb: "3344:40CC", buttons: 31 | null } */
  function drawing(s) {
    const key = USB[s.usb] || ''
    return BY_BUTTONS[s.usb] && s.buttons === 31 ? BY_BUTTONS[s.usb] : key
  }
  const lefty = (key) => !!(DEV[key].left || DEV[key].hand)
  const title = (key) => NAMES[base(key)] + (HANDED.includes(base(key)) ? (lefty(key) ? ', left hand' : ', right hand') : '')

  /** One word for it, where there is no room for its name. */
  const word = (key) => (HANDED.includes(base(key)) ? (lefty(key) ? 'Left' : 'Right') : { t16000: 'Stick', twcs: 'Throttle', mongoos: 'Throttle', vmax: 'Throttle', pedals: 'Pedals' }[base(key)] || 'Panel')

  /** The joysticks in the order they are shown, from the order of their numbers. A left hand and a right one that stand the wrong
      way round trade places, and nothing else moves. order: what the member has chosen, by spot; those it does not name stay
      where they are. Every joystick gets its spot here: its key, and "#2" for the second of two that are alike. */
  function arrange(sticks, order) {
    const seen = {}
    sticks.forEach((s) => { const n = seen[s.key] = (seen[s.key] || 0) + 1; s.spot = s.key + (n > 1 ? '#' + n : '') })
    const side = (s) => { const k = drawing(s); return k && HANDED.includes(base(k)) ? (lefty(k) ? 1 : 2) : 0 }
    const among = (list, rank) => {
      const some = list.filter(rank).sort((a, b) => rank(a) - rank(b))
      return list.map((s) => (rank(s) ? some.shift() : s))
    }
    const own = among(sticks, side)
    return order && order.length ? among(own, (s) => order.indexOf(s.spot) + 1) : own
  }

  /** Every place on a drawing that sends something: [place, mode]. Keys that count anew in each mode are there once per mode. */
  function places(key) {
    const d = DEV[key], out = []
    d.parts.forEach((p) => p.rows.forEach((r) => {
      if (/^K\d$/.test(r[0])) d.modes.K.forEach((_, i) => out.push([r[0], i + 1]))
      else out.push([String(r[0]), 0])
    }))
    ;(WHOLE[base(key)] || []).forEach((w) => out.push([w[1], 0]))
    return out
  }

  /** The number the maker's default sends from a place: "K3" in mode 4 is "70". */
  const plain = (key, place, mode) => (/^K\d$/.test(place) ? String(DEV[key].modes.K[mode - 1] + Number(place[1]) - 1) : String(place))

  /** Which of the two numberings fits: the one whose axes the joystick has. Seen from the stick when it is plugged in,
      else from the axes that are bound. On a stick the twist moves from Z to RZ. A hat that can be set to send buttons does
      when its buttons are bound and the hat is not. */
  function guess(key, s) {
    const n = other(key)
    const bound = () => Object.entries(s.inputs || {}).filter(([, v]) => v.items.some((x) => x.src !== 'default')).map(([k]) => k)
    if (n && n.hat) {
      const b = bound()
      return Object.values(n.n).some((v) => b.includes('button' + v)) && !Object.values(HAT).some((v) => b.includes(v)) ? 'newer' : 'plain'
    }
    if (!n || !Object.keys(n.ax).length) return 'plain'
    const seen = (s.axes && s.axes.length ? s.axes : bound()).filter((a) => AXES.some((x) => GAME[x] === a))
    if (!seen.length) return 'plain'
    const mine = [...new Set(places(key).map((p) => p[0]).filter((p) => AXES.includes(p)))]
    const miss = (as) => {
      const have = mine.map((a) => GAME[as === 'newer' ? n.ax[a] || a : a])
      return seen.filter((a) => !have.includes(a)).length
    }
    return miss('newer') < miss('plain') ? 'newer' : 'plain'
  }

  /** Between a drawing and the game, for one joystick. of("12") -> "button12", at("button12") -> { place, mode }.
      s.numbers is what the member has shown Link about it: { as, own: { place's own number: the number it sends } }. */
  function wiring(key, s) {
    const kept = s.numbers || null, as = (kept && kept.as) || guess(key, s), own = (kept && kept.own) || {}, n = as === 'newer' ? other(key) : null
    const loose = LOOSE.includes(s.usb), back = new Map()
    const of = (place, mode) => {
      if (loose || /^M\d$/.test(place)) return null
      const p = plain(key, String(place), mode || 1)
      let v = own[p]
      if (v === undefined) v = !n ? (LEFT[key] || {})[p] || p : AXES.includes(p) ? n.ax[p] || p : p in n.n ? n.n[p] : p
      return v === null || v === 'NO' ? null : GAME[v] || 'button' + v
    }
    places(key).forEach(([place, mode]) => {
      const g = of(place, mode)
      if (g && !back.has(g)) back.set(g, { place, mode })
    })
    return { as, own, of, at: (input) => back.get(input) || null }
  }

  /** The member pressed a button and clicked where it sits. If a numbering Link knows puts it there, every button moves with it;
      else the two trade places. -> { how: "same" | "all" | "swap", numbers } */
  function teach(key, s, place, mode, heard) {
    const w = wiring(key, s), now = w.of(place, mode), number = (g) => (g === null ? 'NO' : g.replace('button', ''))
    if (now === heard) return { how: 'same', numbers: s.numbers || null }
    for (const as of ['plain', 'newer']) {
      if (as === 'newer' && !other(key)) continue
      if (wiring(key, { ...s, numbers: { as, own: {} } }).of(place, mode) === heard) return { how: 'all', numbers: { as, own: {} } }
    }
    const own = { ...w.own }, was = w.at(heard)
    if (was) own[plain(key, was.place, was.mode)] = number(now)
    own[plain(key, place, mode)] = number(heard)
    return { how: 'swap', numbers: { as: w.as, own } }
  }

  // ---- to put one on a page: DEFS once, then the three layers with what lights between them
  const arm = (p) =>
    !p.arm ? '' : `<g class="arm" transform="translate(${p.arm.x} ${p.arm.y}) rotate(${p.arm.a0 + (p.arm.at - 1) * p.arm.step})">${p.arm.svg}</g>`
  const hand = (p) => !p.hand ? '' : line(pointer(p.hand, p.hand.at), '#E8E8E8', 2.6)
  /** live: without the pointers of its dials, which the page turns itself. */
  const layers = (key, live) => {
    const d = DEV[key]
    return {
      back: d.parts.filter((p) => p.back).map((p) => p.art).join(''),
      body: d.body,
      front: d.parts.filter((p) => !p.back).map((p) => p.art + (p.mode ? '' : arm(p)) + (live ? '' : hand(p))).join('')
    }
  }
  const turn = (a, mode) => `translate(${a.x} ${a.y}) rotate(${a.a0 + (mode - 1) * a.step})`

  return { DEV, DEFS, USB, NEWER, WHOLE, LOOSE, GAME, AXES, base, other, drawing, title, word, arrange, places, plain, guess, wiring, teach, layers, turn, pointer, sweep }
})()
if (typeof module !== 'undefined') module.exports = JOY
