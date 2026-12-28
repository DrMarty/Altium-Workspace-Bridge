#!/usr/bin/env bash
# build-extension.sh [release|debug]   Build the Altium extension into dist/extension/<.NET version>. Installs nothing.
# One build per .NET version hosted by the Altium installations found (net8.0: 26.1 to 26.11, net10.0: 26.12 on).
# Env: DOTNET (default ~/.dotnet/dotnet), ALTIUM_DIRS (installation folders, separated by ':').
set -euo pipefail
cd "$(dirname "$0")/../extension"
case "${1:-release}" in release) CONF=Release;; debug) CONF=Debug;; *) echo "ERROR: use release or debug"; exit 1;; esac
DOTNET="${DOTNET:-$HOME/.dotnet/dotnet}"
export DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1 DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=1
if [ -n "${ALTIUM_DIRS:-}" ]; then IFS=: read -ra dirs <<< "$ALTIUM_DIRS"; else dirs=(/mnt/?/"Program Files"/Altium/*); fi
rm -rf ../dist/extension
for d in "${dirs[@]}"; do
  tfm=$(grep -oE '"tfm": *"net[0-9.]+' "$d/X2.runtimeconfig.json" 2>/dev/null | grep -oE 'net[0-9.]+$') || continue
  out=../dist/extension/$tfm; [ -d "$out" ] && continue
  echo "== $CONF $tfm against $d"
  "$DOTNET" build AdomWorkspace/AdomWorkspace/AdomWorkspace.csproj -c $CONF -v m -p:EnableWindowsTargeting=true "-p:AltiumSystemDir=$d/System"
  mkdir -p "$out"; cp AdomWorkspace/AdomWorkspace/bin/$CONF/$tfm-windows/* AdomWorkspace/AdomWorkspace/Images/.*Image.png "$out/"
  [ $CONF = Release ] || cp AdomWorkspace/AdomWorkspace.Impl/bin/$CONF/$tfm-windows/AdomWorkspace.Impl.* "$out/"
done
ls ../dist/extension/*/AdomWorkspace.dll > /dev/null || { echo "ERROR: no Altium installation with a readable .NET version was found"; exit 1; }
[ $CONF = Debug ] || python3 -I - ../dist/extension "$HOME" "$USER" <<'PY'
import os, re, sys
bad = []
for folder, _, files in os.walk(sys.argv[1]):
    for f in files:
        b = open(os.path.join(folder, f), "rb").read()
        for text in (b.decode("latin-1"), b.decode("utf-16le", "ignore"), b[1:].decode("utf-16le", "ignore")):
            bad += ["%s: %s" % (f, m[0]) for m in re.finditer(r"/home/\w+|/mnt/[a-z]/|[A-Za-z]:\\Users\\\w+|HotReloadHost|" + re.escape(sys.argv[2]), text)]
if bad: sys.exit("ERROR: the release files hold paths of this PC or developer code:\n" + "\n".join(sorted(set(bad))))
print("OK: no paths of this PC and no hot-reload code in the release files")
PY
