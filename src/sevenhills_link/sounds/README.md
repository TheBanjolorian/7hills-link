# Callout sounds

Made by the "Voice pack" workflow (`.github/workflows/voice.yml`) from `voice/lines.toml` and
`voice/voice.toml` with Azure neural voices: do not edit or record these by hand. Change a
line in `voice/lines.toml`, push to a branch, and the workflow commits the new WAV here.

`manifest.json` keeps a hash per line so only changed lines are made again.
Format: WAV, 16-bit PCM, mono, 24 kHz (what `winsound` plays).
