#!/bin/sh
# Runs Jellyfin's "Refresh Guide" scheduled task. Key is in ./api-key (root only).
D=$(dirname "$0"); K=$(cat "$D/api-key"); U=http://127.0.0.1:8096
H="Authorization: MediaBrowser Token=\"$K\""
ID=$(curl -s -H "$H" $U/ScheduledTasks | python3 -c "import sys,json;print(next(t['Id'] for t in json.load(sys.stdin) if t.get('Key')=='RefreshGuide'))")
curl -s -o /dev/null -w 'start http=%{http_code}\n' -X POST -H "$H" $U/ScheduledTasks/Running/$ID
for i in $(seq 1 24); do
  S=$(curl -s -H "$H" $U/ScheduledTasks/$ID | python3 -c "import sys,json;d=json.load(sys.stdin);print(d['State'],d.get('CurrentProgressPercentage'),(d.get('LastExecutionResult') or {}).get('Status'))")
  echo "$S"; case "$S" in Idle*) break;; esac; sleep 10
done
echo "channels: $(curl -s -H "$H" "$U/LiveTv/Channels?limit=1" | python3 -c "import sys,json;print(json.load(sys.stdin)['TotalRecordCount'])")"
