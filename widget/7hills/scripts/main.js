// The 7Hills Link widget. It asks 7Hills Link on this PC (src/sevenhills_link/widgetfeed.py in the
// client) four times a second and draws what it gets. It only reads: it presses nothing, and it
// talks to no other address. Names come from other players, so all text goes in as text, never as HTML.
// Everything is inside a function: iCUE puts names of its own on the page.
;(function () {
'use strict'
const L = globalThis.Logic
const PORT = 47862, URL_ = 'http://localhost:' + PORT + '/v1/widget'
const VERSION = '0.1.0'
const EVERY = 250, SLOW = 2000
const TABS = [['flight', 'Flight'], ['way', 'Way'], ['party', 'Party'], ['voice', 'Voice'], ['timers', 'Timers']]
const store = { get(k) { try { return localStorage.getItem('7hills.' + k) } catch (e) { return null } }, set(k, v) { try { localStorage.setItem('7hills.' + k, v) } catch (e) { /* not kept */ } } }

let data = null, state = 'starting', tab = store.get('tab') || 'flight', picked = store.get('way')
const keys = { pasted: null, file: null, kept: store.get('key') }
const tried = []        // what happened, for the small print while nothing works

// ---- the key: from the file Link writes, else pasted in iCUE

function useCode(text) { keys.pasted = L.readKey(text); wake() }
function gotFile(text) {
  const k = L.readKey(text)
  if (!k || k === keys.file) return
  keys.file = k
  store.set('key', k)
  note('file', 'read')
  wake()
}
function followFile() {
  try {
    const p = window.plugins.Filesystemprovider
    p.fileChanged.connect((path, content) => gotFile(content))
    p.watchPath('{Home}/AppData/Local/7HillsLink/widget.json')
    note('file', 'followed')
  } catch (e) { note('file', 'no plugin') }
}
function fetchFile() {
  const url = L.fileUrl(location.href)
  if (!url) return
  fetch(url).then(r => r.text()).then(gotFile).catch(() => note('fetch', 'no'))
}
function note(what, how) {
  const i = tried.findIndex(t => t[0] === what)
  if (i >= 0) tried[i][1] = how; else tried.push([what, how])
}

// ---- asking Link

let timer = null, asking = false, again = false
/** Ask now: there is a new key. In the middle of a question, ask again right after it. */
function wake() { again = asking; if (!asking) { clearTimeout(timer); timer = setTimeout(ask, 0) } }
async function ask() {
  if (asking) return
  asking = true
  let next = SLOW
  const all = [...new Set([keys.pasted, keys.file, keys.kept].filter(Boolean))]
  try {
    let answer = null, reached = false
    for (const key of all.length ? all : ['none']) {
      const stop = new AbortController(), t = setTimeout(() => stop.abort(), 3000)
      try {
        const r = await fetch(URL_, { headers: { Authorization: 'Bearer ' + key }, cache: 'no-store', signal: stop.signal })
        reached = true
        note('Link', String(r.status))
        if (r.ok) { answer = await r.json(); break }
      } finally { clearTimeout(t) }
    }
    if (answer) { data = answer; state = 'on'; next = EVERY } else if (reached) { data = null; state = 'code'; fetchFile() }
  } catch (e) {
    data = null
    state = 'off'
    note('Link', e && e.name === 'AbortError' ? 'no answer' : 'not reached')
    if (!keys.file) fetchFile()
  }
  asking = false
  draw()
  clearTimeout(timer)
  timer = setTimeout(ask, again ? 0 : next)
  again = false
}

// ---- drawing

function el(cls, ...kids) {
  const e = document.createElement('div')
  if (cls) e.className = cls
  for (const k of kids) if (k != null && k !== false) e.append(k)
  return e
}
const n0 = v => Math.round(v).toLocaleString('en-US').replace(/,/g, '\u2009')
const tone = v => v < 25 ? 'crit' : v < 50 ? 'low' : 'ok'
function bar(label, v) {
  const fill = el('fill ' + (v == null ? '' : tone(v)))
  fill.style.width = (v == null ? 0 : v) + '%'
  return el('bar', el('lab', label), el('track', fill), el('val', v == null ? '–' : v + '%'))
}
const head = (a, b) => el('head', el('', a), b ? el('', b) : null)
const card = (cls, ...kids) => el('card ' + cls, ...kids)
const row = (dot, a, b, right) => el('row', dot ? el('dot ' + dot) : null, el('two', el('a', a), b ? el('b', b) : null), right ? el('aside', right) : null)
const empty = (a, b) => el('empty', el('a', a), b ? el('b', b) : null)

function shield(f) {
  const s = el('shield')
  for (const side of ['front', 'back', 'left', 'right']) s.append(el('face ' + side + ' ' + tone(f[side])), el('num ' + side, String(f[side])))
  s.append(el('mid', 'SHLD'))
  return s
}
function speed(ship) { return el('big', n0(ship.speed), el('unit', 'm/s')) }
function flight(d, small) {
  const s = d.ship
  if (!d.game) return card('', head('Flight'), empty('Star Citizen is not running', 'Your ship shows here when you play.'))
  if (!d.telemetry) return card('', head('Flight'), empty('No data from the game', 'Open 7Hills Link and look at Telemetry.'))
  if (!d.seated || !s) return foot(d, small)
  const title = el('title', el('name', s.name || 'Ship'), s.mode ? el('mode', s.mode) : null)
  if (small) return card('', title, speed(s), bar('Shields', s.shield), bar('Hull', s.hull))
  const a = [s.altitude != null ? 'Altitude ' + n0(s.altitude) + ' m' : null, s.g != null ? s.g.toFixed(1) + ' G' : null].filter(Boolean).join('  ·  ')
  const b = [s.landed ? 'Landed' : s.gear ? 'Gear ' + s.gear : null, s.heading != null ? 'Heading ' + Math.round(s.heading) + '°' : null].filter(Boolean).join('  ·  ')
  return card('', head('Flight', d.role), title,
    el('mid-row', el('grow', speed(s), a ? el('sub', a) : null, b ? el('sub', b) : null), s.faces ? shield(s.faces) : null),
    s.faces ? null : bar('Shields', s.shield), bar('Hull', s.hull), bar('Hydrogen', s.hydrogen), bar('Quantum', s.quantum))
}
function foot(d, small) {
  const b = d.body || {}
  if (small) return card('', el('title', el('name', 'On foot')), bar('Health', b.health), bar('Oxygen', b.oxygen), bar('Water', b.water))
  return card('', head('On foot', d.place), bar('Health', b.health), bar('Oxygen', b.oxygen), bar('Food', b.food), bar('Water', b.water))
}
function arrow(turn) {
  const NS = 'http://www.w3.org/2000/svg', svg = document.createElementNS(NS, 'svg')
  svg.setAttribute('viewBox', '0 0 100 100')
  svg.setAttribute('class', 'arrow')
  const c = document.createElementNS(NS, 'circle')
  for (const [k, v] of [['cx', 50], ['cy', 50], ['r', 47]]) c.setAttribute(k, v)
  svg.append(c)
  if (turn != null) {
    const p = document.createElementNS(NS, 'path')
    p.setAttribute('d', 'M50 14 72 72 50 60 28 72Z')
    p.setAttribute('transform', 'rotate(' + turn + ' 50 50)')
    svg.append(p)
  }
  return svg
}
const KIND = { operation: 'Event', squad: 'Squad', party: 'Party', personal: 'Yours', shared: 'Shared', bookmark: 'Bookmark' }
function way(d, small) {
  const t = L.currentWay(d.nav, picked)
  if (!t) return card('', head('Waypoint'), empty('No waypoint', small ? '' : 'Set one on 7Net or in Cockpit.'))
  const g = L.guide(t, d.where, d.seated && d.ship ? d.ship.heading : null)
  const arrived = g.km != null && g.km <= 0.2
  const deg = g.turn == null ? null : Math.round(Math.abs(g.turn))
  const say = arrived ? 'You are there' : g.mode === 'elsewhere' ? 'Jump to ' + (t.qt_name || t.body_name || t.name) : g.mode === 'nopos' ? 'Your position is not known' : deg == null ? '' : deg < 5 ? 'Straight ahead' : 'Turn ' + (g.turn > 0 ? 'right ' : 'left ') + deg + '°'
  const eta = !small && !arrived && g.km != null && d.seated && d.ship && d.ship.speed > 5 ? g.km * 1000 / d.ship.speed : null
  const far = g.km == null ? null : L.distance(g.km)
  const mid = el('mid-row way', arrow(arrived ? null : g.turn), el('grow', far ? el('big dist', far[0], el('unit', far[1])) : null, say ? el('sub gold', say) : null,
    eta != null && eta < 36000 ? el('sub', eta < 90 ? 'About ' + Math.max(1, Math.round(eta)) + ' s' : 'About ' + Math.round(eta / 60) + ' min') : null))
  if (small) return card('', head('Waypoint'), mid, el('foot-name', t.name))
  const btn = (text, by) => { const b = document.createElement('button'); b.type = 'button'; b.textContent = text; b.dataset.way = by; return b }
  return card('', head('Waypoint', KIND[t.kind]), el('name', t.name), mid, d.nav.length > 1 ? el('buttons', btn('‹ Previous', -1), btn('Next ›', 1)) : null)
}
function party(d) {
  if (!d.party) return card('', head('Party'), empty('You are not in a party', 'Start or join one in Cockpit or on 7Net.'))
  const p = d.party.people
  return card('', head('Party', String(p.length)), el('list', ...p.map(m => row('ok', m.name, m.text))))
}
function voice(d) {
  const v = d.voice
  if (!v || !v.on) return card('', head('Voice'), empty('Voice is off', 'Turn it on in 7Hills Link.'))
  return card('', head('Voice', v.muted ? 'Muted' : 'Listening'), el('list', ...v.nets.map(n =>
    row(n.talking.length || n.me ? 'talk' : 'none', n.label, n.me ? 'You are talking' : n.talking.length ? n.talking.join(', ') : 'Quiet'))))
}
function timers(d) {
  const p = d.timers, list = (p && p.timers) || []
  const now = Date.now() + ((p && p.clock_offset_ms) || 0)
  const rows = list.map(t => {
    const s = L.timerAt(t, now)
    return s && s.left != null ? row(null, t.name, (s.open ? 'Open, closes in' : 'Closed, opens in') + (t.status === 'confirmed' ? '' : ' (not confirmed)'), L.countdown(s.left)) : row(null, t.name, 'Not set')
  })
  return card('', head('Timers'), rows.length ? el('list', ...rows) : empty('No timers', ''))
}
const VIEWS = { flight, way, party, voice, timers }

function topBar(d) {
  const who = d && d.voice && d.voice.on && d.voice.talkers[0]
  const pill = (t, on) => el('pill', el('dot ' + (on ? 'ok' : 'none')), t)
  return el('top', el('brand', '7HILLS'), el('grow'), who ? el('pill talk-now', el('dot talk'), el('who', who.name)) : null, pill('Game', d && d.game && d.telemetry), pill('7Net', d && d.net))
}
function message() {
  const small = 'Widget ' + VERSION + ' · ' + tried.map(t => t.join(' ')).join(' · ')
  const [a, b] = state === 'code' ? ['This widget needs a code', 'In 7Hills Link: Settings, Stream Deck, Copy code. Paste it in this widget\'s settings in iCUE.']
    : state === 'off' ? ['7Hills Link is not running', 'Start it on this PC and this widget connects by itself. Is it running already? Allow this widget to reach localhost in iCUE.'] : ['Connecting to 7Hills Link', '']
  return card('center', el('name', a), b ? el('sub', b) : null, el('tiny', small))
}

let last = ''
function draw() {
  const size = sizeNow(), app = document.getElementById('app')
  const next = document.createElement('div')
  next.className = 'w ' + size
  next.append(topBar(data))
  const body = el('body')
  next.append(body)
  if (!data) body.append(message())
  else if (size === 's') body.append(flight(data, true), way(data, true))
  else if (size === 'm') body.append((VIEWS[tab] || flight)(data))
  else {
    body.append(flight(data), way(data), party(data))
    if (size === 'xl') body.append(el('stack', voice(data), timers(data)))
  }
  if (data && size === 'm') {
    next.append(el('tabs', ...TABS.map(([id, label]) => {
      const b = document.createElement('button')
      b.type = 'button'
      b.dataset.tab = id
      b.textContent = id === 'flight' && data.game && data.telemetry && !data.seated ? 'On foot' : label
      if (id === tab) b.className = 'on'
      return b
    })))
  }
  // Only what changed is put on the page, and never under a finger that is down.
  if (next.outerHTML === last || down) return
  last = next.outerHTML
  const lists = [...app.querySelectorAll('.list')].map(l => l.scrollTop)
  app.replaceChildren(next)
  app.querySelectorAll('.list').forEach((l, i) => { l.scrollTop = lists[i] || 0 })
}

let down = false
addEventListener('pointerdown', () => { down = true })
for (const e of ['pointerup', 'pointercancel', 'blur']) addEventListener(e, () => setTimeout(() => { down = false }, 0))
addEventListener('click', e => {
  const b = e.target.closest && e.target.closest('button')
  if (!b) return
  if (b.dataset.tab) { tab = b.dataset.tab; store.set('tab', tab) }
  if (b.dataset.way && data) { picked = L.stepWay(data.nav, picked, Number(b.dataset.way)); store.set('way', picked || '') }
  down = false
  draw()
})
addEventListener('resize', () => { fit(); draw() })
/** The layout is made for iCUE's own sizes; anything else is the nearest one, scaled. */
function fit() {
  const [w, h] = { s: [840, 344], m: [840, 696], l: [1688, 696], xl: [2536, 696] }[sizeNow()]
  document.documentElement.style.fontSize = (10 * Math.min(innerWidth / w, innerHeight / h)) + 'px'
}
function sizeNow() { const k = devicePixelRatio || 1; return L.sizeOf(innerWidth * k, innerHeight * k) }
fit()
draw()
ask()

// What index.html calls when iCUE is ready.
window.useCode = useCode
window.followFile = followFile
})()
