#!/usr/bin/env bash
# Test, build and install the working copy on this PC. Publishes nothing.
set -euo pipefail
cd "$(dirname "$0")/.."
python3 test/test_bridge.py 2>&1 | tail -3
python3 test/test_live.py 2>&1 | tail -3
python3 test/test_extension.py 2>&1 | tail -3
scripts/build.sh
python3 -I -m http.server 47392 --bind 127.0.0.1 --directory dist >/dev/null 2>&1 &
SERVER=$!; trap 'kill $SERVER' EXIT
sleep 1
AB=(adom-bridge --ai-thread altium-workspace-bridge)
"${AB[@]}" bridge_dev_mode '{"name":"altium-workspace","on":false}' >/dev/null 2>&1 || true
"${AB[@]}" bridge_install '{"manifestUrl":"http://127.0.0.1:47392/manifest.json","force":true}'
"${AB[@]}" bridge_dev_mode '{"name":"altium-workspace","on":true}' >/dev/null
