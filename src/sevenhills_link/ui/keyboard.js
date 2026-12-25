/* The keyboard and the mouse, drawn (0.53.0), for Assist › Bindings › Keyboard, mouse (bindings.html).

   Where every key lies, what the game calls it and what is printed on it. The game goes by where a key lies: its "lbracket" is the
   key to the right of P, and that one has Å on it on a Swedish keyboard. What is printed comes from Windows by way of the browser
   (navigator.keyboard.getLayoutMap), and the shape with it: a European keyboard has a key more beside the left Shift and a tall Enter.
   When Windows does not say, it is an American one, as in the game's own names.

   What a key does is not in here: that comes from Link with every line (game/keycaps.py). Nothing in here touches the page, so the
   tests run it by itself (tests/test_keyboard.py). */
const KEYB = (() => {
  const letters = (s) => s.split('').map((c) => [c, 'Key' + c.toUpperCase(), c.toUpperCase(), 1])
  const f = (a, b) => Array.from({ length: b - a + 1 }, (_, i) => ['f' + (a + i), 'F' + (a + i), 'F' + (a + i), 1])
  const gap = (w) => [null, '', '', w]
  /** Row by row: [the game's name, the browser's, what is printed on it, its width in keys, "ent" for a tall Enter]. */
  const rows = (iso) => [
    [['escape', 'Escape', 'Esc', 1], gap(1), ...f(1, 4), gap(.5), ...f(5, 8), gap(.5), ...f(9, 12)],
    [['grave', 'Backquote', '`', 1], ...'1234567890'.split('').map((c) => [c, 'Digit' + c, c, 1]), ['minus', 'Minus', '-', 1], ['equals', 'Equal', '=', 1], ['backspace', 'Backspace', '← Backspace', 2]],
    [['tab', 'Tab', 'Tab', 1.5], ...letters('qwertyuiop'), ['lbracket', 'BracketLeft', '[', 1], ['rbracket', 'BracketRight', ']', 1], iso ? ['enter', 'Enter', 'Enter', 1.5, 'ent'] : ['backslash', 'Backslash', '\\', 1.5]],
    [['capslock', 'CapsLock', 'Caps', 1.75], ...letters('asdfghjkl'), ['semicolon', 'Semicolon', ';', 1], ['apostrophe', 'Quote', '\'', 1], iso ? ['backslash', 'Backslash', '\\', 1] : ['enter', 'Enter', 'Enter', 2.25]],
    [['lshift', 'ShiftLeft', 'Shift', iso ? 1.25 : 2.25], ...(iso ? [['oem_102', 'IntlBackslash', '<', 1]] : []), ...letters('zxcvbnm'), ['comma', 'Comma', ',', 1], ['period', 'Period', '.', 1], ['slash', 'Slash', '/', 1], ['rshift', 'ShiftRight', 'Shift', 2.75]],
    [['lctrl', 'ControlLeft', 'Ctrl', 1.25], ['lwin', 'MetaLeft', 'Win', 1.25], ['lalt', 'AltLeft', 'Alt', 1.25], ['space', 'Space', 'Space', 6.25], ['ralt', 'AltRight', iso ? 'AltGr' : 'Alt', 1.25], ['rwin', 'MetaRight', 'Win', 1.25], ['menu', 'ContextMenu', 'Menu', 1.25], ['rctrl', 'ControlRight', 'Ctrl', 1.25]]
  ]
  // To the right: [the game's name, the browser's, what is printed on it, column, row, width, height].
  const NAV = [['insert', 'Insert', 'Ins', 0, 0], ['home', 'Home', 'Home', 1, 0], ['pgup', 'PageUp', 'PgUp', 2, 0], ['delete', 'Delete', 'Del', 0, 1], ['end', 'End', 'End', 1, 1], ['pgdn', 'PageDown', 'PgDn', 2, 1],
    ['up', 'ArrowUp', '↑', 1, 3], ['left', 'ArrowLeft', '←', 0, 4], ['down', 'ArrowDown', '↓', 1, 4], ['right', 'ArrowRight', '→', 2, 4]]
  const NUM = [['numlock', 'NumLock', 'Num', 0, 0], ['np_divide', 'NumpadDivide', '/', 1, 0], ['np_multiply', 'NumpadMultiply', '*', 2, 0], ['np_subtract', 'NumpadSubtract', '−', 3, 0], ['np_7', 'Numpad7', '7', 0, 1], ['np_8', 'Numpad8', '8', 1, 1], ['np_9', 'Numpad9', '9', 2, 1],
    ['np_add', 'NumpadAdd', '+', 3, 1, 1, 2], ['np_4', 'Numpad4', '4', 0, 2], ['np_5', 'Numpad5', '5', 1, 2], ['np_6', 'Numpad6', '6', 2, 2], ['np_1', 'Numpad1', '1', 0, 3], ['np_2', 'Numpad2', '2', 1, 3], ['np_3', 'Numpad3', '3', 2, 3], ['np_enter', 'NumpadEnter', 'Ent', 3, 3, 1, 2],
    ['np_0', 'Numpad0', '0', 0, 4, 2], ['np_period', 'NumpadDecimal', '.', 2, 4]]
  const MOUSE = [['mouse1', 'Left'], ['mouse2', 'Right'], ['mwheel_up', 'Wheel ↑'], ['mwheel_down', 'Wheel ↓'], ['mouse3', 'Middle'], ['move', 'Move'], ['mouse5', 'Side 5'], ['mouse4', 'Side 4']]
  // The keys the game does not take: they are drawn, and never said to be free.
  const NEVER = ['escape', 'lwin', 'rwin', 'menu', 'capslock', 'numlock']

  // The size it is drawn in, at a width of WIDE; the page makes it larger or smaller as a whole.
  const WIDE = 881, HIGH = 308, UNIT = 57.2, LEFT = 10, GAP = 3, TOP = [9, 52, 102, 152, 202, 252], TALL = [36, 47, 47, 47, 47, 47], SMALL = 32

  /** A European keyboard has a sign of its own beside the left Shift, mostly <. An American one has no key there: Windows then says
      what is on the key by Enter, and Linux says < all the same. */
  const iso = (printed) => !!printed && !!printed.IntlBackslash && printed.IntlBackslash !== printed.Backslash && !(printed.Backslash === '\\' && printed.KeyA === 'a')
  // An accent that waits for a letter can come as the bare accent, which is drawn on whatever stands before it.
  const ACCENT = { '\u0300': '`', '\u0301': '´', '\u0302': '^', '\u0303': '~', '\u0304': '¯', '\u0306': '˘', '\u0307': '˙', '\u0308': '¨', '\u030a': '°', '\u030b': '˝', '\u030c': 'ˇ', '\u0327': '¸', '\u0328': '˛' }
  /** What is printed on a key: a letter or a sign as Windows has it; the digit row is always called by its digits. text: the American one,
      for when Windows says nothing at all. A key it leaves out while it knows the others gets no sign rather than a wrong one. */
  const sign = (code, text, printed) => {
    if (!/^(?:Key|Backquote|Minus|Equal|Bracket|Backslash|Semicolon|Quote|Comma|Period|Slash|Intl)/.test(code) || !printed || !printed.KeyA) return text
    const s = ACCENT[printed[code]] || printed[code] || ''
    return s.length === 1 && s.toUpperCase().length === 1 ? s.toUpperCase() : s
  }
  /** Every key with its place: { main: the keyboard, pads: the arrows and the number pad }, each { id, code, t, x, y, w, h, tall }. */
  function lay(printed) {
    const main = rows(iso(printed)).flatMap((row, r) => {
      let x = 0
      return row.map(([id, code, t, w, tall]) => {
        const k = { id, code, t: id ? sign(code, t, printed) : '', x: LEFT + x * UNIT, y: TOP[r], w: w * UNIT - GAP, h: tall ? 97 : TALL[r], tall: !!tall }
        x += w
        return k
      }).filter((k) => k.id)
    })
    const pad = (list, x0) => list.map(([id, code, t, col, row, w, h]) => ({ id, code, t, x: x0 + col * (SMALL + 3), y: 15 + row * (SMALL + 3), w: (w || 1) * (SMALL + 3) - 3, h: (h || 1) * (SMALL + 3) - 3, tall: false }))
    return { main, pads: [...pad(NAV, 10), ...pad(NUM, 118)] }
  }
  /** The signs on this keyboard by the game's name for the key: { lbracket: "Å" }. */
  const signs = (printed) => printed ? Object.fromEntries(lay(printed).main.filter((k) => k.code in printed && sign(k.code, '', printed)).map((k) => [k.id, k.t])) : {}

  const CODE = Object.fromEntries([...rows(true).flat().filter((k) => k[0]), ...NAV, ...NUM].map((k) => [k[1], k[0]]))
  /** The browser's name for a pressed key -> the game's. */
  const byCode = (code) => CODE[code] || null
  /** What the game names once and the mouse has in two places, and the other way round. */
  const on = (cap) => cap === 'maxis_x' || cap === 'maxis_y' ? ['move'] : cap === 'maxis_z' ? ['mwheel_up', 'mwheel_down'] : cap === 'mouse1_2' ? ['mouse1', 'mouse2'] : [cap === 'tilde' ? 'grave' : cap]
  const ofMouse = (cap) => MOUSE.some((m) => m[0] === cap)

  return { WIDE, HIGH, MOUSE, NEVER, iso, lay, signs, byCode, on, ofMouse }
})()

if (typeof module !== 'undefined') module.exports = KEYB
