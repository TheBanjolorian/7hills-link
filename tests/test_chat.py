import wave

from sevenhills_link import api, chat, tones


class FakeApi:
    def __init__(self):
        self.chats = [{"id": "party:p1", "type": "party", "label": "Party", "sub": "Bunker run", "unread": 0}]
        self.friends = {"friends": [{"id": "f1", "name": "Juno", "unread": 0}], "groups": [{"id": "g1", "name": "Mining crew", "unread": 0}]}
        self.msgs = [{"id": "m1", "mine": False, "from": "Kestrel", "body": "Going in", "at": "2026-12-08T21:06:00Z"}]
        self.sent = []
        self.asks = []
        self.answered = []
        self.friends_error = None
        self.patched = []
        self.patch_error = None

    def get_chats(self, token):
        return {"chats": self.chats}

    def get_friends(self, token):
        if self.friends_error:
            raise self.friends_error
        return self.friends

    def chat_messages(self, token, kind, chat_id):
        return {"messages": self.msgs}

    def set_presence(self, token, status, dnd=None):
        self.presence = (status, dnd)
        return {"status": status, "until": "2026-12-11T11:00:00Z" if dnd == "1h" else None}

    def friend_patch(self, token, friend_id, body):
        if self.patch_error:
            raise self.patch_error
        self.patched.append((friend_id, body))
        return {"ok": True}

    def chat_send(self, token, kind, chat_id, body):
        self.sent.append((kind, chat_id, body))
        return {"ok": True}

    def dispatch_asks(self, token):
        return {"asks": self.asks}

    def dispatch_answer(self, token, sos_id, answer):
        self.answered.append((sos_id, answer))
        return {"ok": True}


def make(fake=None, token="7hl_x"):
    fake = fake or FakeApi()
    rings = []
    c = chat.Chats(token=lambda: token, on_new=lambda: rings.append(1), calls=fake)
    return c, fake, rings


def test_lists_party_groups_and_friends_with_keys():
    c, fake, rings = make()
    c.tick(now=100.0)
    s = c.status()
    assert [x["key"] for x in s["channels"]] == ["party:p1", "group:g1", "friend:f1"]
    assert s["unread"] == 0 and rings == []


def test_a_tone_only_when_unread_grows_and_not_on_the_first_look():
    c, fake, rings = make()
    fake.chats[0]["unread"] = 2
    c.tick(now=100.0)
    assert rings == [] and c.status()["unread"] == 2         # what was unread at start stays quiet
    c.tick(now=110.0)
    assert rings == []                                         # not due yet
    fake.friends["friends"][0]["unread"] = 1
    c.tick(now=121.0)
    assert rings == [1]
    c.set_notify(False)
    fake.friends["friends"][0]["unread"] = 3
    c.tick(now=142.0)
    assert rings == [1]


def test_open_reads_sends_and_counts_the_open_chat_as_read():
    c, fake, rings = make()
    fake.chats[0]["unread"] = 3
    c.tick(now=100.0)
    assert c.open_chat("nope") == {"error": "That chat is not open to you now."}
    assert c.open_chat("party:p1") == {"ok": True}
    c.tick(now=101.0)
    s = c.status()
    assert s["open"]["key"] == "party:p1" and s["messages"][0]["body"] == "Going in" and s["unread"] == 0
    assert c.send("   ") == {"error": "Write a message first."}
    assert c.send(" On my way ") == {"ok": True}
    assert fake.sent == [("comms", "party:p1", "On my way")]
    c.open_chat("friend:f1")
    c.send("hi")
    assert fake.sent[-1] == ("friend", "f1", "hi")
    c.open_chat("group:g1")
    c.send("yo")
    assert fake.sent[-1] == ("group", "g1", "yo")


def test_a_chat_you_left_closes_and_no_friends_for_the_rank_is_not_an_error():
    c, fake, rings = make()
    c.tick(now=100.0)
    c.open_chat("party:p1")
    fake.chats = []
    fake.friends_error = api.ApiError(403, "Friends are not open to your rank")
    c.tick(now=121.0)
    s = c.status()
    assert s["open"] is None and s["channels"] == [] and s["error"] is None


def test_unlinked_shows_nothing():
    c, fake, rings = make(token=None)
    c.tick(now=100.0)
    assert c.status()["channels"] == []


def test_dispatch_rings_once_per_ask_and_again_when_asked_again():
    fake, rings = FakeApi(), []
    d = chat.Dispatch(token=lambda: "7hl_x", on_ask=lambda: rings.append(1), calls=fake)
    d.tick(now=100.0)
    assert d.status()["asks"] == [] and rings == []
    fake.asks = [{"id": "a1", "sos_id": "s1", "status": "asked", "ask_count": 1, "name": "Kestrel", "level": "SOS", "needs": ["Medical"], "where": "Daymar"}]
    d.tick(now=121.0)
    d.tick(now=142.0)
    assert rings == [1]
    fake.asks[0]["ask_count"] = 2
    d.tick(now=163.0)
    assert rings == [1, 1]
    assert d.answer("s1", "maybe") == {"error": "Answer Coming or Can't."}
    assert d.answer("s1", "coming") == {"ok": True}
    assert fake.answered == [("s1", "coming")] and d.status()["asks"][0]["status"] == "coming"
    fake.asks = [{**fake.asks[0], "status": "coming"}]
    d.tick(now=200.0)
    assert rings == [1, 1]                                   # an answered ask does not ring


def test_tones_are_short_wav_files(tmp_path):
    for name in ("chat", "dispatch"):
        path, seconds = tones.tone_file(name, tmp_path)
        with wave.open(str(path), "rb") as w:
            assert w.getnchannels() == 1 and w.getsampwidth() == 2 and w.getframerate() == tones.RATE
            assert abs(w.getnframes() / w.getframerate() - seconds) < 0.01
        assert 0.1 < seconds < 1.0


def test_a_shared_waypoint_comes_through_as_a_share():
    c, fake, rings = make()
    sid = "11111111-2222-4333-8444-555555555555"
    fake.msgs = [{"id": "m2", "mine": False, "from": "Kestrel", "body": "Shared a waypoint: Kudre Ore", "at": "2026-12-08T22:00:00Z", "share": {"id": sid}},
                 {"id": "m3", "mine": True, "body": "On my way", "at": "2026-12-08T22:01:00Z"}]
    c.tick(now=100.0)
    c.open_chat("party:p1")
    c.tick(now=101.0)
    msgs = c.status()["messages"]
    assert msgs[0]["share"] == sid and msgs[1]["share"] is None


def test_friends_carry_online_muted_and_hidden_and_blocked_members_are_listed():
    c, fake, rings = make()
    fake.friends = {"friends": [{"id": "f1", "name": "Juno", "unread": 0, "online": True, "muted": True, "show_me": False},
                                {"id": "f2", "name": "Vega", "unread": 1}],
                    "groups": [], "blocked": [{"id": "b1", "name": "Rook", "friend": True}]}
    c.tick(now=100.0)
    s = c.status()
    juno, vega = [x for x in s["channels"] if x["kind"] == "friend"]
    assert (juno["online"], juno["muted"], juno["hidden"]) == (True, True, True)
    assert (vega["online"], vega["muted"], vega["hidden"]) == (False, False, False)     # an older 7Net sends none of them
    assert s["blocked"] == [{"id": "b1", "name": "Rook", "friend": True}]


def test_the_friend_menu_sends_the_choice_and_reads_the_list_again():
    c, fake, rings = make()
    c.tick(now=100.0)
    assert c.friend_set("f1", "mute") == {"ok": True}
    assert c.friend_set("f1", "hide") == {"ok": True}
    assert c.friend_set("f1", "unblock") == {"ok": True}
    assert fake.patched == [("f1", {"muted": True}), ("f1", {"show_me": False}), ("f1", {"block": False})]
    assert c.friend_set("f1", "dance") == {"error": "Unknown choice."} and len(fake.patched) == 3


def test_blocking_the_friend_whose_chat_is_open_closes_it():
    c, fake, rings = make()
    c.tick(now=100.0)
    c.open_chat("friend:f1")
    fake.friends = {"friends": [], "groups": fake.friends["groups"], "blocked": [{"id": "f1", "name": "Juno", "friend": True}]}
    assert c.friend_set("f1", "block") == {"ok": True}
    s = c.status()
    assert s["open"] is None and [b["id"] for b in s["blocked"]] == ["f1"]


def test_an_older_7net_refuses_the_friend_menu_with_a_plain_sentence():
    c, fake, rings = make()
    c.tick(now=100.0)
    fake.patch_error = api.ApiError(401, "Sign in")
    assert c.friend_set("f1", "mute") == {"error": "7Net cannot do that from here yet."}


def test_own_status_is_read_with_the_friends_and_set_from_the_chooser():
    fake = FakeApi()
    fake.friends = {"me_status": "dnd", "me_until": "2026-12-11T12:00:00Z",
                    "friends": [{"id": "f1", "name": "Juno", "unread": 0, "online": True, "status": "dnd"},
                                {"id": "f2", "name": "Vex", "unread": 0, "online": False}], "groups": []}
    c = chat.Chats(token=lambda: "k", calls=fake)
    c._load_list("k")
    st = c.status()
    assert st["me_status"] == "dnd" and st["me_until"] == "2026-12-11T12:00:00Z"
    by = {ch["id"]: ch for ch in st["channels"] if ch["kind"] == "friend"}
    assert by["f1"]["status"] == "dnd" and by["f1"]["online"] is True
    assert by["f2"]["status"] == "offline"          # an older 7Net without status: from the online flag
    fake.friends["me_status"] = "auto"
    assert c.set_presence("hidden") == {"ok": True}
    assert fake.presence == ("hidden", None)
    assert c.set_presence("dnd", "1h") == {"ok": True}
    assert fake.presence == ("dnd", "1h")
    assert c.set_presence("nope") == {"error": "Unknown choice."}
    assert c.set_presence("dnd", "2h") == {"error": "Unknown choice."}
    assert chat.Chats(token=lambda: None, calls=fake).set_presence("auto") == {"error": "Link this PC first."}
