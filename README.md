<div align="center">

<img src="assets/brand/familiar-mark-on-night.svg" alt="Familiar: two green cat eyes in the dark" width="140">

# Familiar

**Your loyal companion.**

A co-pilot for Diablo IV on the Steam Deck. Press a back grip, keep playing,
and hear what matters about the screen in about two seconds.

[![CI](https://github.com/YDP-Chris/familiar/actions/workflows/ci.yml/badge.svg)](https://github.com/YDP-Chris/familiar/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/YDP-Chris/familiar?include_prereleases&label=release&color=7BE08A)](https://github.com/YDP-Chris/familiar/releases)
[![License: MIT](https://img.shields.io/badge/license-MIT-8A8F98)](LICENSE)

[Get started](docs/beta.md) · [Releases](https://github.com/YDP-Chris/familiar/releases) · [Report a bug](https://github.com/YDP-Chris/familiar/issues/new/choose)

</div>

---

You pick up a ring mid-dungeon. Is it better than yours? Normally you stop, open a build guide on your phone, and squint at affixes. With Familiar you press L4 and keep playing:

| On screen | She says |
|---|---|
| A ring drops | *Keep it. More Fury regen than your ring, and you need it.* |
| Junk drops | *Salvage. Bleed power does nothing for you.* |
| A dangerous elite pack | *Back off. Suppressor on the elite.* |
| Five items in a row | *Swap in Impact Hammer of Limitless Rage. Keep everything else.* |

The answer shows in a small banner in the top left and is spoken in your earbuds. Every answer is judged against **your** build: your gear, stats, paragon boards and skills, which Familiar reads from your own screens.

## Features

- **Ask about the screen.** L4 gives a short verdict on whatever you are looking at: an item, a comparison, a glyph, your stats, the map.
- **Ask out loud.** Hold R4, ask "Is this better for Whirlwind?", release. Speech becomes text on the Deck itself.
- **Gear check.** Snap several items within a few seconds and hear one line for all of them.
- **A build file that keeps itself current.** Equip an upgrade and Familiar rewrites that gear line. Snap your character, paragon and skill screens and it fills in the rest. Every old version is kept.
- **Cooldown cues.** "Wrath is up." when your ultimate is ready again in a fight, timed from your own button presses. No API call.
- **A recap after playing.** When you close the game, she says the top things to change next time, checked against fight screenshots, and whether last time's advice took. Next time you start the game, she reminds you of the top one.
- **Glyph catalog.** Snap a glyph's tooltip and it goes into your build file's list of glyphs owned, so advice knows what you have.
- **A panel in the Quick Access menu.** On and off, the last answer and recap, your build, answer quality, spending and a monthly cap. Share logs reports a bug in two taps.

## Fast enough to use mid-fight

Measured on a Steam Deck OLED, from pressing L4 to hearing the first word:

| Step | Time |
|---|---|
| Screen capture | 0.7 s |
| Claude reads the screenshot and answers | 1.7 s typical |
| First sentence of speech | 0.2 s |
| **Press to first sound** | **about 2 to 3 s** |

The voice runs on the Deck ([Piper](https://github.com/rhasspy/piper)) and stays loaded, and the build file is cached with the model, so only the screenshot and the answer cross the network.

## Get started

You need a Steam Deck with [Decky Loader](https://decky.xyz) and an [Anthropic API key](https://console.anthropic.com).

1. In Decky's settings, turn on **Developer mode**. In the **Developer** tab, choose **Install plugin from URL** and paste the `familiar.zip` link from the [newest release](https://github.com/YDP-Chris/familiar/releases).
2. Open Familiar from the Decky tab. Setup runs by itself in about 30 seconds.
3. Add your key: press **Use my phone**, scan the code, and paste the key on your phone or laptop.
4. Set a **Monthly cap** under Spending.
5. In game, snap your character, paragon and skill screens with L4 so Familiar learns your build. Then play.

The full walkthrough, with costs and troubleshooting, is in **[docs/beta.md](docs/beta.md)**.

| Grip | What it does |
|---|---|
| **L4** | A short answer about the screen |
| **R4** | Hold, ask out loud, release (optional 460 MB download) |
| **L5** | Repeat the last answer, free |

## What it costs

Familiar is free. You bring your own Anthropic API key and pay Anthropic directly for what you use, with no account or server of ours in between.

| What | Usual cost |
|---|---|
| One L4 answer | about half a cent |
| A build review | about 6 cents |
| A recap after playing | about 11 cents |
| Repeat, cooldown cues | free |

A typical evening is well under a dollar. Set a monthly cap in the panel and Familiar stops asking Claude when you reach it.

## Privacy and safety

- **Read only.** Familiar reads screenshots and the controller. It never presses buttons, never sends input to the game, never touches game memory or files. Nothing it does is automation.
- **What leaves the Deck.** One screenshot per press, with your build file and your question. For the recap, up to 8 screenshots Familiar takes during fights and a count of the buttons you pressed (not the sticks). All of it goes to Anthropic's API and nowhere else. Turn the recap off in the panel to send only what you press for.
- **Other players.** Screenshots can show other players' names and chat. Familiar is told never to repeat them.
- **Your key** stays on the Deck in a file only your user can read, and is sent only to Anthropic.
- **Your voice** is turned into text on the Deck. The audio never leaves it.
- **No server, no accounts, no analytics.** Recaps, build files and the spending log stay on the Deck.
- **Updates.** Once a day the panel asks GitHub whether a newer Familiar is out. That request carries nothing about you, and Check for updates in Settings turns it off.
- **Bug reports.** Share logs in the Help section opens a page on your phone or laptop: Report a bug fills in GitHub's form with the version and the latest errors, and you see everything before you submit it. The logs have no key, no screenshots and no player name.

## Questions

**Can this get me banned?**
Familiar only reads the screen and the controller, like a friend looking over your shoulder. It sends nothing to the game. That said, it is an unofficial tool and nobody can promise what any game's rules allow; use your own judgment.

**Which model does it use?**
Claude Sonnet 5.5 at low effort for answers during play, which is what keeps them near two seconds, and at medium effort for build reviews and recaps. **Answer quality** in the panel trades speed and cost for depth.

**Does it work offline?**
Answers need the internet. Repeat (L5) and cooldown cues work without it.

**Other games?**
Diablo IV first. Nothing in Familiar's design is tied to one game, but its prompts are.

**Does it need Steam Input bindings?**
No. In Game Mode Familiar captures the screen itself. Leave L4, R4 and L5 unbound.

## How it works

```mermaid
flowchart TB
    subgraph ask["Ask, about 2 seconds"]
        direction LR
        a1(["L4: press<br/>R4: hold and ask"]) --> a2["Screenshot<br/>and your words,<br/>heard on the Deck"]
        a2 --> a3{{"Claude, with<br/>your build file"}}
        a3 --> a4["Banner and voice:<br/>Keep it. More Fury regen."]
    end
    subgraph build["Your build stays current"]
        direction LR
        b1(["Item comparisons,<br/>character, paragon,<br/>skill and glyph screens"]) --> b2{{"Claude reads<br/>what you wear"}}
        b2 --> b3[("Build file<br/>updated, old<br/>versions kept")]
    end
    subgraph free["Free, never leaves the Deck"]
        direction LR
        f1(["L5"]) --> f2["The last answer again"]
        f3(["Skill buttons"]) --> f4["Cooldown timers"] --> f5["Voice:<br/>Wrath is up."]
    end
    subgraph after["After you play"]
        direction LR
        r1(["Close the game,<br/>or 5 idle minutes"]) --> r2["Button counts and<br/>up to 8 fight screenshots"]
        r2 --> r3{{"Claude"}} --> r4["Recap: spoken<br/>and in the panel"]
        r4 -.-> r5["Next launch:<br/>its top change, spoken"]
    end
    ask ~~~ build ~~~ free ~~~ after
```

Claude sees only what you press for, plus the recap's fight screenshots. Repeats and cooldown cues never leave the Deck. The **Decky plugin** sets everything up on first run (its own Python, the voice, pinned and hash-checked downloads), runs the **watcher**, and shows the panel. The watcher reads the controller, captures the screen, calls Claude, and speaks.

| Folder | What is in it |
|---|---|
| [`familiar/`](familiar) | The watcher: controller, capture, the model call (`llm.py`), voice (`tts.py`), cues, build file updates, recaps |
| [`decky-plugin/`](decky-plugin) | The plugin backend (`main.py`, first-run `setup_env.py`, `key_entry.py`, `log_share.py`) and the panel (`src/`) |
| [`prompts/`](prompts) | What Claude is told for answers, build reviews, gear updates and recaps |
| [`builds/_template.md`](builds/_template.md) | The empty build file a new character starts from |
| [`tests/`](tests) | About 240 tests, no network needed |

## Development

```bash
pip install -r requirements.txt -r requirements-dev.txt
ruff check . && pytest -q && python scripts/check_style.py

cd decky-plugin && npm ci && npm run build && cd ..
bash scripts/package_plugin.sh familiar   # out/familiar.zip
```

Issues and pull requests are welcome. Some house rules:

- **Latency is a feature.** Live answers stay short and fast; measure before and after a change to the live path.
- **Read only, always.** No change may send input to a game or write to the controller.
- **Test on a Deck** before calling something done; the tests cannot see the banner or hear the voice.
- **Written style:** short sentences, verdict first, no em dashes and no emojis (`scripts/check_style.py` checks).

## Thanks

Familiar stands on other people's work:

- **Her voice** is Piper's Lessac voice, trained on audiobook recordings by **Catherine Byers**, released by **Lessac Technologies** through the [Centre for Speech Technology Research](https://www.cstr.ed.ac.uk/projects/blizzard/2013/lessac_blizzard2013/) at the University of Edinburgh. The recordings are licensed for non-commercial use only, which is how Familiar uses them: it is free and not sold.
- [Piper](https://github.com/rhasspy/piper) speaks, with [eSpeak NG](https://github.com/espeak-ng/espeak-ng) behind it.
- [faster-whisper](https://github.com/SYSTRAN/faster-whisper) and OpenAI's [Whisper](https://github.com/openai/whisper) model hear R4 questions, on the Deck.
- [Decky Loader](https://decky.xyz) runs the plugin and its panel.
- [Claude](https://www.anthropic.com/claude) reads the screen and answers.

Every library, model and dataset, with its license, is listed in [docs/third-party.md](docs/third-party.md).

## License

The code is [MIT](LICENSE) licensed. The name Familiar and the cat art are reserved to Yadkin Data Partners and are not covered by the license; see [docs/brand.md](docs/brand.md).

Familiar is an unofficial tool. It is not affiliated with or endorsed by Blizzard Entertainment.

<div align="center"><sub>Made by <a href="https://github.com/YDP-Chris">Yadkin Data Partners</a></sub></div>
