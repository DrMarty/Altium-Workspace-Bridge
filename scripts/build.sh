#!/usr/bin/env bash
# Build the runtime zip and a local manifest into dist/.
set -euo pipefail
cd "$(dirname "$0")/.."
VER=$(python3 -c 'import json;print(json.load(open("bridge/bridge.json"))["version"])')
ZIP="altium-workspace-bridge-v$VER.zip"
mkdir -p dist && rm -f dist/*.zip dist/manifest.json
[ -d dist/extension ] || { echo "ERROR: run scripts/build-extension.sh first"; exit 1; }
(cd bridge && zip -qX "../dist/$ZIP" server.py live.py library.py schfile.py extension.py bridge.json tested.json about.json)
(cd dist && zip -qXr "$ZIP" extension)
python3 - "$VER" "$ZIP" <<'PY'
import hashlib,json,sys
ver,name=sys.argv[1:]
data=open("dist/"+name,"rb").read()
json.dump({"manifest_version":1,"name":"altium-workspace","version":ver,"url":"http://127.0.0.1:47392/"+name,"sha256":hashlib.sha256(data).hexdigest(),
           "size":len(data),"verbPrefixes":["altiumws_"],"healthEndpoint":"/health"},open("dist/manifest.json","w"),indent=2)
PY
echo "OK: dist/$ZIP"
