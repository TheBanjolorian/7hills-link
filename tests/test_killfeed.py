"""killfeed.py: SPLASH and DESTROYED from Game.log lines, and the big picture of overlay.py."""
from datetime import datetime, timezone

import pytest

from sevenhills_link import killfeed, overlay

ME, ME_ID = "PilotOne", "204100504470"
T0 = 1_800_000_000.0


class Rig:
    def __init__(self, card=None):
        self.now = T0
        self.shown, self.sent = [], []
        self.card = card
        self.k = killfeed.KillFeed(lambda: ME, lambda key, v, new: self.shown.append((key, v, new)), self._send, clock=lambda: self.now)
        # No threads in the tests: the question to 7Net is asked at once.
        self.k._ask = lambda ev: self.k._answer(dict(ev), {**ev})

    def _send(self, ev):
        self.sent.append(ev)
        return self.card

    def line(self, text, ago=0.0):
        at = datetime.fromtimestamp(self.now - ago, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        self.k.feed(f"<{at}> [Notice] {text} [Team_X][Y]\n")

    def ship(self, killer, kid, owner="204000000002", vid="967804072736", cls="ANVL_Paladin", level="0] -> [2", driver=None, ago=0.0):
        self.line(f"<Vehicle Destroyed> Vehicle '{cls}_{vid}' [{vid}] class '{cls}' (owner player [{owner}], driver [{driver or owner}]) destroyed: "
                  f"reason [Combat] level [{level}] flags [2022] killer '{killer}' [{kid}] authority [0]", ago)

    def aboard(self, name, pid, vid="967804072736"):
        self.line(f"<CEntity::OnOwnerRemoved - unblock removal> Moving zone hosted child id = {pid} name = {name} to unblock removal of parent id = {vid} "
                  f"name = ANVL_Paladin_{vid} into zone host id = 1 name = OOC_Stanton_2b_Daymar")

    def notice(self, text):
        self.line(f'<SHUDEvent_OnNotification> Added notification "{text}" [7]')

    def crime(self, name="PilotTwo"):
        """The game writes the name on a line of its own."""
        at = datetime.fromtimestamp(self.now, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        self.k.feed(f'<{at}> [Notice] <SHUDEvent_OnNotification> Added notification "Crime Committed: Homicide: \n')
        self.k.feed(f'<{at}> against {name}: " [7] to queue. New queue size: 1 [Team_X][Y]\n')

    def wait(self, s):
        self.now += s
        self.k.tick()

    @property
    def new(self):
        return [v for _, v, fresh in self.shown if fresh]


def test_splash_first_from_the_log_then_with_the_org():
    r = Rig({"other": "PilotTwo", "org": {"symbol": "WXYZ", "name": "Example Traders"}, "player_id": ME_ID})
    r.ship(ME, ME_ID)
    assert r.shown[0][1] == {"word": "SPLASH", "line": "You destroyed a Paladin", "org": None, "tone": "green", "text": "Player · owner not named by the game yet"}
    key, v, new = r.shown[1]
    assert key == r.shown[0][0] and not new
    assert (v["line"], v["org"], v["text"]) == ("You destroyed PilotTwo", "WXYZ", "Player · Example Traders · Paladin")
    assert r.sent[0]["other_id"] == "204000000002" and r.sent[0]["vehicle_id"] == "967804072736"


def test_disabled_then_destroyed_is_said_once():
    r = Rig()
    r.ship(ME, ME_ID, level="0] -> [1")
    r.ship(ME, ME_ID, level="1] -> [2")
    assert len(r.new) == 1


def test_an_npc_ship_you_destroy_does_not_show():
    r = Rig()
    r.ship(ME, ME_ID, owner="0")
    assert not r.shown and not r.sent


def test_your_own_ship_by_a_player_and_by_an_npc():
    r = Rig()
    r.aboard(ME, ME_ID, vid="111111111111")                    # teaches my number
    r.ship("RaiderOne", "204000000009", owner=ME_ID)
    assert r.new[-1]["word"] == "DESTROYED" and r.new[-1]["line"] == "by RaiderOne" and r.new[-1]["text"] == "Player · your Paladin"
    r.ship("PU_Pilots-Human-Criminal-Pilot_967804079999", "967804079999", owner=ME_ID, vid="967804072737")
    assert (r.new[-1]["line"], r.new[-1]["text"]) == ("by an NPC", "Your Paladin")
    assert r.sent[-1]["npc"] is True and r.sent[-1]["other"] is None


@pytest.mark.parametrize("killer,kid", [("none", "0"), ("ANVL_Paladin_967804072736", "967804072736"), ("GPI_Openable_Door", "5"), (ME, ME_ID)])
def test_nobody_took_it(killer, kid):
    r = Rig()
    r.aboard(ME, ME_ID, vid="111111111111")
    r.ship(killer, kid, owner=ME_ID)
    r.line(f"<[ActorState] Dead> [ACTOR STATE] Actor '{ME}' [{ME_ID}] ejected from zone 'OOC_Pyro_1' [1] to zone 'OOC_Pyro_1' [1]")
    r.wait(5)
    assert not r.shown                                          # and the death belongs to the crash


def test_a_ship_you_were_aboard():
    r = Rig()
    r.ship("RaiderOne", "204000000009")                         # somebody else's: nothing yet
    assert not r.shown
    r.now += 10
    r.aboard("PilotSix", "204000000002")
    r.aboard(ME, ME_ID)
    assert len(r.new) == 1 and r.new[0]["text"] == "Player · the Paladin you were aboard"


def test_the_owner_named_later_is_sent_again_without_a_new_pop_up():
    r = Rig()
    r.ship(ME, ME_ID)
    r.now += 10
    r.aboard("PilotTwo", "204000000002")
    assert len(r.new) == 1 and [s["other"] for s in r.sent] == [None, "PilotTwo"] and r.sent[0]["id"] == r.sent[1]["id"]


def test_a_kill_on_foot_named_by_the_crime():
    r = Rig()
    r.crime()
    assert not r.shown                                           # waits a moment for a ship
    r.wait(4)
    assert r.new[0]["line"] == "You killed PilotTwo" and r.new[0]["text"] == "Player · on foot"
    assert r.sent[0]["how"] == "foot"


def test_the_crime_for_a_pilot_is_not_a_second_kill_and_names_the_ship():
    r = Rig()
    r.ship(ME, ME_ID)
    r.crime()
    r.wait(4)
    assert len(r.new) == 1 and r.sent[-1]["other"] == "PilotTwo"
    assert "204000000002" not in r.k.ids                         # a guess is never the number's name
    r.aboard("RealOwner", "204000000002")
    assert r.sent[-1]["other"] == "RealOwner"


def test_killed_on_foot_by_a_player_is_one_death():
    r = Rig()
    r.line(f"<[ActorState] Dead> [ACTOR STATE] Actor '{ME}' [{ME_ID}] ejected from zone 'OOC_Pyro_1' [1] to zone 'OOC_Pyro_1' [1]")
    r.notice("RaiderOne committed Murder against you: ")
    r.wait(4)
    assert [v["line"] for v in r.new] == ["by RaiderOne"] and r.new[0]["word"] == "KILLED"


def test_a_death_the_game_does_not_explain_is_said_once():
    r = Rig()
    r.line(f"<AttachmentReceived> Player[{ME}] Attachment[body_01_noMagicPocket_42000000001, body_01, 42000000001] Status[persistent] Port[Body_ItemPort]")
    r.line(f"<[ActorState] Dead> [ACTOR STATE] Actor '{ME}' [{ME_ID}] ejected from zone 'OOC_Pyro_1' [1] to zone 'OOC_Pyro_1' [1]")
    r.wait(4)
    r.now += 27
    r.line("<Adding non kept item [CSCActorCorpseUtils::X]> Item 'body_01_noMagicPocket_42000000001 - Class(body_01)'")
    r.wait(4)
    assert [v["line"] for v in r.new] == ["The game does not say who"]


def test_old_lines_teach_but_do_not_show():
    r = Rig()
    r.ship(ME, ME_ID, ago=3600)
    assert not r.shown and ME_ID in r.k._me


def test_blue_on_blue_does_not_say_splash():
    r = Rig({"other": "WingmanSix", "org": {"symbol": "7HILLS"}, "ours": True})
    r.ship(ME, ME_ID)
    assert r.shown[-1][1] == {"word": "BLUE ON BLUE", "line": "WingmanSix", "org": "7HILLS", "tone": "blue", "text": "You destroyed their Paladin"}


def test_7net_down_leaves_the_pop_up():
    r = Rig()
    r.k._send = lambda ev: (_ for _ in ()).throw(OSError("down"))
    r.ship(ME, ME_ID)
    assert len(r.shown) == 1


# ------------------------------------------------------------------ the big picture

def test_the_big_picture_fits_any_name():
    for b in ({"word": "SPLASH", "line": "You destroyed PilotTwo", "org": "WXYZ", "text": "Player", "tone": "green"},
              {"word": "BLUE ON BLUE", "line": "x" * 200, "org": "ABCDEFGHIJ", "text": "y" * 300, "tone": "nope"}):
        img = overlay.big_picture(overlay.clean_big(b), 1.0)
        assert img.size == (overlay.BIG_W, 290)
        assert img.getpixel((2, 145))[3] < 20                    # fades out to the sides
    assert overlay.clean_big({"word": ""}) is None


def test_premultiplied_is_bgra():
    from PIL import Image
    img = Image.new("RGBA", (1, 1), (200, 100, 50, 128))
    b, g, r, a = overlay.premultiplied(img)
    assert (a, abs(b - 25) <= 1, abs(g - 50) <= 1, abs(r - 100) <= 1) == (128, True, True, True)


def test_the_big_one_goes_by_itself_and_a_small_line_waits():
    s = overlay.Showing()
    big = {"big": "a", "new": True, "seconds": 2.5, "word": "SPLASH"}
    s.add(big, 0.0)
    assert s.step(0.0, True)[0] == "paint"
    assert s.step(0.1, True) == ("fade", 128)
    s.add({"title": "SOS", "seconds": 6.0}, 0.5)
    s.add({**big, "new": False, "org": "WXYZ"}, 1.0)
    assert s.step(1.0, True) == ("paint", 255) and s.now["org"] == "WXYZ"
    assert s.step(2.6, True)[0] == "paint" and s.now["title"] == "SOS"
    s.add({**big, "new": False}, 3.0)
    assert s.now["title"] == "SOS"                               # an answer never brings it back
    assert s.step(9.0, True) == ("hide", 0) and s.step(9.1, True) == (None, 0)


def test_the_switch():
    b = overlay.Banner(lambda: True, lambda: False)
    assert "off" in b.big("a", {"word": "SPLASH"})["error"]
