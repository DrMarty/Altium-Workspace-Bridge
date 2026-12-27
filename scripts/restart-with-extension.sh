#!/usr/bin/env bash
# restart-with-extension.sh [install|remove]   Polite close (never forced), change the extension, reopen Develop. Holds the shared Altium turn.
set -uo pipefail
cd "$(dirname "$0")/.."; ACTION="${1:-install}"
LOCK=/home/adom/project/aiflow-altium/boards/.altium.lock; [ -e "$LOCK" ] || LOCK=/tmp/altium-turn.lock
exec 9>"$LOCK"; flock -w 5 9 || { echo "ERROR: another job is using Altium; nothing was changed"; exit 1; }
B(){ timeout 100 adom-bridge --ai-thread altium-workspace-bridge "$@" 9>&-; }
count(){ B altium_instances '{}' | python3 -c "import json,sys;d=json.load(sys.stdin);print(d['count'] if d.get('success') else 'unknown')"; }
S(){ python3 -c "import json,sys;d=json.load(sys.stdin);print({k:d.get(k) for k in('success','error','errorCode','edition','pid','closed') if k in d})"; }
if [ "$(count)" != 0 ]; then
  open=$(B altium_agent_start '{}' >/dev/null; B altium_state '{}' | python3 -c "import json,sys;d=json.load(sys.stdin);l=(d.get('logical') or {}).get('data');print('unknown' if l is None else len(l['documents']))")
  [ "$open" = 0 ] || { echo "ERROR: open documents: $open; Altium was not closed"; exit 1; }
  B altium_close '{}' | S
  for i in $(seq 15); do n=$(count); [ "$n" = 0 ] && break; sleep 2; done
  [ "$n" = 0 ] || { echo "ERROR: Altium has not closed ($n); it was not forced"; exit 1; }
fi
scripts/install-extension.sh "$ACTION"; r=$?
B altium_launch '{"install":"develop"}' | S          # reopen whatever happened above
exit $r
