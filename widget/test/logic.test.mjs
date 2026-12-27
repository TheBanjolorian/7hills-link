// node --test widget/test/*.test.mjs
import test from 'node:test'
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { readFileSync } from 'node:fs'
const L = createRequire(import.meta.url)('../7hills/scripts/logic.js')

test('iCUE sizes', () => {
  assert.deepEqual([[840, 344], [840, 696], [1688, 696], [2536, 696], [696, 840]].map(s => L.sizeOf(...s)), ['s', 'm', 'l', 'xl', 'm'])
})
test('the way to a point on a moon', () => {
  const g = L.guide({ body: 'x', lat: 0, lon: 1 }, { pos: { body: 'x', lat: 0, lon: 0, r: 300 } }, 45)
  assert.ok(Math.abs(g.km - 5.236) < 0.01 && Math.abs(g.turn - 45) < 0.01)
  assert.equal(L.guide({ body: 'y', lat: 0, lon: 1 }, { pos: { body: 'x', lat: 0, lon: 0 } }, 0).mode, 'elsewhere')
  assert.equal(L.guide({ body: 'x', lat: 0, lon: 1 }, null, 0).mode, 'nopos')
  assert.equal(L.guide({ body: 'x', lat: 0, lon: 359 }, { pos: { body: 'x', lat: 0, lon: 0, r: 300 } }, 0).turn, -90)
})
test('a waypoint of the event goes before your own, and next goes round', () => {
  const nav = [{ id: 'a', kind: 'personal' }, { id: 'b', kind: 'operation' }]
  assert.equal(L.currentWay(nav, null).id, 'b')
  assert.equal(L.stepWay(nav, null, 1), 'a')
  assert.equal(L.stepWay([], null, 1), null)
})
test('timers: open, closed, and a wrap round the cycle', () => {
  const t = { anchor_at: '2026-01-01T00:00:00Z', phases: [{ seconds: 60, state: 'closed' }, { seconds: 30, state: 'open' }, { seconds: 10, state: 'closed' }] }
  const at = s => L.timerAt(t, Date.parse(t.anchor_at) + s * 1000)
  assert.deepEqual(at(10), { open: false, left: 50000 })
  assert.deepEqual(at(70), { open: true, left: 20000 })
  assert.deepEqual(at(95), { open: false, left: 65000 })
  assert.equal(L.timerAt({ phases: [] }, 0), null)
  assert.equal(L.countdown(3725000), '1:02:05')
})
test('the key: from the file or pasted, nothing else', () => {
  const k = 'a'.repeat(43)
  assert.equal(L.readKey(` ${k}\n`), k)
  assert.equal(L.readKey(JSON.stringify({ key: k })), k)
  for (const bad of ['', 'abc', '{"key":"x"}', '{', null]) assert.equal(L.readKey(bad), null)
  assert.equal(L.fileUrl('file:///C:/Users/Some%20One/AppData/Local/Corsair/w/index.html'), 'file:///C:/Users/Some%20One/AppData/Local/7HillsLink/widget.json')
  assert.equal(L.fileUrl('qrc:/w/index.html'), null)
})
test('names are never put in as HTML', () => {
  assert.doesNotMatch(readFileSync(new URL('../7hills/scripts/main.js', import.meta.url), 'utf8'), /innerHTML\s*=|insertAdjacentHTML/)
})
