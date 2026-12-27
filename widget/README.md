# 7Hills Link widget for iCUE (test)

Shows your ship, waypoint, party, voice and game timers on a Corsair Xeneon Edge, beside other widgets.
It reads 7Hills Link on the same PC (`http://localhost:47862/v1/widget`, see `src/sevenhills_link/widgetfeed.py`) and only reads.

- `7hills/` is the widget. `scripts/logic.js` holds the maths, `scripts/main.js` asks and draws.
- Test: `node --test widget/test/*.test.mjs`
- Check and pack: `npx icuewidget-cli validate widget/7hills` and `npx icuewidget-cli package widget/7hills`

The key: the widget follows the file Link writes, `%LOCALAPPDATA%\7HillsLink\widget.json`. Where iCUE does not
let it, the member copies the code from Link (Settings, Stream Deck, iCUE widget) and pastes it in the widget's settings.
