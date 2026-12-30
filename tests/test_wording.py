"""A game in another language, and names with a language pack's tags (wording.py, contracts.py)."""
import json

from sevenhills_link import blueprints, contracts, gamelog
from sevenhills_link.wording import Words

SPANISH = "\ufeff" + "\n".join([
    "other_key=%s",
    "crafting_hud_notification_received_blueprint,P=Plano recibido: %s",
    "mobiGlas_ui_MissionEvent_Activated=Contrato aceptado:  %s",
    "mobiGlas_ui_MissionEvent_Complete=Contrato completado: %s",
    "mobiGlas_ui_ObjectiveEvent_Activated=Nuevo objetivo: %s",
    "text_UEC_reward_text=Has recibido %i aUEC",
    "hud_law_EnteredJurisdiction,P=Has entrado en la jurisdicción de %ls",
    "hud_enter_green_zone=%s",
]) + "\n"


def notice(text, at="2026-12-30T10:00:00.000Z", n=3):
    return f'<{at}> [Notice] <SHUDEvent_OnNotification> Added notification "{text}: " [{n}] to queue. New queue size: 1\n'


def game(tmp_path, text=SPANISH, folder="Data/Localization/spanish_(spain)"):
    live = tmp_path / "LIVE"
    d = live / folder
    d.mkdir(parents=True)
    (d / "global.ini").write_text(text, encoding="utf-8")
    return live


def test_notices_come_out_in_english(tmp_path):
    w = Words(game(tmp_path))
    assert '"Received Blueprint: Arclight Pistol: " [3]' in w.english(notice("Plano recibido: Arclight Pistol"))
    assert '"Entered Hurston Dynamics Jurisdiction: " [3]' in w.english(notice("Has entrado en la jurisdicción de Hurston Dynamics"))
    assert '"Awarded 23,500 aUEC: "' in w.english(notice("Has recibido 23,500 aUEC"))


def test_everything_else_is_left_as_it_was(tmp_path):
    w = Words(game(tmp_path))
    for line in (notice("Algo muy distinto"), notice("Received Blueprint: X"), "<2026-12-30T10:00:00.000Z> Plano recibido: X\n"):
        assert w.english(line) == line


def test_an_english_game_has_nothing_to_do(tmp_path):
    w = Words(game(tmp_path, "mobiGlas_ui_MissionEvent_Activated=Contract Accepted:  %s\n", "data/localization/english"))
    assert not w.active
    assert not Words(tmp_path / "nothing").active


def test_blueprints_are_found_and_old_logs_read_again_once(tmp_path):
    live = game(tmp_path)
    (live / "logbackups").mkdir()
    old = live / "logbackups" / "old.log"
    old.write_text(notice("Plano recibido: Old Rifle"), encoding="utf-8")
    (live / "Game.log").write_text("", encoding="utf-8")
    st = old.stat()
    state = tmp_path / "blueprints.json"
    state.write_text(json.dumps({"read": {"old.log": [st.st_size, int(st.st_mtime)]}}))   # read by an older Link
    sent = []

    def run():
        w = blueprints.Watcher(send=lambda is_live, s: sent.append((is_live, s)) or {"added": 1}, folder=lambda: live,
                               ready=lambda: True, state_path=state)
        w.set_enabled(True)
        for t in range(0, 60, 5):
            w.tick(1000.0 + t)
        return w

    w = run()
    assert [i["raw"].split('"')[0] for _, s in sent for x in s for i in x["items"]] == ["Received Blueprint: Old Rifle: "]
    with open(live / "Game.log", "a", encoding="utf-8") as f:
        f.write(notice("Plano recibido: New Pistol"))
    w.tick(2000.0)
    w.tick(2010.0)
    assert sent[-1][0] is True and "Received Blueprint: New Pistol" in sent[-1][1][0]["items"][0]["raw"]
    n = len(sent)
    (live / "Game.log").write_text("", encoding="utf-8")
    run()
    assert len(sent) == n


def test_game_log_events_go_in_english_with_the_same_key(tmp_path):
    line = notice("Contrato aceptado: Llevar carga")
    plain, worded = gamelog.Picker().feed(line)[0], gamelog.Picker(Words(game(tmp_path))).feed(line)[0]
    assert "Contract Accepted: Llevar carga" in worded["raw"]
    assert worded["k"] == plain["k"]


def test_contract_card_in_spanish(tmp_path):
    w, c = Words(game(tmp_path)), contracts.Contracts()
    for t in ("Contrato aceptado: (XP +200) Llevar carga", "Nuevo objetivo: Recoge la carga", "Contrato completado: Llevar carga"):
        c.feed(w.english(notice(t)))
    s = c._list
    assert [(x["name"], x["status"]) for x in s] == [("Llevar carga", "complete")]
    assert s[0]["objectives"][0]["text"] == "Recoge la carga"


def test_pack_tags_are_taken_off_the_contract():
    for name in ("(XP +200) Protect Tanks", "<EM4>(XP +500/1000/2000)</EM4> (BP) Protect Tanks", "[BP] Protect Tanks", "[BP?] Protect Tanks",
                 "Protect Tanks (XP +250-4000) (BP)", "[BP Complete] Protect Tanks", "Protect Tanks [RS 4,270]"):
        c = contracts.Contracts()
        c.feed(notice("Contract Accepted: " + name))
        assert c._list[0]["name"] == "Protect Tanks", name
    c = contracts.Contracts()
    c.feed(notice("Contract Accepted: Ambush [Hard] (Pyro)"))
    assert c._list[0]["name"] == "Ambush [Hard] (Pyro)"
