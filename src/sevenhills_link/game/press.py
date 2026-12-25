"""How a button is pressed for an action, and whether one press sets off two.

The game lets one button carry several actions and keeps them apart in two ways, and only both
together tell a clash from a clever setup:

- How it is pressed. Every action has a press type of its own (activationMode in the game's
  defaultProfile.xml, "mode" in catalogue.py) and the player can give it another. The game has 18;
  for a player they are five: Tap acts as you let go, Press at once, Hold once you have held it for
  a moment, While held at once and until you let go, Double tap on the second press. Tap and Hold
  live together on one button. Press and Hold do not: holding does both.
- Where you are. Guns, missiles, scanning, mining, salvage and quantum are the ship's operator
  modes, one at a time (the game's own defaults put five of them on the same button). On foot, in
  EVA, in a ground vehicle and in a turret the ship's own controls do not answer.

Until 0.48 every action without a press type of its own in the player's file counted as the same
"tap", so Link listed buttons that do no harm and could not tell what holding one does.
"""

from __future__ import annotations

from typing import Callable

TAP, PRESS, HOLD, WHILE, DOUBLE = "tap", "press", "hold", "while", "double"
WORDS = {TAP: "Tap", PRESS: "Press", HOLD: "Hold", WHILE: "While held", DOUBLE: "Double tap"}
# The press type Link writes for each, when the action's own is another one.
MODES = {TAP: "tap", PRESS: "press", HOLD: "delayed_press", WHILE: "hold", DOUBLE: "double_tap"}

# Where an action answers, by action map. A map that is in none of these (menus, the spectator
# camera, the interaction wheel) is never said to clash: Link cannot know when it is open.
SEAT, TURRET, FOOT, EVA, GROUND, EVERYWHERE = "seat", "turret", "foot", "eva", "ground", "everywhere"
PLACE = {
    **dict.fromkeys(("seat_general", "spaceship_general", "vehicle_mfd", "spaceship_view", "spaceship_movement",
                     "spaceship_quantum", "spaceship_docking", "spaceship_targeting", "spaceship_targeting_advanced",
                     "spaceship_target_hailing", "spaceship_radar", "spaceship_scanning", "spaceship_mining",
                     "spaceship_salvage", "spaceship_weapons", "spaceship_auto_weapons", "spaceship_missiles",
                     "spaceship_defensive", "spaceship_power", "spaceship_hud", "lights_controller"), SEAT),
    "turret_movement": TURRET, "turret_advanced": TURRET,
    **dict.fromkeys(("player", "prone", "tractor_beam", "mining", "incapacitated", "player_emotes"), FOOT),
    "zero_gravity_eva": EVA, "zero_gravity_traversal": EVA,
    "vehicle_general": GROUND, "vehicle_driver": GROUND,
    "player_input_optical_tracking": EVERYWHERE,
}
# The ship's operator modes: one at a time.
OPERATOR = {"spaceship_weapons": "guns", "spaceship_auto_weapons": "guns", "spaceship_missiles": "missiles",
            "spaceship_scanning": "scanning", "spaceship_mining": "mining", "spaceship_salvage": "salvage",
            "spaceship_quantum": "quantum"}
# What of the ship also answers in a turret seat.
IN_TURRET = {"seat_general", "spaceship_view", "spaceship_targeting", "spaceship_targeting_advanced", "spaceship_weapons",
             "spaceship_hud", "vehicle_mfd"}
PLACE_WORDS = {SEAT: "in the pilot's seat", TURRET: "in a turret", FOOT: "on foot", EVA: "in EVA", GROUND: "in a ground vehicle"}


def kind(mode: str | None, multitap: int | None = None, axis: bool = False) -> str:
    """Which of the five a press type is. No press type: at once, or for something that moves
    (a strafe, the space brake) as long as it is held."""
    m = (mode or "").lower()
    if "double" in m or (multitap or 0) >= 2:
        return DOUBLE
    if m.startswith("delayed"):
        return HOLD                     # delayed_press*, delayed_hold*: nothing happens until it has been held
    if "hold" in m or m == "all":
        return WHILE
    if m.startswith("tap"):
        return TAP
    if not m and axis:
        return WHILE
    return PRESS


def together(a: str, b: str) -> bool:
    """Can two action maps answer at the same moment? Link's own buttons ("" as map) always do."""
    if not a or not b:
        return True
    pa, pb = PLACE.get(a), PLACE.get(b)
    if pa is None or pb is None:
        return False
    if EVERYWHERE in (pa, pb):
        return True
    if {pa, pb} == {SEAT, TURRET}:
        return (a if pa == SEAT else b) in IN_TURRET
    if pa != pb:
        return False
    oa, ob = OPERATOR.get(a), OPERATOR.get(b)
    return not (oa and ob and oa != ob)


def meet(a: tuple[str, str], b: tuple[str, str]) -> str:
    """What one press does with two actions, each (action map, kind): "" when the game keeps them
    apart, "hold" when holding does both, "press" when every press does. No kind ("") is an action
    that does nothing any more (moved.py)."""
    if not together(a[0], b[0]) or DOUBLE in (a[1], b[1]) or "" in (a[1], b[1]):
        return ""
    kinds = {a[1], b[1]}
    if HOLD in kinds:
        return "" if TAP in kinds else "hold"
    return "press"


def clash(items: list[tuple[str, str]]) -> str:
    """The first pair on one button that one press sets off together: "press", "hold" or ""."""
    for i, a in enumerate(items):
        for b in items[i + 1:]:
            got = meet(a, b)
            if got:
                return got
    return ""


def words_for(maps: list[str]) -> list[str]:
    """Where each of these answers, in words: the operator mode when that is what tells them apart,
    else the place. ["guns", "missiles", "scanning"], ["in the pilot's seat", "on foot"]."""
    places = {PLACE.get(m) for m in maps}
    out: list[str] = []
    for m in maps:
        w = OPERATOR.get(m) if places == {SEAT} else None
        w = w or PLACE_WORDS.get(PLACE.get(m) or "") or "somewhere else"
        if w not in out:
            out.append(w)
    return out


# (action map, action, activationMode, multiTap) -> kind
Kind = Callable[[str, str, "str | None", "int | None"], str]


def kinds_from(entry: Callable[[str, str], "dict | None"]) -> Kind:
    """The kind of any binding, with the action's own press type from the game's list where the
    player has not chosen one. entry(action map, action) -> the catalogue's row or None."""
    def of(actionmap: str, action: str, mode: str | None = None, multitap: int | None = None) -> str:
        if mode or multitap:
            return kind(mode, multitap)
        e = entry(actionmap, action) or {}
        return kind(e.get("mode"), None, bool(e.get("axis")))
    return of
