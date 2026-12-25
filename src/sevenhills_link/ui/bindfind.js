/* Finding an action the way a player says it, for the bindings page (0.50.0, bindings.html).

   The game's own names are not always the words people use: "gear" is its Landing System, "flares" are its Decoys.
   A search goes by the beginning of words, so "light" finds the lights and not everything about flight. It also takes
   a key ("n", "left alt + n") or a button ("js2 b17"), and then finds what is on it.

   Nothing in here touches the page, so the tests run it by itself (tests/test_bindings_window.py). */
const FIND = (() => {
  // What people say, and the words the game has for it. More than one: the first is the likelier.
  const SAME = {
    gear: 'landing system', wheels: 'landing system', land: 'autoland, request landing, landing system', landing: 'landing system, request landing, autoland',
    flare: 'decoy', flares: 'decoy', chaff: 'noise', countermeasure: 'decoy, noise', countermeasures: 'decoy, noise', cm: 'decoy, noise',
    qt: 'quantum', jump: 'quantum drive, jump drive, jump', warp: 'quantum drive', nav: 'master mode', scm: 'master mode', afterburner: 'boost',
    brake: 'spacebrake, brake', brakes: 'spacebrake, brake', light: 'headlights, flashlight, lights', lights: 'headlights, flashlight, lights', torch: 'flashlight',
    atc: 'request landing', hangar: 'request landing', pip: 'engines, shields, weapons, reset assignments', pips: 'engines, shields, weapons, reset assignments',
    shoot: 'fire guns, attack', fire: 'fire guns, weapon preset', shield: 'shields', radar: 'activate ping', scan: 'activate scanning, activate ping', coupled: 'decoupled',
    decouple: 'decoupled', esp: 'e.s.p.', gsafe: 'g-force', gforce: 'g-force', ptt: 'push talk', talk: 'push talk, talk', voice: 'push talk', mic: 'push talk',
    ramp: 'doors', door: 'doors, door', heal: 'medical, medpen', medpen: 'medical, medpen', leave: 'exit seat, exit', mobi: 'mobiglas', trackir: 'head tracking',
    missile: 'missiles', rocket: 'missiles', rockets: 'missiles', gun: 'guns', lock: 'lock target, lock', eva: 'e.v.a.', throttle: 'throttle', eject: 'eject'
  }
  const phrases = (w) => (Object.hasOwn(SAME, w) ? SAME[w].split(', ') : []).map((t) => t.split(' '))
  const split = (t) => String(t || '').toLowerCase().split(/[^\p{L}\p{N}.\-+]+/u).map((w) => w.replace(/^[.\-+]+(?=.)|(?<=[^.])[\-+]+$/g, '')).filter((w) => /[\p{L}\p{N}]/u.test(w))

  // ---- keys, in words
  const KEYS = {
    up: '↑', down: '↓', left: '←', right: '→', lalt: 'Left Alt', ralt: 'Right Alt', lshift: 'Left Shift', rshift: 'Right Shift', lctrl: 'Left Ctrl', rctrl: 'Right Ctrl',
    comma: ',', period: '.', space: 'Space', mouse1: 'Left mouse', mouse2: 'Right mouse', mouse3: 'Middle mouse', mouse4: 'Mouse 4', mouse5: 'Mouse 5',
    mouse1_2: 'Both mouse buttons', mwheel_up: 'Wheel up', mwheel_down: 'Wheel down', maxis_x: 'Mouse left / right', maxis_y: 'Mouse up / down', maxis_z: 'Wheel',
    np_add: 'Num +', np_subtract: 'Num -', np_multiply: 'Num *', np_divide: 'Num /', np_period: 'Num .', np_enter: 'Num Enter', lbracket: '[', rbracket: ']',
    pgup: 'Page Up', pgdn: 'Page Down', capslock: 'Caps Lock', numlock: 'Num Lock', escape: 'Esc'
  }
  const MODS = ['lalt', 'ralt', 'lctrl', 'rctrl', 'lshift', 'rshift']
  let SIGN = {}
  /** What is printed on the member's own keyboard, by the game's name for the key (keyboard.js): "lbracket" is Å on a Swedish one. */
  const signs = (s) => { SIGN = s || {} }
  /** "lalt+n" -> "Left Alt + N", with what is held first. */
  function cap(key) {
    const parts = String(key || '').toLowerCase().split('+').filter(Boolean)
    return [...parts.filter((p) => MODS.includes(p)), ...parts.filter((p) => !MODS.includes(p))]
      .map((p) => SIGN[p] || KEYS[p] || (/^np_\d$/.test(p) ? 'Num ' + p.slice(3) : p.length < 4 ? p.toUpperCase() : p[0].toUpperCase() + p.slice(1).replace(/_/g, ' '))).join(' + ')
  }

  // ---- the search
  /** name: what it is called. also: other words for it (the kinds of it, the game's own word for the action, its group).
      keys: the keys it is on, as cap() says them. on: where it sits, "js2 b17". first: how much it is used. */
  const make = (o) => ({
    name: split(o.name), also: split(o.also), group: split(o.group), keys: (o.keys || []).filter(Boolean).map((k) => k.toLowerCase()),
    on: (o.on || []).map((t) => t.toLowerCase()), first: o.first || 0
  })
  /** "left alt + n", or just "alt + n": what is held and then the key, as [what is held.., key]. Anything else is null. */
  function combo(text) {
    const parts = String(text || '').toLowerCase().split('+').map((t) => t.trim()).filter(Boolean)
    return parts.length > 1 && parts.slice(0, -1).every((t) => /^(?:(?:left|right) )?(?:alt|ctrl|shift)$/.test(t)) ? parts : null
  }
  /** How well it fits, 0 when a word is nowhere. Every word has to be there. Keys held together are one thing to find:
      only what is on just those keys fits. */
  function score(x, words, text) {
    const whole = String(text || '').trim().toLowerCase(), held = combo(whole)
    if (held) return x.keys.some((k) => { const p = k.split(' + '); return p.length === held.length && held.every((h, i) => p[i] === h || p[i].endsWith(' ' + h)) }) ? 40 + x.first / 20 : 0
    if (words.length > 1 && x.on.includes(whole)) return 40
    let sum = 0
    for (const w of words) {
      let s = 0
      x.name.forEach((n, i) => { if (n === w) s = Math.max(s, 16 - Math.min(i, 4)); else if (n.startsWith(w)) s = Math.max(s, 11 - Math.min(i, 4)) })
      phrases(w).forEach((p, i) => { if (p.every((y) => x.name.includes(y))) s = Math.max(s, 15 - i) })
      if (x.also.some((n) => n.startsWith(w))) s = Math.max(s, 6)
      if (x.keys.some((k) => k === w)) s = Math.max(s, 15)
      else if (w.length > 1 && x.keys.some((k) => k.split(/[ +]+/).includes(w))) s = Math.max(s, 5)
      if (x.on.some((t) => t.split(' ').includes(w))) s = Math.max(s, 9)
      if (!s && x.group.some((n) => n.startsWith(w))) s = 2
      if (!s) return 0
      sum += s
    }
    return sum + x.first / 20
  }
  /** The part of a name that a search hit, as [before, hit, after]. */
  function mark(name, words) {
    const low = String(name).toLowerCase(), have = split(name)
    for (const w of [...words].sort((a, b) => b.length - a.length)) {
      for (const y of [w, ...phrases(w).filter((p) => p.every((z) => have.includes(z))).map((p) => p[0])]) {
        const m = new RegExp('(^|[^a-z0-9])' + y.replace(/[.*+?^${}()|[\]\\\-]/g, '\\$&')).exec(low)
        if (m) { const a = m.index + m[1].length; return [name.slice(0, a), name.slice(a, a + y.length), name.slice(a + y.length)] }
      }
    }
    return [name, '', '']
  }

  // ---- keys as the browser names them -> as the game does. Only those whose name is in the game's own list
  const CODES = {
    Space: 'space', Enter: 'enter', Tab: 'tab', Backspace: 'backspace', Insert: 'insert', Delete: 'delete', Home: 'home', End: 'end', PageUp: 'pgup', PageDown: 'pgdn',
    ArrowUp: 'up', ArrowDown: 'down', ArrowLeft: 'left', ArrowRight: 'right', Comma: 'comma', BracketLeft: 'lbracket', BracketRight: 'rbracket',
    NumpadAdd: 'np_add', NumpadSubtract: 'np_subtract', NumpadMultiply: 'np_multiply', NumpadDivide: 'np_divide', NumpadDecimal: 'np_period'
  }
  const HELD = { AltLeft: 'lalt', AltRight: 'ralt', ControlLeft: 'lctrl', ControlRight: 'rctrl', ShiftLeft: 'lshift', ShiftRight: 'rshift' }
  /** What is held once this key went down too. AltGr is the game's Right Alt; Windows says Left Ctrl along with it on most European keyboards. */
  const hold = (held, code) => { const k = HELD[code]; return !k || held.includes(k) ? held : [...(k === 'ralt' ? held.filter((h) => h !== 'lctrl') : held), k] }
  function keyOf(code) {
    let m
    if ((m = /^Key([A-Z])$/.exec(code))) return m[1].toLowerCase()
    if ((m = /^(?:Digit(\d)|Numpad(\d))$/.exec(code))) return m[1] !== undefined ? m[1] : 'np_' + m[2]
    if ((m = /^F([1-9]|1[0-2])$/.exec(code))) return 'f' + m[1]
    return CODES[code] || null
  }
  /** The game's name for a key is in its own list. */
  const known = (name) => Object.values(CODES).includes(name)
  return { SAME, split, cap, signs, combo, make, score, mark, keyOf, known, hold, HELD }
})()

if (typeof module !== 'undefined') module.exports = FIND
