# Familiar beta: getting started

Thanks for testing Familiar. This page takes about ten minutes, most of it waiting for downloads. If anything on it is wrong or unclear, that is a bug: [tell us](https://github.com/YDP-Chris/familiar/issues/new/choose).

## What you need

- A Steam Deck (LCD or OLED) on SteamOS 3.9, connected to Wi-Fi. Familiar uses SteamOS's own Python 3.14 (tested on SteamOS 3.9.8); if yours has another version, setup stops and says what to do.
- Diablo IV. Familiar works in Game Mode, where you normally play.
- [Decky Loader](https://decky.xyz). If you have not installed it, follow the one-line install on its site first.
- An Anthropic account with a few dollars of credit, for the API key. See [What it costs](#what-it-costs).

## 1. Install the plugin

1. Open the Quick Access menu (the `...` button), go to the Decky tab (the plug icon), and open Decky's settings (the gear).
2. Under General, turn on **Developer mode**.
3. Open the new **Developer** tab and choose **Install plugin from URL**. Paste the link to `familiar.zip` from the [newest release](https://github.com/YDP-Chris/familiar/releases), then Install.
4. Familiar shows up in the Decky tab. Open it.

## 2. Let setup finish

The first time you open Familiar, it sets itself up: its own Python, the voice and the libraries it needs. This takes about 30 seconds and 300 MB, and only needs Wi-Fi. You can close the menu while it runs; the Setup section says when it is done, or what went wrong with a Try again button.

## 3. Add your API key

1. On a phone or laptop, sign in at [console.anthropic.com](https://console.anthropic.com), open **API keys**, and create a key. Copy it.
2. In Familiar's **API key** section, press **Use my phone**. Scan the QR code, or type the link into a laptop browser on the same Wi-Fi, and paste the key there. You can also type it on the Deck.
3. The section turns green: "API key works".

The key is saved on the Deck, readable only by your user, and sent only to Anthropic. Familiar never shows it again; the panel only shows its last four characters.

## 4. Set a monthly cap

Under **Spending**, pick a **Monthly cap**. At the cap, Familiar stops asking Claude and says why. You can also set a limit for the whole key in the Anthropic Console under Limits.

## 5. Teach it your character

Familiar judges everything against a build file for your character, and fills it in from what it sees. In game:

1. Open your character screen and press **L4**. Then open the paragon board and press L4, and the skill tree and press L4. Do these within a few seconds of each other.
2. About 45 seconds after the last one, you hear a short build review. Familiar has filled in your stats, paragon, skills and controller layout.
3. Open your equipped items one by one, or compare a drop with what you wear: each Equipped item it sees goes into the build file's gear list.

The build file is in the **Character** section, where you can also start a new one for another character, and set your name so answers can use it.

## 6. Play

| Grip | What it does |
|---|---|
| **L4** | A short answer about the screen. |
| **R4** | Hold, ask a question out loud, release. Needs hold to talk (below). |
| **L5** | Repeat the last answer. Free. |

- **Gear check:** snap several items within 4 seconds of each other and you hear one line for all of them.
- **Cooldown cues:** "Wrath is up." when the skill on RT, usually your ultimate, is ready again in a fight, timed from your own button presses. Free. The build review learns which skill is on RT from your skill screen.
- **Recap:** when you close the game, or after 5 minutes without pressing anything, Familiar says the top changes for next time. The full recap is in the panel.

Leave L4, R4 and L5 unbound in Steam Input. Familiar only reads the controller; it never presses anything for you.

**Hold to talk** is a separate download (about 460 MB): press **Download hold to talk** in the Settings section. Your speech is turned into text on the Deck; only the text is sent.

## What it costs

You pay Anthropic directly, for what you use. From the first weeks on the developer's Deck:

| What | Usual cost |
|---|---|
| One L4 press | about half a cent, at most about 3 cents |
| A gear check | about half a cent per item |
| A build review | about 6 cents |
| A recap after playing | about 11 cents |
| Repeat (L5), cooldown cues | free |

A typical evening of play is well under a dollar. **Answer quality** in Settings trades speed and cost for depth; the panel shows the cost per press for each.

## When something goes wrong

1. Open Familiar's **Help** section and press **Share logs**.
2. Scan the code with your phone, or open the link on a laptop on the same Wi-Fi.
3. Press **Report a bug**. GitHub's bug form opens with your Familiar version and the latest errors filled in. Say what went wrong and submit it. You need a GitHub account.

The same page has **Download the logs** for the whole file, if we ask for it. Nothing is sent until you submit, and the logs have no API key, no screenshots and no player name.

Things worth reporting, beyond crashes:

- Any answer that was wrong, with what was on screen.
- Anything in setup or this page that made you stop and guess.
- Anything that cost more than you expected.

## Updating and removing

- **Update:** when a new version is out, an Update section shows at the top of Familiar's panel. Press Update and confirm in Decky's prompt; Decky downloads it, checks it and installs it. Or install from the newer release's link the same way you installed it. Your key, build files and settings stay either way.
- **Remove:** uninstall Familiar from Decky's plugin list. Its files are in `~/homebrew/data/familiar` and `~/homebrew/settings/familiar`; delete them too if you want everything gone, including your key.
