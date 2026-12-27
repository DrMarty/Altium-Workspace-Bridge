#!/usr/bin/env bash
# Build the Altium extension (Debug, hot-reloadable) into dist/extension. Installs nothing.
# Env: DOTNET (default: dotnet), ALTIUM_SYSTEM, MODULE_DIR (Windows folder the module will be loaded from).
set -euo pipefail
cd "$(dirname "$0")/../extension"
DOTNET="${DOTNET:-$HOME/.dotnet/dotnet}"
ALTIUM_SYSTEM="${ALTIUM_SYSTEM:-/mnt/c/Program Files/Altium/ADDevelop/System}"
MODULE_DIR="${MODULE_DIR:-C:\\Users\\User\\AppData\\Local\\AdomWorkspace\\module}"
export DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1 DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=1
src="$(mktemp --suffix=.cs)"; trap 'rm -f "$src"' EXIT
printf 'namespace Altium.Designer.HotReload { internal static class HotReloadBuild { public const string ModulePath = @"%s"; } }\n' \
  "$MODULE_DIR\\AdomWorkspace.Impl.dll" > "$src"
"$DOTNET" build AdomWorkspace/AdomWorkspace/AdomWorkspace.csproj -c Debug -v m -p:EnableWindowsTargeting=true \
  "-p:AltiumSystemDir=$ALTIUM_SYSTEM" "-p:AdomModulePathSource=$src"
out=../dist/extension; rm -rf "$out"; mkdir -p "$out/shim" "$out/module"
cp AdomWorkspace/AdomWorkspace/bin/Debug/net*-windows/* "$out/shim/"
cp AdomWorkspace/AdomWorkspace.Impl/bin/Debug/net*-windows/* "$out/module/"
python3 -I - "$out/shim/AdomWorkspace.dll" "$MODULE_DIR\\AdomWorkspace.Impl.dll" <<'PY'
import sys
if sys.argv[2].encode("utf-16le") not in open(sys.argv[1], "rb").read():
    sys.exit("ERROR: the module path was not compiled into the extension: " + sys.argv[2])
print("OK: module path compiled in:", sys.argv[2])
PY
