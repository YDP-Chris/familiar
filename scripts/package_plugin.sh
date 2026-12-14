#!/usr/bin/env bash
# Build the Familiar plugin as a zip a fresh Deck can install, with Familiar's code,
# prompts and starting files in its defaults/ folder. First-run setup (setup_env.py)
# then makes the venv, unpacks Piper and downloads the voice; nothing comes from a
# clone of this repo.
#
# Usage: bash scripts/package_plugin.sh [folder]
#   folder: the plugin folder name, default "familiar". "familiar-fresh" makes a
#   second copy, named "Familiar Fresh" in Decky, that keeps all its files in its own
#   folders, for testing a fresh install beside Chris's real one.
# Output: out/<folder>/ and out/<folder>.zip
set -euo pipefail

FOLDER="${1:-familiar}"
case "$FOLDER" in
  familiar) NAME="Familiar" ;;
  familiar-fresh) NAME="Familiar Fresh" ;;
  *) echo "folder must be familiar or familiar-fresh" >&2; exit 1 ;;
esac

REPO="$(cd "$(dirname "$0")/.." && pwd)"
PLUGIN="$REPO/decky-plugin"
OUT="$REPO/out"
STAGE="$OUT/$FOLDER"

cd "$PLUGIN"
[ -d node_modules ] || npm ci
npm run build

rm -rf "$STAGE" "$OUT/$FOLDER.zip"
mkdir -p "$STAGE/dist" "$STAGE/defaults/familiar" "$STAGE/defaults/prompts" "$STAGE/defaults/builds"
cp package.json main.py setup_env.py key_entry.py log_share.py updates.py requirements-core.lock requirements-talk.lock README.md "$STAGE/"
cp dist/index.js "$STAGE/dist/"
# The name is in plugin.json and also baked into the built panel code: @decky/api
# routes every backend call by it. Both must change, or Familiar Fresh's panel calls
# the real Familiar's backend.
python - "$PLUGIN/plugin.json" "$STAGE/plugin.json" "$STAGE/dist/index.js" "$NAME" <<'PY'
import json, sys
src, dst, bundle, name = sys.argv[1:]
data = json.load(open(src))
old = data["name"]
data["name"] = name
open(dst, "w").write(json.dumps(data, indent=2) + "\n")
code = open(bundle, encoding="utf-8").read()
baked = "const manifest = " + json.dumps({"name": old}, separators=(",", ":")) + ";"
if code.count(baked) != 1:
    sys.exit(f"could not find the plugin name in {bundle}; not packaging")
code = code.replace(baked, "const manifest = " + json.dumps({"name": name}) + ";")
open(bundle, "w", encoding="utf-8").write(code)
PY
cp "$REPO"/familiar/*.py "$STAGE/defaults/familiar/"
cp "$REPO"/prompts/*.md "$STAGE/defaults/prompts/"
# Only the template: the other build files are Chris's characters.
cp "$REPO/builds/_template.md" "$STAGE/defaults/builds/"
cp "$REPO/config.example.toml" "$STAGE/defaults/"
cp "$REPO/LICENSE" "$STAGE/" 2>/dev/null || true
cp "$REPO/docs/third-party.md" "$STAGE/THIRD_PARTY.md"

cd "$OUT"
python -m zipfile -c "$FOLDER.zip" "$FOLDER/"
echo "Built $OUT/$FOLDER.zip ($(du -h "$FOLDER.zip" | cut -f1))"
