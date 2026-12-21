"""0.43.0: the loadout from Game.log for Edge's On foot tab (lines as in Costas's LIVE logs, 2026-12-20/21)."""

from sevenhills_link import loadout
from sevenhills_link.loadout import Loadout

ME = "TheBanjolorian"


def att(ts: str, cls: str, item_id: str, port: str, player: str = ME) -> str:
    return (f"<{ts}.413Z> [Notice] <AttachmentReceived> Player[{player}] Attachment[{cls}_{item_id}, {cls}, {item_id}] "
            f"Status[persistent] Port[{port}] Elapsed[0.000089] [Team_CoreGameplayFeatures][Inventory]")


def spawn(lo: Loadout, ts: str = "2026-12-20T15:16:58") -> None:
    for cls, iid, port in [
        ("body_01_noMagicPocket", "204710975110", "Body_ItemPort"),
        ("rsi_odyssey_undersuit_01_01_01", "1003357990001", "Armor_Undersuit"),
        ("cds_armor_heavy_core_01_01_01", "1003357990002", "Armor_Torso"),
        ("cds_armor_heavy_arms_01_01_01", "1003357990003", "Armor_Arms"),
        ("cds_armor_heavy_legs_01_01_01", "1003357990005", "Armor_Legs"),
        ("rrs_specialist_heavy_helmet_03_01_01", "1003357990032", "Armor_Helmet"),
        ("rrs_combat_heavy_backpack_03_01_01", "1003357990024", "backpack"),
        ("klwe_rifle_energy_01", "1003357990025", "wep_stocked_3"),
        ("crlf_medgun_01", "1003357990004", "wep_sidearm"),
        ("grin_multitool_01_blue_white01", "1003357990006", "utility_attach_1"),
        ("klwe_rifle_energy_01_mag", "1003357990010", "magazine_attach_1"),
        ("klwe_rifle_energy_01_mag", "1003357990011", "magazine_attach_2"),
        ("klwe_rifle_energy_01_mag", "1003357990012", "magazine_attach"),     # loaded in the gun: not a spare
        ("ksar_gren_frag_01", "1003357990013", "grenade_attach_1"),
        ("ksar_gren_frag_01", "1003357990014", "grenade_attach_2"),
        ("crlf_consumable_healing_01", "1003357990015", "medPen_attach_1"),
        ("crlf_consumable_healing_01", "1003357990016", "oxyPen_attach_1"),
        ("klwe_optics_tsco_x2", "1003357990017", "optics_attach"),
    ]:
        lo.feed(att(ts, cls, iid, port))


def pockets(s: dict) -> dict:
    return {(p["kind"], p["class"]): p["n"] for p in s["pockets"]}


def test_spawn_fills_slots_and_pockets():
    lo = Loadout()
    assert lo.snapshot() is None
    spawn(lo)
    s = lo.snapshot(now=lo._last_ts)
    assert s["slots"] == {
        "undersuit": "rsi_odyssey_undersuit_01_01_01", "torso": "cds_armor_heavy_core_01_01_01",
        "arms": "cds_armor_heavy_arms_01_01_01", "legs": "cds_armor_heavy_legs_01_01_01",
        "helmet": "rrs_specialist_heavy_helmet_03_01_01", "backpack": "rrs_combat_heavy_backpack_03_01_01",
        "back3": "klwe_rifle_energy_01", "sidearm": "crlf_medgun_01", "utility1": "grin_multitool_01_blue_white01",
    }
    assert s["helmet"] == "on"
    assert pockets(s) == {("mag", "klwe_rifle_energy_01_mag"): 2, ("grenade", "ksar_gren_frag_01"): 2,
                          ("pen", "crlf_consumable_healing_01"): 2}
    assert s["at"] == "2026-12-20T15:16:58Z"
    assert "1003357990025" not in str(s)          # no ids leave the PC


def test_draw_and_holster_keep_the_id():
    lo = Loadout()
    spawn(lo)
    lo.feed(att("2026-12-20T17:47:14", "klwe_rifle_energy_01", "1003357990025", "weapon_attach_hand_right"))
    s = lo.snapshot(now=lo._last_ts)
    assert s["slots"]["hand"] == "klwe_rifle_energy_01" and "back3" not in s["slots"]
    lo.feed(att("2026-12-20T17:47:17", "klwe_rifle_energy_01", "1003357990025", "wep_stocked_3"))
    s = lo.snapshot(now=lo._last_ts)
    assert s["slots"]["back3"] == "klwe_rifle_energy_01" and "hand" not in s["slots"]


def test_helmet_off_to_hip_and_on_again():
    lo = Loadout()
    spawn(lo)
    lo.feed(att("2026-12-20T15:42:23", "rrs_specialist_heavy_helmet_03_01_01", "1003357990032", "weapon_attach_hand_left"))
    assert lo.snapshot(now=lo._last_ts)["helmet"] == "swapping"
    lo.feed(att("2026-12-20T15:42:26", "rrs_specialist_heavy_helmet_03_01_01", "1003357990032", "helmethook_attach"))
    s = lo.snapshot(now=lo._last_ts)
    assert s["helmet"] == "hip" and s["slots"]["helmet_hook"].startswith("rrs_specialist") and "helmet" not in s["slots"]
    lo.feed(att("2026-12-20T15:43:08", "rrs_specialist_heavy_helmet_03_01_01", "1003357990032", "weapon_attach_hand_left"))
    lo.feed(att("2026-12-20T15:43:10", "rrs_specialist_heavy_helmet_03_01_01", "1003357990032", "Armor_Helmet"))
    assert lo.snapshot(now=lo._last_ts)["helmet"] == "on"


def test_grenade_and_pen_leave_the_pocket_and_the_hand():
    lo = Loadout()
    spawn(lo)
    lo.feed(att("2026-12-20T21:07:10", "ksar_gren_frag_01", "1003357990013", "weapon_attach_hand_right"))
    s = lo.snapshot(now=lo._last_ts)
    assert pockets(s)[("grenade", "ksar_gren_frag_01")] == 1
    assert s["slots"]["hand"] == "ksar_gren_frag_01"
    # Thrown: no line. Gone from the hand after a while.
    s = lo.snapshot(now=lo._last_ts + loadout.HAND_USED_S + 1)
    assert "hand" not in s["slots"]
    # A pen from the oxyPen slot.
    lo.feed(att("2026-12-20T21:08:00", "crlf_consumable_healing_01", "1003357990016", "weapon_attach_hand_right"))
    assert pockets(lo.snapshot(now=lo._last_ts))[("pen", "crlf_consumable_healing_01")] == 1


def test_reload_moves_a_spare_into_the_gun():
    lo = Loadout()
    spawn(lo)
    lo.feed(att("2026-12-20T21:10:00", "klwe_rifle_energy_01_mag", "1003357990010", "magazine_attach"))
    assert pockets(lo.snapshot(now=lo._last_ts))[("mag", "klwe_rifle_energy_01_mag")] == 1


def test_stored_and_unstowed():
    lo = Loadout()
    spawn(lo)
    lo.feed(att("2026-12-21T01:22:57", "none_rifle_multi_01_store01", "990940550917", "inventory_pocket"))
    assert "hand" not in lo.snapshot(now=lo._last_ts)["slots"]
    lo.feed(att("2026-12-21T01:22:58", "none_rifle_multi_01_store01", "990940550917", "weapon_attach_hand_right"))
    assert lo.snapshot(now=lo._last_ts)["slots"]["hand"] == "none_rifle_multi_01_store01"
    lo.feed(att("2026-12-21T01:23:03", "none_rifle_multi_01_store01", "990940550917", "wep_stocked_2"))
    assert lo.snapshot(now=lo._last_ts)["slots"]["back2"] == "none_rifle_multi_01_store01"
    lo.feed("<2026-12-21T01:24:30.100Z> [Notice] <StoreItem> Request[99] store 'none_rifle_multi_01_store01_990940550917' "
            "[990940550917] by 'TheBanjolorian' [204710975110] To Inventory[INVALID] Class[none_rifle_multi_01_store01] "
            "Rank[x] ItemsCount[644] [Team_CoreGameplayFeatures][Inventory]")
    assert "back2" not in lo.snapshot(now=lo._last_ts)["slots"]
    lo.feed(att("2026-12-21T01:25:00", "none_rifle_multi_01_store01", "990940550918", "wep_stocked_2"))
    lo.feed("<2026-12-21T01:26:00.751Z> [Notice] <OnInventoryStoreItem> Entity[none_rifle_multi_01_store01_990940550918 - "
            "Class(none_rifle_multi_01_store01) - Context(Streamable Runtime-spawned) - Socpak()] Inventory[0:ClientOnly:1] "
            "[Team_CoreGameplayFeatures][Inventory]")
    assert "back2" not in lo.snapshot(now=lo._last_ts)["slots"]


def test_one_item_per_slot_and_other_players():
    lo = Loadout()
    spawn(lo)
    lo.feed(att("2026-12-20T18:00:00", "klwe_pistol_energy_01", "200000000224", "wep_sidearm"))
    assert lo.snapshot(now=lo._last_ts)["slots"]["sidearm"] == "klwe_pistol_energy_01"
    lo.feed(att("2026-12-20T18:00:01", "behr_rifle_ballistic_01", "555", "wep_stocked_2", player="SomeoneElse"))
    assert "back2" not in lo.snapshot(now=lo._last_ts)["slots"]


def test_death_and_respawn_start_over():
    lo = Loadout()
    spawn(lo)
    lo.feed("<2026-12-20T19:00:00.000Z> [Notice] <[ActorState] Dead> [ACTOR STATE][SSCActorStateCVars::LogActorState] "
            "Player 'TheBanjolorian' [204710975110] Actor 'TheBanjolorian' [204710975110] ejected from zone")
    assert lo.snapshot() is None
    # A new body: only the new burst counts.
    lo.feed(att("2026-12-20T19:02:00", "rsi_odyssey_undersuit_01_01_01", "777", "Armor_Undersuit"))
    lo.feed(att("2026-12-20T19:02:00", "body_01_noMagicPocket", "204710975999", "Body_ItemPort"))
    assert lo.snapshot(now=lo._last_ts)["slots"] == {"undersuit": "rsi_odyssey_undersuit_01_01_01"}


def test_respawn_without_a_death_line_forgets_the_old_body():
    lo = Loadout()
    spawn(lo)
    lo.feed(att("2026-12-20T21:22:53", "body_01_noMagicPocket", "204710975555", "Body_ItemPort"))
    lo.feed(att("2026-12-20T21:22:53", "cds_armor_heavy_core_01_01_01", "888", "Armor_Torso"))
    s = lo.snapshot(now=lo._last_ts)
    assert s["slots"] == {"torso": "cds_armor_heavy_core_01_01_01"} and s["pockets"] == []


def test_new_log_resets():
    lo = Loadout()
    spawn(lo)
    lo.on_new_log()
    assert lo.snapshot() is None


def test_slot_names():
    assert loadout.slot_of("wep_stocked_2") == "back2"
    assert loadout.slot_of("utility_attach_2") == "utility2"
    assert loadout.slot_of("magazine_attach_3") is None and loadout.pocket_of("magazine_attach_3") == "mag"
    assert loadout.pocket_of("magazine_attach") is None
    assert loadout.slot_of("inventory_pocket") is None
