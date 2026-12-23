# The bindings window

*Joysticks and bindings* on the Assist and Game tabs opens a window of its own: the member's joysticks drawn as they look, with what every button does in the game right now. Press a button on a joystick and it lights up; click one on the drawing and change it. Only in Link, not on the Edge screen and not on 7Net.

| File | What |
|---|---|
| `bindwin.py` | The window (open, close, where it stands) and `BindApi`, what the page can call |
| `ui/bindings.html` | The page: list, drawing with its words, the panel to the right, *Check and save*, *All on one page* |
| `ui/joysticks.js` | The drawings and everything known about each joystick |
| `game/layout.py` | What is on every button (`layout`), and changing it (`change`) |
| `game/press.py` | How a button is pressed, and when one press does two things |

## What is on a button

`layout()` puts four sources together per joystick and button:

1. The player's own bindings in `actionmaps.xml`, with changes that wait for the game to close and changes that are not saved yet already in place (edited in memory, never on disk).
2. The game's own defaults. They count on joystick 1 only, and only for actions the player has not touched. Shown greyer, and left out of *All on one page*.
3. Link's own buttons: talk keys, the 7Net AI, comms, and the game actions under Assist. Found by the joystick itself when it is plugged in, else by its USB ids.
4. Two buttons held together (`button3+button1`) stand under the last of them, with the other one named. Link leaves those alone.

A joystick number with nothing behind it is listed as *No joystick*, and one that is plugged in but not in the game's file yet as *Not in the game yet* (only Link's own buttons can be put on it).

## One button, several actions

The game keeps actions on the same button apart in two ways, and `press.py` knows both:

- **How it is pressed.** The game has 18 press types; for a player they are five: Tap, Press, Hold (`delayed_*`), While held and Double tap. Tap and Hold live together on one button. Press and Hold do not: holding does both.
- **Where you are.** Guns, missiles, scanning, mining, salvage and quantum are the ship's operator modes, one at a time. On foot, in EVA, in a ground vehicle and in a turret the ship's own controls do not answer.

Only what is left is a clash. The same rule is used on the Game tab, on the Edge screen, in the bindings sheet and in the CSV. Until 0.48.0 every action without a press type in the player's own file counted as the same, so Link listed buttons that did no harm. Without the game's list of actions (from 7Net) the old rule still stands there, and the window says that it cannot tell.

## Changing something

`change()` starts the editor's own path from the button instead of from the action: `editor.py` writes, `guard.py` checks, `writer.py` saves with a backup first. Nothing is written before *Save*, LIVE is locked until it is unlocked, a flight control that would lose its joystick needs its word typed, and while the game runs everything waits until it closes. An action moves: the game has one joystick binding per action. A press type the player has given it moves with it.

Link's own buttons are Link's own setting: they work at once, with *Undo* beside.

## Which joystick it is

By its USB ids, so there is nothing to choose. `JOY.USB` holds the ids, `JOY.DEV` the drawings. A joystick without a drawing is shown by its numbers, a virtual one as text.

Every control on a drawing has a **place** (`17`, `K3`, `S1`, `PU`), and `wiring()` says which input of the game's it is. The numbers come from published button maps; only the numbers are used, never pictures or files from other tools. Virpil's newer software counts another way, so those drawings have two sets: the axes tell which one it is (`guess()`). When the wrong button lights up all the same, *Wrong button lights up?* lets the member press the button and click where it sits: `teach()` then swaps two numbers, or takes the other set when that explains it. It is kept per joystick in `joysticks.json` (`numbers`).

To add a joystick: a drawing in `DEV` (body in three layers, controls with a name, a side, a point to draw the line to, rows and the shapes that light), its ids in `USB`, and its whole-stick axes in `WHOLE`. `tests/test_bindings_window.py` runs through every drawing with node: every place must light and have an input, and no input may sit in two places.

## Not checked on a real joystick

- Virpil's newer numbering, and telling an ALPHA from an ALPHA Prime where both have been seen with one id (43E8, 83E8: 31 or 32 buttons).
- Thrustmaster SOL-R: buttons 25, 26, 27 and 29, and the whole left-hand version.
- VKB Gunfighter, left hand: buttons 21 and 22.
- Rudder pedals 044F:B678, 231D:011F and 4098:BEF0: which axis is which. Their bindings stand by the game's own names.
