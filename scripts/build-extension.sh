#!/usr/bin/env bash
# Build the Altium extension (Debug, hot-reloadable) into dist/extension. Installs nothing.
# Env: DOTNET (default: dotnet), ALTIUM_SYSTEM, MODULE_DIR (Windows folder the module will be loaded from).
set -euo pipefail
cd "$(dirname "$0")/../extension"
DOTNET="${DOTNET:-dotnet}"
ALTIUM_SYSTEM="${ALTIUM_SYSTEM:-/mnt/c/Program Files/Altium/ADDevelop/System}"
MODULE_DIR="${MODULE_DIR:-C:\\ProgramData\\AdomWorkspace\\module}"
export DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1 DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=1
"$DOTNET" build AdomWorkspace/AdomWorkspace/AdomWorkspace.csproj -c Debug -v m -p:EnableWindowsTargeting=true \
  "-p:AltiumSystemDir=$ALTIUM_SYSTEM" "-p:AdomModulePath=$MODULE_DIR\\AdomWorkspace.Impl.dll"
out=../dist/extension; mkdir -p "$out/shim" "$out/module"
cp AdomWorkspace/AdomWorkspace/bin/Debug/net*-windows/* "$out/shim/"
cp AdomWorkspace/AdomWorkspace.Impl/bin/Debug/net*-windows/* "$out/module/"
