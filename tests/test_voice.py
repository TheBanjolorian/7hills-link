"""The voice pack: voice/*.toml must be valid, and tools/make_voice.py must make WAVs the client
can play (16-bit PCM mono) and make a line again only when its sound changes. Azure is
replaced by a made-up tone, so this runs without a key."""

import json
import shutil
import subprocess
import sys
import wave
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import make_voice  # noqa: E402

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")


def test_lines_and_voices_are_valid():
    cfg, lines = make_voice.load()
    assert {"missile", "pull_up", "tone_missile", "test"} <= set(lines)
    for line in lines.values():
        if "tone" not in line:
            # Every SSML a line would send is well-formed XML.
            import xml.dom.minidom
            xml.dom.minidom.parseString(make_voice.ssml_for(line, cfg["voices"][line["voice"]]))


def test_bad_lines_are_refused():
    cfg, _ = make_voice.load()
    with pytest.raises(SystemExit):
        make_voice.check(cfg, {"x": {"voice": "nobody", "text": "hi"}})
    with pytest.raises(SystemExit):
        make_voice.check(cfg, {"x": {"tone": "1000:70"}})
    with pytest.raises(SystemExit):
        make_voice.check(cfg, {"Bad-Name": {"voice": "ship", "text": "hi"}})


def test_fingerprint_follows_the_sound():
    cfg, _ = make_voice.load()
    a = make_voice.fingerprint("x", {"voice": "ship", "text": "Missile"}, cfg)
    assert a == make_voice.fingerprint("x", {"voice": "ship", "text": "Missile"}, cfg)
    assert a != make_voice.fingerprint("x", {"voice": "ship", "text": "Missile, missile"}, cfg)
    assert a != make_voice.fingerprint("x", {"voice": "suit", "text": "Missile"}, cfg)


@needs_ffmpeg
def test_makes_playable_files_once(tmp_path, monkeypatch):
    calls = []

    def fake_azure(ssml, key, region):
        calls.append(ssml)
        raw = tmp_path / "fake.wav"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "sine=f=300:d=0.4",
                        "-ar", "48000", "-ac", "1", str(raw)], check=True)
        return raw.read_bytes()

    monkeypatch.setattr(make_voice, "azure_tts", fake_azure)
    monkeypatch.setenv("AZURE_SPEECH_KEY", "k")
    monkeypatch.setenv("AZURE_SPEECH_REGION", "r")
    out = tmp_path / "sounds"
    assert make_voice.main(["--out", str(out), "--only", "missile", "tone_missile"]) == 0
    for name in ("missile", "tone_missile"):
        with wave.open(str(out / f"{name}.wav")) as w:
            assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, 24000)
            assert w.getnframes() > 0
    assert len(calls) == 1
    manifest = json.loads((out / "manifest.json").read_text())
    assert set(manifest) == {"missile", "tone_missile"}
    # Run again: nothing changed, so Azure is not asked.
    make_voice.main(["--out", str(out), "--only", "missile", "tone_missile"])
    assert len(calls) == 1
