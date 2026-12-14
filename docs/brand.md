# Familiar brand

The short version of the brand brief, for anyone building the plugin. Chris owns the full brief; ask him before changing anything here.

## What it is

- **Name:** Familiar
- **Tagline:** Your loyal companion.
- **Promise:** She watches your game and tells you what matters, so you never stop playing to look something up.
- **Maker:** Yadkin Data Partners. Free and open source, bring your own Anthropic API key.
- **Scope:** Diablo IV first. Nothing in the name or art ties it to one game.

## Who she is

A grey cat with big green eyes. She has no name of her own; she is the Familiar.

Three words: watchful, dry, loyal.

She never appears on screen during play. The mark shows in the plugin list, the settings header, the store listing and the README only.

## How she talks

Her voice is a woman's voice that fits a dark fantasy game: low, even, unhurried. These rules apply to spoken answers, banner text and all written copy.

- One or two sentences, under 30 words.
- Verdict first: keep, salvage, swap, leave, go here.
- One reason: the stat or affix that decides it.
- Plain words. No hype, no jokes about the player, no exclamation marks.
- When there is nothing to say: "Nothing here for you."
- No em dashes and no emojis anywhere.

| Situation | She says |
|---|---|
| Upgrade drops | Keep it. More Fury regen than your ring, and you need it. |
| Junk drops | Salvage. Bleed power does nothing for you. |
| Dangerous pack | Back off. Suppressor on the elite. |

## The mark

"Eyes in the dark": two big round green eyes with slit pupils under the tips of her ears, nothing else.

| File | Use |
|---|---|
| `assets/brand/familiar-mark.svg` | Color mark on a dark background |
| `assets/brand/familiar-mark-on-night.svg` | Color mark on its own dark tile (store image, social card) |
| `assets/brand/familiar-glyph.svg` | One color, uses `currentColor`. Plugin list and any small or single-color spot |
| `assets/brand/familiar-lockup.svg` | Mark, name and tagline together |

Rules:

- Dark backgrounds only. Do not place the color mark on light backgrounds.
- Do not recolor the eyes. Green is the only accent in the brand.
- Use the glyph, not the color mark, at 32 px and below.
- The lockup uses live text. It needs IM Fell English and Inter loaded, or the text converted to outlines before it ships as an image.
- These files are sketches of the chosen direction. Final art is to be redrawn by a person before public release.

## Color

| Role | Hex | Use |
|---|---|---|
| Eye green | `#7BE08A` | The eyes, verdict words, the one accent |
| Fur grey | `#8A8F98` | Secondary text |
| Night | `#15171A` | Backgrounds, banner fill |
| Bone | `#E6E1D6` | Body text on dark |
| Ear grey | `#4A4E55` | Ear strokes in the color mark only |

Mood: dark fantasy. Shadow, candlelight, ink and old stone, with her eyes as the only glow. No neon, no falling code, and nothing that looks like Diablo's own art (red and black gothic lettering, horns, flames).

## Type

- **IM Fell English** (open license, Google Fonts): the name only.
- **Inter** (open license): everything functional.

## In the plugin

- **Answer banner:** Night fill, Bone text, the verdict word in Eye green. No cat on the banner.
- **Settings panel:** follow Steam's own look. The brand shows only in the header (glyph and name) and status line.
- **Plugin list icon:** the glyph. Confirm the icon format Decky expects.

## Legal lines

- Every listing carries: "Familiar is an unofficial tool. It is not affiliated with or endorsed by Blizzard Entertainment."
- No Blizzard names, logos or art in the product name, icon, images or any domain.
- The tagline and brand images do not use the Steam Deck name or show the hardware. The store description says plainly which device and game it works with.
- The code license does not cover the name or the cat art. Both are reserved to Yadkin Data Partners. The README must say so.
