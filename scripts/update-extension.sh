#!/usr/bin/env bash
# Developers only: rebuild and hand an Altium that runs a debug build (build-extension.sh debug) the new commands. No restart.
# Env: MODULE_DIR = AdomWorkspace/module in the Windows user's AppData/Local, as seen from here; NET (default net10.0).
set -euo pipefail
cd "$(dirname "$0")/.."
: "${MODULE_DIR:?set MODULE_DIR, e.g. /mnt/c/Users/<you>/AppData/Local/AdomWorkspace/module}"
scripts/build-extension.sh debug 2>&1 | grep -E 'error|ERROR' | sort -u || true
src=dist/extension/${NET:-net10.0}/AdomWorkspace.Impl
mkdir -p "$MODULE_DIR"; for f in pdb dll; do cp --no-preserve=all "$src.$f" "$MODULE_DIR/"; done
cmp "$src.dll" "$MODULE_DIR/AdomWorkspace.Impl.dll" && echo "OK: module updated"
