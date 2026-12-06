"""Game log events from Game.log and logbackups (no network, no game). Handles are made up."""

import json
import os
import time

import pytest

from sevenhills_link import gamelog

T = "2026-12-05T22:16:25.004Z"
JOIN = f"<{T}> [Notice] <Join PU> address[1.2.3.4] port[64364] shard[pub_euw1b_13165946_360] locationId[-1] [Team_GameServices][GIM][Matchmaking]\n"
VD = (f"<{T}> [Notice] <Vehicle Destroyed> Vehicle 'ANVL_Paladin_967804072736' [967804072736] class 'ANVL_Paladin' "
      "(owner player [204100504470], driver [204100504470]) destroyed: reason [SelfDestruct] level [0] -> [2] flags [2022] "
      "killer 'PilotOne' [204000000001] authority [0] [Team_CGP4][Vehicle]\n")
ABOARD = (f"<{T}> [Notice] <CEntity::OnOwnerRemoved - unblock removal> Moving zone hosted child id = 204821712062 "
          "name = PilotTwo to unblock removal of parent id = 971097377283 name = RSI_Perseus_971097377283 into zone host id = 1 name = OOC_Stanton_2b_Daymar [Team_EntitySystemTech]\n")
ELEVATOR = (f"<{T}> [Notice] <CEntity::OnOwnerRemoved - unblock removal> Moving zone hosted child id = 204821712062 "
            "name = PilotTwo to unblock removal of parent id = 971097377283 name = StreamingSOC_elev_util into zone host id = 2 name = rs_ext [Team_EntitySystemTech]\n")
ITEM = (f"<{T}> [Notice] <CEntity::OnOwnerRemoved - Item> Force detaching ITEM id = 972730790619 name = "
        "AEGS_Sabre_SeatAccess_972730790619 to unblock removal of parent id = 972730796150 name = X_972730796150 [Team_EntitySystemTech]\n")
CORPSE = (f"<{T}> [Notice] <Adding non kept item [CSCActorCorpseUtils::PopulateItemPortForItemRecoveryEntitlement]> "
          "Item 'body_01_noMagicPocket_926248504674 - Class(body_01_noMagicPocket) - Context(x) - Socpak(y)' [Team_Inventory]\n")
NAV_KEEP = (f"<{T}> [Notice] <Player Selected Quantum Target - Local> [ItemNavigation][CL][1] | NOT AUTH | ANVL_Paladin_1[1]"
            "|CSCItemNavigation::OnPlayerSelectedQuantumTarget|Player has selected point OOC_Stanton_2b_Daymar as their destination [Team_CGP4][QuantumTravel]\n")
NAV_DROP = (f"<{T}> [Notice] <Player Requested Fuel> [ItemNavigation][CL][1] | NOT AUTH | ANVL_Paladin_1[1]"
            "|CSCItemNavigation::OnPlayerRequestFuelToQuantumTarget|fuel [Team_CGP4][QuantumTravel]\n")
CRIME = (f'<{T}> [Notice] <SHUDEvent_OnNotification> Added notification "Crime Committed: Destruction of Vehicle\n'
         f'<{T}> against PilotThree: " [20] to queue. New queue size: 1 [Team_CoreGameplayFeatures][Missions][Comms]\n'
         f'<{T}>    "Crime Committed: Destruction of Vehicle\n'
         f'<{T}> against PilotThree: " [20]\n')
NOTICE = f'<{T}> [Notice] <SHUDEvent_OnNotification> Added notification "Contract Complete: Protect Fuel Tanks: " [4] to queue. [Team_CoreGameplayFeatures][Missions][Comms]\n'
NOISE = f"<{T}> [Notice] <CPU Particle Limit reached> whatever [Team_VFX]\n"


def pick(text):
    p = gamelog.Picker()
    out = []
    for line in text.splitlines(keepends=True):
        out += p.feed(line)
    return out + p.close()


def test_kept_lines_lose_timestamp_tags_and_address():
    items = pick(JOIN + VD + NOISE)
    assert [i["raw"][:16] for i in items] == ["<Join PU> addres", "<Vehicle Destroy"]
    assert all(i["at"] == T for i in items)
    assert not any("[Team_" in i["raw"] for i in items)
    assert all(len(i["k"]) == 20 for i in items)


def test_same_body_dies_again_after_a_minute():
    later = CORPSE.replace("2026-12-05T22:16:25.004Z", "2026-12-05T22:16:40.000Z")
    much_later = CORPSE.replace("2026-12-05T22:16:25.004Z", "2026-12-05T22:43:51.000Z")
    items = pick(CORPSE + later + much_later)
    assert [i["at"] for i in items] == [T, "2026-12-05T22:43:51.000Z"]


def test_aboard_only_people_and_corpse_once():
    items = pick(ABOARD + ELEVATOR + ITEM + CORPSE + CORPSE)
    assert len(items) == 2
    assert "PilotTwo" in items[0]["raw"]
    assert "CSCActorCorpseUtils" in items[1]["raw"]


def test_navigation_only_targets_and_routes():
    items = pick(NAV_KEEP + NAV_DROP)
    assert len(items) == 1 and "OOC_Stanton_2b_Daymar" in items[0]["raw"]


def test_crime_joins_its_next_line_and_echo_is_dropped():
    items = pick(CRIME + NOTICE)
    assert len(items) == 2
    assert items[0]["raw"].startswith('<SHUDEvent_OnNotification> Added notification "Crime Committed: Destruction of Vehicle | against PilotThree:')
    assert items[1]["raw"].startswith('<SHUDEvent_OnNotification> Added notification "Contract Complete')


def test_same_line_same_key():
    assert pick(VD)[0]["k"] == pick(VD)[0]["k"]
    assert pick(VD)[0]["k"] != pick(JOIN)[0]["k"]


class Sent:
    def __init__(self):
        self.calls = []
        self.fail = None

    def __call__(self, live, sessions):
        if self.fail:
            raise self.fail
        self.calls.append((live, json.loads(json.dumps(sessions))))
        return {"added": sum(len(s["items"]) for s in sessions)}


@pytest.fixture
def game(tmp_path):
    live = tmp_path / "LIVE"
    (live / "logbackups").mkdir(parents=True)
    return live


def watcher(game, tmp_path, sent, linked=True):
    w = gamelog.Watcher(send=sent, folder=lambda: game, ready=lambda: linked, state_path=tmp_path / "gamelog.json")
    w.set_enabled(True)
    return w


def run(w, start=1000.0, rounds=6, step=3.0):
    now = start
    for _ in range(rounds):
        w.tick(now)
        now += step
    return now


def test_reads_current_log_backups_and_skips_old_files(game, tmp_path):
    (game / "Game.log").write_text(JOIN + VD)
    (game / "logbackups" / "recent.log").write_text(JOIN + NOTICE)
    old = game / "logbackups" / "old.log"
    old.write_text(JOIN + VD)
    t = time.time() - 40 * 86400
    os.utime(old, (t, t))
    sent = Sent()
    w = watcher(game, tmp_path, sent)
    run(w)
    raws = [i["raw"][:12] for _, s in sent.calls for x in s for i in x["items"]]
    assert sorted(raws) == sorted(["<Join PU> ad", "<Vehicle Des", "<Join PU> ad", "<SHUDEvent_O"])
    assert all(live is False for live, _ in sent.calls)
    # Sent files are remembered: a restart does not send them again.
    sent2 = Sent()
    run(watcher(game, tmp_path, sent2))
    assert [c for c in sent2.calls if any("Contract" in i["raw"] for x in c[1] for i in x["items"])] == []


def test_new_lines_go_live_after_the_wait(game, tmp_path):
    (game / "Game.log").write_text(JOIN)
    sent = Sent()
    w = watcher(game, tmp_path, sent)
    now = run(w)
    with open(game / "Game.log", "a") as f:
        f.write(VD)
    w.tick(now)
    assert not any(live for live, _ in sent.calls)
    run(w, start=now + gamelog.LIVE_WAIT + 1, rounds=2)
    live = [s for l, s in sent.calls if l]
    assert len(live) == 1 and "Vehicle Destroyed" in live[0][0]["items"][0]["raw"]


def test_failed_send_is_retried(game, tmp_path):
    (game / "Game.log").write_text(JOIN)
    sent = Sent()
    sent.fail = RuntimeError("offline")
    w = watcher(game, tmp_path, sent)
    now = run(w, rounds=3)
    assert w.status()["state"] == "error"
    sent.fail = None
    run(w, start=now + gamelog.RETRY_AFTER + 1, rounds=3)
    assert sent.calls and w.status()["state"] == "watching"


def test_off_sends_nothing(game, tmp_path):
    (game / "Game.log").write_text(JOIN)
    sent = Sent()
    w = watcher(game, tmp_path, sent)
    w.set_enabled(False)
    run(w)
    assert sent.calls == [] and w.status()["state"] == "off"
