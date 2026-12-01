#!/usr/bin/env python3
"""Make the callout voice pack: one WAV a line, spoken by Azure, with a helmet-radio sound.

    AZURE_SPEECH_KEY=... AZURE_SPEECH_REGION=swedencentral python tools/make_voice.py
    python tools/make_voice.py --dry-run      # list what would be made, no Azure, no files
    python tools/make_voice.py --only missile --force

Reads voice/voice.toml (voices, radio sound) and voice/lines.toml (the lines) and writes
src/sevenhills_link/sounds/<id>.wav plus manifest.json. A line is made again only when its
sound would change: manifest.json keeps a hash of everything that goes into each file
(text or SSML, voice settings, radio filter). Files for lines that were removed are
deleted. Tones ("tone" in lines.toml) are made by ffmpeg alone, without Azure.

Normally this runs in the "Voice pack" workflow (.github/workflows/voice.yml), which
commits the files; nobody has to record or run anything. Needs ffmpeg on PATH.
Standard library only, so the workflow needs no packages.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import tomllib
import urllib.error
import urllib.request
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent.parent
VOICE_DIR = ROOT / "voice"
OUT_DIR = ROOT / "src" / "sevenhills_link" / "sounds"
MANIFEST = "manifest.json"
# Bumped when the way a file is made changes, so every file is made again.
RECIPE = 3


def load(voice_dir: Path = VOICE_DIR) -> tuple[dict, dict]:
    with open(voice_dir / "voice.toml", "rb") as f:
        cfg = tomllib.load(f)
    with open(voice_dir / "lines.toml", "rb") as f:
        lines = tomllib.load(f)
    check(cfg, lines)
    return cfg, lines


def check(cfg: dict, lines: dict) -> None:
    """Stop with a clear message on a mistake in the TOML files, before anything is made."""
    errors = []
    voices = cfg.get("voices", {})
    for lid, line in lines.items():
        if not lid.replace("_", "").isalnum() or lid != lid.lower():
            errors.append(f"[{lid}]: the name must be lower-case letters, digits and _")
        if "tone" in line:
            try:
                parse_tone(line["tone"])
            except ValueError as e:
                errors.append(f"[{lid}]: {e}")
            continue
        if not line.get("text"):
            errors.append(f"[{lid}]: no text")
        if line.get("voice") not in voices:
            errors.append(f"[{lid}]: voice {line.get('voice')!r} is not in voice.toml ({', '.join(voices)})")
    if errors:
        sys.exit("voice/lines.toml:\n  " + "\n  ".join(errors))


def parse_tone(spec: str) -> tuple[int, int, int, int]:
    parts = str(spec).split(":")
    if len(parts) != 4 or not all(p.isdigit() for p in parts):
        raise ValueError(f"tone {spec!r} must be frequency:on_ms:off_ms:count")
    freq, on, off, count = map(int, parts)
    if not (100 <= freq <= 8000 and 10 <= on <= 2000 and 0 <= off <= 2000 and 1 <= count <= 20):
        raise ValueError(f"tone {spec!r} is out of range")
    return freq, on, off, count


def ssml_for(line: dict, voice: dict) -> str:
    inner = line.get("ssml") or escape(line["text"])
    return (
        '<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="en-US">'
        f'<voice name="{escape(voice["name"])}">'
        f'<prosody rate="{escape(voice.get("rate", "+0%"))}" pitch="{escape(voice.get("pitch", "+0%"))}">'
        f"{inner}</prosody></voice></speak>"
    )


def fingerprint(lid: str, line: dict, cfg: dict) -> str:
    radio = cfg.get("radio", {})
    if "tone" in line:
        what = {"tone": line["tone"], "rate": radio.get("sample_rate", 24000)}
    else:
        what = {"ssml": ssml_for(line, cfg["voices"][line["voice"]]), "radio": radio}
    raw = json.dumps({"recipe": RECIPE, "id": lid, **what}, sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def azure_tts(ssml: str, key: str, region: str) -> bytes:
    req = urllib.request.Request(
        f"https://{region}.tts.speech.microsoft.com/cognitiveservices/v1",
        data=ssml.encode("utf-8"),
        headers={
            "Ocp-Apim-Subscription-Key": key,
            "Content-Type": "application/ssml+xml",
            "X-Microsoft-OutputFormat": "riff-48khz-16bit-mono-pcm",
            "User-Agent": "7HillsLink-voicepack",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        body = e.read()[:300].decode("utf-8", "replace")
        sys.exit(f"Azure answered {e.code} {e.reason}: {body}")


def ffmpeg(args: list[str]) -> None:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"ffmpeg failed: {r.stderr.strip()}")


def radio(raw_wav: Path, out: Path, radio_cfg: dict) -> None:
    """Band-pass, compress and level a spoken line; a short radio click before it."""
    rate = int(radio_cfg.get("sample_rate", 24000))
    flt = radio_cfg.get("filter", "loudnorm=I=-14")
    pcm = ["-ar", str(rate), "-ac", "1", "-c:a", "pcm_s16le", str(out)]
    if radio_cfg.get("click", True):
        # The click: 25 ms of filtered noise falling away, then 40 ms of quiet.
        graph = (
            f"anoisesrc=d=0.025:c=white:a=0.5:r=48000,highpass=f=1500,afade=t=out:d=0.025,"
            f"apad=pad_dur=0.04[c];[0:a]aresample=48000,{flt}[v];[c][v]concat=n=2:v=0:a=1"
        )
        ffmpeg(["-i", str(raw_wav), "-filter_complex", graph, *pcm])
    else:
        ffmpeg(["-i", str(raw_wav), "-af", flt, *pcm])


def tone(spec: str, out: Path, rate: int) -> None:
    freq, on, off, count = parse_tone(spec)
    period = (on + off) / 1000
    # A sine switched on for `on` ms of every period (sample-exact), with 5 ms ramps at each
    # edge so it does not click, at -6 dBFS like the spoken lines' peaks.
    on_s, ramp = on / 1000, 0.005
    gate = f"min(1\\,min(mod(t\\,{period})\\,{on_s}-mod(t\\,{period}))/{ramp})*lt(mod(t\\,{period})\\,{on_s})"
    ffmpeg([
        "-f", "lavfi", "-i", f"aevalsrc=0.5*sin(2*PI*{freq}*t)*{gate}:s=48000:d={period * count}",
        "-ar", str(rate), "-ac", "1", "-c:a", "pcm_s16le", str(out),
    ])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dry-run", action="store_true", help="list what would be made")
    ap.add_argument("--force", action="store_true", help="make every file again")
    ap.add_argument("--only", nargs="*", help="only these line ids")
    ap.add_argument("--out", type=Path, default=OUT_DIR)
    a = ap.parse_args(argv)

    cfg, lines = load()
    out_dir: Path = a.out
    out_dir.mkdir(parents=True, exist_ok=True)
    man_path = out_dir / MANIFEST
    manifest = json.loads(man_path.read_text()) if man_path.exists() else {}

    todo = []
    for lid, line in lines.items():
        if a.only and lid not in a.only:
            continue
        fp = fingerprint(lid, line, cfg)
        if a.force or manifest.get(lid, {}).get("hash") != fp or not (out_dir / f"{lid}.wav").exists():
            todo.append((lid, line, fp))
    gone = [lid for lid in manifest if lid not in lines] if not a.only else []

    for lid, line, _ in todo:
        print(f"make   {lid:24} {line.get('tone') or line['voice'] + ': ' + line['text']}")
    for lid in gone:
        print(f"remove {lid}")
    if not todo and not gone:
        print(f"nothing to do: {len(lines)} lines up to date")
    if a.dry_run:
        return 0

    key, region = os.environ.get("AZURE_SPEECH_KEY"), os.environ.get("AZURE_SPEECH_REGION")
    if any("tone" not in line for _, line, _ in todo) and not (key and region):
        sys.exit("AZURE_SPEECH_KEY and AZURE_SPEECH_REGION must be set to make spoken lines")

    rate = int(cfg.get("radio", {}).get("sample_rate", 24000))
    with tempfile.TemporaryDirectory() as tmp:
        for lid, line, fp in todo:
            target = out_dir / f"{lid}.wav"
            if "tone" in line:
                tone(line["tone"], target, rate)
            else:
                raw = Path(tmp) / f"{lid}.raw.wav"
                raw.write_bytes(azure_tts(ssml_for(line, cfg["voices"][line["voice"]]), key, region))
                radio(raw, target, cfg.get("radio", {}))
            manifest[lid] = {"hash": fp, "text": line.get("text", ""), "voice": line.get("voice", "tone")}
    for lid in gone:
        (out_dir / f"{lid}.wav").unlink(missing_ok=True)
        manifest.pop(lid, None)

    man_path.write_text(json.dumps(dict(sorted(manifest.items())), indent=1) + "\n")
    print(f"done: {len(todo)} made, {len(gone)} removed, {len(manifest)} in the pack")
    return 0


if __name__ == "__main__":
    sys.exit(main())
