"""killfeed.py: who took whom, from Game.log lines. The words are 7Net's (lib/kill-words.mjs)."""
from datetime import datetime, timezone

import pytest

from sevenhills_link import killfeed

ME, ME_ID = "PilotOne", "204100504470"
T0 = 1_800_000_000.0


class Rig:
    def __init__(self, card=None):
        self.now = T0
        self.sent = []
        self.card = card
        self.k = killfeed.KillFeed(lambda: ME, self._send, clock=lambda: self.now)
        # No threads in the tests: the question to 7Net is asked at once.
        self.k._ask = lambda ev: self.k._answer({**ev})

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
        """Each kill once, as it was first told."""
        first = {}
        for e in self.sent:
            first.setdefault(e["id"], e)
        return list(first.values())


def test_a_ship_you_destroyed():
    r = Rig({"player_id": "204000000077"})
    r.ship(ME, ME_ID)
    assert (r.sent[0]["kind"], r.sent[0]["how"], r.sent[0]["other"], r.sent[0]["ship"]) == ("win", "ship", None, "ANVL_Paladin")
    assert "204000000077" in r.k._me                             # 7Net knows my number
    assert r.sent[0]["other_id"] == "204000000002" and r.sent[0]["vehicle_id"] == "967804072736"


def test_disabled_then_destroyed_is_told_once():
    r = Rig()
    r.ship(ME, ME_ID, level="0] -> [1")
    r.ship(ME, ME_ID, level="1] -> [2")
    assert len(r.new) == 1


def test_your_own_ship_is_known_from_the_login_line():
    """0.60.1: a loss right after Link started was taken for somebody else's ship."""
    login = "<AccountLoginCharacterStatus_Character> Character: createdAt 1 - updatedAt 2 - geid {} - accountId 5 - name {} - state STATE_CURRENT"
    for name, told in ((ME, [("loss", "RaiderOne", True)]), ("PilotTwo", [])):
        r = Rig()
        r.line(login.format(ME_ID, name), ago=3600)
        r.ship("RaiderOne", "204000000009", owner=ME_ID, driver="0")
        assert [(e["kind"], e["other"], e["mine"]) for e in r.new] == told


def test_an_npc_ship_you_destroy_is_not_told():
    r = Rig()
    r.ship(ME, ME_ID, owner="0")
    assert not r.sent


def test_your_own_ship_by_a_player_and_by_an_npc():
    r = Rig()
    r.aboard(ME, ME_ID, vid="111111111111")                    # teaches my number
    r.ship("RaiderOne", "204000000009", owner=ME_ID)
    assert (r.new[-1]["kind"], r.new[-1]["other"], r.new[-1]["mine"], r.new[-1]["npc"]) == ("loss", "RaiderOne", True, False)
    r.ship("PU_Pilots-Human-Criminal-Pilot_967804079999", "967804079999", owner=ME_ID, vid="967804072737")
    assert r.sent[-1]["npc"] is True and r.sent[-1]["other"] is None


@pytest.mark.parametrize("killer,kid", [("none", "0"), ("ANVL_Paladin_967804072736", "967804072736"), ("GPI_Openable_Door", "5"), (ME, ME_ID)])
def test_nobody_took_it(killer, kid):
    r = Rig()
    r.aboard(ME, ME_ID, vid="111111111111")
    r.ship(killer, kid, owner=ME_ID)
    r.line(f"<[ActorState] Dead> [ACTOR STATE] Actor '{ME}' [{ME_ID}] ejected from zone 'OOC_Pyro_1' [1] to zone 'OOC_Pyro_1' [1]")
    r.wait(5)
    assert not r.sent                                          # and the death belongs to the crash


def test_a_ship_you_were_aboard():
    r = Rig()
    r.ship("RaiderOne", "204000000009")                         # somebody else's: nothing yet
    assert not r.sent
    r.now += 10
    r.aboard("PilotSix", "204000000002")
    r.aboard(ME, ME_ID)
    assert len(r.new) == 1 and r.new[0]["mine"] is False and r.new[0]["other"] == "RaiderOne"


def test_the_owner_named_later_is_sent_again_without_a_new_pop_up():
    r = Rig()
    r.ship(ME, ME_ID)
    r.now += 10
    r.aboard("PilotTwo", "204000000002")
    assert len(r.new) == 1 and [s["other"] for s in r.sent] == [None, "PilotTwo"] and r.sent[0]["id"] == r.sent[1]["id"]


def test_a_kill_on_foot_named_by_the_crime():
    r = Rig()
    r.crime()
    assert not r.sent                                           # waits a moment for a ship
    r.wait(4)
    assert (r.new[0]["kind"], r.new[0]["other"]) == ("win", "PilotTwo")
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
    assert [(e["kind"], e["other"]) for e in r.new] == [("loss", "RaiderOne")]


def test_a_death_the_game_does_not_explain_is_said_once():
    r = Rig()
    r.line(f"<AttachmentReceived> Player[{ME}] Attachment[body_01_noMagicPocket_42000000001, body_01, 42000000001] Status[persistent] Port[Body_ItemPort]")
    r.line(f"<[ActorState] Dead> [ACTOR STATE] Actor '{ME}' [{ME_ID}] ejected from zone 'OOC_Pyro_1' [1] to zone 'OOC_Pyro_1' [1]")
    r.wait(4)
    r.now += 27
    r.line("<Adding non kept item [CSCActorCorpseUtils::X]> Item 'body_01_noMagicPocket_42000000001 - Class(body_01)'")
    r.wait(4)
    assert [(e["kind"], e["other"]) for e in r.new] == [("died", None)]


def test_old_lines_teach_but_are_not_told():
    r = Rig()
    r.ship(ME, ME_ID, ago=3600)
    assert not r.sent and ME_ID in r.k._me


def test_7net_down_changes_nothing_here():
    r = Rig()
    r.k._send = lambda ev: (_ for _ in ()).throw(OSError("down"))
    r.ship(ME, ME_ID)
    assert r.k.count == 1
