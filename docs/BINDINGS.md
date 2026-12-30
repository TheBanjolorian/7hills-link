# Bindings and joysticks

**Assist › Bindings** shows what is set in the game, read from the game's own file, and changes it there. Link presses nothing for it. The same page opens in a window of its own (*Own window*), for a second screen. Only in Link, not in Cockpit and not on 7Net.

| File | What |
|---|---|
| `ui/bindings.html` | The page: *Joysticks*, *Keyboard, mouse*, *My bindings*, *New binding*, *Check and save*, *All on one page* |
| `ui/joysticks.js` | The drawings and everything known about each joystick |
| `ui/keyboard.js` | The keyboard and the mouse: where every key lies and what is printed on it |
| `ui/bindfind.js` | The search, and keys in words |
| `bindwin.py` | `BindApi`, what the page can call, and the window (open, close, where it stands) |
| `game/layout.py` | What is on every button (`layout`), and changing it (`change`) |
| `game/bindlist.py` | The lists: what is set (`bound`), what there is to pick from (`choices`), what is on a button before something is added (`look`) |
| `game/keycaps.py` | What stands on a key: the words, and where each action answers |
| `game/press.py` | How a button is pressed, and when one press does two things |
| `game/moved.py` | Where the game has every action now, for bindings a patch has left behind |

## One page in two places

Under Assist the page is a frame in Link's main window (`body.in`), loaded the first time it is looked at. pywebview gives a bridge to a window, not to a frame, so the page asks through the window around it: `HOST.pywebview.api.bind(name, args as text)` → `JsApi.bind` → `BindApi`. The main window tells the page when it shows and for which channel (`shown(on, channel)`). While it does not show, it asks for nothing and the joysticks are let go. What only the main window has (Backup, Restore, Copy, the flight check) opens there: `toMain(part)` → `openAssist(part)`.

The page looks for something new five times a second (`beat`): a press, and whether `layout()` would say anything else than last time (`revision`).

## The order they stand in

`layout()` gives the joysticks by their numbers, and `JOY.arrange()` puts them in the order they are shown (0.59.0): under *Joysticks*, on *All on one page* and in the filters of *My bindings*. A left-hand stick and a right-hand one that stand the wrong way round trade places, and nothing else moves. The hand comes from the drawing, so a stick that is the same for both hands, such as a T.16000M, stays where its number puts it.

*Move left* and *Move right* (*Move up* and *Move down* in the window of its own) put them in any other order, kept in `joysticks.json` (`order`), and *Reset order* goes back. This is only for show: the numbers are the game's, and nothing is written to its files. *Sheet and CSV* still goes by the numbers.

## What is on a button

`layout()` puts four sources together per joystick and button:

1. The player's own bindings in `actionmaps.xml`, with changes that wait for the game to close and changes that are not saved yet already in place (edited in memory, never on disk).
2. The game's own defaults. They count on joystick 1 only, and only for actions the player has not touched. Shown greyer, and left out of *All on one page*.
3. Link's own buttons: talk keys, the 7Net AI, comms, and the sequences under Assist. Found by the joystick itself when it is plugged in, else by its USB ids. Those on a key or a mouse button stand in the lists and on the drawn keyboard (0.53.0).
4. Two buttons held together (`button3+button1`) stand under the last of them, with the other one named. Link leaves those alone.

A joystick number with nothing behind it is listed as *No joystick*, and one that is plugged in but not in the game's file yet as *New* (only Link's own buttons can be put on it).

`bound()` is the same the other way round, for every device: one line for each action and device type, in the game's groups and order and under its names. `src` says whose it is: `mine`, `default` (the game's own until it is changed), `off` (taken off, and the game has something to put back) or `link`. `state` marks what is not saved yet: `new`, `gone` or `back`.

## The axes, live

Every axis on *Joysticks* shows what it gives right now (0.53.0): the cards under the drawing, the words beside a lever or a dial, the dials themselves, and the chosen axis in large with how far it has been. A lever that stops at 86 % shows by it. When the player has a curve on what the axis does, or a dead zone, it is drawn with the point where the axis is now and what the game makes of it.

- `joysticks.LiveSticks` has read the joysticks with DirectInput all along; `axes_of(dev)` gives one joystick's axes and their `reach`, which is forgotten when nobody looks any more. The old way of reading (SDL) does not name an axis as the game does, so nothing is shown then.
- The page gets them with the beat (`beat(…, dev)`), and asks for them alone (`axes(dev)`) 20 times a second while something moves, 8 while the game runs. When nothing has moved for a second it goes back to the beat. Less than half a percent is not a movement.
- An axis that rests in the middle says its two ways (*34 % back*); a lever or a dial goes from 0 to 100 %. `endsOf()` in the page takes that from the words in `JOY.WHOLE` and on the drawing.
- The curve comes from `<options>` in `actionmaps.xml`: the points the player has drawn, or its `exponent`. The dead zone comes from `<deviceoptions>`, by the joystick's name. Link shows them and does not change them.

## The keyboard and the mouse

*Keyboard, mouse* (0.53.0) draws every key with a word for what it does, in one place at a time: the pilot's seat, a turret, on foot, in EVA or in a ground vehicle. The same key does different things in each. Another layer shows what the keys do with Shift, Ctrl or Alt held, and *Free keys* what nothing is on. Press a key, or click on it, and everything on it stands beside the drawing, alone and with each thing held, with *Change*, *Remove* and *Add another*. Keys are listened to only while this view is in front, and nothing is kept.

- **Where a key lies counts, not what is printed on it.** The game's `lbracket` is the key right of P, which is Å on a Swedish keyboard. What is printed comes from Windows (`navigator.keyboard.getLayoutMap`), and the shape with it: a European keyboard has a key more beside the left Shift and a tall Enter. When Windows says nothing it is an American one.
- **AltGr is the game's Right Alt.** Windows says Left Ctrl along with it, and `FIND.hold` leaves that out.
- **The words** are Link's own (`keycaps.WORDS`), since the game's names are too long for a key. An action that is not in the list gets its name from the game, cut down. After a patch, look for new ones there. A word that is still too wide is set in narrower letters, measured on the page.
- **Where an action answers** goes by its section in the game's list (`press.PLACE`), as everywhere else. The film maker's and the spectator's cameras are left out, because their defaults would cover half the keyboard; what the player has put there himself is shown everywhere.
- The colours: gold is the player's own, dim gold the game's own, green Link's own, struck through what was taken off, red a clash or a line a patch has moved.
- **Mouse buttons and the wheel** can be bound from 0.61.0: *Put something here* on the drawn mouse, or in *New binding* click the box and press the button (the left one only from the drawing, since it is the click itself). To the game the keyboard and the mouse are one device, and it writes a mouse button as `kb1_mouse4` or `mo1_mouse4`, by which of the two the action has in its own list. `keycaps.written()` does the same, so that the new button takes the place of what the action has there, and `keycaps.spot()` sees that both are the same button. Seen in layouts players have exported from the game; not yet tried in the game with a file Link has written.
- Moving the mouse, and the few keys whose name in the game Link does not know, are still bound in the game. The page says so on those.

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

**Changed, and not from Link** (0.61.0, `game/changed.py`): Link keeps the bindings the player last knew of per channel (`known_bindings.json`), and `manager.changed()` compares the game's file with them while the game is closed. What Link writes is known at once; everything else is listed under Assist › Backup with before and now, to put back or keep. It asks once per change. Compared as the game uses them, so a file the game has only written again gives nothing. Link cannot tell the player's own change in the game from somebody else's, so it asks. A patch that took bindings away and a reset have their own cards, which come first. A flight control on the list is not also warned about by the watch, but the notice when the game starts still comes.

**Copy between channels** (0.61.0): the page asks `copy_targets()` what is in each channel and makes one plan per ticked one, run one at a time, each with its own backup. To LIVE the plan has `needs_word`, and `writer.write_files()` refuses without the `Confirmation` for LIVE. `characters` (`user/client/0/CustomCharacters/*.chf`) is a group for Copy alone: it is not in the backups and not sent to 7Net, and a name the target has already is left as it is. The folder is where players' guides say it is; not yet seen on a PC of ours. `fill_new()` (`game_fill`, off from the start) copies LIVE into a channel that has neither `actionmaps.xml` nor `attributes.xml`, with the game closed, once per channel while Link runs, and never when *Bindings in Link* is off.

**Off for good** (0.61.0): the switch *Bindings in Link* at the top of Assist › Bindings (`game_change`, on from the start; until 0.61.1 it was *Let Link change my bindings* under Backup). Off, `manager.may_change()` stops every way to `writer.write_files()`: Save, Undo, Put back, Restore, Copy and what waits for the game to close, which goes back to not saved (`Pending.hold()`). Link then asks nothing about the bindings either: no *Keep or undo?*, no warning about a flight control without its joystick, no patch day, no *Known good*, no card about changed ones. They are still read and backed up. The page gives way to a card that says what is off and what still works; *Look at my bindings* shows them without anything to change them with. It is for whoever has another program for them, such as SC Launch Configurator. With it on, Link writes nothing when the game closes unless a change waits for that.

Link's own buttons are Link's own setting: they work at once, with *Undo* beside.

Not from here yet: two buttons held together, and keys whose name is not in the game's own list (`bindfind.js`, `keyOf`). Bind those in the game.

## What a patch has moved

The game keeps a binding under the section (action map) its action belongs to. When a patch moves the action to another section, the player's line in `actionmaps.xml` is still under the old one. It does nothing, and the game does not say so. 5.0 moved the nine door and port commands from the cockpit and the ground vehicle to the seats, and the two that change remote turret from one turret section to the other.

`manager.places(channel)` gives a `moved.Places`, which holds the player's lines against the game's own list:

- **It is said.** In *My bindings* the line stands in the group the action is in now, with *Moved, does nothing in 5.0* under it. *Does nothing* above the list shows only those. The drawing says it beside the button. Such a line is no clash, and it is in nobody's way in *New binding*.
- **Move it** (`{"do": "move"}`) puts the same button in the new section, with the press type the player had given it, and takes the old line away. To the player that is one binding: one change, one *Undo*, one line under *Last change*.
- **Any change takes the old lines along.** Binding the action again leaves nothing behind.
- A door in a ship and a door in a ground vehicle were two lines and are one action now. With the same button on both it is said once. With two buttons the player moves the one to keep.
- An action the game has dropped, or that is in several other sections, can only be removed: *Not in 5.0, does nothing*. Link does not guess where it went.
- An old line beside one that works, for the same action and device type, is not shown.
- **Put back** reads a backup as this version of the game would have it (`today()`), so its lines go where the game has the action now.

All this needs a list from the same version as the game in the folder. The version is the first two numbers of the build (5.0), so a new build of the same version changes nothing. With a list from 4.10 beside a game from 5.0 nothing is marked, because what is not in the list may be new, and *New binding* says which versions the two are and can look for a newer list. The list does not come with the dump: it is made on the gaming PC (`tools/gaming-pc/upload-bindings.ps1` in 7Net) and has to be run after every patch.

## Which joystick it is

By its USB ids, so there is nothing to choose. `JOY.USB` holds the ids, `JOY.DEV` the drawings. A joystick without a drawing is shown by its numbers, a virtual one as text.

Every control on a drawing has a **place** (`17`, `K3`, `S1`, `PU`), and `wiring()` says which input of the game's it is. The numbers come from published button maps; only the numbers are used, never pictures or files from other tools. Virpil's newer software counts another way, so those drawings have two sets (`NEWER`): the axes tell which one it is (`guess()`). When the wrong button lights up all the same, *Wrong button lights up?* lets the member press the button and click where it sits: `teach()` then swaps two numbers, or takes the other set when that explains it. It is kept per joystick in `joysticks.json` (`numbers`).

A left hand is drawn from the right one (`mirror`), and `LEFT` holds the numbers that differ there. On a left ALPHA the red button is 6 and the black one 12, the other way round than on the right (0.50.1). The two hats on the head have traded numbers as well, 7 to 11 on top and 13 to 17 in the middle, and so have the wheel's two presses, 22 and then 21 (0.51.1).

A Thrustmaster SOL-R is not a mirror image, so its left hand is a drawing of its own (`solrForLeft`). The head and the base are the same for both hands. The triggers, the grip button and the rests change sides, and so does the PoV hat: the right hat in a right hand, the left hat in a left hand. The numbers are those in the maker's manual. The PoV hat can be turned off in Thrustmaster's control panel, and then its four ways are buttons. Link sees that when those buttons are bound and the hat is not, or when the member shows it one of them.

To add a joystick: a drawing in `DEV` (body in three layers, controls with a name, a side, a point to draw the line to, rows and the shapes that light), its ids in `USB`, and its whole-stick axes in `WHOLE`. `tests/test_bindings_window.py` runs through every drawing with node: every place must light and have an input, and no input may sit in two places.

## Not tried in the game

That a line under a section its action has left does nothing comes from the game's own files (the action is not in that section any more), not from pressing the button.

## Not checked on a real joystick

- The live axes: tried with made-up movements, not with a joystick in the hand.
- The two hats and the wheel on a left ALPHA. Three maps made by owners agree about them, but only the red and the black button have been seen on a real one. The maps do not agree about which way of the wheel is 23 and which is 24.
- Virpil's newer numbering, and telling an ALPHA from an ALPHA Prime where both have been seen with one id (43E8, 83E8: 31 or 32 buttons).
- Thrustmaster SOL-R, either hand. The numbers are from the maker's manual, which does not say which way the knob turns for 9 and for 10.
- VKB Gunfighter, left hand: buttons 21 and 22.
- Rudder pedals 044F:B678, 231D:011F and 4098:BEF0: which axis is which. Their bindings stand by the game's own names.
