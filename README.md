# Familiar

A co-pilot for Diablo IV on the Steam Deck. Press a back grip, keep playing, and get a short answer about what is on screen, in a banner and in your earbuds. When you stop playing, it recaps how you played.

Familiar is a Decky Loader plugin. It is free and open source, and you bring your own Anthropic API key: you pay Anthropic directly for what you use, usually under a cent a press.

Familiar is an unofficial tool. It is not affiliated with or endorsed by Blizzard Entertainment.

## What it does

| Grip | What it does |
|---|---|
| L4 | A short answer about the screen: an item, a skill, your stats |
| R4 | Hold, ask a question out loud, release (after you download hold to talk) |
| L5 | Repeat the last answer, no API call |

- **Gear check.** Snap several items within 4 seconds of each other and you hear one line for all of them.
- **Your build.** Answers are judged against your build file. Familiar fills it in from what it sees: item comparisons, your character screens, paragon and skills.
- **Cooldown cues.** It times your cooldowns from your own button presses and says "Wrath is up." when one is ready in a fight. No API call.
- **Recap.** When you close the game, or after 5 idle minutes, it says the top changes for next time. The full recap is in the panel.

Familiar only reads screenshots and the controller. It never sends input to the game.

## Install

1. Install [Decky Loader](https://decky.xyz).
2. In Decky's settings, turn on Developer mode. In the Developer tab, choose Install plugin from URL and paste the `familiar.zip` link from the [latest release](../../releases).
3. Open Familiar in the Quick Access menu. Setup runs by itself (about 30 seconds, 300 MB).
4. Add your API key under API key. You can type it, or open the page shown there from a phone or laptop on the same Wi-Fi and paste it. Get a key at [console.anthropic.com](https://console.anthropic.com).
5. Set a monthly cap under Spending.
6. Optional: Download hold to talk (about 460 MB) to ask questions out loud. Speech is turned into text on the Deck.

Leave L4, R4 and L5 unbound in Steam Input.

## Privacy

- Each press sends one screenshot to Anthropic with your build file. Screenshots can show other players' names and chat; Familiar is told never to repeat them.
- Your key stays on the Deck, readable only by your user. It is sent only to Anthropic.
- Recaps, build reviews and the spending log stay on the Deck. Familiar has no server of its own, no accounts and no analytics.
- Hold to talk turns your voice into text on the Deck. Only the text is sent.

## For developers

- `familiar/`: the watcher (Python): capture, the model call, voice, cues, recaps.
- `decky-plugin/`: the plugin backend (`main.py`, `setup_env.py`, `key_entry.py`) and the panel (`src/`).
- `prompts/`: the instructions for answers, build reviews and recaps.
- Tests: `pip install -r requirements.txt -r requirements-dev.txt`, then `pytest -q` and `ruff check .`.
- Build the plugin zip: `cd decky-plugin && npm ci && npm run build && cd .. && bash scripts/package_plugin.sh familiar`.

## License

MIT, see `LICENSE`. The name Familiar and the cat art are reserved to Yadkin Data Partners and are not covered by the license. The brand rules are in `docs/brand.md`.
