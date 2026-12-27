#!/usr/bin/env bash
# Rebuild and hand the running Altium the new commands. No restart, unless the shim itself changed.
set -euo pipefail
cd "$(dirname "$0")/.."
scripts/build-extension.sh 2>&1 | grep -E 'error|OK:|ERROR' | sort -u
M=/mnt/c/Users/User/AppData/Local/AdomWorkspace/module
for f in deps.json pdb dll; do cp --no-preserve=all "dist/extension/module/AdomWorkspace.Impl.$f" "$M/"; done
cmp dist/extension/module/AdomWorkspace.Impl.dll "$M/AdomWorkspace.Impl.dll" && echo "OK: module updated"
