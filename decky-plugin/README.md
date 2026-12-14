# Familiar Decky plugin

The Familiar plugin runs Familiar on the Deck and is where you control it, from the Quick Access menu ("...", then Decky, then Familiar).

- **Runs the watcher.** It starts the watcher with the plugin's own Python when it loads, restarts it if it stops (after 5 s, 15 s, then every 60 s), and stops it when the plugin unloads; the kernel stops it too if the plugin process dies. The watcher's output goes to `watcher.log` in the cache folder. Only one watcher runs at a time.
- **Panel.** Familiar on or off, status (running, API key works, last error), the last answer (with a line per item after a gear check), the last recap, settings and spending. See the README's Panel section.
- **Settings.** The panel writes `settings.json` in the settings folder; the watcher picks up changes within a second, without restarting.
- **Folders.** The plugin and the watcher use only the plugin's own folders, passed to the watcher as `FAMILIAR_DATA_DIR`, `FAMILIAR_CONFIG_DIR` and `FAMILIAR_CACHE_DIR`: data in `~/homebrew/data/familiar`, cache in its `cache/` folder, settings, the key and build files in `~/homebrew/settings/familiar`. The original developer install with `~/familiar/venv` uses `~/familiar`, `~/.config/familiar` and `~/.cache/familiar` instead.
- **Setup.** A plugin install sets itself up on first load. While setup is needed, running or failed, the panel shows a Setup section at the top: the current step and message while it runs, and the error with a Try again button if it fails.

The answer itself shows over the game in the top left, drawn by the watcher's banner (`familiar/banner.py`). Steam's toasts were tried first and cut answers off after one line.

The backend only reads and writes files in the deck user's home and starts the watcher. It reads the API key only in `key_entry.py`, to check and save a new one; the panel gets whether there is a key, its last 4 characters and whether it works, never the key.

## Build

From the repo root, with Node 22 and Python 3:

```
cd decky-plugin && npm ci && npm run build && cd ..
bash scripts/package_plugin.sh familiar
```

That makes `out/familiar.zip`, with one top folder `familiar/`, ready for Decky's Install plugin from URL or from ZIP. Releases are built the same way by `.github/workflows/release.yml`.

## Layout

- `main.py`: backend. Runs and supervises the watcher, sends new answers to the panel, reads the status file, usage log and recap, and writes settings. Runs as the `deck` user (`"flags": []`).
- `setup_env.py`: first-run setup for a plugin install without `~/familiar/venv`: a venv in the plugin's data folder, the pinned core libraries, the Piper voice checked by sha256, and a rebuild if a SteamOS update breaks the venv. Progress goes to `setup.json` in the data folder; `main.py` exposes `start_setup` and `setup_status` for the panel. The developer install skips it.
- `key_entry.py`: the API key from the panel's API key section. Typed: `set_key` checks it with one GET of Anthropic's models list (free), then writes `key` in the config folder (`~/.config/familiar`, or the plugin's settings folder for a plugin install), mode 600, atomically, and restarts the watcher so it reads the new key. A key Anthropic refuses is not saved; one it could not check (no network) is. Use my phone: `start_key_page` serves one small page on the Deck's local network address for 5 minutes, at a URL with a random one-time token, shown as a QR code. Other paths get 404. The phone posts the key through the same check and save, and the page closes after one key. With no network the page does not start and the panel says so. The page is plain HTTP on the home network, so the key crosses it unencrypted once; typing it in the panel avoids that.
- `src/index.tsx`: frontend. The Quick Access panel, in the brand colors from `docs/brand.md`. `src/key.tsx` is its API key section; its QR code comes from `qrcode-generator` (MIT, no dependencies).
- `plugin.json`, `package.json`: Decky metadata and build tools (from the official decky-plugin-template).

MIT licensed, see `LICENSE` at the repo root. The name Familiar and the cat art are not covered.
