#!/usr/bin/env bash
# check-sdk.sh [--record]   Compare the Altium SDK members the extension uses with the list kept for that build
# (extension/sdk-used/<.NET version>.txt), for every Altium found.
# Run it after an Altium update, before adding the version to bridge/tested.json. --record: accept what the Altium installations have now.
# Needs scripts/build-extension.sh release first. Env: DOTNET, ALTIUM_DIRS as in build-extension.sh. Exit 1: something differs.
set -euo pipefail
cd "$(dirname "$0")/.."
DOTNET="${DOTNET:-$HOME/.dotnet/dotnet}"
export DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1 DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=1
if [ -n "${ALTIUM_DIRS:-}" ]; then IFS=: read -ra dirs <<< "$ALTIUM_DIRS"; else dirs=(/mnt/?/"Program Files"/Altium/*); fi
"$DOTNET" build scripts/sdk-check/sdk-check.csproj -c Release -v q >&2
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT; bad=0; seen=0
for d in "${dirs[@]}"; do
  tfm=$(grep -oE '"tfm": *"net[0-9.]+' "$d/X2.runtimeconfig.json" 2>/dev/null | grep -oE 'net[0-9.]+$') || continue
  name="$(basename "$d") $(python3 -c 'import sys;sys.path.insert(0,"bridge");import extension;print(extension.file_version(sys.argv[1]))' "$d/X2.EXE")"
  [ -d "dist/extension/$tfm" ] || { echo "$name: no $tfm build of the extension in dist"; bad=1; continue; }
  seen=1; rc=0; LIST=extension/sdk-used/$tfm.txt
  "$DOTNET" scripts/sdk-check/bin/Release/net10.0/sdk-check.dll "dist/extension/$tfm" "$d/System" > "$T/now" || rc=$?
  [ $rc -le 1 ] || { bad=1; continue; }
  if [ "${1:-}" = --record ]; then [ $rc = 0 ] && mkdir -p extension/sdk-used && cp "$T/now" "$LIST"; fi
  if diff "$LIST" "$T/now" > "$T/diff" 2>&1; then echo "$name: $(wc -l < "$T/now") SDK types and members, no change"
  else echo "$name: differs from $LIST (< listed, > in this Altium)"; cat "$T/diff"; bad=1; fi
done
[ $seen = 1 ] || { echo "ERROR: no Altium to compare"; exit 1; }
exit $bad
