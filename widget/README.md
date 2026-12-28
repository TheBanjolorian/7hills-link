# 7Hills Link widget for iCUE (beta)

Shows your ship, waypoint, party, voice and game timers on a Corsair Xeneon Edge, beside other widgets.
It reads 7Hills Link on the same PC (`http://localhost:47862/v1/widget`, see `src/sevenhills_link/widgetfeed.py`) and only reads.

- `7hills/` is the widget. `scripts/logic.js` holds the maths, `scripts/main.js` asks and draws.
- Test: `node --test widget/test/*.test.mjs`
- Check: `npx icuewidget-cli validate widget/7hills`
- Pack: `python widget/pack.py dist/7HillsLink.icuewidget`. The build does this and puts the file in every release:
  https://github.com/TheBanjolorian/7hills-link/releases/latest/download/7HillsLink.icuewidget
- A changed widget gets a new version in `manifest.json` and in `main.js`.

Needs 7Hills Link 0.58.0 or newer. A member has it running in the largest size on a real Edge. The smaller sizes have not been tried there, so it is a beta.

The key: the widget follows the file Link writes, `%LOCALAPPDATA%\7HillsLink\widget.json`. Where iCUE does not
let it, the member copies the code from Link (Settings, Stream Deck, iCUE widget) and pastes it in the widget's settings.
