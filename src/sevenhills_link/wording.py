"""The game's notices put back into English, for a game that runs in another language.

Game.log holds the notices as the player sees them. "Received Blueprint: X" is "Plano recibido: X"
in a Spanish game, and every reader in Link (and 7Net, for the lines it gets) looks for the English
words. A game in another language takes its texts from a file the player has put there:

    <channel>\\data\\Localization\\<language>\\global.ini        key=text, one per line

So nothing is guessed: Link looks up the few texts it needs by the game's own keys in the files that
lie there, and when a notice has that wording it is given its English one. Every language folder is
read, not only the one in use, because an old log may be from before the player changed. The files
are only read, never written, and nothing from them leaves the PC.

Not covered: a language the game carries inside its own archive with no file beside it, and what
stands inside a notice (the name of an item, a crime or a planet's company), which stays as it was.
"""

from __future__ import annotations

import re
from pathlib import Path

from .log import log

# The game's key -> its English text (Star Citizen's own global.ini). Only what Link or 7Net reads.
ENGLISH = {
    "crafting_hud_notification_received_blueprint": "Received Blueprint: %s",
    "mobiGlas_ui_MissionEvent_Activated": "Contract Accepted: %s",
    "mobiGlas_ui_MissionEvent_Complete": "Contract Complete: %s",
    "mobiGlas_ui_MissionEvent_Deactivate": "Contract Withdrawn: %s",
    "mobiGlas_ui_MissionEvent_Fail": "Contract Failed: %s",
    "mobiGlas_ui_Mission_Shared": "Contract Shared: %s",
    "mobiGlas_ui_ObjectiveEvent_Activated": "New Objective: %s",
    "mobiGlas_ui_ObjectiveEvent_Complete": "Objective Complete: %s",
    "mobiGlas_ui_ObjectiveEvent_Deactivated": "Objective Withdrawn: %s",
    "mobiGlas_ui_ObjectiveEvent_Fail": "Objective Failed: %s",
    "text_UEC_reward_text": "Awarded %i aUEC",
    "hud_enter_green_zone": "Entering Armistice Zone - Combat Prohibited",
    "hud_leave_green_zone": "Leaving Armistice Zone - Caution Advised",
    "hud_law_EnteredJurisdiction": "Entered %ls Jurisdiction",
    "notification_calibration_onCalibrationStart_title": "Quantum Travel Calibration Started By ~quantumLink(PlayerName)",
    "notification_calibration_onCalibrationCompleted_title": "Quantum Travel Calibration Complete By ~quantumLink(PlayerName)",
    "ATC_GatewayQueue_End": "Hangar Request Completed",
}
_KEYS = {k.lower().encode(): k for k in ENGLISH}

NOTICE = 'Added notification "'
_HOLE = re.compile(r"%(?:\d+\$)?[-+0-9.]*l?[sSidufc]|~\w+\([^)]*\)")
# Where a value that stands last in a notice ends: the game writes ': " [3] to queue' after it.
_END = r'(?=:\s*"|:?\s*$)'
MAX_FILE = 64 * 1024 * 1024


def _squeeze(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\\n", " ")).strip()


def _pattern(text: str) -> tuple[re.Pattern, int] | None:
    """A text of the game's as something to look for, and how many letters of its own it has."""
    parts = _HOLE.split(text)
    own = sum(len(re.sub(r"\W", "", p)) for p in parts)
    if own < 2:             # "%s" alone would be every notice
        return None
    out = "^"
    for i, p in enumerate(parts):
        if i:
            out += r"(.+?)"
        out += re.sub(r"(?:\\ )+", r"\\s+", re.escape(p))
    if len(parts) > 1 and not parts[-1].strip():
        out += _END
    return re.compile(out), own


def read_texts(path: Path) -> dict[str, str]:
    """{key: text} for the keys in ENGLISH, from one global.ini."""
    found: dict[str, str] = {}
    if path.stat().st_size > MAX_FILE:
        return found
    with open(path, "rb") as f:
        for raw in f:
            head, eq, text = raw.partition(b"=")
            if not eq:
                continue
            key = _KEYS.get(head.removeprefix(b"\xef\xbb\xbf").split(b",", 1)[0].strip().lower())
            if key:
                found[key] = _squeeze(text.decode("utf-8", errors="replace"))
    return found


def files(channel: Path) -> list[Path]:
    """The language files in a channel folder, whatever case the folders are written in."""
    at = [Path(channel)]
    for want in ("data", "localization", None, "global.ini"):
        nxt: list[Path] = []
        for d in at:
            try:
                nxt += [p for p in d.iterdir() if want is None or p.name.lower() == want]
            except OSError:
                pass
        at = nxt
    return sorted(p for p in at if p.is_file())


class Words:
    """`english(line)` gives a Game.log line with its notice in English, or the line as it was."""

    def __init__(self, channel: Path | None = None) -> None:
        self._sig: list | None = None
        self._rules: list[tuple[int, re.Pattern, str]] = []
        if channel is not None:
            self.load(channel)

    @property
    def active(self) -> bool:
        return bool(self._rules)

    def load(self, channel: Path) -> None:
        """Read the files again if any of them is new. Cheap when nothing has changed."""
        sig, paths = [], []
        for p in files(channel):
            try:
                st = p.stat()
            except OSError:
                continue
            sig.append((str(p), st.st_size, st.st_mtime_ns))
            paths.append(p)
        if sig == self._sig:
            return
        rules: dict[str, tuple[int, re.Pattern, str]] = {}
        for p in paths:
            try:
                texts = read_texts(p)
            except OSError as e:
                log.warning("language file not read: %s", e)
                continue
            for key, text in texts.items():
                english = ENGLISH[key]
                if text == english or text in rules or len(_HOLE.findall(text)) != len(_HOLE.findall(english)):
                    continue
                made = _pattern(text)
                if made:
                    rules[text] = (made[1], made[0], english)
        # The longest wording first: one text can be the beginning of another.
        self._rules = sorted(rules.values(), key=lambda r: -r[0])
        self._sig = sig
        if self._rules:
            log.info("game texts in another wording: %d notices are read as English", len(self._rules))

    def english(self, line: str) -> str:
        if not self._rules:
            return line
        i = line.find(NOTICE)
        if i < 0:
            return line
        i += len(NOTICE)
        body = line[i:]
        for _, pattern, english in self._rules:
            m = pattern.match(body)
            if m:
                values = iter(m.groups())
                return line[:i] + _HOLE.sub(lambda _: next(values), english) + body[m.end():]
        return line
