"""The status pills: Game, 7Net, Telemetry, Stream Deck, Voice.

One place works them out (0.23.1), so the main window and the Edge page (7Net /edge, through
edgewin.py) always show the same names and colours. Before, the Edge page made three dots of its
own (GAME, 7NET, LOCAL) with other meanings: its GAME was this Telemetry.

Colours: "g" green, "y" yellow, "r" red, "x" grey (nothing to say yet).
"""

from __future__ import annotations


def pills(s: dict) -> list[dict]:
    """The pills for a Core.status() dict, in the order they are shown."""
    sent = s.get("last_upload_ago") is not None
    cfg_on = bool(s.get("cfg_ok")) and s.get("env_ok") is not False
    game_found = bool(s.get("game_found"))
    linked = bool(s.get("linked"))
    upload_error = s.get("upload_error")
    out = [{"name": "Game", "color": "g" if game_found else "y"}]

    # 7Net: this PC is linked and what it sends arrives. Red only when an upload failed.
    net_ok = linked and not upload_error and sent
    out.append({"name": "7Net", "color": "g" if net_ok else "r" if linked and upload_error else "y"})

    # Telemetry. Red: the game runs and sends none, it is switched off, or it could not be read.
    # Grey: the game is not running. Yellow while the game waits for its passphrase.
    waiting = (s.get("passphrase") or {}).get("state")
    if s.get("game_connected"):
        tele = "g"
    elif waiting:
        tele = "y"
    elif s.get("place_only") or s.get("proto_error") or (game_found and not cfg_on):
        tele = "r"
    else:
        tele = "x"
    out.append({"name": "Telemetry", "color": tele})

    # Stream Deck: shown while the feed is on; green when a plugin is connected.
    deck = s.get("deck") or {}
    if deck.get("on"):
        out.append({"name": "Stream Deck", "color": "g" if deck.get("clients") else "x"})

    # Voice: shown while voice runs; green when at least one net is connected.
    voice = s.get("voice") or {}
    if voice.get("on") and voice.get("running"):
        up = any(n.get("state") == "connected" for n in voice.get("nets") or [])
        out.append({"name": "Voice", "color": "g" if up else "y"})
    return out
