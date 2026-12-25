#!/bin/sh
# Turns monitoring off for Radarr movies that are monitored AND already have a file.
K=$(sed -n 's:.*<ApiKey>\(.*\)</ApiKey>.*:\1:p' /config/config.xml)
B=http://localhost:7878/api/v3
ids=$(curl -s -H "X-Api-Key: $K" $B/movie | jq -c '[.[] | select(.monitored and .hasFile) | .id]')
n=$(echo "$ids" | jq length)
[ "$n" -gt 0 ] && echo "{\"movieIds\":$ids,\"monitored\":false}" | curl -s -o /dev/null -H "X-Api-Key: $K" -H 'Content-Type: application/json' -X PUT --data @- $B/movie/editor
echo "$(date '+%F %T') unmonitored $n downloaded movies"
