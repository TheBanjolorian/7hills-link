# Bindings and joysticks

**Assist › Bindings** shows what is set in the game, read from the game's own file, and changes it there. Link presses nothing for it. The same page opens in a window of its own (*Own window*), for a second screen. Only in Link, not in Cockpit and not on 7Net.

| File | What |
|---|---|
| `ui/bindings.html` | The page: *Joysticks*, *My bindings*, *New binding*, *Check and save*, *All on one page* |
| `ui/joysticks.js` | The drawings and everything known about each joystick |
| `ui/bindfind.js` | The search, and keys in words |
| `bindwin.py` | `BindApi`, what the page can call, and the window (open, close, where it stands) |
| `game/layout.py` | What is on every button (`layout`), and changing it (`change`) |
| `game/bindlist.py` | The lists: what is set (`bound`), what there is to pick from (`choices`), what is on a button before something is added (`look`) |
| `game/press.py` | How a button is pressed, and when one press does two things |

## One page in two places

Under Assist the page is a frame in Link's main window (`body.in`), loaded the first time it is looked at. pywebview gives a bridge to a window, not to a frame, so the page asks through the window around it: `HOST.pywebview.api.bind(name, args as text)` → `JsApi.bind` → `BindApi`. The main window tells the page when it shows and for which channel (`shown(on, channel)`). While it does not show, it asks for nothing and the joysticks are let go. What only the main window has (Backup, Restore, Copy, the flight check) opens there: `toMain(part)` → `openAssist(part)`.

The page looks for something new five times a second (`beat`): a press, and whether `layout()` would say anything else than last time (`revision`).

## What is on a button

`layout()` puts four sources together per joystick and button:

1. The player's own bindings in `actionmaps.xml`, with changes that wait for the game to close and changes that are not saved yet already in place (edited in memory, never on disk).
2. The game's own defaults. They count on joystick 1 only, and only for actions the player has not touched. Shown greyer, and left out of *All on one page*.
3. Link's own buttons: talk keys, the 7Net AI, comms, and the sequences under Assist. Found by the joystick itself when it is plugged in, else by its USB ids.
4. Two buttons held together (`button3+button1`) stand under the last of them, with the other one named. Link leaves those alone.

A joystick number with nothing behind it is listed as *No joystick*, and one that is plugged in but not in the game's file yet as *New* (only Link's own buttons can be put on it).

`bound()` is the same the other way round, for every device: one line for each action and device type, in the game's groups and order and under its names. `src` says whose it is: `mine`, `default` (the game's own until it is changed), `off` (taken off, and the game has something to put back) or `link`. `state` marks what is not saved yet: `new`, `gone` or `back`.

## Finding an action

The game's names are not always the words players use. `FIND.SAME` holds those that differ: gear is its *Landing System*, flares are its *Decoys*. A search goes by the beginning of words, so *light* finds the lights and not everything about flight. A key (`n`, `left alt + n`) or a button (`js2 b17`) finds what is on it.

`choices()` makes one line of what the game has as several actions: *Landing System* with *Toggle*, *Deploy* and *Retract*. *Common* is a short list picked by hand (`COMMON` in the page), not a measurement.

## One button, several actions

The game keeps actions on the same button apart in two ways, and `press.py` knows both:

- **How it is pressed.** The game has 18 press types; for a player they are five: Tap, Press, Hold (`delayed_*`), While held and Double tap. Tap and Hold live together on one button. Press and Hold do not: holding does both.
- **Where you are.** Guns, missiles, scanning, mining, salvage and quantum are the ship's operator modes, one at a time. On foot, in EVA, in a ground vehicle and in a turret the ship's own controls do not answer.

Only what is left is a clash. The same rule is used in Cockpit, in the bindings sheet and in the CSV. Until 0.48.0 every action without a press type in the player's own file counted as the same, so Link listed buttons that did no harm. Without the game's list of actions (from 7Net) the old rule still stands there, and the page says that it cannot tell.

## Changing something

Everything goes through `change()`: put an action on a button, an axis or a key (`on`), take it off (`off`), or let the game's own count again (`game`). `editor.py` writes, `guard.py` checks, `writer.py` saves with a backup first. Nothing is written before *Save*, LIVE is locked until it is unlocked, a flight control that would lose its joystick needs its word typed, and while the game runs everything waits until it closes. An action moves: the game has one binding per action and device type. A press type the player has given it moves with it.

Link's own buttons are Link's own setting: they work at once, with *Undo* beside.

Not from here yet: two buttons held together, mouse buttons, and keys whose name is not in the game's own list (`bindfind.js`, `keyOf`). Bind those in the game.

## Which joystick it is

By its USB ids, so there is nothing to choose. `JOY.USB` holds the ids, `JOY.DEV` the drawings. A joystick without a drawing is shown by its numbers, a virtual one as text.

Every control on a drawing has a **place** (`17`, `K3`, `S1`, `PU`), and `wiring()` says which input of the game's it is. The numbers come from published button maps; only the numbers are used, never pictures or files from other tools. Virpil's newer software counts another way, so those drawings have two sets: the axes tell which one it is (`guess()`). A left hand is drawn from the right one (`mirror`), and `LEFT` holds the numbers that differ there: on an ALPHA the red button is 6 and the black one 12, the other way round than on the right (0.50.1; before that they lit each other's place). When the wrong button lights up all the same, *Wrong button lights up?* lets the member press the button and click where it sits: `teach()` then swaps two numbers, or takes the other set when that explains it. It is kept per joystick in `joysticks.json` (`numbers`).

To add a joystick: a drawing in `DEV` (body in three layers, controls with a name, a side, a point to draw the line to, rows and the shapes that light), its ids in `USB`, and its whole-stick axes in `WHOLE`. `tests/test_bindings_window.py` runs through every drawing with node: every place must light and have an input, and no input may sit in two places.

## Not checked on a real joystick

- The two hats on the head of a left ALPHA. One published map has them the other way round too (7 to 11 on top, 13 to 17 in the middle); those who have the stick name only the two buttons.
- Virpil's newer numbering, and telling an ALPHA from an ALPHA Prime where both have been seen with one id (43E8, 83E8: 31 or 32 buttons).
- Thrustmaster SOL-R: buttons 25, 26, 27 and 29, and the whole left-hand version.
- VKB Gunfighter, left hand: buttons 21 and 22.
- Rudder pedals 044F:B678, 231D:011F and 4098:BEF0: which axis is which. Their bindings stand by the game's own names.
