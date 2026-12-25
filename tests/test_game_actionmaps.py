from gamefix import fixture_bytes, game, home  # noqa: F401 - fixtures

from sevenhills_link.game import actionmaps, remap


def live():
    return actionmaps.parse(fixture_bytes("live_actionmaps.xml"))


def test_counts_match_costas_live_setup():
    p = live()
    assert len(p.active) == 60
    assert len(p.removed) == 22
    names = [d.name for d in p.joysticks]
    assert names == ["VPC Panel #1", "LEFT VPC Stick WarBRD", "vJoy Device", "RIGHT VPC Stick WarBRD", "VPC MongoosT-50CM3"]
    s = actionmaps.summary(p)
    per = {d["key"]: d["bindings"] for d in s["devices"] if d["kind"] == "joystick"}
    assert per == {"js1": 14, "js2": 12, "js3": 2, "js4": 24, "js5": 8}
    assert s["curves"] == 2
    left = p.device("joystick", 2)
    assert left.guid == "80CC3344-0000-0000-0000-504944564944"
    assert left.inverted == ["flight_strafe_longitudinal"]


def test_conflicts_found():
    c = {x["input"]: x["actions"] for x in actionmaps.conflicts(live())}
    assert c["js1_button11"] == ["v_autoland", "v_toggle_all_doorlocks"]
    assert c["js2_button6"] == ["v_master_mode_cycle", "v_toggle_qdrive_engagement"]
    assert set(c["js4_button4"]) == {"v_scanning_trigger_scan", "v_weapon_preset_fire_guns0", "v_weapon_toggle_launch_missile"}


def test_labels():
    p = live()
    b = next(b for b in p.bindings if b.input == "js1_button7")
    assert actionmaps.input_label(b) == "Button 7"
    assert actionmaps.action_label(b.action) == "Flight ready"
    ax = next(b for b in p.bindings if b.input == "js4_y")
    assert actionmaps.input_label(ax) == "Y axis"
    assert actionmaps.action_label("v_some_new_thing") == "Some new thing"


def test_press_types():
    b = actionmaps.Binding("m", "a", "kb1_n", "keyboard", 1, "n", False, activation="delayed_hold")
    assert b.press == "hold"
    b2 = actionmaps.Binding("m", "a", "kb1_n", "keyboard", 1, "n", False, multitap=2)
    assert b2.press == "double_tap"
    b3 = actionmaps.Binding("m", "a", "kb1_lalt+n", "keyboard", 1, "lalt+n", False)
    assert b3.press == "modifier"


def test_same_button_different_press_is_not_a_conflict():
    xml = b"""<ActionMaps><ActionProfiles><actionmap name="spaceship_general">
    <action name="v_autoland"><rebind input="js1_button11" activationMode="delayed_hold"/></action>
    <action name="v_toggle_all_doorlocks"><rebind input="js1_button11"/></action>
    </actionmap></ActionProfiles></ActionMaps>"""
    assert actionmaps.conflicts(actionmaps.parse(xml)) == []


def test_match_and_remap_after_renumbering():
    src = live()
    # On the new PC: right stick got js2, left js3, mongoose js4, no vJoy.
    new_pc = actionmaps.parse(b"""<ActionMaps><ActionProfiles>
      <options type="joystick" instance="1" Product="VPC Panel #1  {02593344-0000-0000-0000-504944564944}"/>
      <options type="joystick" instance="2" Product="RIGHT VPC Stick WarBRD  {40CC3344-0000-0000-0000-504944564944}"/>
      <options type="joystick" instance="3" Product="LEFT VPC Stick WarBRD  {80CC3344-0000-0000-0000-504944564944}"/>
      <options type="joystick" instance="4" Product="VPC MongoosT-50CM3  {01943344-0000-0000-0000-504944564944}"/>
    </ActionProfiles></ActionMaps>""")
    matches = remap.match_devices(src, new_pc.devices)
    m = remap.mapping_from(matches)
    assert m == {1: 1, 2: 3, 3: None, 4: 2, 5: 4}
    out, stats = remap.apply(fixture_bytes("live_actionmaps.xml"), m, new_pc.devices)
    p = actionmaps.parse(out)
    assert stats["skipped"] == 2          # the vJoy bindings
    pitch = next(b for b in p.bindings if b.action == "v_pitch")
    assert pitch.input == "js2_y"         # right stick moved from js4 to js2
    lat = next(b for b in p.bindings if b.action == "v_strafe_lateral")
    assert lat.input == "js3_x"           # left stick moved from js2 to js3
    assert not any(b.input.startswith("js3_") and b.action in ("v_strafe_forward", "v_strafe_back") for b in p.bindings)
    left = p.device("joystick", 3)
    assert left.name == "LEFT VPC Stick WarBRD" and "flight_strafe_longitudinal" in left.curves
    inst = [d.instance for d in p.devices if d.kind == "joystick"]
    assert inst == sorted(inst) and len(inst) == len(set(inst)) == 8
    assert len(p.active) == 58


# ------------------------------------------------------------------ the player's own curves and dead zones (0.53.0)

def with_options(options: str, device: str = "") -> actionmaps.Device:
    """The left stick from a file with these options on it."""
    text = f'''<ActionMaps><ActionProfiles version="1" profileName="default">{device}
     <options type="joystick" instance="2" Product="LEFT VPC Stick WarBRD  {{80CC3344-0000-0000-0000-504944564944}}">{options}</options>
    </ActionProfiles></ActionMaps>'''
    return actionmaps.parse(text).device("joystick", 2)


def test_the_curves_of_the_left_stick():
    left = live().device("joystick", 2)
    assert set(left.shapes) == {"flight_move_strafe_lateral", "flight_strafe_longitudinal"} == set(left.curves)
    points = left.shapes["flight_strafe_longitudinal"]
    assert points[0] == [0, 0] and points[-1] == [1, 1] and points[1] == [.1265, .073] and points == sorted(points)
    assert not live().device("joystick", 4).shapes and not left.dead
    # What goes to 7Net with a backup is the same as before: the drawing needs this, the site does not.
    assert "shapes" not in str(actionmaps.summary(live())) and "dead" not in str(actionmaps.summary(live()))


def test_an_exponent_is_a_curve_and_a_straight_line_is_none():
    d = with_options('<flight_move_pitch exponent="2"/><flight_move_yaw exponent="1"/><flight_move_roll invert="1"/><flight_view exponent="nan"/>'
                     '<flight_aim><nonlinearity_curve><point in="0" out="0"/><point in="0.5" out="0.5"/><point in="1" out="1"/></nonlinearity_curve></flight_aim>')
    assert set(d.shapes) == {"flight_move_pitch"}
    assert dict(map(tuple, d.shapes["flight_move_pitch"]))[.5] == .25 and len(d.shapes["flight_move_pitch"]) == 21


def test_a_curve_that_makes_no_sense_is_left_out():
    d = with_options('<a><nonlinearity_curve><point in="x" out="0"/><point out="1"/></nonlinearity_curve></a><b exponent="-3"/><c exponent="0"/>'
                     '<e><nonlinearity_curve><point in="0" out="0"/><point in="2" out="9"/></nonlinearity_curve></e>')
    assert d.shapes == {}


def test_a_dead_zone_goes_by_the_name_of_the_joystick():
    zone = '<deviceoptions name="%s"><option input="x" deadzone="0.015"/><option input="y" deadzone="0"/><option input="rotz" saturation="0.9"/></deviceoptions>'
    assert with_options("", zone % "LEFT VPC Stick WarBRD  {80CC3344-0000-0000-0000-504944564944}").dead == {"x": .015}
    assert with_options("", zone % "RIGHT VPC Stick WarBRD  {40CC3344-0000-0000-0000-504944564944}").dead == {}
