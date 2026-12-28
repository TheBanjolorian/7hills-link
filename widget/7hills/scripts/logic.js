// What the widget works out itself, with nothing of the page in it (tested in widget/test).
// The way to a waypoint and the timers are the same maths as in the 7Hills Deck plugin
// (src/state/nav.ts and src/timers.ts there), so the two agree.
(function (root) {
  'use strict'
  const RAD = Math.PI / 180
  const norm = d => ((d % 360) + 360) % 360

  function bearing(from, to) {
    const la = from[0] * RAD, lb = to[0] * RAD, dl = (to[1] - from[1]) * RAD
    return norm(Math.atan2(Math.sin(dl) * Math.cos(lb), Math.cos(la) * Math.sin(lb) - Math.sin(la) * Math.cos(lb) * Math.cos(dl)) / RAD)
  }
  function groundKm(from, to, radius) {
    const la = from[0] * RAD, lb = to[0] * RAD
    const c = Math.sin(la) * Math.sin(lb) + Math.cos(la) * Math.cos(lb) * Math.cos((from[1] - to[1]) * RAD)
    return Math.acos(Math.min(1, Math.max(-1, c))) * radius
  }
  function distance(km) {
    if (km < 1) return [String(Math.max(10, Math.round(km * 100) * 10)), 'm']
    if (km >= 1e6) return [(km / 1e6).toFixed(1), 'Gm']
    if (km >= 10000) return [String(Math.round(km / 1000)), 'Mm']
    return [km < 100 ? km.toFixed(1) : String(Math.round(km)), 'km']
  }

  /** How far, and how far to turn, to a waypoint. mode: body, space, elsewhere or nopos. */
  function guide(t, where, shipHeading) {
    const g = { mode: 'nopos', km: null, turn: null }
    if (!where) return g
    const pos = where.pos
    const hdg = Number.isFinite(shipHeading) ? norm(shipHeading) : pos && pos.hdg != null ? norm(pos.hdg) : null
    if (t.space) {
      const s = where.space
      if (!s || s.sys !== t.body) { g.mode = 'elsewhere'; return g }
      g.mode = 'space'
      g.km = Math.hypot(s.x - t.space.x, s.y - t.space.y, s.z - t.space.z)
    } else if (t.body && t.lat != null && t.lon != null) {
      if (!pos || pos.body !== t.body) { g.mode = 'elsewhere'; return g }
      g.mode = 'body'
      g.km = pos.r > 0 ? groundKm([pos.lat, pos.lon], [t.lat, t.lon], pos.r) : null
      if (hdg != null) g.turn = ((bearing([pos.lat, pos.lon], [t.lat, t.lon]) - hdg + 540) % 360) - 180
    } else if (t.place_id) {
      const there = where.place_id && (where.place_id === t.place_id || where.place_id.startsWith(t.place_id + '/'))
      g.mode = there ? 'body' : 'elsewhere'
      if (there) g.km = 0
    }
    return g
  }

  const ORDER = ['operation', 'squad', 'party', 'personal', 'shared', 'bookmark']
  function currentWay(nav, picked) {
    const t = nav.find(n => n.id === picked)
    return t || nav.slice().sort((a, b) => ORDER.indexOf(a.kind) - ORDER.indexOf(b.kind))[0] || null
  }
  function stepWay(nav, picked, by) {
    const cur = currentWay(nav, picked)
    if (!cur) return null
    return nav[(nav.findIndex(n => n.id === cur.id) + by + nav.length) % nav.length].id
  }

  /** Open or closed at `now`, and how long until that changes; null for a timer that is not set. */
  function timerAt(t, now) {
    const ph = t.phases || []
    const cycle = ph.reduce((s, p) => s + p.seconds * 1000, 0) + (Number.isFinite(t.drift_ms) ? Math.trunc(t.drift_ms) : 0)
    const anchor = t.anchor_at ? Date.parse(t.anchor_at) : NaN
    if (Number.isNaN(anchor) || !ph.length || cycle <= 0) return null
    const into = (((now - anchor) % cycle) + cycle) % cycle
    const off = []
    ph.reduce((at, p) => { off.push(at); return at + p.seconds * 1000 }, 0)
    let i = ph.length - 1
    for (let k = 0; k < off.length; k++) if (into < (k + 1 < off.length ? off[k + 1] : cycle)) { i = k; break }
    const open = ph[i].state === 'open'
    for (let k = 1; k <= ph.length; k++) {
      const n = (i + k) % ph.length
      if ((ph[n].state === 'open') !== open) return { open, left: Math.floor((i + k) / ph.length) * cycle + off[n] - into }
    }
    return { open, left: null }
  }
  function countdown(ms) {
    const s = Math.max(0, Math.ceil(ms / 1000)), h = Math.floor(s / 3600), two = n => String(n).padStart(2, '0')
    return (h ? h + ':' : '') + two(Math.floor((s % 3600) / 60)) + ':' + two(s % 60)
  }

  /** Which of iCUE's four sizes this is. */
  function sizeOf(w, h) {
    const r = w / h
    if (r > 3) return 'xl'
    if (r > 1.9 && h >= 0.2 * w && w >= 1200) return 'l'
    return r > 1.9 ? 's' : 'm'
  }

  /** The file Link leaves beside itself, seen from where iCUE keeps this page (…/Users/<name>/AppData/…). */
  function fileUrl(href) {
    const m = /^file:\/\/\/?([A-Za-z]:\/Users\/[^/]+)\//i.exec(decodeURI(href || ''))
    return m ? encodeURI('file:///' + m[1] + '/AppData/Local/7HillsLink/widget.json') : null
  }
  /** The key and the port in that file, or in what was pasted. */
  function readKey(text) {
    const s = String(text || '').trim()
    if (/^[A-Za-z0-9_-]{43}$/.test(s)) return s
    try { const k = JSON.parse(s).key; return /^[A-Za-z0-9_-]{43}$/.test(k) ? k : null } catch (e) { return null }
  }

  root.Logic = { bearing, groundKm, distance, guide, currentWay, stepWay, timerAt, countdown, sizeOf, fileUrl, readKey }
})(typeof globalThis !== 'undefined' ? globalThis : this)
if (typeof module !== 'undefined') module.exports = globalThis.Logic
