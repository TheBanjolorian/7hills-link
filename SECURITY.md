# Security

7Hills Link is a free Windows program for members of [7Hills Industries](https://www.7hills.space), an organization in the game Star Citizen. All of its code is in this repository.

## What it does on your PC

- **Reads the game's own telemetry** from the game's local server on the same PC, and the game's log file. It never reads the game's memory and never touches Easy Anti-Cheat.
- **Reads one corner of the screen** for the place you are at, on your PC with Windows' own text recognition, if the game shows its debug text there. No picture is kept or sent.
- **Changes the game's settings files** for what you have switched on or pressed: `user.cfg` for the telemetry, its passphrase and ship control, and your settings and key bindings when you save, copy or restore them in Link.
- **Listens for the keys and joystick buttons you have chosen**, such as push to talk, and presses your own key bindings in the game when you use a button for that in Cockpit.
- **Sends your voice only while you hold a talk key or a talk button.**
- **Runs a small local server** for the Stream Deck plugin, and for the iCUE widget that came with 0.58.0. It answers only on this PC (`127.0.0.1`) and asks for a key.
- **Starts with Windows**, unless you switch that off under Settings.

## What it sends

Data about your game goes to 7Net, www.7hills.space, after you have connected the PC to your account. [What 7Hills Link sends](docs/your-data.md) lists every kind of data, who sees it and how to switch it off.

## How it updates

Link looks for a new version in this repository's releases, and nowhere else. It installs a file only when its SHA-256 matches the one of the release. The exe is built from this code by [the workflow in this repository](.github/workflows/build.yml). It is not code-signed yet, so Windows warns the first time you start it.

This repository does not link to packed or executable files on other sites. [A test](tests/test_file_links.py) stops the build if one is added.

## Report a problem

Found a security problem? Please do not write it in an open issue. Join [our Discord](https://discord.gg/7hills) and send a direct message to an admin. Say which version you have, what you did and what happened.

Only the latest release gets fixes. Link updates itself.

Anything else that is wrong can go in [an issue](https://github.com/TheBanjolorian/7hills-link/issues).
