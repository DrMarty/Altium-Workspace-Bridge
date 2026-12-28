#!/usr/bin/env bash
# restart-with-extension.sh <install|remove> <installation, e.g. AD26>   For developers: polite close (never forced), change the
# extension, reopen the same Altium. ALTIUM_LOCK: lock file shared with other jobs that drive this PC's Altium.
set -uo pipefail
ACTION="$1"; INSTALL="$2"; LOCK="${ALTIUM_LOCK:-/tmp/altium-turn.lock}"
exec 9>"$LOCK"; flock -w 5 9 || { echo "ERROR: another job is using Altium; nothing was changed"; exit 1; }
B(){ timeout 100 adom-bridge --ai-thread altium-workspace-bridge "$@" 9>&-; }
count(){ B altium_instances '{}' | python3 -c "import json,sys;d=json.load(sys.stdin);print(d['count'] if d.get('success') else 'unknown')"; }
S(){ python3 -c "import json,sys;d=json.load(sys.stdin);print({k:d[k] for k in('success','error','errorCode','edition','pid','closed','changed','build','extensionsListed','backup') if d.get(k) not in (None,'')});sys.exit(not d.get('success'))"; }
if [ "$(count)" != 0 ]; then
  open=$(B altium_agent_start '{}' >/dev/null; B altium_state '{}' | python3 -c "import json,sys;d=json.load(sys.stdin);l=(d.get('logical') or {}).get('data');print('unknown' if l is None else len(l['documents']))")
  [ "$open" = 0 ] || { echo "ERROR: open documents: $open; Altium was not closed"; exit 1; }
  B altium_close '{}' | S
  for i in $(seq 15); do n=$(count); [ "$n" = 0 ] && break; sleep 2; done
  [ "$n" = 0 ] || { echo "ERROR: Altium has not closed ($n); it was not forced"; exit 1; }
fi
B altiumws_extension "{\"action\":\"$ACTION\",\"install\":\"$INSTALL\"}" | S; r=$?
B altium_launch "{\"install\":\"$INSTALL\"}" | S          # reopen whatever happened above
exit $r
