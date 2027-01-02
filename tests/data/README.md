# Test sessions

`sessions_2026-11.log` is seven real play sessions on 4.10 LIVE (build 13220821, 21 to 24
November 2026, 12.6 hours in the PU, six logins), cut down with
[`tools/extract_gamelog.py`](../../tools/extract_gamelog.py) to the lines 7Hills Link reads
for the place: joining a server, the location number changes, landing areas by name, the
ship navigation lines, jurisdiction, armistice and quantum notices, and the planet whose
ground is loaded.

Nothing personal is in it: the player's handle is `TestPilot`, party members are
`PartyMember1` … `PartyMember7`, server addresses are zeroed, the ids of ships, party
markers and mission beacons are stand-ins (`900000000001` …), and chat, missions and
everything else is left out. The location numbers are the game's own number for a
place, the same for every player. The times are the real ones.

What happens in it, for reading the tests ([`test_sessions.py`](../test_sessions.py)):

| When (UTC) | What |
|---|---|
| 21 Nov 18:23 – 18:50 | Three logins at Ruin Station (Pyro) |
| 21 Nov 18:56 | Login aboard a ship in open space in Pyro; it arrives at the Stanton Gateway at 19:02 |
| 21 Nov 19:10 | Login at that gateway, through the jump point to Stanton at 19:15, quantum to a party member on Daymar at 19:16 |
| 21 Nov 19:20 – 21:10 | On Daymar: outposts Lamina and Shubin SCD-1. Party members calibrate their own jumps all evening |
| 21 Nov 21:10 – 21:26 | Route plotted to microTech, changed to Crusader, arrival 21:20, six minutes there |
| 21 Nov 21:26 – 01:44 | Back on Daymar until the session ends |
| 23 Nov 17:58 | Login on Daymar. Two mission jumps, mission sites in Crusader's jurisdiction |
| 23 Nov 18:51 – 18:57 | Stanton → Nyx through the gateways `RR_JP_StantonMagnus` and `RR_JP_NyxCastra` (no route plotted on this PC) |
| 23 Nov 19:00 – 23:20 | Nyx: open space, two bases, the Pyro Gateway, a jump to the Glaciem Ring |

To add a session: `python tools/extract_gamelog.py Game.log > tests/data/<name>.log`, and read
the result before committing it.

# Debug text pictures

`debug_numbers_*.png` are the top-right 760 × 420 px of four real PTU 5.0 screens at
2560 × 1440 (29 November 2026), for [`test_glyphs.py`](../test_glyphs.py) and the build:
the numbers of the debug text are read from them by shape
([`glyphs.py`](../../src/sevenhills_link/glyphs.py)).

Everything is blacked out but the strips with the lines that are read: the `Zone:` lines
and, where the screen had them, the `CamPos Planet Zone:` and `Radius:` lines. The lines
with the account's name, the session, the shard and the server are not in them. What is
left is zone names and a position in Nyx on a test server.

| Picture | Behind the text | What it is for |
|---|---|---|
| `sky` | daylight sky on Nyx I | system, planet, camera and radius lines all read |
| `clouds` | cloud and sky | the same with cloud behind the text |
| `nebula` | cyan nebula, open space | no planet near: the zone above the system line is not taken for one |
| `white_mesh` | a white mesh right behind the numbers | must give nothing: the first minus sign is washed out on two lines alike |
| `sun_hud` | the sun, cloud and a mission text of the HUD, in a ship 12 km over Nyx I (LIVE 5.0, 2 January 2027) | the white alone gives nothing; with the black every line is read (0.63.0) |
| `outpost_night` | rock at night, on foot at Canard View on Terminus (LIVE 4.10, 13 December 2026) | no `CamPos` line on the screen: the planet's line is confirmed by the `Radius:` line instead (0.30.1) |

`outpost_night` is from a LIVE screen, not PTU: what is left in it is the three zone lines
and the `Radius:` line, a position at a public outpost. The lines above and between them
(camera direction, session, shard, server, times, the location line) are blacked out.

To add one: a lossless screenshot (PNG, not the game's JPEG), cropped and blacked out the
same way, and looked at before committing it.
